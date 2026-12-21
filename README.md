# zotero-bridge (`cn-literature-bridge` Skill + MCP + CLI)

**严格只读的中文文献科研工作流：打通 知网 (CNKI) / 读秀 (Duxiu) → Zotero / Obsidian → 主流大模型与 AI Agent。**

Read-only Chinese academic literature skill, CLI, and MCP server bridging CNKI/Duxiu exported bibliographies, local Zotero libraries (PDF/CAJ/highlights/notes), and Obsidian vaults.

---

## 为什么做这个项目？

知网（CNKI）和读秀（Duxiu）没有面向个人的全文 API，且存在强登录态、验证码与版权限制；而通用英文学术 MCP 往往漏检中文核心期刊、无法解析 `.caj`，遇到读秀扫描版 PDF 更是直接读空。

`zotero-bridge` 将“文献发现筛选”和“全文精读”解耦为一条**零封号风险、原始库严格只读、页码与引文可追溯**的闭环：

1. **知网 / 读秀批量题录初筛 (`screen`)**：自动解析 RefWorks (`.txt`) / RIS / NoteExpress / BibTeX / CSV（支持多文件目录合并与批内去重），**自动对照本地 Zotero 查重**并标注核心期刊层级，让大模型读摘要筛出 Top 20 再定点下载。
2. **本地 Zotero + Obsidian 只读检索 (`search` / `item` / `grep`)**：通过隔离快照读取 `zotero.sqlite` 与 `fulltext.sqlite`（Zotero 运行时不锁库、零写入），自动关联 Better BibTeX `citekey`、**全部 Zotero PDF 高亮与批注**、笔记以及 Obsidian `literatures/` 笔记状态。
3. **中文 PDF 分栏 + `.caj` 自动隔离转换 + 扫描书按页 OCR (`read`)**：
   - 中文双栏排版阅读顺序优化 + `<!-- page: N -->` 页码锚点；
   - `.caj` 拷贝至隔离缓存区自动调用 `caj2pdf` / `caj2pdf-easy` 转换，绝不污染 `Zotero/storage`；
   - 读秀扫描版 PDF 自动标记扫描页，支持**按页码范围按需中文 OCR**（优先 RapidOCR，兜底 Tesseract `chi_sim`）并显式标注 `[ocr:...]` 来源。

---

## 支持的主流模型与 Agent

本项目采用 **Agent Skill (`SKILL.md`) + 标准 MCP Server (stdio) + 独立 CLI** 三层解耦架构，不绑定任何特定模型厂商：

| 平台 / 客户端 | 集成方式 | 支持的底层模型 |
| :--- | :--- | :--- |
| **Claude Code** | `SKILL.md` + MCP (`configs/claude-code.json`) | Claude Sonnet / Opus / Haiku |
| **OpenAI Codex** | `SKILL.md` + MCP (`configs/codex.toml`) / CLI | GPT-5 / o3 / Codex 系列 |
| **Google Antigravity / Gemini CLI** | `SKILL.md` + MCP (`configs/antigravity-mcp.json`) | Gemini 系列 / 多模型 |
| **Cursor / Windsurf / Cline / OpenCode** | `SKILL.md` + MCP (`configs/cursor-mcp.json`) | Claude / GPT / Gemini / DeepSeek / Qwen |
| **Claude Desktop / Cherry Studio / ChatWise** | MCP (`configs/claude-desktop.json`) | 任意支持的云端或本地模型（含 DeepSeek / Kimi / Qwen / Ollama） |
| **网页版大模型（ChatGPT / DeepSeek / Kimi / 豆包等）** | CLI 导出 Markdown + `skills/cn-literature-bridge/references/prompt-templates.md` | 任意支持上传文件的模型 |

---

## 快速安装

### 1. 克隆并一键安装（Linux / macOS）

