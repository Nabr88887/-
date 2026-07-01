# Visual Web Agent

Visual Web Agent 是一个本地运行的网页视觉分析工具。它会用 Playwright 打开真实浏览器、截图页面，再把截图交给支持视觉输入的 OpenAI 兼容模型分析。

这个项目不是传统爬虫。默认工作方式以“浏览器可见内容”和“截图证据”为准，不读取隐藏 DOM、HTML、网络响应、Cookie 或站点私有接口。项目也包含一组面向 B 站场景的脚本，用于登录态复用、可视化浏览任务，以及“原神官方投稿评论”采集流水线。

## 目录

- [功能概览](#功能概览)
- [技术栈](#技术栈)
- [项目结构](#项目结构)
- [环境要求](#环境要求)
- [快速开始](#快速开始)
- [配置项](#配置项)
- [常用命令](#常用命令)
- [输出文件](#输出文件)
- [原神评论流水线](#原神评论流水线)
- [安全边界](#安全边界)
- [开发与检查](#开发与检查)
- [上传到 GitHub](#上传到-github)
- [排障](#排障)

## 功能概览

- 打开指定 `http://` 或 `https://` 页面并截图。
- 使用视觉模型回答关于页面截图的问题。
- 可选组织整理模型输出，生成更清晰的 Markdown 报告。
- 支持复用项目本地浏览器登录态，例如先手动登录 B 站，再运行后续任务。
- 支持截图驱动的浏览器动作循环：截图、让模型决定下一步点击/输入/滚动/等待、再截图。
- 提供 manifest 驱动的 B 站原神官方评论采集流水线。
- 默认阻止本地和私有网络地址，避免误访问内网资源。

## 技术栈

| 类型 | 内容 |
| --- | --- |
| 语言 | Python 3.8+ |
| 浏览器自动化 | Playwright Chromium |
| 模型 SDK | OpenAI Python SDK `>=1.109.1,<2` |
| 打包方式 | setuptools / `pyproject.toml` |
| 主要入口 | `visual-web-agent` CLI、`run_visual_task.py`、`run_pipeline.py` |

## 项目结构

```text
visual-web-agent/
├── agents/
│   └── visual_web_agent.yaml        # 视觉代理配置
├── pipelines/
│   └── yuanshen-official-comments.json
├── src/
│   └── visual_web_agent/
│       ├── agent.py                 # 高层 VisualWebAgent 封装
│       ├── browser.py               # Playwright 截图与 URL 策略
│       ├── cli.py                   # visual-web-agent 命令行入口
│       ├── config.py                # OpenAI 环境变量与客户端
│       ├── organizer.py             # 分析结果整理
│       ├── pipeline.py              # 流水线 manifest 加载
│       ├── preflight.py             # 运行前检查
│       ├── report.py                # 报告写入
│       ├── vision.py                # 截图视觉分析
│       └── visual_loop.py           # 截图驱动浏览器动作循环
├── bilibili_niko_comments.py        # 示例 B 站视觉任务
├── check_openai.py                  # OpenAI 连接检查
├── login_browser.py                 # 手动登录并保存浏览器 profile
├── run_pipeline.py                  # manifest 驱动流水线入口
├── run_visual_agent.py              # 单页视觉分析脚本入口
├── run_visual_task.py               # 交互式截图任务入口
├── summarize_yuanshen.py            # 原神评论结果汇总
├── verify_comments_api.py           # 评论 API 验证辅助脚本
├── verify_comments_dom.py           # 评论 DOM 验证辅助脚本
├── yuanshen_collect.py              # 原神评论采集器
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

运行时会生成以下本地目录，它们不会提交到 Git：

```text
.venv/
.playwright-browsers/
browser-profile/
runs/
```

## 环境要求

- Python 3.8 或更高版本。
- 可访问 OpenAI API 或 OpenAI 兼容网关。
- Windows PowerShell。项目主要在 Windows 本地环境下使用。
- Chromium 浏览器由 Playwright 安装到项目本地目录。

## 快速开始

### 1. 克隆项目

```powershell
git clone https://github.com/<your-name>/visual-web-agent.git
cd visual-web-agent
```

如果你是在当前本地目录继续开发，可以直接进入项目根目录：

```powershell
cd E:\runrunrun\visual-web-agent
```

### 2. 创建虚拟环境

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

### 3. 安装项目依赖

```powershell
pip install -e .
```

### 4. 安装 Playwright Chromium

```powershell
python -m playwright install chromium
```

如需把浏览器下载到项目本地目录，可先设置：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = ".\.playwright-browsers"
python -m playwright install chromium
```

### 5. 配置环境变量

复制示例环境文件：

```powershell
Copy-Item .env.example .env
```

在当前 PowerShell 中设置 API Key：

```powershell
$env:OPENAI_API_KEY = "your_api_key"
```

如果使用 OpenAI 兼容网关：

```powershell
$env:OPENAI_BASE_URL = "https://your-gateway.example/v1"
$env:OPENAI_MODEL = "gpt-4.1-mini"
$env:OPENAI_TIMEOUT_SECONDS = "60"
```

也可以把这些变量写入 Windows 用户环境变量。`run_pipeline.py` 会尝试从 Windows 用户环境变量补齐当前进程缺失的 OpenAI 配置。

### 6. 检查模型连接

```powershell
python .\check_openai.py
```

### 7. 分析一个网页

```powershell
visual-web-agent analyze "https://example.com" --question "总结这个页面里可见的重要信息。"
```

输出会写入：

```text
runs/<timestamp>/
```

## 配置项

| 环境变量 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | 是 | 无 | OpenAI 或兼容网关 API Key |
| `OPENAI_BASE_URL` | 否 | 官方 OpenAI API | OpenAI 兼容网关地址 |
| `OPENAI_MODEL` | 否 | `gpt-4.1-mini` | 截图分析模型 |
| `OPENAI_ORGANIZER_MODEL` | 否 | 跟随 `OPENAI_MODEL` | 报告整理模型 |
| `OPENAI_TIMEOUT_SECONDS` | 否 | `60` | API 请求超时时间 |
| `PLAYWRIGHT_BROWSERS_PATH` | 否 | Playwright 默认路径 | Chromium 浏览器安装路径 |

## 常用命令

### 手动登录网站

打开项目专用浏览器 profile，并手动登录 B 站或其他站点：

```powershell
python .\login_browser.py "https://www.bilibili.com/"
```

登录后回到终端按 Enter 关闭浏览器。登录态保存在：

```text
browser-profile/
```

后续任务默认会复用这个 profile。

### 单页视觉分析

```powershell
visual-web-agent analyze "https://example.com" --question "请列出页面中可见的主要信息。"
```

常用选项：

| 选项 | 说明 |
| --- | --- |
| `--out .\runs\example` | 指定输出目录 |
| `--full-page` | 截取完整滚动页面 |
| `--no-profile` | 不复用浏览器 profile |
| `--no-organize` | 只保存原始视觉模型输出 |
| `--model <model>` | 指定截图分析模型 |
| `--organizer-model <model>` | 指定报告整理模型 |
| `--allow-private-network` | 允许访问 localhost 或私有网络地址 |
| `--viewport-width 1440` | 设置浏览器宽度 |
| `--viewport-height 1200` | 设置浏览器高度 |

也可以用脚本入口：

```powershell
python .\run_visual_agent.py "https://example.com"
```

### 截图驱动的浏览器任务

这个模式只把截图发给模型。模型每一步只能返回一个动作：点击、输入、按键、滚动、等待或完成。

```powershell
python .\run_visual_task.py "https://www.bilibili.com/" "搜索 Niko 相关视频，并总结当前可见内容。" --max-steps 40
```

如果需要看到浏览器窗口：

```powershell
python .\run_visual_task.py "https://www.bilibili.com/" "打开搜索框并搜索 Niko。" --headed
```

### B 站 Niko 示例任务

```powershell
python .\bilibili_niko_comments.py --max-steps 80
```

## 输出文件

单页分析默认输出：

```text
runs/<timestamp>/
├── screenshot.png       # 发送给模型的截图
├── raw_analysis.md      # 视觉模型原始回答
├── analysis.md          # 整理后的分析报告
└── metadata.json        # URL、标题、模型、截图路径、浏览器设置等元数据
```

截图驱动任务默认输出：

```text
runs/visual-task-<timestamp>/
├── step-001.png
├── step-002.png
├── visual_steps.json    # 每一步截图、观察、动作和提取项
└── visual_report.md     # 最终报告
```

原神评论流水线会在 manifest 指定或命令指定的输出目录中保存截图证据、状态文件、失败摘要和汇总报告。

## 原神评论流水线

项目内置了一个 B 站原神官方投稿评论采集 manifest：

```text
pipelines/yuanshen-official-comments.json
```

默认目标：

```text
https://space.bilibili.com/401742377/upload/video
```

### 运行完整流水线

```powershell
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase all
```

### 分阶段运行

```powershell
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase preflight
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase discover
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase first_pass
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase backfill_partial
python .\run_pipeline.py yuanshen-official-comments --out .\runs\yuanshen --phase summarize
```

可调参数：

```powershell
python .\run_pipeline.py yuanshen-official-comments `
  --out .\runs\yuanshen `
  --phase first_pass `
  --max-videos 3 `
  --comments-per-video 50
```

### 阶段说明

| 阶段 | 作用 |
| --- | --- |
| `preflight` | 检查模型连接、浏览器和目标站点登录/访问状态 |
| `discover` | 打开目标空间并发现投稿卡片 |
| `first_pass` | 首轮采集评论 |
| `backfill_partial` | 对未达目标数量的视频继续补采 |
| `retry_failed` | 针对失败项重试 |
| `summarize` | 生成失败摘要和最终汇总 |
| `all` | 依次执行主要阶段 |

## 安全边界

这个项目遵循以下边界：

- 不绕过登录、付费墙、验证码、风控或明确访问限制。
- 默认不访问 `localhost`、内网 IP 或私有网络地址，除非显式传入 `--allow-private-network`。
- 默认不读取隐藏 DOM、HTML、网络响应、Cookie 或浏览器 profile 文件作为证据。
- 对 B 站等第三方站点使用时，应控制频率并遵守目标站点规则。
- `.env`、浏览器登录态、运行截图和采集结果默认不会提交到 Git。

## 开发与检查

### 语法检查

```powershell
python -m compileall src
```

也可以检查根目录脚本：

```powershell
python -m compileall src .\*.py
```

### 本地 CLI 调试

```powershell
python -m visual_web_agent.cli analyze "https://example.com"
```

### 安装为可编辑包

```powershell
pip install -e .
```

安装后可使用：

```powershell
visual-web-agent analyze "https://example.com"
```

## 上传到 GitHub

上传前建议确认不会提交本地敏感文件：

```powershell
git status --short
```

如果当前目录还不是 Git 仓库：

```powershell
git init
git add .
git commit -m "Initial commit"
```

使用 GitHub CLI 创建远端仓库并推送：

```powershell
gh repo create visual-web-agent --public --source . --remote origin --push
```

如果你已经在 GitHub 创建了仓库：

```powershell
git remote add origin https://github.com/<your-name>/visual-web-agent.git
git branch -M main
git push -u origin main
```

## 排障

### `OPENAI_API_KEY is not set`

当前 shell 没有 API Key：

```powershell
$env:OPENAI_API_KEY = "your_api_key"
python .\check_openai.py
```

### Playwright 找不到 Chromium

安装浏览器：

```powershell
python -m playwright install chromium
```

如果使用项目本地浏览器目录：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = ".\.playwright-browsers"
python -m playwright install chromium
```

### B 站任务显示未登录

先打开登录浏览器：

```powershell
python .\login_browser.py "https://www.bilibili.com/"
```

手动完成登录后再运行采集或视觉任务。

### 页面长时间加载或截图为空

可以尝试调低等待条件或增加稳定等待时间：

```powershell
visual-web-agent analyze "https://example.com" --wait-until domcontentloaded --settle-ms 3000
```

### 访问本地服务被拒绝

默认会阻止私有网络地址。确认确实需要访问后添加：

```powershell
visual-web-agent analyze "http://localhost:3000" --allow-private-network
```
