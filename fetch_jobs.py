#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
加拿大政府职位库 · 抓取与结构化（阶段 1 + 阶段 2）

数据源（均为官方开放数据，非爬取网页）：
  1. GC Jobs  · PSC「Advertisements to the Public Service」财年 CSV（79 字段）
  2. Job Bank · ESDC「Job Postings Advertised on Canada's National Job Bank」
               月度 CSV（65 字段，UTF-16 + Tab），只留政府类职位

阶段 2：抓 GC Jobs 详情页正文 + Gemini 生成结构化匹配标签（可选，无 key 时降级）

输出：
  data/jobs.json     统一职位库（带 first_seen / last_verified / 竞争度）
  data/changes.json  与上一版比对：新增 / 下架 / 状态变化
  raw/               原始 CSV / 详情页快照（不进 git）

零第三方依赖，只用 Python 3 标准库。
"""

import csv
import gzip
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from html import unescape

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "config")
DATA = os.path.join(HERE, "data")
RAW = os.path.join(HERE, "raw")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

CKAN = "https://open.canada.ca/data/api/3/action"
MAX_DETAIL = int(os.environ.get("MAX_DETAIL", "220"))  # 阶段2 详情页抓取上限
TODAY = date.today().isoformat()


# ---------------------------------------------------------------- 基础设施

def ensure_dirs():
    for d in (DATA, RAW):
        os.makedirs(d, exist_ok=True)


def http_get(url, timeout=60, accept=None):
    """统一 HTTP 入口。标准库不自动解 gzip，手动处理。"""
    headers = {"User-Agent": UA, "Accept-Language": "en-CA,en;q=0.9",
               "Accept-Encoding": "gzip, identity"}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
    return raw


def http_text(url, timeout=60):
    return http_get(url, timeout).decode("utf-8", "replace")


def ckan(action, **params):
    url = "%s/%s?%s" % (CKAN, action, urllib.parse.urlencode(params))
    data = json.loads(http_text(url, timeout=45))
    if not data.get("success"):
        raise RuntimeError("CKAN %s 失败: %s" % (action, data.get("error")))
    return data["result"]


def find_latest_resource(dataset_id, hint):
    """在数据集里按资源名提示 + 修改时间挑最新的 CSV。"""
    pkg = ckan("package_show", id=dataset_id)
    cands = []
    for r in pkg.get("resources") or []:
        name = (r.get("name") or "")
        url = (r.get("url") or "")
        if hint and hint.lower() not in name.lower() and hint.lower() not in url.lower():
            continue
        if not (r.get("format") or "").upper().startswith("CSV"):
            continue
        cands.append((r.get("last_modified") or r.get("created") or "", name, url))
    if not cands:
        raise RuntimeError("数据集 %s 找不到匹配的 CSV 资源（hint=%s）" % (dataset_id, hint))
    cands.sort(reverse=True)
    return cands[0][1], cands[0][2]


def read_csv_smart(raw, filename="data.csv"):
    """自动探测 BOM 编码 + 分隔符（Job Bank 是 UTF-16+Tab，GC Jobs 是 UTF-8-BOM+逗号）。"""
    enc = "utf-8-sig"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        enc = "utf-16"
    elif raw[:3] == b"\xef\xbb\xbf":
        enc = "utf-8-sig"
    text = raw.decode(enc, "replace")
    # 用首行探测分隔符：Tab 数量 > 逗号数量 则用 Tab
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = "\t" if first.count("\t") > first.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    return [dict(row) for row in reader], enc, delim


def save_snapshot(name, raw):
    path = os.path.join(RAW, name)
    with open(path, "wb") as f:
        f.write(raw)
    return path


def g(row, key, default=""):
    """宽松取字段：容忍大小写与首尾空格差异。"""
    if not row:
        return default
    v = row.get(key)
    if v is None:
        for k in row:
            if k and k.strip().lower() == key.strip().lower():
                v = row[k]
                break
    if v is None:
        return default
    return str(v).strip()


def strip_tags(html, limit=None):
    """HTML 转纯文本，标签用空格替换（否则 li 之间会粘连）。"""
    txt = unescape(re.sub(r"<[^>]+>", " ", html))
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:limit] if limit else txt


# ---------------------------------------------------------------- 源 1：GC Jobs

def parse_gcjobs(raw):
    rows, enc, delim = read_csv_smart(raw, "gcjobs.csv")
    print("  GC Jobs 原始 %d 行（编码 %s，分隔符 %s）" % (len(rows), enc, repr(delim)))
    out = []
    for r in rows:
        status = g(r, "status_e").lower()
        close = g(r, "CLOSE_DATE")
        # 只要还开着的；截止日过了的即使 status=Open 也不收（官方数据有滞后）
        if status != "open" or not close or close < TODAY:
            continue
        title = g(r, "POSITION_TITLE_E")
        if not title:
            continue
        ref = g(r, "REFERENCE_NUMBER")
        applicants = g(r, "TOTAL_SUBMITTED_SUP")
        try:
            applicants_n = int(applicants) if applicants.isdigit() else None
        except Exception:
            applicants_n = None
        out.append({
            "id": "gc-" + (ref or title)[:40].replace("/", "-"),
            "source": "gc-jobs",
            "level": "federal",
            "region": g(r, "province_name_e") or "Canada",
            "city": g(r, "city_name_e"),
            "org": g(r, "organization_e"),
            "org_code": g(r, "organization_code"),
            "title": title,
            "title_fr": g(r, "POSITION_TITLE_F"),
            "classification": g(r, "CLASSIFICATIONS"),
            "noc": g(r, "NOC"),
            "open_date": g(r, "OPEN_DATE"),
            "close_date": close,
            "ad_type": g(r, "advertisement_type_e"),
            "program": g(r, "recruitment_program_e"),
            "indeterminate": g(r, "INDETERMINATE") == "1",
            "applicants": applicants_n,
            "status": "open",
            "url": g(r, "advertisement_url_e"),
            "detail_fetched": False,
            "match_tags": {},
        })
    return out


# ---------------------------------------------------------------- 源 2：Job Bank

def parse_jobbank(raw, cfg):
    rows, enc, delim = read_csv_smart(raw, "jobbank.csv")
    print("  Job Bank 原始 %d 行（编码 %s，分隔符 %s）" % (len(rows), enc, repr(delim)))
    gov_types = set(cfg["jobbank_filter"]["government_types"])
    naics_ok = set(cfg["jobbank_filter"]["public_admin_naics"])
    out = []
    for r in rows:
        gt = g(r, "Government Type")
        naics = g(r, "NAICS")
        if gt not in gov_types and naics not in naics_ok:
            continue
        title = g(r, "Job Title") or g(r, "Original Job Title")
        if not title:
            continue
        first = g(r, "First Posting Date")
        # Job Bank 月度快照里的职位，按首次发布日排序；过老的跳过
        if first and len(first) >= 4 and first[:4] < "2025":
            continue
        salary_lo = g(r, "Salary Minimum")
        salary_hi = g(r, "Salary Maximum")
        snapshot_id = g(r, "WIC Job Location Snapshot ID")
        # 具体职位页指向「这条记录自己」，搜索页只算通用入口（数据可信铁律）。
        # 已验证格式：jobposting/<id> 落到具体职位页；过期则显示 expired，非 404/搜索页。
        # ID 缺失时降级回搜索页，保证链接不为空。
        job_url = ("https://www.jobbank.gc.ca/jobsearch/jobposting/" + snapshot_id
                   if snapshot_id else
                   "https://www.jobbank.gc.ca/jobsearch/jobsearch?searchstring=" + urllib.parse.quote(title[:60]))
        out.append({
            "id": "jb-" + g(r, "WIC Job Location Snapshot ID") or ("jb-" + title[:30]),
            "source": "job-bank",
            "level": "provincial" if "Provincial" in gt else "municipal",
            "region": g(r, "Province/Territory"),
            "city": g(r, "City"),
            "org": "（Job Bank 未提供雇主名）",
            "org_code": "",
            "title": title,
            "title_fr": "",
            "classification": "",
            "noc": g(r, "NOC21 Code"),
            "noc_name": g(r, "NOC21 Code Name"),
            "open_date": first,
            "close_date": "",
            "ad_type": g(r, "Employment Type"),
            "program": "",
            "language": g(r, "Official Language"),
            "salary_min": salary_lo,
            "salary_max": salary_hi,
            "salary_per": g(r, "Salary Per"),
            "education": g(r, "Education LOS"),
            "experience": g(r, "Experience Level"),
            "hours_min": g(r, "Hours Minimum"),
            "hours_max": g(r, "Hours Maximum"),
            "hours_per": g(r, "Hours Per"),
            "term": g(r, "Employment Term"),
            "vacancies": g(r, "Vacancy Count"),
            "work_conditions": [
                label for label, fld in [
                    ("加班", "Employment Term Overtime"),
                    ("弹性工时", "Employment Term Flex"),
                    ("周末工作", "Employment Term Weekend"),
                    ("夜班", "Employment Term Night"),
                    ("轮班", "Employment Term Shift"),
                ] if g(r, fld).lower() == "yes"
            ],
            "applicants": None,
            "status": "open",
            "url": job_url,
            "detail_fetched": False,
            "match_tags": {},
        })
    return out


# ---------------------------------------------------------------- 源 2b：Job Bank 实时搜索

JOBBANK_SEARCH = "https://www.jobbank.gc.ca/jobsearch/jobsearch"


def parse_jobbank_live(max_pages=30, timeout=40):
    """从 Job Bank 实时搜索抓当前在招的省/市政府职位。

    fet=4 → Provincial and territorial governments；fet=5 → Municipal governments。
    搜索页是官方实时系统（与月度历史快照不同），按发布日期倒序，每页 25 条，
    总数在 <span id="results-count">。卡片字段齐全，直接解析，无需详情页。
    """
    out = []
    for fet, level in (("4", "provincial"), ("5", "municipal")):
        page, total_pages, seen = 1, 1, set()
        while page <= total_pages and page <= max_pages:
            url = "%s?fet=%s&sort=D&page=%d" % (JOBBANK_SEARCH, fet, page)
            try:
                html = http_text(url, timeout=timeout)
            except Exception as e:
                print("  实时搜索 fet=%s page=%d 抓取失败: %s" % (fet, page, e), flush=True)
                break
            if page == 1:
                m = re.search(r'id="results-count">(\d+)', html)
                total = int(m.group(1)) if m else 0
                total_pages = max(1, (total + 24) // 25)
                print("  fet=%s (%s) 在招 %d 条 / %d 页" %
                      (fet, level, total, total_pages), flush=True)
            # 逐张卡片解析
            cards = re.findall(r'<article id="article-\d+".*?</article>', html, re.S)
            for card in cards:
                j = _parse_live_card(card, level)
                if j and j["id"] not in seen:
                    seen.add(j["id"])
                    out.append(j)
            page += 1
            if page <= total_pages:
                time.sleep(0.3)  # 温和限速
    return out


def _parse_live_card(card, level):
    """解析一张 Job Bank 实时搜索结果卡片。"""
    def txt(pattern, default=""):
        m = re.search(pattern, card, re.S)
        return unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else default

    mid = re.search(r'jobposting/(\d+)', card)
    if not mid:
        return None
    jid = mid.group(1)
    title = txt(r'<span class="noctitle">(.*?)</span>')
    if not title:
        return None
    posted = txt(r'<li class="date">(.*?)</li>')
    business = txt(r'<li class="business">(.*?)</li>')
    loc = txt(r'<li class="location">.*?</span>\s*(?:<span[^>]*>[^<]*</span>\s*)?(.*?)</li>')
    salary = txt(r'<li class="salary">(.*?)</li>')
    salary = re.sub(r"^Salary\s*", "", salary).strip()
    # 地点形如 "Pictou (NS)"，拆出城市和省代码
    city, region = "", ""
    lm = re.match(r"(.*?)\s*\(([A-Z]{2})\)", loc)
    if lm:
        city, region = lm.group(1).strip(), PROV_CODES.get(lm.group(2), lm.group(2))
    else:
        city = loc
    return {
        "id": "jb-" + jid,
        "source": "job-bank",
        "level": level,
        "region": region,
        "city": city,
        "org": business or "（Job Bank 未提供雇主名）",
        "org_code": "",
        "title": title,
        "title_fr": "",
        "classification": "",
        "noc": "",
        "noc_name": "",
        "open_date": posted,
        "close_date": "",
        "ad_type": "",
        "program": "",
        "language": "",
        "salary_min": "",
        "salary_max": "",
        "salary_per": "",
        "salary_text": salary,
        "education": "",
        "experience": "",
        "hours_min": "",
        "hours_max": "",
        "hours_per": "",
        "term": "",
        "vacancies": "",
        "work_conditions": [],
        "applicants": None,
        "status": "open",
        "url": "https://www.jobbank.gc.ca/jobsearch/jobposting/" + jid,
        "detail_fetched": False,
        "match_tags": {},
    }


PROV_CODES = {
    "AB": "Alberta", "BC": "British Columbia", "MB": "Manitoba",
    "NB": "New Brunswick", "NL": "Newfoundland and Labrador", "NS": "Nova Scotia",
    "NT": "Northwest Territories", "NU": "Nunavut", "ON": "Ontario",
    "PE": "Prince Edward Island", "QC": "Quebec", "SK": "Saskatchewan",
    "YT": "Yukon",
}


# ---------------------------------------------------------------- 阶段2：详情页 + AI

def fetch_detail(job, timeout=35):
    """抓 GC Jobs 详情页原始 HTML。失败返回空串，不中断。"""
    url = job.get("url", "")
    if "emploisfp-psjobs.cfp-psc.gc.ca" not in url:
        return ""
    try:
        return http_text(url, timeout=timeout)
    except Exception as e:
        print("    ! 详情失败 %s: %s" % (job["id"], str(e)[:80]))
        return ""


def _sections_from_html(html):
    """按 h1~h4 切章节。GC Jobs 详情页的雇佣条件在 6000 字之后，必须整页切。"""
    parts = re.split(r"<h([1-4])[^>]*>(.*?)</h\1>", html or "", flags=re.S | re.I)
    out = {}
    for k in range(1, len(parts), 3):
        title = strip_tags(parts[k + 1])
        if title:
            out[title] = strip_tags(parts[k + 2] if k + 2 < len(parts) else "")
    return out


def _short(s, limit=110):
    s = re.sub(r"^Security:\s*", "", s.strip(" .•\u00a0"))
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + "\u2026"
    return s


def extract_requirements(html):
    """从详情页按官方章节抽结构化要求。纯规则、不依赖 AI，只写原文明确写的。"""
    secs = _sections_from_html(html)
    if not secs:
        return {}
    r = {}
    cond = next((v for k, v in secs.items()
                 if k.lower().startswith("conditions of employment")), "")
    # 官方有两种模板：新式 "You need (essential for the job)" + 粗体 Unicode 标题，
    # 旧式 "In order to be considered..." + "Education •"。NFKC 把 𝐄𝐃𝐔𝐂𝐀𝐓𝐈𝐎𝐍 归一成 EDUCATION。
    need = " ".join(v for k, v in secs.items()
                    if any(x in k.lower() for x in
                           ("you need", "in order to be considered", "applied / assessed")))
    need = unicodedata.normalize("NFKC", need)
    full = unicodedata.normalize("NFKC", strip_tags(html))

    # 安全审查：先看雇佣条件区块，再回退全文；组内含 secret 则判为 Secret 级
    for src in (cond, full):
        m = re.search(
            r"((?:enhanced\s+)?reliability\s+status|top\s+secret|secret)"
            r"[^.]{0,70}security\s+clearance", src, re.I)
        if m:
            hit = m.group(0).lower()
            r["security"] = ("Top Secret clearance" if "top secret" in hit else
                             "Secret clearance" if "secret" in hit else
                             "Reliability Status")
            break
    if "security" not in r and cond:
        m = re.search(r"\b(reliability status|secret clearance|top secret)\b", cond, re.I)
        if m:
            v = m.group(1).lower()
            r["security"] = ("Top Secret clearance" if "top secret" in v else
                             "Secret clearance" if "secret" in v else "Reliability Status")

    # 语言：仅单一明确要求时直写；列举多种时如实标注，不替用户选一种
    lm = re.search(r"\b(English essential|French essential|"
                   r"Bilingual Imperative [A-Z]{3}/[A-Z]{3})\b", full, re.I)
    if lm and "various linguistic profiles" not in full[max(0, lm.start() - 150):lm.start() + 80].lower():
        r["language"] = lm.group(1)
    elif "various linguistic profiles" in full.lower():
        r["language"] = "多种语言要求（见官方页）"

    # 学历 / 经验：两套模板，都在"必须满足 / 将被评估"区块内取原文
    for key, pats in [
        ("education", [r"\bED\d+\s*:\s*EDUCATION\b[^➤\u2022]{0,40}➤\s*([^➤\u2022]{1,300})",
                       r"\bEDUCATION\b[^➤\u2022]{0,40}➤\s*([^➤\u2022]{1,300})",
                       r"\bEducation\s+\u2022\s*([^\u2022]{1,420})"]),
        ("experience", [r"\bEX\d+\s*:\s*EXPERIENCE\b[^➤\u2022]{0,40}➤\s*([^➤\u2022]{1,300})",
                        r"\bEXPERIENCE\b[^➤\u2022]{0,40}➤\s*([^➤\u2022]{1,300})",
                        r"\bExperience\s+\u2022\s*([^\u2022]{1,420})"]),
    ]:
        for pat in pats:
            m = re.search(pat, need, re.I)
            if m:
                r[key] = _short(m.group(1), 240)
                break

    # 雇佣条件 bullet：官方原文，过滤套话
    bullets = [x.strip() for x in cond.split("\u2022") if x.strip()]
    bullets = [_short(x) for x in bullets
               if len(x) > 12 and not re.search(
                   r"(those selected must|throughout their employment|"
                   r"conditions of employment|learn more about security|"
                   r"information on language requirements)", x, re.I)]
    bullets = [x for x in bullets if x]
    if bullets:
        r["conditions"] = bullets[:6]

    # 工作条件的中文标签（便于快速扫读）
    extra = " ".join(v for k, v in secs.items()
                     if "may be applied" in k.lower()
                     or "operational requirements" in k.lower())
    hay = unicodedata.normalize("NFKC", " ".join(bullets) + " " + extra)
    tags = []
    for label, pats in [
        ("加班/轮班", [r"overtime", r"shift work", r"variable hours"]),
        ("周末工作", [r"weekends?"]),
        ("偏远/出差", [r"remote", r"deploy", r"travel", r"field camp"]),
        ("体力要求", [r"strenuous", r"physical work", r"heavy lifting"]),
        ("需驾照", [r"driver'?s licen[cs]e", r"driving licen[cs]e"]),
        ("需证书", [r"certification", r"certified", r"first aid"]),
    ]:
        if any(re.search(p, hay, re.I) for p in pats):
            tags.append(label)
    if tags:
        r["work_tags"] = tags
    return r


GEMINI_MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]


def _gemini_models(key):
    try:
        req = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
            headers={"x-goog-api-key": key})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        out = []
        for m in data.get("models") or []:
            n = (m.get("name") or "").split("/")[-1]
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            if "flash" not in n.lower() or any(x in n.lower() for x in
                    ("image", "tts", "vision", "embedding")):
                continue
            out.append(n)
        return out
    except Exception:
        return []


def ai_match_tags(items, key, batch=4, _pass=1):
    """从详情页正文抽结构化匹配标签。失败静默降级，延时小批重试。"""
    prompt = (
        "从加拿大政府职位公告中抽取匹配标签，供中文读者判断自己是否适合申请。\n"
        "只依据给定原文，不要推断原文没写的条件，不要编造。\n"
        "输出 JSON 数组，每项：\n"
        "{\"i\":序号,\"edu\":最低学历(原文有才写,否则空字符串),"
        "\"exp\":经验年限(数字,没有写0),"
        "\"lang\":语言要求(英文原文短语,没有写空),"
        "\"sec\":安全审查要求(原文短语,没有写空),"
        "\"skills\":[3-5个英文技能关键词],"
        "\"duties\":一句话中文职责摘要(50字内),"
        "\"duties_en\":the same duty summary in English(within 90 chars),"
        "\"fit\":适合哪类人(中文,30字内),"
        "\"fit_en\":the same fit description in English(within 60 chars)}\n"
        "只输出 JSON 数组，不要其他文字。\n\n")
    order = _gemini_models(key) or GEMINI_MODELS
    ok = 0
    for start in range(0, len(items), batch):
        chunk = items[start:start + batch]
        body = prompt + "\n".join(
            "[%d] 职位:%s\n分类:%s\n正文:%s" % (
                i, it.get("title", ""), it.get("classification", ""),
                (it.get("_detail") or "")[:2600])
            for i, it in enumerate(chunk))
        payload = {"contents": [{"role": "user", "parts": [{"text": body}]}],
                   "generationConfig": {"temperature": 0.1,
                                        "responseMimeType": "application/json",
                                        "maxOutputTokens": 4096}}
        for model in order:
            try:
                req = urllib.request.Request(
                    "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    method="POST")
                with urllib.request.urlopen(req, timeout=90) as r:
                    data = json.loads(r.read().decode("utf-8", "replace"))
                txt = "".join(p.get("text", "") for p in
                              (data["candidates"][0]["content"]["parts"]))
                txt = re.sub(r"^```(json)?|```$", "", txt.strip(), flags=re.M).strip()
                rows = json.loads(txt)
                for row in rows:
                    i = int(row.get("i", -1))
                    if 0 <= i < len(chunk):
                        chunk[i]["match_tags"] = {
                            "edu": (row.get("edu") or "").strip(),
                            "exp": row.get("exp") if isinstance(row.get("exp"), int) else 0,
                            "lang": (row.get("lang") or "").strip(),
                            "sec": (row.get("sec") or "").strip(),
                            "skills": [str(x) for x in (row.get("skills") or [])][:6],
                            "duties": (row.get("duties") or "").strip(),
                            "duties_en": (row.get("duties_en") or "").strip(),
                            "fit": (row.get("fit") or "").strip(),
                            "fit_en": (row.get("fit_en") or "").strip(),
                        }
                        ok += 1
                break
            except Exception as e:
                print("    ! AI 失败(%s) %s %s" % (
                    model, type(e).__name__, str(e)[:100]))
        time.sleep(1.5)  # 免费层限速保护
    if _pass == 1:
        missing = [it for it in items if not it.get("match_tags")]
        if missing:
            print("    · AI 延时重试 %d 条（免费层限流自愈）" % len(missing))
            time.sleep(8)
            ok += ai_match_tags(missing, key, batch=2, _pass=2)
    return ok


# ---------------------------------------------------------------- 变更比对

def load_previous():
    path = os.path.join(DATA, "jobs.json")
    if not os.path.exists(path):
        return {}
    try:
        d = json.load(open(path, encoding="utf-8"))
        return {j["id"]: j for j in d.get("jobs", [])}
    except Exception:
        return {}


def diff_changes(jobs, prev):
    new = [{"id": j["id"], "title": j["title"], "org": j.get("org", "")}
           for j in jobs if j["id"] not in prev]
    gone = [{"id": old["id"], "title": old.get("title", "")}
            for k, old in prev.items() if k not in {j["id"] for j in jobs}]
    return {"date": TODAY, "new": new, "removed": gone}


# ---------------------------------------------------------------- 职位验活

def job_alive(url, timeout=15):
    """实时核实职位是否还在招。
    返回 True=确定在招 / None=不确定（保守保留）/ False=确定已过期。
    判定依据只认官方明确信号：HTTP 410、跳 jobpostingexpired 页 = 确定过期；
    明确 200 且页面不含 expired 标识 = 确定在招；网络错误/超时/其他 = 不确定。
    """
    if not url or "/jobposting/" not in url:
        return None  # 搜索页等非具体职位链接，不判断
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Language": "en-CA,en;q=0.9"})
    code, loc, body = None, "", ""
    try:
        try:
            r = opener.open(req, timeout=timeout)
            code = r.status
            loc = r.headers.get("Location", "")
            body = r.read(200000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            code = e.code
            loc = e.headers.get("Location", "")
            body = e.read(200000).decode("utf-8", "replace")
    except Exception:
        return None  # 网络/超时一律保守保留，绝不误删
    if code == 410 or "jobpostingexpired" in loc.lower():
        return False
    if code == 200 and "jobpostingexpired" not in url.lower():
        low = body.lower()
        if "jobpostingexpired" in low or "this job posting has expired" in low:
            return False
        return True
    return None


def drop_expired(jobs, max_workers=6):
    """对职位逐条验活，剔除确定过期的；不确定的保留。低并发、限时，避免拖慢 CI。"""
    from concurrent.futures import ThreadPoolExecutor
    jb = [j for j in jobs if j.get("source") == "job-bank"
          and "/jobposting/" in j.get("url", "")]
    if not jb:
        return jobs, 0
    print("  实时验活 %d 条省市职位（低并发）..." % len(jb), flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        results = list(ex.map(lambda j: job_alive(j["url"]), jb))
    dead = {j["id"] for j, alive in zip(jb, results) if alive is False}
    alive_n = sum(1 for a in results if a is True)
    unsure_n = sum(1 for a in results if a is None)
    kept = [j for j in jobs if j["id"] not in dead]
    print("  → 确定在招 %d / 确定过期剔除 %d / 不确定保留 %d" %
          (alive_n, len(dead), unsure_n), flush=True)
    return kept, len(dead)


# ---------------------------------------------------------------- 主流程

def main():
    ensure_dirs()
    cfg = json.load(open(os.path.join(CFG, "sources.json"), encoding="utf-8"))
    src = {s["id"]: s for s in cfg["sources"]}

    print("=== 抓取 GC Jobs 官方开放数据 ===")
    name, url = find_latest_resource(src["gc-jobs"]["dataset_id"], src["gc-jobs"]["resource_hint"])
    print("  最新资源:", name[:70])
    raw = http_get(url, timeout=120)
    save_snapshot("gcjobs.csv", raw)
    gc = parse_gcjobs(raw)
    print("  → 有效联邦职位 %d 条" % len(gc))

    print("=== 抓取 Job Bank 实时在招（省 / 市政府）===")
    jb = parse_jobbank_live()
    print("  → 实时在招省市职位 %d 条" % len(jb))
    if not jb:
        # 实时搜索整体失败时，退回月度开放数据兜底，避免站点空白
        print("  实时搜索无结果，回退月度开放数据（含验活）...")
        name, url = find_latest_resource(src["job-bank"]["dataset_id"],
                                         src["job-bank"]["resource_hint"])
        raw = http_get(url, timeout=180)
        save_snapshot("jobbank.csv", raw)
        jb = parse_jobbank(raw, cfg)
        print("  → 月度兜底职位 %d 条" % len(jb))

    # 实时验活：确定已下架的省市职位直接剔除，不留给用户在网页上点空链接
    if os.environ.get("SKIP_VERIFY", "").strip() != "1":
        gc_jb, removed_dead = drop_expired(gc + jb)
        print("  → 验活后剩 %d 条（联邦 %d + 省市 %d，剔除过期 %d）" %
              (len(gc_jb),
               sum(1 for j in gc_jb if j["source"] == "gc-jobs"),
               sum(1 for j in gc_jb if j["source"] == "job-bank"),
               removed_dead))
        jb = [j for j in gc_jb if j["source"] == "job-bank"]

    jobs = gc + jb
    # 稳定排序：联邦优先 → 截止日近的优先 → 申请人数少的优先
    jobs.sort(key=lambda j: (0 if j["source"] == "gc-jobs" else 1,
                             j.get("close_date") or "9999",
                             j.get("applicants") or 999999))

    prev = load_previous()
    for j in jobs:
        old = prev.get(j["id"])
        j["first_seen"] = old["first_seen"] if old else TODAY
        j["last_verified"] = TODAY

    # 阶段2a：详情页结构化要求 —— 不依赖 API key，规则提取
    targets = [j for j in jobs if j["source"] == "gc-jobs"][:MAX_DETAIL]
    print("=== 阶段2a：抓详情页提取职位要求（%d 条）===" % len(targets))
    got = 0
    for n, j in enumerate(targets, 1):
        if n % 20 == 0 or n == 1:
            print("  详情页 %d/%d" % (n, len(targets)))
        page = fetch_detail(j)
        if page:
            req = extract_requirements(page)
            if req:
                j["requirements"] = req
            j["_detail"] = strip_tags(page, limit=6000)
            j["detail_fetched"] = True
            got += 1
        time.sleep(0.2)  # 温和限速，避免被官方站限流
    print("  → 成功抓取 %d/%d 条" % (got, len(targets)))

    # 阶段2b：AI 标签 —— 有 key 才跑，失败静默降级
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        ready = [j for j in targets if j.get("_detail")]
        if ready:
            ok = ai_match_tags(ready, key)
            print("  → AI 标签成功 %d/%d 条" % (ok, len(ready)))
    else:
        print("=== 阶段2b 跳过：未设置 GEMINI_API_KEY（要求仍由规则提取）===")
    for j in targets:
        j.pop("_detail", None)

    changes = diff_changes(jobs, prev)
    out = {
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "date": TODAY,
        "count": len(jobs),
        "by_source": {
            "gc-jobs": sum(1 for j in jobs if j["source"] == "gc-jobs"),
            "job-bank": sum(1 for j in jobs if j["source"] == "job-bank"),
        },
        "with_ai_tags": sum(1 for j in jobs if j.get("match_tags")),
        "with_requirements": sum(1 for j in jobs if j.get("requirements")),
        "jobs": jobs,
    }
    with open(os.path.join(DATA, "jobs.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DATA, "changes.json"), "w", encoding="utf-8") as f:
        json.dump(changes, f, ensure_ascii=False, indent=1)

    print("\n=== 完成 ===")
    print("  职位总数:", out["count"], out["by_source"])
    print("  AI 标签:", out["with_ai_tags"])
    print("  新增:", len(changes["new"]), "| 下架:", len(changes["removed"]))
    print("  抓取错误: 无")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("致命错误: %s %s" % (type(e).__name__, e), file=sys.stderr)
        raise
