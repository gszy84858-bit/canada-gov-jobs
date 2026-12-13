#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
加拿大政府职位库 · 静态站生成

输入 data/jobs.json（由 fetch_jobs.py 生成）
输出 docs/index.html + docs/meta.json + docs/.nojekyll

全部搜索/筛选/画像匹配均为前端原生 JS，无后端、无数据库、无 API 调用。
Python 三引号模板里的 JS 换行用 String.fromCharCode(10)，不要写 \n。
"""

import json
import os
import re
import struct
import zlib
from datetime import datetime
from html import escape
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
DOCS = os.path.join(HERE, "docs")


def esc(s):
    return escape(str(s or ""), quote=True)


def annual_salary(text):
    """把职位薪资文本规一化成年薪数字（用于最低薪资匹配）。解析失败返回 0。"""
    if not text:
        return 0
    t = str(text).lower()
    nums = re.findall(r"[\d,]+(?:\.\d+)?", t.replace(",", ""))
    if not nums:
        return 0
    try:
        v = float(nums[0])
    except ValueError:
        return 0
    if "hour" in t:
        v *= 2080
    elif "biweek" in t:
        v *= 26
    elif "week" in t:
        v *= 52
    elif "month" in t:
        v *= 12
    # 年薪或按任期(contract)不换算；取区间下限作为保守年薪
    return int(v)


def money(v, per=""):
    """薪资显示：时薪保留小数，年薪取整。"""
    if not v:
        return ""
    try:
        n = float(v)
    except (ValueError, TypeError):
        return str(v)
    unit = str(per or "").lower()
    if "hour" in unit:
        return "$%.2f/h" % n
    if "week" in unit:
        return "$%d/wk" % round(n)
    if "month" in unit:
        return "$%d/mo" % round(n)
    if n < 1000:
        return "$%.2f/h" % n  # 兜底：数值太小必是时薪
    return "$%sK" % (("%.0f" % (n / 1000)))


def days_left(j):
    d = j.get("close_date") or ""
    if not d:
        return None
    try:
        from datetime import date
        y, m, dd = (int(x) for x in d.split("-")[:3])
        return (date(y, m, dd) - date.today()).days
    except Exception:
        return None


def anchor(j):
    return "j-" + re.sub(r"[^a-zA-Z0-9]", "", j["id"])[-44:]


def competition(j):
    """竞争度分档：基于申请人数。宁缺勿错，无数据不上标签。"""
    n = j.get("applicants")
    if not isinstance(n, int):
        return ("", "未知")
    if n <= 25:
        return ("low", "低竞争")
    if n <= 80:
        return ("mid", "中等")
    return ("high", "高竞争")


ZH = {
    "no experience": "无经验要求",
    "secondary (high) school graduation certificate": "高中毕业",
    "no degree, certificate or diploma": "无学历门槛",
    "college/cegap": "大专 / CEGEP",
    "bachelor's degree": "本科",
    "master's degree": "硕士",
    "full time": "全职",
    "part time": "兼职",
    "part time leading to full time": "兼职转全职",
    "permanent employment": "永久职位",
    "term or contract": "定期合同",
    "casual employment": "临时工",
    "seasonal employment": "季节性",
    "hour": "小时", "year": "年", "month": "月", "week": "周",
    "*no data": "", "english": "英语", "french": "法语",
    "english or french": "英语或法语",
    "1 year to less than 2 years": "1–2 年",
    "2 years to less than 3 years": "2–3 年",
    "3 years to less than 5 years": "3–5 年",
    "5 years or more": "5 年以上",
}


def zh(v):
    """固定值翻成中文；不在词表里的保留官方英文原文，避免误译。"""
    s = (v or "").strip()
    if not s:
        return ""
    if s.lower() in ZH:
        return ZH[s.lower()]
    return s[:95]


# ---- 中英双语：界面文案映射，用于 <span data-en> 运行时切换 ----
UI = {
    "政府职位": "Government Jobs",
    "搜索职位 / 机构 / 代码": "Search jobs / agencies / codes",
    "筛选": "Filter", "匹配": "Match", "安装": "Install",
    "加拿大政府职位库": "Canadian Government Jobs",
    "说明": "Info", "收起": "Close",
    "个职位": "jobs", "联邦": "Federal", "省市": "Provincial / Municipal",
    "更新": "updated", "共": "", "·": "·",
    "来源": "Source", "全部": "All",
    "竞争度（基于官方申请人数）": "Competition (based on official applicant counts)",
    "低竞争": "Low", "中等": "Medium", "高竞争": "High", "未知": "Unknown",
    "招聘类型": "Job type", "人才库 Inventory": "Talent pool (Inventory)",
    "人才库": "Talent pool", "普通招聘 Poster": "Regular posting",
    "地区": "Region",
    "我的求职画像（只在本机计算，不上传、不保存）":
        "My job profile (computed on this device only, never uploaded or saved)",
    "职位代码": "Job code", "不限": "Any", "语言": "Language",
    "经验年限": "Years of experience", "竞争接受度": "Competition tolerance",
    "只想要低竞争": "Low competition only", "中等也可以": "Medium is OK",
    "不在乎竞争": "Any competition", "算匹配度": "Calculate match", "清空": "Clear",
    "省级": "Provincial", "市级": "Municipal", "薪资": "Salary",
    "公告未列明（按集体协议）": "Not listed (per collective agreement)",
    "学历": "Education", "经验": "Experience", "任期": "Term",
    "永久职位": "Permanent", "工时": "Hours", "招录": "Vacancies",
    "小时/周": "hrs/wk", "小时/双周": "hrs/bi-week", "小时/月": "hrs/mo",
    "人": "positions", "安全审查": "Security clearance",
    "匹配解读：": "Match insight: ", "适合：": "Good fit: ",
    "已截止": "Closed", "今天截止": "Closes today",
    "天后截止": "days left", "截止": "Closes",
    "官方职位页 ↗": "Official job page ↗",
    "上月数据，职位可能已下架 · ": "Last month's data — job may have expired · ",
    "在 Job Bank 搜当前在招 ↗": "Search current openings on Job Bank ↗",
    "（已按匹配度排序）": " (sorted by match)",
    "匹配 ": "Match ",
}

# 这些中文词在 data 值里由 zh() 翻译；英文版要显示原文，反查回英文
ZH_REVERSE = {v: k for k, v in ZH.items() if v}
ZH_REVERSE.update({
    "1–2 年": "1 year to less than 2 years",
    "2–3 年": "2 years to less than 3 years",
    "3–5 年": "3 years to less than 5 years",
    "5 年以上": "5 years or more",
    "英语": "English", "法语": "French", "英语或法语": "English or French",
})

# 规则提取出来的展示值 → 英文，供英文模式切换（这些值本身是中文硬编码在抓取脚本里）
DATA_EN = {
    "多种语言要求（见官方页）": "Multiple language requirements (see official notice)",
    "公告未列明（按集体协议）": "Not listed (per collective agreement)",
    "加班/轮班": "Overtime / shift work",
    "周末工作": "Weekend work",
    "偏远/出差": "Remote / travel",
    "夜班": "Night shift",
    "轮班": "Shift work",
    "加班": "Overtime",
    "需驾照": "Driver's licence required",
    "弹性工时": "Flexible hours",
    "需证书": "Certification required",
    "体力要求": "Physical demands",
    "（Job Bank 未提供雇主名）": "(Employer not provided by Job Bank)",
}


def den(text):
    """把已知中文数据值包成可切换 span；未知则原样返回（保持中文，不谎译）。"""
    en = DATA_EN.get(text) or ZH_REVERSE.get(text) or UI.get(text)
    if en and en != text:
        return '<span data-en="%s">%s</span>' % (esc(en), esc(text))
    return esc(text)


def ispan(text):
    """把中文文案包成可切换的 span，en 文案从 UI 查；查不到则留原文。"""
    en = UI.get(text, text)
    return '<span data-en="%s">%s</span>' % (esc(en), esc(text))


def card(j, idx):
    cls, comp_label = competition(j)
    meta = []
    if j.get("classification"):
        meta.append(ispan("职位代码") + " " + esc(j["classification"]))
    if j.get("language"):
        meta.append(ispan("语言") + " " + den(j["language"]))
    if j.get("region"):
        meta.append(esc(j["region"]))
    if j.get("org"):
        meta.append(den(j["org"]))
    # 竞争度标签也做成可切换（值来自 competition()）
    comp_en = {"low": "Low", "mid": "Medium", "high": "High", "": "Unknown"}.get(cls, comp_label)
    tags = ('<span class="tag %s"><span data-en="%s">%s</span></span>' % (cls, esc(comp_en), esc(comp_label))) if cls else ""
    if j.get("source") == "gc-jobs":
        tags += '<span class="tag fed">' + ispan("联邦") + '</span>'
        if j.get("ad_type") and "Inventory" in j["ad_type"]:
            tags += '<span class="tag inv">' + ispan("人才库") + '</span>'
    else:
        tags += '<span class="tag prov">' + ispan("省级" if j.get("level") == "provincial" else "市级") + '</span>'

    salary = ""
    if j.get("salary_min") or j.get("salary_max"):
        lo = money(j.get("salary_min"), j.get("salary_per"))
        hi = money(j.get("salary_max"), j.get("salary_per"))
        salary = "%s – %s" % (lo, hi) if lo and hi and lo != hi else (lo or hi)
    elif j.get("salary_text"):
        # 实时搜索源直接给出薪资原文（英文），数字无需翻译，两种语言都显示原文
        salary = j["salary_text"]

    req = j.get("requirements") or {}
    facts = []

    def fact(k, v, full=False, raw=None):
        """raw: 中文展示值对应的英文原文（zh() 翻译前的值），英文版显示它。"""
        if v:
            s = str(v)
            if len(s) > 105:
                has_han = bool(re.search(r"[\u4e00-\u9fff]", s))
                tail = "…（详见官方页）" if has_han else "… (see official notice)"
                s = s[:105].rsplit(" ", 1)[0] + tail
            cls = ' class="full"' if full else ""
            han = re.compile(r"[\u4e00-\u9fff]")
            raw_ok = raw and not han.search(str(raw))  # raw 若是中文则不可用
            en_val = (raw_ok and str(raw)) or DATA_EN.get(s) or ZH_REVERSE.get(s) or UI.get(s)
            v_html = ('<span class="v" data-en="%s">%s</span>' % (esc(en_val), esc(s))) if en_val else ('<span class="v">%s</span>' % esc(s))
            facts.append('<div%s><span class="k">%s</span>%s</div>'
                         % (cls, ispan(k), v_html))

    # 省市薪资已在顶部绿色行单独显示，这里只补联邦的"未列明"说明
    if not salary and j.get("source") == "gc-jobs":
        fact("薪资", "公告未列明（按集体协议）")

    if j.get("source") == "gc-jobs":
        lang_raw = req.get("language") or j.get("language")
        fact("语言", req.get("language") or zh(j.get("language")), raw=lang_raw if req.get("language") else None)
        fact("学历", req.get("education"), full=True)
        fact("经验", req.get("experience"), full=True)
        if j.get("indeterminate"):
            fact("任期", "永久职位", raw="Permanent")
    else:
        if j.get("hours_min") or j.get("hours_max"):
            hm, hx = j.get("hours_min", ""), j.get("hours_max", "")
            hp = {"Week": "小时/周", "Bi-weekly": "小时/双周",
                  "Month": "小时/月"}.get(j.get("hours_per", ""), "")
            hp_en = {"Week": "hrs/wk", "Bi-weekly": "hrs/bi-week",
                     "Month": "hrs/mo"}.get(j.get("hours_per", ""), "")
            hv = ("%s–%s" % (hm, hx)) if hm and hx and hm != hx else (hm or hx)
            fact("工时", (str(hv) + " " + hp).strip(), raw=(str(hv) + " " + hp_en).strip())
        fact("学历", zh(j.get("education")), full=True, raw=j.get("education"))
        fact("经验", zh(j.get("experience")), full=True, raw=j.get("experience"))
        fact("任期", zh(j.get("term")), raw=j.get("term"))
        if j.get("vacancies") and str(j["vacancies"]) != "1":
            fact("招录", str(j["vacancies"]) + " 人", raw=str(j["vacancies"]) + " positions")
        fact("语言", zh(j.get("language")), raw=j.get("language"))
    facts_html = '<div class="facts">%s</div>' % "".join(facts) if facts else ""

    pills = []
    if req.get("security"):
        pills.append('<span class="pill sec">%s · %s</span>' % (ispan("安全审查"), den(req["security"])))
    for t in (req.get("work_tags") or j.get("work_conditions") or [])[:5]:
        pills.append('<span class="pill">%s</span>' % den(t))
    pills_html = '<div class="pills">%s</div>' % "".join(pills) if pills else ""

    cond_html = ""
    if req.get("conditions"):
        items = "".join("<li>%s</li>" % esc(x) for x in req["conditions"])
        summary = ('<span data-en="Special requirements (%d) — expand for official text">'
                   '特殊要求 %d 条 · 展开看官方原文</span>') % (len(req["conditions"]), len(req["conditions"]))
        cond_html = ('<details class="cond"><summary>%s</summary>'
                     '<ul>%s</ul></details>' % (summary, items))

    dd = days_left(j)
    ddline = ""
    if dd is not None:
        if dd < 0:
            ddline = '<span class="expired">' + ispan("已截止") + '</span>'
        elif dd == 0:
            ddline = '<span class="soon">' + ispan("今天截止") + '</span>'
        elif dd <= 7:
            ddline = ('<span class="soon"><span data-en="days left">%d 天后截止</span></span>' % dd)
        else:
            ddline = ('<span data-en="Closes %s">截止 %s</span>' % (esc(j["close_date"]), esc(j["close_date"])))

    mt = j.get("match_tags") or {}

    def aitext(zh_text, en_text):
        """AI 文案：有英文版则随语言切换；没有英文版则英文模式隐藏整块，绝不露中文。"""
        if not zh_text:
            return ""
        if en_text:
            return '', '<span data-en="%s">%s</span>' % (esc(en_text), esc(zh_text))
        # 无英文版：中文模式显示中文，英文模式隐藏（返回标记类）
        return ' no-en', esc(zh_text)

    fit = ""
    if mt.get("duties"):
        cls1, body1 = aitext(mt["duties"], mt.get("duties_en"))
        fit = '<div class="aiduty%s">%s%s</div>' % (cls1, ispan("匹配解读："), body1)
    if mt.get("fit"):
        cls2, body2 = aitext(mt["fit"], mt.get("fit_en"))
        fit += '<div class="aifit%s">%s%s</div>' % (cls2, ispan("适合："), body2)

    # 省市职位来自 Job Bank 实时在招搜索，且已验活，无需"可能已下架"提示。
    # 仅当确为旧月度快照来源（带 _snapshot 标记）时才标注。
    stale = ""
    if j.get("source") == "job-bank" and j.get("_snapshot"):
        q = quote(j.get("title", "")[:80])
        live = "https://www.jobbank.gc.ca/jobsearch/jobsearch?searchstring=" + q
        stale = ('<div class="stale">⚠ <span data-en="Last month\'s data — job may have expired · ">'
                 '上月数据，职位可能已下架 · </span>'
                 '<a href="%s" target="_blank" rel="noopener"><span data-en="Search current openings on Job Bank ↗">'
                 '在 Job Bank 搜当前在招 ↗</span></a></div>' % esc(live))

    return """<article class="card" id="%s" data-text="%s" data-source="%s" data-level="%s" data-comp="%s" data-class="%s" data-lang="%s" data-region="%s" data-exp="%s" data-edu="%s" data-salary="%d">
