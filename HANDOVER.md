# 交接文档 · 加拿大政府职位库

> 新会话接手时先读这一页，不要从代码开始读。

## 1. 这是什么

中文静态站，聚合联邦 GC Jobs + Job Bank 政府职位。搜索 + 筛选 + 问卷式匹配。每天自动更新，零依赖、零成本。

| 项 | 值 |
|---|---|
| 本地路径 | `~/Documents/GitHub/canada-gov-jobs` |
| 仓库 | 待建（推送后填） |
| 线上地址 | 待建（Pages 开启后填） |
| 定时任务 | 每天 11:00 UTC = 多伦多 6-7 点，实际常晚几小时，属正常 |
| 数据源 | 2 个官方开放数据集（CKAN API），非网页爬取 |
| 当前规模 | 352 条（联邦 191 + 省市 161），每天波动 |

## 2. 八条铁律

1. **零第三方依赖**。只用 Python 3 标准库，不装 requests/bs4/pandas。
2. **数据只认官方开放数据**。GC Jobs / Job Bank 的 CKAN CSV 是权威源，不爬网页。
3. **正文只在详情页抓**。开放 CSV 里没有职位描述，阶段2 的 AI 标签要靠 `emploisfp-psjobs.cfp-psc.gc.ca` 详情页。
4. **AI 只在构建时调用**。CI 里用 Gemini 抽标签，前端只做本地打分。绝不能把 API key 写进前端。
5. **生成物不进 git**。`docs/` / `data/` 由 CI 重建，靠 Actions 缓存跨天传递。删页面要改生成器再让 CI 重跑。
6. **时区锁 `America/Toronto`**。CI runner 是 UTC。
7. **宁缺勿错**。申请人数没有就不标竞争度；AI 提示词禁止推断原文没写的条件。
8. **改代码先 Read 再精确 Edit**，不用字符串切片替换。改坏立刻 `git checkout --`。

## 3. 三条命令

```bash
cd ~/Documents/GitHub/canada-gov-jobs
python3 fetch_jobs.py     # 抓取 → data/jobs.json（无 key 时跳过 AI，约 30 秒）
python3 build_site.py     # 生成 → docs/index.html（不联网）
open docs/index.html
```

测 AI：`GEMINI_API_KEY=xxx MAX_DETAIL=20 python3 fetch_jobs.py`

## 4. 想改东西，去哪儿

| 想改 | 动哪里 | 怎么验 |
|---|---|---|
| 加信源 | `config/sources.json` + `fetch_jobs.py` 加 `parse_xxx()` | 跑抓取看条数 |
| 改筛选档 | `build_site.py` 的 `HTML_TPL` 里 `.chips` 那段 | 本地构建 + 手机宽度看 |
| 改匹配算法 | `HTML_TPL` 里的 `score()` 函数 | 无头 Chrome 渲染看控制台 |
| 改 AI 标签字段 | `fetch_jobs.py` 的 `ai_match_tags()` 提示词 | 需 key，本地或 CI |
| 改薪资显示 | `build_site.py` 的 `money()` | 看 Job Bank 卡片 |
| 改定时 | `.github/workflows/daily.yml` 的 cron | 只能等下次跑或手动 Run |

## 5. 已知坑（都踩过并修了）

- **Job Bank CSV 是 UTF-16 + Tab**，GC Jobs 是 UTF-8-BOM + 逗号 → `read_csv_smart()` 自动探测编码和分隔符。
- **Job Bank 薪资单位混用**：`Salary Per` 有 Hourly/Annual，数值差三个数量级 → 存在 `salary_per` 字段，`money()` 按单位显示。
- **`data-text` 里的 `&` 被 HTML 转义成 `&amp;`** → JS 用 `unent()` / `av()` 反转义后再匹配。
- **`www.canada.ca` 本机沙箱连不上**（HTTP/2 被代理掐），但官方开放数据 `open.canada.ca` 和详情页域名都正常，CI 上没这问题。
- **安省 gojobs 有 Radware 验证码墙**，不要爬，走开放数据。
- **AI 标签失败会静默降级**：`match_tags` 为空时页面只是没解读，不报错。判断成功看 CI 摘要的「有 AI 标签」条数。

## 6. 待办

- [ ] 推送到 GitHub，开 Pages，填线上地址
- [ ] 配置 `GEMINI_API_KEY` 到 GitHub Secrets（Actions → Secrets → Actions）
- [ ] 首次 CI 跑完核 `meta.json` 的 `built_at`
- [ ] 抽 5 条点官方链接，确认落到具体职位页
- [ ] 看 `with_ai_tags` 是否 > 0，无则查 Gemini 日志
- [ ] 验证流量后再决定是否扩市级源（多伦多 21 条，SuccessFactors JS 渲染，抓取成本高）
