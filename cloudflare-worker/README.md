# Cloudflare Workers Cron 定时触发器

由于 GitHub Actions 原生 `schedule`（cron）触发器容易出现数小时延迟甚至连续多天丢弃事件，本目录提供一个极简、免费、零运行依赖的 Cloudflare Worker，用于每天 **北京时间 03:17（`17 19 * * *` UTC）** 准时调用 GitHub REST API 触发 `.github/workflows/digest.yml`（`workflow_dispatch`），并传入：

```json
{
  "ref": "main",
  "inputs": {
    "send_email": "true",
    "trigger_source": "cloudflare-cron"
  }
}
```

## 1. 准备 GitHub Fine-grained PAT

1. 打开 [GitHub Fine-grained personal access tokens](https://github.com/settings/personal-access-tokens/new)。
2. **Repository access**：选择 **Only select repositories** → 仅勾选 `uuiii221/Arxiv-tracker`。
3. **Repository permissions**：只开启 **Actions → Access: Read and write**（其余全部保持 No access）。
4. 生成后复制保存（Token 以 `github_pat_` 开头）。

## 2. 安装依赖并部署到 Cloudflare

> 需要 Node.js 18+ 及一个免费 Cloudflare 账号。

```powershell
cd cloudflare-worker
npm install
npx wrangler login
npx wrangler secret put GITHUB_TOKEN
npx wrangler deploy
```

执行 `npx wrangler secret put GITHUB_TOKEN` 时粘贴第 1 步生成的 Fine-grained PAT。密钥以加密形式保存在 Cloudflare，**不会**写入代码或仓库。

## 3. 验证定时任务

* **方式 A（推荐，在线测试）**：登录 [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages** → 点击 `arxiv-tracker-cron` → **Settings → Trigger Events → Cron Triggers** → 点击测试触发（或查看 **Observability / Logs** 实时日志），随后在 GitHub 仓库的 **Actions → arxiv-digest** 查看是否出现新的运行记录，且 Summary 中 `Trigger source` 为 `cloudflare-cron`。
* **方式 B（查看实时日志）**：
  ```powershell
  npx wrangler tail
  ```

## 4. 后续维护

* **修改触发时间**：编辑 `cloudflare-worker/wrangler.toml` 中的 `crons = ["17 19 * * *"]`（UTC 时间，北京时间减 8 小时），重新执行 `npx wrangler deploy`。
* **Token 到期轮换**：生成新 PAT 后执行 `npx wrangler secret put GITHUB_TOKEN` 覆盖即可，无需改代码。
* **安全说明**：Worker 默认仅开放 `GET /health` 健康检查接口，`POST /trigger` 只有在显式设置 `TRIGGER_SECRET` Secret 且携带匹配的 `Authorization: Bearer <TRIGGER_SECRET>` 时才会生效，公网无法随意触发工作流。

## 5. 本地单元测试

```powershell
cd cloudflare-worker
npm test
```