<div class="tags">%s</div>
<h3>%s</h3>
<div class="meta">%s</div>
%s
%s
%s
%s
%s
%s
<div class="foot"><span class="dd">%s</span><a href="%s" target="_blank" rel="noopener"><span data-en="Official job page ↗">官方职位页 ↗</span></a></div>
</article>""" % (
        anchor(j),
        esc(" ".join([j.get("title", ""), j.get("org", ""), j.get("classification", ""),
                      j.get("noc_name", ""), j.get("region", ""),
                      j.get("education", ""), j.get("experience", ""), j.get("term", ""),
                      req.get("education", ""), req.get("experience", ""),
                      " ".join(req.get("work_tags") or []),
                      mt.get("duties", ""), " ".join(mt.get("skills", []))]).lower()),
        esc(j.get("source", "")), esc(j.get("level", "")), esc(cls),
        esc(j.get("classification", "").split(",")[0][:3]),
        esc(req.get("language") or j.get("language", "")), esc(j.get("region", "")),
        esc(str(mt.get("exp", 0))), esc(mt.get("edu", "")), annual_salary(salary),
        tags, esc(j.get("title", "")), " · ".join(meta),
        ("<div class=\"salary\">" + ispan("薪资") + " " + esc(salary) + "</div>") if salary else "",
        facts_html, pills_html, cond_html, fit, stale, ddline, esc(j.get("url", "#")),
    )


# ---------------------------------------------------------------- PWA（零依赖手绘图标）
# 用 zlib/struct 直接编码 PNG，不引入 Pillow。深蓝底 + 白色放大镜 + 三横线，
# 主屏图标在 48px 下也能辨认。
def _png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff))


def _pixel(x, y, n):
    """返回 RGBA；n 为边长，坐标按 n 归一化。"""
    bg = (31, 58, 95)        # #1f3a5f 主题蓝
    white = (255, 255, 255)
    u, v = x / n, y / n
    # 放大镜：圆心 (0.42,0.40) 半径 0.20，环宽 0.032；手柄到 (0.80,0.78)
    cx, cy, r, ring = 0.42, 0.40, 0.20, 0.030
    d = ((u - cx) ** 2 + (v - cy) ** 2) ** 0.5
    if abs(d - r) < ring:
        return white + (255,)
    # 手柄：沿 45° 方向，宽 0.045
    if u > cx + r * 0.6 and v > cy + r * 0.6 and abs((v - cy) - (u - cx)) < 0.045:
        t = ((u - cx) + (v - cy)) / 2
        if t < 0.56:
            return white + (255,)
    # 镜内三条横线（列表意象）
    if 0.30 < u < 0.54:
        for ly in (0.345, 0.40, 0.455):
            if abs(v - ly) < 0.014:
                return white + (255,)
    return bg + (255,)


def make_icon(n):
    raw = bytearray()
    for y in range(n):
        raw.append(0)  # filter type 0
        for x in range(n):
            raw.extend(_pixel(x, y, n))
    ihdr = struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)  # RGBA
    return (b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", ihdr)
            + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _png_chunk(b"IEND", b""))


MANIFEST_TPL = {
    "name": "加拿大政府职位库",
    "short_name": "政府职位",
    "description": "联邦与省市加拿大政府职位中文索引，每日更新，支持搜索、筛选与匹配。",
    "start_url": "./",
    "scope": "./",
    "display": "standalone",
    "orientation": "portrait",
    "background_color": "#f7f6f3",
    "theme_color": "#1f3a5f",
    "lang": "zh-CN",
    "icons": [
        {"src": "./icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
        {"src": "./icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
    ],
}

# Service Worker：app shell 预缓存 + 离线可用。__VER__ 由构建时间戳替换，
# 保证每次构建 sw.js 字节变化、浏览器能收到更新。
SW_TPL = """const CACHE='govjobs-__VER__';
const SHELL=['./','./index.html','./manifest.json','./icon-192.png','./icon-512.png'];
self.addEventListener('install',function(e){
  e.waitUntil(caches.open(CACHE).then(function(c){return c.addAll(SHELL)}).then(function(){return self.skipWaiting()}));
});
self.addEventListener('activate',function(e){
  e.waitUntil(caches.keys().then(function(ks){
    return Promise.all(ks.filter(function(k){return k!==CACHE}).map(function(k){return caches.delete(k)}));
  }).then(function(){return self.clients.claim()}));
});
self.addEventListener('fetch',function(e){
  var req=e.request;
  if(req.method!=='GET')return;
  var url=new URL(req.url);
  if(url.origin!==self.location.origin)return;
  if(req.mode==='navigate'){
    e.respondWith(fetch(req).then(function(r){
      var cp=r.clone();
      caches.open(CACHE).then(function(c){c.put('./index.html',cp)});
      return r;
    }).catch(function(){return caches.match('./index.html')}));
    return;
  }
  e.respondWith(caches.match(req).then(function(hit){
    return hit||fetch(req).then(function(r){
      var cp=r.clone();
      caches.open(CACHE).then(function(c){c.put(req,cp)});
      return r;
    });
  }));
});
"""


HTML_TPL = """<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#1f3a5f">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="政府职位">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="description" content="加拿大联邦与省市职位中文索引，每日更新，支持搜索、筛选与匹配。">
<link rel="manifest" href="./manifest.json">
<link rel="apple-touch-icon" href="./icon-192.png">
<link rel="icon" href="./icon-192.png" type="image/png">
<title data-en="Canadian Government Jobs · Search & Match">加拿大政府职位库 · 搜索与匹配</title>
<style>
:root{--bg:#f7f6f3;--card:#fff;--fg:#1c1c1a;--mut:#6b6a66;--line:#e4e2dc;
--acc:#1f3a5f;--ok:#1f6f4a;--warn:#a8551a;--bad:#a32d2d;--soft:#eef2f7}
@media(prefers-color-scheme:dark){:root{--bg:#141413;--card:#1f1f1e;--fg:#eceae4;
--mut:#a5a29b;--line:#33322f;--acc:#8ab4e0;--ok:#5dcaa5;--warn:#e0a458;--bad:#e2645c;--soft:#242628}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif}
.bar{position:sticky;top:0;z-index:20;background:#1f3a5f;color:#fff;
padding:8px 10px;display:flex;align-items:center;gap:6px}
.brand{font-size:13.5px;font-weight:500;white-space:nowrap}
.bar input[type=search]{flex:1;min-width:0;padding:6px 9px;font-size:15px;
border-radius:8px;border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.95);
color:#1c1c1a;outline:none;font-family:inherit}
.bar .btn{flex:0 0 auto;color:#fff;background:transparent;border:1px solid rgba(255,255,255,.55);
border-radius:6px;padding:4px 9px;font-size:12px;white-space:nowrap}
.bar .btn.on{background:#fff;color:#1f3a5f}
.bar .btn.inst{border-color:#8ab4e0;background:rgba(138,180,224,.2)}
.bar .btn.lang{border-color:rgba(255,255,255,.7)}
.cntbar{flex:0 0 auto;font-size:12px;line-height:1.4;padding:3px 7px;border-radius:7px;
background:rgba(255,255,255,.16);color:#fff;white-space:nowrap;font-variant-numeric:tabular-nums}
.cntbar b{font-weight:600}
@media(max-width:600px){.brand{display:none}.bar .btn{padding:4px 7px;font-size:11.5px}
 .cntbar{font-size:11px;padding:3px 6px}}
.wrap{max-width:760px;margin:0 auto;padding:16px 16px 70px}
#tip{display:none;position:fixed;left:12px;right:12px;bottom:12px;z-index:60;
background:#1f3a5f;color:#fff;border-radius:10px;padding:12px 14px;font-size:13px;
line-height:1.6;box-shadow:0 6px 24px rgba(0,0,0,.3)}
#tip b{color:#ffd479}
#tip .x{float:right;cursor:pointer;opacity:.7;margin-left:10px;font-size:16px;line-height:1}
h1{font-size:21px;margin:4px 0 6px}
.htitle{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.note-toggle{font-size:12px;color:var(--mut);background:transparent;border:1px solid var(--line);border-radius:6px;padding:2px 9px;cursor:pointer;line-height:1.5}
.note-toggle:hover,.note-toggle.on{color:#1f3a5f;border-color:#1f3a5f}
.sub{color:var(--mut);font-size:13px;margin-bottom:14px;line-height:1.7}
.note{display:none;color:var(--mut);font-size:12px;margin:-8px 0 14px;padding:9px 11px;background:var(--card);border:1px solid var(--line);border-radius:8px;line-height:1.7}
.note.open{display:block}
.panel{display:none;margin:10px 0;padding:12px;background:var(--card);
border:1px solid var(--line);border-radius:10px;
position:sticky;top:var(--barh,48px);z-index:15;
max-height:calc(100vh - var(--barh,48px) - 14px);overflow-y:auto;
box-shadow:0 6px 18px rgba(0,0,0,.12)}
.panel.open{display:block}
.panel h4{margin:0 0 9px;font-size:13px;font-weight:500}
.fg{margin-bottom:6px;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--bg)}
.fg .lbl{font-size:12px;color:var(--mut);margin-bottom:4px}
.fgt{width:100%;display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12.5px;
background:transparent;border:0;color:var(--fg);cursor:pointer;text-align:left;font-family:inherit}
.fgt .fgv{margin-left:auto;color:var(--acc);font-size:12px;max-width:55%;overflow:hidden;
text-overflow:ellipsis;white-space:nowrap}
.fgt .fga{font-size:10px;color:var(--mut);transition:transform .15s}
.fg.open .fga{transform:rotate(180deg)}
.fgbody{display:none;padding:2px 10px 9px}
.fg.open .fgbody{display:block}
.chips{display:flex;gap:5px;flex-wrap:wrap}
.chip{padding:4px 9px;font-size:12px;border:1px solid var(--line);border-radius:14px;
background:var(--bg);color:var(--fg);cursor:pointer;white-space:nowrap}
.chip.on{background:var(--acc);color:#fff;border-color:var(--acc)}
.qrow{display:flex;gap:8px;align-items:center;margin:7px 0;flex-wrap:wrap}
.qrow label{font-size:13px;min-width:78px;color:var(--mut)}
.qrow select,.qrow input[type=number]{padding:6px 8px;font-size:13px;border:1px solid var(--line);
border-radius:7px;background:var(--card);color:var(--fg);font-family:inherit;max-width:100%}
.qrow select{flex:1;min-width:140px}
.qrow input[type=text]{flex:1;min-width:140px;padding:6px 8px;font-size:13px;border:1px solid var(--line);border-radius:7px;background:var(--card);color:var(--fg);font-family:inherit}
.mga{font-size:11px;color:var(--acc);margin:11px 0 4px;padding-top:8px;border-top:1px solid var(--line);font-weight:500}
#count{font-size:12px;color:var(--mut);margin:12px 0 7px}
.card{background:var(--card);border:1px solid var(--line);border-radius:11px;
padding:13px 14px;margin-bottom:10px;scroll-margin-top:calc(var(--barh,48px) + 14px)}
.card.match{display:block}
.card.hide{display:none}
.card.hi{border-color:var(--acc);box-shadow:0 0 0 2px var(--soft)}
.tags{display:flex;gap:5px;flex-wrap:wrap;margin-bottom:5px}
.tag{font-size:10.5px;padding:2px 7px;border-radius:9px;background:var(--soft);color:var(--mut)}
.tag.low{background:var(--ok);color:#fff}
.tag.mid{background:var(--warn);color:#fff}
.tag.high{background:var(--bad);color:#fff}
.tag.fed{background:var(--acc);color:#fff}
.tag.inv{background:var(--warn);color:#fff}
.tag.prov{background:var(--soft);color:var(--fg)}
.card h3{font-size:15px;margin:0 0 6px;font-weight:500;line-height:1.45;
overflow-wrap:anywhere}
.meta{font-size:12px;color:var(--mut);margin-bottom:5px;overflow-wrap:anywhere}
.salary{font-size:13px;color:var(--ok);margin:5px 0}
.facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 10px;
margin:8px 0;padding:8px 9px;background:var(--soft);border-radius:8px}
.facts div{display:flex;gap:6px;min-width:0;font-size:12px;line-height:1.45}
.facts .full{grid-column:1/-1}
.facts .k{color:var(--mut);flex:0 0 2.6em}
.facts .v{color:var(--fg);min-width:0;flex:1;overflow-wrap:anywhere;word-break:break-word}
.pills{display:flex;gap:4px;flex-wrap:wrap;margin:6px 0}
.pill{font-size:10.5px;padding:2px 7px;border-radius:9px;background:var(--soft);
color:var(--fg);border:1px solid var(--line)}
.pill.sec{color:var(--warn);border-color:var(--warn)}
.cond{margin:7px 0;font-size:12px;color:var(--mut)}
.cond summary{cursor:pointer;color:var(--acc);font-size:12px;
list-style:none;-webkit-tap-highlight-color:transparent}
.cond summary::-webkit-details-marker{display:none}
.cond summary:before{content:"\\25B8 ";display:inline-block}
.cond[open] summary:before{content:"\\25BE "}
.cond ul{margin:5px 0 0;padding-left:17px;line-height:1.5}
.cond li{margin-bottom:3px;overflow-wrap:anywhere}
.aiduty{font-size:12.5px;color:var(--fg);background:var(--soft);padding:6px 8px;
border-radius:7px;margin:7px 0;line-height:1.55}
.aifit{font-size:12px;color:var(--mut)}
html[lang=en] .no-en{display:none}
.foot{display:flex;justify-content:space-between;align-items:center;
margin-top:8px;font-size:12px;gap:8px}
.foot a{color:var(--acc);text-decoration:none;white-space:nowrap}
.dd{color:var(--mut)}
.soon{color:var(--warn);font-weight:500}
.expired{color:var(--bad)}
.stale{margin-top:7px;font-size:12px;color:var(--warn);line-height:1.5}
.stale a{color:var(--acc);text-decoration:none}
.score{font-size:12px;padding:2px 7px;border-radius:9px;background:var(--acc);color:#fff}
.note{font-size:12px;color:var(--mut);margin-top:14px;line-height:1.7;
border-top:1px solid var(--line);padding-top:12px}
@media(max-width:470px){
 .wrap{padding:12px 11px 60px}
 .bar{padding:6px 7px;gap:4px}
 .brand{font-size:11.5px}
 .bar .btn{padding:3px 6px;font-size:11px}
 .bar input[type=search]{font-size:14px}
 .card{padding:11px 11px}
 .qrow label{min-width:66px;font-size:12px}
}
</style></head><body>
<div class="bar">
 <span class="brand" data-en="Government Jobs">政府职位</span>
 <input type="search" id="q" placeholder="搜索职位 / 机构 / 代码" data-en-ph="Search jobs / agencies / codes" autocomplete="off">
 <span class="cntbar" id="cntBar" title="筛选结果 / 总数"><b>__COUNT__</b>/__COUNT__</span>
 <button class="btn" id="bFilter"><span data-en="Filter">筛选</span></button>
 <button class="btn" id="bMatch"><span data-en="Match">匹配</span></button>
 <button class="btn inst" id="bInstall"><span data-en="Install">安装</span></button>
 <button class="btn lang" id="bLang" title="中 / EN">EN</button>
</div>
<div id="tip"><span class="x" id="tipX">✕</span><span id="tipText"></span></div>
<div class="wrap">
<div class="htitle"><h1 data-en="Canadian Government Jobs">加拿大政府职位库</h1><button class="note-toggle" id="bNote" aria-expanded="false" aria-controls="dataNote"><span data-en="Info">说明</span></button></div>
<div class="sub" data-en="__COUNT__ jobs · Federal __FED__ · Provincial/Municipal __PROV__ · updated __DATE__">共 __COUNT__ 个职位 · 联邦 __FED__ · 省市 __PROV__ · __DATE__ 更新</div>
<div class="note" id="dataNote" data-en="Data comes from official GC Jobs and Job Bank open datasets. Federal postings usually omit salary (set by collective agreement); provincial/municipal roles list official pay. Special requirements are excerpts from the official text. Open 'Official job page' to verify — the official source prevails.">数据来自 GC Jobs 与 Job Bank 官方开放数据。联邦公告通常不列薪资（按集体协议），省市职位列出官方薪资；特殊要求为官方原文摘录。点「官方职位页」核对，以官方为准。</div>

<div class="panel" id="pFilter">
 <div class="fg"><button type="button" class="fgt" aria-expanded="false"><span data-en="Source">来源</span><span class="fgv"></span><span class="fga">▾</span></button><div class="fgbody"><div class="chips" data-g="source">
  <span class="chip on" data-v="" data-en="All">全部</span>
  <span class="chip" data-v="gc-jobs" data-en="Federal">联邦</span>
  <span class="chip" data-v="job-bank" data-en="Provincial / Municipal">省市</span>
 </div></div></div>
 <div class="fg"><button type="button" class="fgt" aria-expanded="false"><span data-en="Competition">竞争度</span><span class="fgv"></span><span class="fga">▾</span></button><div class="fgbody"><div class="chips" data-g="comp">
  <span class="chip on" data-v="" data-en="All">全部</span>
  <span class="chip" data-v="low" data-en="Low">低竞争</span>
  <span class="chip" data-v="mid" data-en="Medium">中等</span>
  <span class="chip" data-v="high" data-en="High">高竞争</span>
 </div></div></div>
 <div class="fg"><button type="button" class="fgt" aria-expanded="false"><span data-en="Job type">招聘类型</span><span class="fgv"></span><span class="fga">▾</span></button><div class="fgbody"><div class="chips" data-g="type">
  <span class="chip on" data-v="" data-en="All">全部</span>
  <span class="chip" data-v="inv" data-en="Talent pool (Inventory)">人才库 Inventory</span>
  <span class="chip" data-v="poster" data-en="Regular posting">普通招聘 Poster</span>
 </div></div></div>
 <div class="fg"><button type="button" class="fgt" aria-expanded="false"><span data-en="Region">地区</span><span class="fgv"></span><span class="fga">▾</span></button><div class="fgbody"><div class="chips" data-g="region">
  <span class="chip on" data-v="" data-en="All">全部</span>__REGIONS__
 </div></div></div>
</div>

<div class="panel" id="pMatch">
 <h4 data-en="My job profile (computed on this device only, never uploaded or saved)">我的求职画像（只在本机计算，不上传、不保存）</h4>
 <div class="mga" data-en="Personal situation · from official data">个人情况 · 官方数据提供</div>
 <div class="qrow"><label data-en="Government level">政府层级</label><select id="mLevel">
  <option value="" data-en="Any">不限</option>
  <option value="federal" data-en="Federal">联邦</option>
  <option value="provincial" data-en="Provincial">省级</option>
  <option value="municipal" data-en="Municipal">市级</option>
 </select></div>
 <div class="qrow"><label data-en="Region">地区</label><select id="mRegion">
  <option value="" data-en="Any">不限</option>__REGIONS_OPT__
 </select></div>
 <div class="qrow"><label data-en="Language">语言</label><select id="mLang">
  <option value="" data-en="Any">不限</option><option>English</option><option>French</option>
  <option>Bilingual</option><option>English or French</option>
 </select></div>
 <div class="qrow"><label data-en="Job code">职位代码</label><select id="mClass">
  <option value="" data-en="Any">不限</option>__CLASSES__
 </select></div>
 <div class="mga" data-en="Education & experience · partial postings only, for reference">教育与经历 · 部分职位提供，仅供参考</div>
 <div class="qrow"><label data-en="Education">最高学历</label><select id="mEdu">
  <option value="" data-en="Any">不限</option>
  <option value="highschool" data-en="High school">高中</option>
  <option value="college" data-en="College / diploma">大专</option>
  <option value="bachelor" data-en="Bachelor's">本科</option>
  <option value="master" data-en="Master's+">硕士及以上</option>
 </select></div>
 <div class="qrow"><label data-en="Years of experience">工作年限</label><input type="number" id="mExp" min="0" max="40" value="0"></div>
 <div class="qrow"><label data-en="My field / skills">我的专业/技能</label><input type="text" id="mKeys" data-en-ph="e.g. nurse, accounting, IT" placeholder="如 护士、会计、IT（逗号分隔）" autocomplete="off"></div>
 <div class="mga" data-en="Preferences · fine-tune the shortlist">求职偏好 · 进一步缩小范围</div>
 <div class="qrow"><label data-en="Min. annual salary (C$)">最低年薪(加元)</label><input type="number" id="mSalary" min="0" step="1000" value="0" placeholder="0"></div>
 <div class="qrow"><label data-en="Job type">招聘类型</label><select id="mType">
  <option value="" data-en="Any">不限</option>
  <option value="poster" data-en="Regular posting">普通招聘</option>
  <option value="inv" data-en="Talent pool (Inventory)">人才库 Inventory</option>
 </select></div>
 <div class="qrow"><label data-en="Competition tolerance">竞争接受度</label><select id="mComp">
  <option value="low" data-en="Low competition only">只想要低竞争</option>
  <option value="mid" selected data-en="Medium is OK">中等也可以</option>
  <option value="high" data-en="Any competition">不在乎竞争</option>
 </select></div>
 <div class="qrow"><button class="btn on" id="bRun"><span data-en="Calculate match">算匹配度</span></button>
 <button class="btn" id="bClear"><span data-en="Clear">清空</span></button></div>
</div>

<div id="count" data-en="__COUNT__ jobs">__COUNT__ 个职位</div>
<div id="cards">__CARDS__</div>
<div class="note" data-en="Data updates automatically every day. Applicant counts are official cumulative figures, for reference only — they do not indicate hiring odds. Talent pool (Inventory) postings build a candidate roster rather than filling an immediate vacancy; check the official notice before applying. This is an unofficial tool and does not constitute career advice — the official job page always prevails.">数据每日自动更新。申请人数为官方公开的累计申请量，仅供参考，不代表录取概率。
人才库（Inventory）职位是建立候选人名册，并非立即空缺，投递前请看清官方说明。
本站为非官方工具，不构成求职建议，最终以官方职位页为准。</div>
</div>

<script>
(function(){
var $=function(s){return document.querySelector(s)};
var $$=function(s){return Array.prototype.slice.call(document.querySelectorAll(s))};
var cards=$$('#cards .card');
var state={source:'',comp:'',type:'',region:'',q:'',match:false};
// 顶栏是 sticky，实测它的高度写进 --barh，筛选面板正好吸在它下面
function measureBar(){
  try{
    var bar=$('.bar');
    if(bar) document.documentElement.style.setProperty('--barh',bar.offsetHeight+'px');
  }catch(err){}
}
measureBar();
window.addEventListener('resize',measureBar);

// ---- 中英切换：data-en 属性承载英文文案，切回时用首次缓存的中文 ----
var LANG='zh';
try{LANG=localStorage.getItem('govjobs-lang')==='en'?'en':'zh'}catch(err){}
function applyLang(){
  var en=(LANG==='en');
  $$('[data-en]').forEach(function(el){
    if(el.__zh===undefined) el.__zh=el.textContent;
    el.textContent=en?(el.getAttribute('data-en')||el.__zh):el.__zh;
  });
  var q=$('#q');
  if(q){q.placeholder=en?(q.getAttribute('data-en-ph')||''):(q.__ph||(q.__ph=q.placeholder));}
  var mk=$('#mKeys');
  if(mk){mk.placeholder=en?(mk.getAttribute('data-en-ph')||''):(mk.__ph||(mk.__ph=mk.placeholder));}
  var bl=$('#bLang'); if(bl) bl.textContent=en?'中文':'EN';
  document.documentElement.lang=en?'en':'zh-CN';
  var bn=$('#bNote');
  if(bn && bn.getAttribute('aria-expanded')==='true'){
    bn.textContent=en?'Close':'收起';
  }
  syncFgv();
  measureBar();
  render();
}
var langBtn=$('#bLang');
if(langBtn) langBtn.onclick=function(){
  LANG=(LANG==='en'?'zh':'en');
  try{localStorage.setItem('govjobs-lang',LANG)}catch(err){}
  applyLang();
};

function togglePanel(id,btn){
  var p=$(id), open=p.classList.contains('open');
  $$('.panel').forEach(function(x){x.classList.remove('open')});
  $$('.bar .btn').forEach(function(x){x.classList.remove('on')});
  if(!open){p.classList.add('open');btn.classList.add('on')}
  return !open;
}
// 每个筛选组收成一个按钮：点开才显示里面的选项（手风琴，一次只开一个）
function syncFgv(){
  $$('#pFilter .fg').forEach(function(fg){
    var on=fg.querySelector('.chip.on'), v=fg.querySelector('.fgv');
    if(v && on){
      v.textContent=(LANG==='en')?(on.getAttribute('data-en')||on.textContent):(on.__zh||on.textContent);
    }
  });
}
function resetFilters(){
  state.source='';state.comp='';state.type='';state.region='';state.q='';state.match=false;
  $$('.chips').forEach(function(box){
    Array.prototype.forEach.call(box.children,function(c){c.classList.remove('on')});
    var first=box.querySelector('.chip[data-v=""]'); if(first)first.classList.add('on');
  });
  var qi=$('#q'); if(qi)qi.value='';
  clearProfile();
  syncFgv(); measureBar(); render();
}
$('#bFilter').onclick=function(){
  var opened=togglePanel('#pFilter',this);
  if(!opened) resetFilters();   // 面板本来就开着 → 再点即收起并清空、恢复全部职位
};
$('#bMatch').onclick=function(){togglePanel('#pMatch',this)};

$$('#pFilter .fgt').forEach(function(btn){
  btn.onclick=function(){
    var fg=btn.parentNode, willOpen=!fg.classList.contains('open');
    $$('#pFilter .fg').forEach(function(x){
      x.classList.remove('open');var b=x.querySelector('.fgt');if(b)b.setAttribute('aria-expanded','false');
    });
    if(willOpen){fg.classList.add('open');btn.setAttribute('aria-expanded','true')}
    measureBar();
  };
});

$$('.chips').forEach(function(box){
  box.onclick=function(e){
    var t=e.target;
    if(!t.classList.contains('chip'))return;
    Array.prototype.forEach.call(box.children,function(c){c.classList.remove('on')});
    t.classList.add('on');
    state[box.getAttribute('data-g')]=t.getAttribute('data-v');
    syncFgv();
    render();
  };
});

function unent(s){var d=document.createElement('div');d.innerHTML=s;return d.textContent||''}
function av(c,n){return unent(c.getAttribute(n)||'')}
$('#q').oninput=function(){state.q=unent(this.value).toLowerCase().trim();render()};

var EDU_KW={
  highschool:['high school','secondary school','grade 12','diploma'],
  college:['college','diploma','certificate','cegep'],
  bachelor:['bachelor','bachelors','undergraduate degree'],
  master:['master','masters','phd','doctorate','graduate degree']
};
function score(c){
  var s=0;
  var lvl=$('#mLevel').value, cls=$('#mClass').value, lang=$('#mLang').value;
  var region=$('#mRegion').value, edu=$('#mEdu').value, typ=$('#mType').value;
  var exp=parseInt($('#mExp').value||'0',10), tol=$('#mComp').value;
  var minSal=parseInt($('#mSalary').value||'0',10);
  var keys=($('#mKeys').value||'').toLowerCase().split(/[，,、\\s]+/).filter(function(x){return x.length>=2});
  var text=av(c,'data-text').toLowerCase();
  var ccls=av(c,'data-class'), clang=av(c,'data-lang'), creg=av(c,'data-region');
  var clevel=av(c,'data-level'), ccomp=av(c,'data-comp'), cedu=av(c,'data-edu');
  var csal=parseInt(av(c,'data-salary')||'0',10);
  var isInv=!!c.querySelector('.tag.inv');

  // 个人情况（官方数据，命中才加）
  if(lvl&&clevel&&lvl.toLowerCase()===clevel.toLowerCase())s+=25;
  if(region&&creg&&region.toLowerCase()===creg.toLowerCase())s+=15;
  if(lang&&clang&&clang.toLowerCase().indexOf(lang.toLowerCase())>=0)s+=15;
  if(cls&&ccls&&ccls.indexOf(cls)===0)s+=15;

  // 教育与经历（部分职位提供：正文命中关键词或结构化字段才加，缺失不扣分）
  if(edu){
    var hit=false;
    if(cedu&&cedu.toLowerCase().indexOf(edu.toLowerCase())>=0)hit=true;
    var kws=EDU_KW[edu]||[];
    for(var i=0;i<kws.length;i++){if(text.indexOf(kws[i])>=0){hit=true;break}}
    if(hit)s+=10;
  }
  if(exp>0){
    var reqY=parseInt(av(c,'data-exp')||'0',10);
    if(reqY>0&&exp>=reqY)s+=6;
    // 正文里出现的年限要求（如 "3 years experience"），用户够格也加
    else if(!reqY){
      var m=text.match(/(\\d{1,2})\\s*(?:\\+)?\\s*years?\\s+(?:of\\s+)?(?:relevant\\s+)?experience/);
      if(m&&exp>=parseInt(m[1],10))s+=6;
    }
  }
  if(keys.length){
    var matched=0;
    for(var j=0;j<keys.length;j++){if(text.indexOf(keys[j])>=0)matched++}
    s+=Math.min(20,matched*10);
  }

  // 求职偏好
  if(minSal>0){ if(csal>0&&csal>=minSal)s+=15; }
  if(typ==='inv'&&isInv)s+=10;
  else if(typ==='poster'&&!isInv)s+=10;
  if(ccomp){
    if(tol==='low'&&ccomp==='low')s+=12;
    else if(tol==='mid'&&ccomp!=='high')s+=8;
    else if(tol==='high')s+=5;
    else if(tol==='low'&&ccomp==='high')s-=15;
  }
  return Math.max(0,s);
}

function render(){
  var shown=0;
  cards.forEach(function(c){
    var ok=true;
    if(state.source && av(c,'data-source')!==state.source)ok=false;
    if(state.comp && av(c,'data-comp')!==state.comp)ok=false;
    var isInv=!!c.querySelector('.tag.inv');
    if(state.type==='inv' && !isInv)ok=false;
    if(state.type==='poster' && isInv)ok=false;
    if(state.region && av(c,'data-region')!==state.region)ok=false;
    if(state.q && av(c,'data-text').indexOf(state.q)<0)ok=false;
    if(!ok){c.classList.add('hide');return}
    c.classList.remove('hide');shown++;
    var old=c.querySelector('.score');if(old)old.remove();
    if(state.match){
      var sc=score(c);
      var tag=document.createElement('span');tag.className='score';
      tag.textContent=(LANG==='en'?'Match ':'匹配 ')+sc;
      c.querySelector('.tags').appendChild(tag);
    }
  });
  var cntText=shown+(LANG==='en'?' jobs':' 个职位')+(state.match?(LANG==='en'?' (sorted by match)':'（已按匹配度排序）'):'');
  $('#count').textContent=cntText;
  // 顶栏常驻徽章：滚动时也能看到筛选结果数（蓝色数字=当前结果，灰色=总数）
  var cb=$('#cntBar');
  if(cb){cb.innerHTML='<b>'+shown+'</b>/'+cards.length;cb.title=(LANG==='en'?'Filtered':'筛选结果')+' '+shown+' / '+cards.length;}
  if(state.match){
    var arr=cards.filter(function(c){return !c.classList.contains('hide')});
    arr.sort(function(a,b){return score(b)-score(a)});
    var box=$('#cards');
    arr.forEach(function(c){box.appendChild(c)});
    if(arr[0])arr[0].classList.add('hi');
  }else{
    cards.forEach(function(c){c.classList.remove('hi')});
  }
}

$('#bRun').onclick=function(){state.match=true;render()};
$('#bClear').onclick=function(){
  clearProfile();
  state.match=false;render();
};
function clearProfile(){
  ['#mLevel','#mClass','#mLang','#mRegion','#mEdu','#mType'].forEach(function(id){var el=$(id);if(el)el.value=''});
  ['#mExp','#mSalary'].forEach(function(id){var el=$(id);if(el)el.value='0'});
  var mk=$('#mKeys');if(mk)mk.value='';
  var mc=$('#mComp');if(mc)mc.value='mid';
}
applyLang();

// 数据来源说明：标题后按钮展开/收起
(function(){
  var b=$('#bNote'),n=$('#dataNote');
  if(!b||!n) return;
  b.onclick=function(){
    var open=n.classList.toggle('open');
    b.setAttribute('aria-expanded',open?'true':'false');
    b.textContent=open?(LANG==='en'?'Close':'收起'):(LANG==='en'?'Info':'说明');
    if(open) b.classList.add('on'); else b.classList.remove('on');
  };
})();

// PWA：Service Worker 注册 + 安装到主屏引导
if('serviceWorker' in navigator){
  navigator.serviceWorker.register('./sw.js').catch(function(){});
}
var deferredPrompt=null;
window.addEventListener('beforeinstallprompt',function(e){
  e.preventDefault(); deferredPrompt=e;
});
var isStandalone=window.matchMedia('(display-mode: standalone)').matches||window.navigator.standalone===true;
var bi=$('#bInstall');
if(isStandalone){
  // 已经以主屏 APP 方式打开，不必再装
  if(bi) bi.style.display='none';
}else if(bi){
  // 安装按钮常驻：桌面点一下直接装；手机/微信给明确步骤
  bi.onclick=function(){
    if(deferredPrompt){
      deferredPrompt.prompt();
      deferredPrompt.userChoice.then(function(){deferredPrompt=null;bi.style.display='none'});
      return;
    }
    var isWx=/MicroMessenger/i.test(navigator.userAgent);
    var isIos=/iPad|iPhone|iPod/.test(navigator.userAgent);
    var msg;
    if(isWx){
      msg=(LANG==='en')
        ?'To install: tap "···" (top right) → "Open in Browser", then use the browser menu → "Add to Home Screen".'
        :'要装到桌面：点右上角「···」→「在浏览器中打开」，再用浏览器菜单的「添加到主屏幕」。';
    }else if(isIos){
      msg=(LANG==='en')
        ?'In Safari: tap the Share button (bottom) → "Add to Home Screen". Then open from the home icon.'
        :'用 Safari 打开本页，点底部「分享」→「添加到主屏幕」，再回桌面图标打开。';
    }else{
      msg=(LANG==='en')
        ?'Use your browser menu → "Add to Home Screen" / "Install app" to put it on your home screen.'
        :'用浏览器菜单里的「添加到主屏幕 / 安装应用」把它装到桌面。';
    }
    tipShow(msg);
  };
  // 首次访问且是 iOS/微信：主动提示一次怎么装（浏览器会自动装时不打扰）
  var ios=/iPad|iPhone|iPod/.test(navigator.userAgent);
  var wx=/MicroMessenger/i.test(navigator.userAgent);
  if((ios||wx)&&!deferredPrompt){
    try{
      if(!localStorage.getItem('govjobs-tip-seen')){
        var tip=(LANG==='en')
          ?'Add to home screen for full-screen, subway-friendly access. Tap the <b>安装</b> button above for steps.'
          :'想装到手机桌面、像 APP 一样全屏打开？点上方蓝色 <b>安装</b> 按钮看步骤。';
        $('#tipText').innerHTML=tip;
        $('#tip').style.display='block';
        localStorage.setItem('govjobs-tip-seen','1');
      }
    }catch(err){}
  }
}
function tipShow(msg){
  $('#tipText').textContent=msg; $('#tip').style.display='block';
}
var tx=$('#tipX'); if(tx) tx.onclick=function(){$('#tip').style.display='none'};
})();
</script>
</body></html>"""


def main():
    os.makedirs(DOCS, exist_ok=True)
    data = json.load(open(os.path.join(DATA, "jobs.json"), encoding="utf-8"))
    jobs = data["jobs"]

    cards = "\n".join(card(j, i) for i, j in enumerate(jobs, 1))
    regions = sorted({j.get("region", "") for j in jobs if j.get("region") and j["region"] != "Canada"})
    region_chips = "".join('<span class="chip" data-v="%s">%s</span>' % (esc(r), esc(r)) for r in regions[:10])
    region_opts = "".join("<option>%s</option>" % esc(r) for r in regions)
    classes = sorted({j.get("classification", "").split(",")[0][:3] for j in jobs
                      if j.get("classification") and j.get("source") == "gc-jobs"})
    class_opts = "".join("<option>%s</option>" % esc(c) for c in classes[:40])

    html = HTML_TPL
    for k, v in {
        "__COUNT__": str(len(jobs)),
        "__FED__": str(data["by_source"].get("gc-jobs", 0)),
        "__PROV__": str(data["by_source"].get("job-bank", 0)),
        "__DATE__": esc(data.get("date", "")),
        "__REGIONS__": region_chips,
        "__REGIONS_OPT__": region_opts,
        "__CLASSES__": class_opts,
        "__CARDS__": cards,
    }.items():
        html = html.replace(k, v)

    # 占位符自检：任何 __XXX__ 残留都算 bug
    left = set(re.findall(r"__[A-Z]+__", html))
    if left:
        raise RuntimeError("未替换占位符: %s" % sorted(left))

    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    meta = {
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "data_date": data.get("date", ""),
        "count": len(jobs),
        "with_ai_tags": data.get("with_ai_tags", 0),
    }
    with open(os.path.join(DOCS, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(DOCS, ".nojekyll"), "w") as f:
        f.write("")

    # PWA 产物：manifest、图标、Service Worker（全部由生成器产出，不进 git）
    with open(os.path.join(DOCS, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(MANIFEST_TPL, f, ensure_ascii=False, indent=1)
    for size in (192, 512):
        with open(os.path.join(DOCS, "icon-%d.png" % size), "wb") as f:
            f.write(make_icon(size))
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    with open(os.path.join(DOCS, "sw.js"), "w", encoding="utf-8") as f:
        f.write(SW_TPL.replace("__VER__", stamp))

    print("生成完成: docs/index.html (%d 张卡片)" % len(jobs))
    print("  AI 标签职位:", data.get("with_ai_tags", 0))
    print("  PWA: manifest.json + icon-192/512.png + sw.js")


if __name__ == "__main__":
    main()
