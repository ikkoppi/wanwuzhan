# 万物站

发布导出为首页每 12 条生成一页静态卡片，为资源生成 `resources/<ID>/` 静态详情。卡片和详情共享网站标签，目录仍可用原标题检索。旧 `#resource=` 地址在浏览器中跳到新详情。正式产物包含 canonical、`sitemap.xml` 和 `robots.txt`，本地候选页面标记为不收录。

`src/` 是页面源码。本机旧原型的资源清单和资源封面由 Git 忽略。正式目录由导出命令生成，并按资源 ID 按需读取详情。

## 导出与审核

采集按原有流程运行，成功入库后用万物站专用提示词生成中文简介。新采集和历史补写都使用 `http://127.0.0.1:3425/v1` 的五个模型。新采集按 `ollama/Qwen3.5-9B`、`cpamc/gpt-6-luna`、`workbuddy/hy4flash-free`、`workbuddy/minimax-m3.1-flash`、`workbuddy/deepseek-v4.1-flash` 的顺序调用。接口错误、超时或正文不合格时切到下一模型。有效的「资料不足」结果进入待补清单。本机接口密钥从 `my-ai-factory` 的 `runtime/config/secrets.local.json` 中的 `website_intro.api_key` 或环境变量 `WEBSITE_INTRO_API_KEY` 读取。程序只使用最终正文。简介和模型信息写入 `runtime/data/website/introductions.db`。

```powershell
uv run python src/tools/backfill_website_intros.py
```

历史补写默认每批并行 5 条，五种模型轮流作为每条的首选，失败时尝试其余模型。每条完成就写入数据库，一批结束后再开始下一批。可用 `--batch-size 1` 至 `--batch-size 5` 调整并发，`--limit` 控制总处理数量。新采集仍按上述固定模型顺序生成。

采集和历史补写一次生成网站标题、简介、2–5 个标签及来源规格。旧版只有简介的资源会自动补写，原始采集内容与人工标签保留。正式发布前需要按新版生成的审核摘要重新核对公开清单。

在 `my-ai-factory` 目录运行。默认扫描全部历史，先查已完成的夸克或百度转存，再读取并解码封面。每条结果立即写入数据库。单条模型全部失败或字段待复核时，继续处理后续记录，本轮扫完后换首选模型集中重试一次。仍失败的记录保留在简介库，命令汇总后返回非零。按 Ctrl+C 中断后重跑同一条命令即可继续。程序按资源 ID 和原文摘要跳过已完成的网站字段，收录条件后来补齐的记录也会重新进入检查。封面暂时打不开时，恢复后重跑。`--limit 20` 可限制试跑数量，`--resource-id` 可检查单条，`--candidate-index` 可限制范围。补写后按下面的命令导出候选站。

从项目目录运行以下命令。默认读取同级 `my-ai-factory` 项目的资源库，也可用 `--db` 指定路径。

```powershell
python -m pip install Pillow requests
python tools/export_resources.py
python -m http.server 8795 --bind 127.0.0.1 --directory runtime/candidate
```

打开 `http://127.0.0.1:8795/`。`runtime/report.json` 记录扫描数、候选数、待补原因、与上一版的差异和每条候选的审核摘要。候选页含待审核资料，只供本机浏览。用 `python tools/export_resources.py --check-shares` 抽查新旧分享页的 HTTP 连通性，再打开记录对应的分享页确认目录能访问。HTTP 200 本身不代表分享仍有效，报告保留 `未确认`，实际查看后可在本地报告里记下结果。

运行 `python tools/export_resources.py --review-csv` 生成 `runtime/review.csv`。核对记录后，在确认可公开的行将 `approved` 填为 `1`，执行 `python tools/export_resources.py --approve runtime/review.csv`。也可以使用下面的 JSON 格式填写资源 ID 和报告中的 `review_digest`。每次都选入本轮所有要公开的条目，包含继续保留的资源。资源内容变化后需要使用重新审核的摘要。JSON 的 `withdrawn_ids` 仅在明确决定下架时填写，允许在对应旧封面暂不可核验的情况下继续发布。

```json
{"approved":{"resource_示例":"报告里的 review_digest"},"withdrawn_ids":[]}
```

```powershell
python tools/export_resources.py --approve runtime/approval.json
```

审核后的站点写入 `runtime/publish/`。确认预览和差异后，将 `runtime/publish/` 的全部内容作为 `public/` 的新快照，删除 `public/` 里本轮已经下架的旧文件。`runtime/` 由 Git 忽略。GitHub Pages 工作流只上传 `public/`。保留 `public/` 作为下一轮导出的差异基线，同一时间只运行一个导出或审核命令。

## GitHub Pages 与域名

1. 在目标账号建立独立站点仓库，启用 **Settings → Pages → GitHub Actions**。将确认好的 `public/` 连同 `.github/workflows/pages.yml` 提交并推送到 `main`，查看部署回执。在 Pages 自带地址验证首页、搜索、分页、详情和分享链接，再改域名。
2. 在 GitHub 验证 `wanwuzhan.com` 的所有权，保存当前 Cloudflare 停放解析后，在仓库 Pages 设置根域名。Cloudflare 为根域名配置 GitHub 文档中的 A 记录，为 `www` 添加指向该账号 `github.io` 的 CNAME，两者先使用 DNS only。确认与停放页冲突的同名 A、AAAA 或 CNAME 记录已经替换。
3. 证书签发后启用 **Enforce HTTPS**。验收根域名 HTTPS、HTTP 和 `www` 跳转。内容回退可重新部署上一版已验收提交，DNS 切换失败可恢复之前保存的解析。

[GitHub Pages 工作流](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages) · [自定义域名配置](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site)
