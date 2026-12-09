# 加拿大政府职位库

把联邦 GC Jobs 和 Job Bank 的政府职位，做成中文、可搜索、可筛选、带匹配度的静态索引站。每天自动更新，免费、免注册、手机直接打开。

## 数据从哪来

全是官方开放数据，不爬网页：

| 源 | 数据集 | 实测规模 |
|---|---|---|
| 联邦 GC Jobs | PSC「Advertisements to the Public Service」财年 CSV | 79 字段，当前可投 191 条 |
| 省市职位 | ESDC「Job Postings Advertised on Canada's National Job Bank」月度 CSV | 65 字段，政府类 161 条 |

联邦数据的独特价值：**有申请人数**（`TOTAL_SUBMITTED_SUP`），能看出竞争度；且明确区分 Inventory（人才库）vs Poster（实际空缺）。

## 两个功能

1. **搜索**：全字段搜索 + 来源/竞争度/招聘类型/地区筛选，纯前端。
2. **匹配**：用户填一份求职画像（职位代码、语言、地区、经验、竞争接受度），前端本地打分排序。**不上传、不保存、不调 API**。

AI 的角色在构建时：CI 里抓职位详情页正文，用 Gemini 把学历/经验/语言/安全审查/职责抽成结构化标签。用户点击时只是本地规则计算，所以 API key 不会暴露在浏览器里。

## 本地运行

```bash
python3 fetch_jobs.py   # 抓取 → data/jobs.json（2-4 分钟）
python3 build_site.py   # 生成 → docs/index.html（用已有 JSON，不联网）
open docs/index.html
```

只改页面时，直接 `python3 build_site.py`，不需要联网抓数据。

想测 AI 标签：

```bash
GEMINI_API_KEY=你的key MAX_DETAIL=20 python3 fetch_jobs.py
```

## 技术原则

- **零第三方依赖**：只用 Python 3 标准库。
- **生成物不进 git**：`docs/` 和 `data/` 由 CI 重建，靠 Actions 缓存跨天传递。
- **时区锁 `America/Toronto`**：CI 是 UTC，页面时间显式按多伦多算。
- **宁缺勿错**：申请人数没有就不标竞争度；官方没写的条件不推断。
- **改代码先 Read 再精确 Edit**。

## 自动更新

`.github/workflows/daily.yml` 每天 11:00 UTC（多伦多上午 6-7 点）跑一次，也支持 push 触发和手动 Run workflow。

判断是否正常：看线上 `meta.json` 的 `built_at` 是否在变。GitHub 免费层的定时任务可能晚几小时，这是平台行为，不要改 cron 去追。
