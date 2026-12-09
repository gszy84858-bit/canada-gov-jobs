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

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
DOCS = os.path.join(HERE, "docs")


def esc(s):
    return escape(str(s or ""), quote=True)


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


def card(j, idx):
    cls, comp_label = competition(j)
    meta = []
    if j.get("classification"):
        meta.append("职位代码 " + esc(j["classification"]))
    if j.get("language"):
        meta.append("语言 " + esc(j["language"]))
    if j.get("region"):
        meta.append(esc(j["region"]))
    if j.get("org"):
        meta.append(esc(j["org"]))
    tags = '<span class="tag %s">%s</span>' % (cls, comp_label) if cls else ""
    if j.get("source") == "gc-jobs":
        tags += '<span class="tag fed">联邦</span>'
        if j.get("ad_type") and "Inventory" in j["ad_type"]:
            tags += '<span class="tag inv">人才库</span>'
    else:
        tags += '<span class="tag prov">%s</span>' % ("省级" if j.get("level") == "provincial" else "市级")

    salary = ""
    if j.get("salary_min") or j.get("salary_max"):
        lo = money(j.get("salary_min"), j.get("salary_per"))
        hi = money(j.get("salary_max"), j.get("salary_per"))
        salary = "%s – %s" % (lo, hi) if lo and hi and lo != hi else (lo or hi)

    req = j.get("requirements") or {}
    facts = []

    def fact(k, v, full=False):
        if v:
            s = str(v)
            if len(s) > 105:
                s = s[:105].rsplit(" ", 1)[0] + "…（详见官方页）"
            cls = ' class="full"' if full else ""
            facts.append('<div%s><span class="k">%s</span><span class="v">%s</span></div>'
                         % (cls, k, esc(s)))

    # 省市薪资已在顶部绿色行单独显示，这里只补联邦的"未列明"说明
    if not salary and j.get("source") == "gc-jobs":
        fact("薪资", "公告未列明（按集体协议）")

    if j.get("source") == "gc-jobs":
        fact("语言", req.get("language") or zh(j.get("language")))
        fact("学历", req.get("education"), full=True)
        fact("经验", req.get("experience"), full=True)
        if j.get("indeterminate"):
            fact("任期", "永久职位")
    else:
        if j.get("hours_min") or j.get("hours_max"):
            hm, hx = j.get("hours_min", ""), j.get("hours_max", "")
            hp = {"Week": "小时/周", "Bi-weekly": "小时/双周",
                  "Month": "小时/月"}.get(j.get("hours_per", ""), "")
            hv = ("%s–%s" % (hm, hx)) if hm and hx and hm != hx else (hm or hx)
            fact("工时", (str(hv) + " " + hp).strip())
        fact("学历", zh(j.get("education")), full=True)
        fact("经验", zh(j.get("experience")), full=True)
        fact("任期", zh(j.get("term")))
        if j.get("vacancies") and str(j["vacancies"]) != "1":
            fact("招录", str(j["vacancies"]) + " 人")
        fact("语言", zh(j.get("language")))
    facts_html = '<div class="facts">%s</div>' % "".join(facts) if facts else ""

    pills = []
    if req.get("security"):
        pills.append('<span class="pill sec">安全审查 · %s</span>' % esc(req["security"]))
    for t in (req.get("work_tags") or j.get("work_conditions") or [])[:5]:
        pills.append('<span class="pill">%s</span>' % esc(t))
    pills_html = '<div class="pills">%s</div>' % "".join(pills) if pills else ""

    cond_html = ""
    if req.get("conditions"):
        items = "".join("<li>%s</li>" % esc(x) for x in req["conditions"])
        cond_html = ('<details class="cond"><summary>特殊要求 %d 条 · 展开看官方原文</summary>'
                     '<ul>%s</ul></details>' % (len(req["conditions"]), items))

    dd = days_left(j)
    ddline = ""
    if dd is not None:
        if dd < 0:
            ddline = '<span class="expired">已截止</span>'
        elif dd == 0:
            ddline = '<span class="soon">今天截止</span>'
        elif dd <= 7:
            ddline = '<span class="soon">%d 天后截止</span>' % dd
        else:
            ddline = "截止 %s" % esc(j["close_date"])

    mt = j.get("match_tags") or {}
    fit = ""
    if mt.get("duties"):
        fit = '<div class="aiduty">匹配解读：%s</div>' % esc(mt["duties"])
    if mt.get("fit"):
        fit += '<div class="aifit">适合：%s</div>' % esc(mt["fit"])

    return """<article class="card" id="%s" data-text="%s" data-source="%s" data-level="%s" data-comp="%s" data-class="%s" data-lang="%s" data-region="%s" data-exp="%s" data-edu="%s">
<div class="tags">%s</div>
<h3>%s</h3>
<div class="meta">%s</div>
%s
%s
%s
%s
%s
<div class="foot"><span class="dd">%s</span><a href="%s" target="_blank" rel="noopener">官方职位页 ↗</a></div>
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
        esc(str(mt.get("exp", 0))), esc(mt.get("edu", "")),
        tags, esc(j.get("title", "")), " · ".join(meta),
        ("<div class=\"salary\">薪资 " + esc(salary) + "</div>") if salary else "",
        facts_html, pills_html, cond_html, fit, ddline, esc(j.get("url", "#")),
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
<title>加拿大政府职位库 · 搜索与匹配</title>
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
.bar .btn.inst{display:none;border-color:#8ab4e0;background:rgba(138,180,224,.2)}
.wrap{max-width:760px;margin:0 auto;padding:16px 16px 70px;overflow-x:hidden}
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
border:1px solid var(--line);border-radius:10px}
.panel.open{display:block}
.panel h4{margin:0 0 9px;font-size:13px;font-weight:500}
.fg{margin-bottom:9px}
.fg .lbl{font-size:12px;color:var(--mut);margin-bottom:4px}
.chips{display:flex;gap:5px;flex-wrap:wrap}
.chip{padding:4px 9px;font-size:12px;border:1px solid var(--line);border-radius:14px;
background:var(--bg);color:var(--fg);cursor:pointer;white-space:nowrap}
.chip.on{background:var(--acc);color:#fff;border-color:var(--acc)}
.qrow{display:flex;gap:8px;align-items:center;margin:7px 0;flex-wrap:wrap}
.qrow label{font-size:13px;min-width:78px;color:var(--mut)}
.qrow select,.qrow input[type=number]{padding:6px 8px;font-size:13px;border:1px solid var(--line);
border-radius:7px;background:var(--card);color:var(--fg);font-family:inherit;max-width:100%}
.qrow select{flex:1;min-width:140px}
#count{font-size:12px;color:var(--mut);margin:12px 0 7px}
.card{background:var(--card);border:1px solid var(--line);border-radius:11px;
padding:13px 14px;margin-bottom:10px;scroll-margin-top:62px}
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
.foot{display:flex;justify-content:space-between;align-items:center;
margin-top:8px;font-size:12px;gap:8px}
.foot a{color:var(--acc);text-decoration:none;white-space:nowrap}
.dd{color:var(--mut)}
.soon{color:var(--warn);font-weight:500}
.expired{color:var(--bad)}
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
 <span class="brand">政府职位</span>
 <input type="search" id="q" placeholder="搜索职位 / 机构 / 代码" autocomplete="off">
 <button class="btn" id="bFilter">筛选</button>
 <button class="btn" id="bMatch">匹配</button>
 <button class="btn inst" id="bInstall">安装</button>
</div>
<div id="tip"><span class="x" id="tipX">✕</span><span id="tipText"></span></div>
<div class="wrap">
<div class="htitle"><h1>加拿大政府职位库</h1><button class="note-toggle" id="bNote" aria-expanded="false" aria-controls="dataNote">说明</button></div>
<div class="sub">共 __COUNT__ 个职位 · 联邦 __FED__ · 省市 __PROV__ · __DATE__ 更新</div>
<div class="note" id="dataNote">数据来自 GC Jobs 与 Job Bank 官方开放数据。联邦公告通常不列薪资（按集体协议），省市职位列出官方薪资；特殊要求为官方原文摘录。点「官方职位页」核对，以官方为准。</div>

<div class="panel" id="pFilter">
 <h4>筛选</h4>
 <div class="fg"><div class="lbl">来源</div><div class="chips" data-g="source">
  <span class="chip on" data-v="">全部</span>
  <span class="chip" data-v="gc-jobs">联邦</span>
  <span class="chip" data-v="job-bank">省市</span>
 </div></div>
 <div class="fg"><div class="lbl">竞争度（基于官方申请人数）</div><div class="chips" data-g="comp">
  <span class="chip on" data-v="">全部</span>
  <span class="chip" data-v="low">低竞争</span>
  <span class="chip" data-v="mid">中等</span>
  <span class="chip" data-v="high">高竞争</span>
 </div></div>
 <div class="fg"><div class="lbl">招聘类型</div><div class="chips" data-g="type">
  <span class="chip on" data-v="">全部</span>
  <span class="chip" data-v="inv">人才库 Inventory</span>
  <span class="chip" data-v="poster">普通招聘 Poster</span>
 </div></div>
 <div class="fg"><div class="lbl">地区</div><div class="chips" data-g="region">
  <span class="chip on" data-v="">全部</span>__REGIONS__
 </div></div>
</div>

<div class="panel" id="pMatch">
 <h4>我的求职画像（只在本机计算，不上传、不保存）</h4>
 <div class="qrow"><label>职位代码</label><select id="mClass">
  <option value="">不限</option>__CLASSES__
 </select></div>
 <div class="qrow"><label>语言</label><select id="mLang">
  <option value="">不限</option><option>English</option><option>French</option>
  <option>Bilingual</option><option>English or French</option>
 </select></div>
 <div class="qrow"><label>地区</label><select id="mRegion">
  <option value="">不限</option>__REGIONS_OPT__
 </select></div>
 <div class="qrow"><label>经验年限</label><input type="number" id="mExp" min="0" max="40" value="0"></div>
 <div class="qrow"><label>竞争接受度</label><select id="mComp">
  <option value="low">只想要低竞争</option>
  <option value="mid" selected>中等也可以</option>
  <option value="high">不在乎竞争</option>
 </select></div>
 <div class="qrow"><button class="btn on" id="bRun">算匹配度</button>
 <button class="btn" id="bClear">清空</button></div>
</div>

<div id="count">__COUNT__ 个职位</div>
<div id="cards">__CARDS__</div>
<div class="note">数据每日自动更新。申请人数为官方公开的累计申请量，仅供参考，不代表录取概率。
人才库（Inventory）职位是建立候选人名册，并非立即空缺，投递前请看清官方说明。
本站为非官方工具，不构成求职建议，最终以官方职位页为准。</div>
</div>

<script>
(function(){
var $=function(s){return document.querySelector(s)};
var $$=function(s){return Array.prototype.slice.call(document.querySelectorAll(s))};
var cards=$$('#cards .card');
var state={source:'',comp:'',type:'',region:'',q:'',match:false};

function togglePanel(id,btn){
  var p=$(id), open=p.classList.contains('open');
  $$('.panel').forEach(function(x){x.classList.remove('open')});
  $$('.bar .btn').forEach(function(x){x.classList.remove('on')});
  if(!open){p.classList.add('open');btn.classList.add('on')}
}
$('#bFilter').onclick=function(){togglePanel('#pFilter',this)};
$('#bMatch').onclick=function(){togglePanel('#pMatch',this)};

$$('.chips').forEach(function(box){
  box.onclick=function(e){
    var t=e.target;
    if(!t.classList.contains('chip'))return;
    Array.prototype.forEach.call(box.children,function(c){c.classList.remove('on')});
    t.classList.add('on');
    state[box.getAttribute('data-g')]=t.getAttribute('data-v');
    render();
  };
});

function unent(s){var d=document.createElement('div');d.innerHTML=s;return d.textContent||''}
function av(c,n){return unent(c.getAttribute(n)||'')}
$('#q').oninput=function(){state.q=unent(this.value).toLowerCase().trim();render()};

function score(c){
  var s=0;
  var cls=$('#mClass').value, lang=$('#mLang').value, region=$('#mRegion').value;
  var exp=parseInt($('#mExp').value||'0',10), tol=$('#mComp').value;
  var ccls=av(c,'data-class'), clang=av(c,'data-lang');
  var creg=av(c,'data-region'), cexp=parseInt(av(c,'data-exp')||'0',10);
  var ccomp=av(c,'data-comp');
  if(cls && ccls && ccls.indexOf(cls)===0)s+=40;
  if(lang && clang && clang.toLowerCase().indexOf(lang.toLowerCase())>=0)s+=25;
  if(region && creg && region.toLowerCase()===creg.toLowerCase())s+=20;
  if(cexp && cexp<=exp)s+=10;
  if(ccomp){
    if(tol==='low'&&ccomp==='low')s+=15;
    else if(tol==='mid'&&ccomp!=='high')s+=10;
    else if(tol==='high')s+=5;
    else if(tol==='low'&&ccomp==='high')s-=20;
  }
  return s;
}

function render(){
  var shown=0;
  cards.forEach(function(c){
    var ok=true;
    if(state.source && av(c,'data-source')!==state.source)ok=false;
    if(state.comp && av(c,'data-comp')!==state.comp)ok=false;
    if(state.type==='inv' && !/人才库/.test(c.textContent))ok=false;
    if(state.type==='poster' && /人才库/.test(c.textContent))ok=false;
    if(state.region && av(c,'data-region')!==state.region)ok=false;
    if(state.q && av(c,'data-text').indexOf(state.q)<0)ok=false;
    if(!ok){c.classList.add('hide');return}
    c.classList.remove('hide');shown++;
    var old=c.querySelector('.score');if(old)old.remove();
    if(state.match){
      var sc=score(c);
      var tag=document.createElement('span');tag.className='score';
      tag.textContent='匹配 '+sc;
      c.querySelector('.tags').appendChild(tag);
    }
  });
  $('#count').textContent=shown+' 个职位'+(state.match?'（已按匹配度排序）':'');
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
  $('#mClass').value='';$('#mLang').value='';$('#mRegion').value='';
  $('#mExp').value='0';$('#mComp').value='mid';
  state.match=false;render();
};
render();

// 数据来源说明：标题后按钮展开/收起
(function(){
  var b=$('#bNote'),n=$('#dataNote');
  if(!b||!n) return;
  b.onclick=function(){
    var open=n.classList.toggle('open');
    b.setAttribute('aria-expanded',open?'true':'false');
    b.textContent=open?'收起':'说明';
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
  var b=$('#bInstall'); if(b) b.style.display='inline-block';
});
var isStandalone=window.matchMedia('(display-mode: standalone)').matches||window.navigator.standalone===true;
if(!isStandalone){
  var ios=/iPad|iPhone|iPod/.test(navigator.userAgent);
  if(ios&&window.navigator.standalone!==true){
    // iOS 无 beforeinstallprompt，只能引导用户走 Safari「分享 → 添加到主屏幕」
    try{
      if(!localStorage.getItem('govjobs-tip-seen')){
        $('#tipText').innerHTML='装到主屏：点底部 <b>分享</b> 按钮 → <b>添加到主屏幕</b>'+String.fromCharCode(10)+'下次从桌面图标打开，全屏、不经过微信。';
        $('#tip').style.display='block';
        localStorage.setItem('govjobs-tip-seen','1');
      }
    }catch(err){}
  }
  var bi=$('#bInstall');
  if(bi) bi.onclick=function(){
    if(deferredPrompt){deferredPrompt.prompt();deferredPrompt.userChoice.then(function(){deferredPrompt=null;bi.style.display='none'})}
    else{tipShow('请用浏览器菜单里的「添加到主屏幕 / 安装应用」把他装到桌面。')}
  };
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