```bash
git clone https://github.com/lq6733/zotero-bridge.git
cd zotero-bridge
chmod +x install.sh

# 基础安装（含 CLI、MCP，并自动链接 SKILL.md 到本机已安装的 Claude/Codex/AGY/Cursor）
./install.sh --target all

# 国内网络可使用清华镜像；如需更高精度中文扫描 OCR 可追加 --ocr
./install.sh --mirror --ocr --target all
```

### 2. 初始化并自检环境

```bash
# 按需写入 ~/.config/zotero-bridge/config.json（默认自动探测 ~/Zotero）
zotero-bridge init --zotero-dir ~/Zotero --obsidian-vault ~/obsidian_vault

# 检查 Zotero 数据库、BibTeX、Obsidian、CAJ 转换器与 OCR 引擎状态
zotero-bridge doctor
```

### 3. 挂载到你使用的 Agent / 客户端

- **标准 Agent Skill（`SKILL.md`）**：位于 [`skills/cn-literature-bridge/SKILL.md`](skills/cn-literature-bridge/SKILL.md)，也兼容支持 `skills/` 目录发现的技能管理器（如 `npx skills add lq6733/zotero-bridge`）。
- **MCP Server 配置示例**：见 [`configs/`](configs/) 目录：
  - Claude Desktop / Cherry Studio：[`configs/claude-desktop.json`](configs/claude-desktop.json)
  - Claude Code：[`configs/claude-code.json`](configs/claude-code.json)（或运行 `claude mcp add zotero-bridge -- zotero-bridge-mcp`）
  - OpenAI Codex：[`configs/codex.toml`](configs/codex.toml)
  - Google Antigravity：[`configs/antigravity-mcp.json`](configs/antigravity-mcp.json)
  - Cursor：[`configs/cursor-mcp.json`](configs/cursor-mcp.json)

---

## 常用命令速查

```bash
# 1. 批量解析知网/读秀导出文件（或整个文件夹），自动与本地 Zotero 查重并过滤核心刊
zotero-bridge screen ~/Downloads/cnki_exports/ --only-missing --core-only --out screening.md

# 2. 检索本地 Zotero 元数据、批注与笔记
zotero-bridge search "关键主题" --collection "研究专题"
zotero-bridge search "" --ext caj

# 3. 查看单篇完整详情（元数据 + Zotero 全部高亮批注 + 笔记 + Obsidian 笔记关联）
zotero-bridge item <ITEM_KEY_OR_CITEKEY>

# 4. 读取带页码全文（自动处理 PDF 分栏与 .caj 转换）
zotero-bridge read <ITEM_KEY> --start 1 --end 8

# 5. 对读秀扫描版 PDF 按页范围按需 OCR（先目录，再目标章节）
zotero-bridge read <ITEM_KEY> --start 1 --end 12 --ocr

# 6. 文内定位页码 / 跨库三合一全文检索（缓存全文 + Zotero fulltext.sqlite + Obsidian）
zotero-bridge grep "核心概念" --item <ITEM_KEY>
zotero-bridge grep "核心概念"
```

---

## 目录结构

```text
zotero-bridge/
├── skills/cn-literature-bridge/    # 符合 Agent Skills 开放标准的 SKILL.md 与参考文档
├── configs/                        # 主流 Agent 的 MCP 配置与自定义核心期刊示例
├── docs/WORKFLOW_GUIDE.md          # 完整端到端中文文献工作流教程
├── zotero_bridge/                  # 核心 Python 包（只读快照、PDF/CAJ/OCR、题录初筛、CLI、MCP）
├── tests/                          # 离线可复现单元测试
├── install.sh                      # 一键安装与多 Agent Skill 软链脚本
└── LICENSE                         # MIT
```

完整实操教程请阅读：[`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md)。

---

## 安全与合规声明

- 本工具**严格只读**访问用户本地已合法获取的 Zotero 数据库与附件，绝不修改原库或绕过任何数据库的登录/反爬/验证码机制。
- 所有派生缓存默认保存在 `~/.cache/zotero-bridge/`，可随时删除重建。
- OCR 识别结果会自动标注 `[ocr:...]`，正式论文引用中的例句、数值、页码及特殊符号请务必回查原 PDF。
