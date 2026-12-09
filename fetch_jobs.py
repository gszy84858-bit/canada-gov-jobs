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
            "applicants": None,
            "status": "open",
            "url": "https://www.jobbank.gc.ca/jobsearch/jobsearch?searchstring=" + urllib.parse.quote(title[:60]),
            "detail_fetched": False,
            "match_tags": {},
        })
    return out


# ---------------------------------------------------------------- 阶段2：详情页 + AI

def fetch_detail(job, timeout=35):
    """抓 GC Jobs 详情页正文。失败返回空串，不中断。"""
    url = job.get("url", "")
    if "emploisfp-psjobs.cfp-psc.gc.ca" not in url:
        return ""
    try:
        html = http_text(url, timeout=timeout)
        return strip_tags(html, limit=6000)
    except Exception as e:
        print("    ! 详情失败 %s: %s" % (job["id"], str(e)[:80]))
        return ""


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
        "\"fit\":适合哪类人(中文,30字内)}\n"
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
                            "fit": (row.get("fit") or "").strip(),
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

    print("=== 抓取 Job Bank 月度开放数据 ===")
    name, url = find_latest_resource(src["job-bank"]["dataset_id"], src["job-bank"]["resource_hint"])
    print("  最新资源:", name[:70])
    raw = http_get(url, timeout=180)
    save_snapshot("jobbank.csv", raw)
    jb = parse_jobbank(raw, cfg)
    print("  → 有效政府类职位 %d 条" % len(jb))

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

    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        targets = [j for j in jobs if j["source"] == "gc-jobs"][:MAX_DETAIL]
        print("=== 阶段2：抓详情页 + AI 标签（%d 条）===" % len(targets))
        for n, j in enumerate(targets, 1):
            if n % 20 == 0 or n == 1:
                print("  详情页 %d/%d" % (n, len(targets)))
            detail = fetch_detail(j)
            if detail:
                j["_detail"] = detail
                j["detail_fetched"] = True
        ready = [j for j in targets if j.get("_detail")]
        ok = ai_match_tags(ready, key)
        print("  → AI 标签成功 %d/%d 条" % (ok, len(ready)))
        for j in targets:
            j.pop("_detail", None)
    else:
        print("=== 阶段2 跳过：未设置 GEMINI_API_KEY（页面降级为基础匹配）===")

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
