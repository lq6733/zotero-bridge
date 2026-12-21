# 全流程教程：知网 / 读秀 → Zotero + Obsidian → 大模型中文文献检索与精读

> 适用平台：macOS / Linux（Windows 可在 WSL 或 Python 虚拟环境中运行）  
> 兼容 Agent：Claude Code、OpenAI Codex、Google Antigravity、Cursor、Windsurf、Cline、Claude Desktop、Cherry Studio 及任意网页端大模型。

---

## 0. 核心思路与三条红线

```mermaid
flowchart LR
    A["知网 / 读秀 / NSSD\n人工检索并批量导出题录"] --> B["zotero-bridge screen\n合并去重 + Zotero自动查重 + 核心刊分级"]
    B --> C["大模型语义初筛\n读摘要 → 输出Top 20待下载清单"]
    C --> D["定点下载收进 Zotero\n(PDF / CAJ / 读秀文献传递PDF)"]
    D --> E["zotero-bridge (只读快照 + 派生缓存)\nPDF分栏抽取 / CAJ隔离转换 / 扫描页按需OCR"]
    E --> F["大模型精读、综述与引文核查\n(MCP工具 / CLI / 导出的Markdown)"]
```

1. **原始库严格只读**：所有 SQLite 快照、CAJ 临时转换结果和带页码 Markdown 均写入隔离缓存目录（默认 `~/.cache/zotero-bridge/`），绝不写入 `Zotero/storage/` 或覆盖 Obsidian 自动同步区。
2. **区分证据边界**：工具自动区分文字层与扫描 OCR（`[ocr:rapidocr]` / `[ocr:tesseract]`）；引用例句、统计数值、页码及专业符号（如国际音标、古文字、公式）务必回查原 PDF。
3. **先筛后读**：摘要初筛只用于决定“下载哪 20 篇”，不可冒充全文精读写入综述。

---

## 1. 环境准备

1. 安装 `zotero-bridge` 并链接 Skill：
   ```bash
   ./install.sh --target all
   # 如需本地高精度中文 OCR（扫描书场景推荐）：
   ./install.sh --ocr --target all
   ```
2. 初始化配置并检查环境：
   ```bash
   zotero-bridge init --zotero-dir ~/Zotero --obsidian-vault ~/obsidian_vault
   zotero-bridge doctor
   ```
3. 可选依赖：
   - **`.caj` 转换**：安装 `caj2pdf`（放入 `PATH`）或 [`caj2pdf-easy`](https://github.com/lq6733/caj2pdf-easy) 并设置 `ZOTERO_BRIDGE_CAJ2PDF_DIR`。
   - **基础中文 OCR 兜底**：Ubuntu/Debian 可 `sudo apt install tesseract-ocr tesseract-ocr-chi-sim`；macOS 可 `brew install tesseract tesseract-lang`。
   - **自定义核心期刊表**：复制 [`configs/core_journals.example.json`](../configs/core_journals.example.json) 至 `~/.config/zotero-bridge/core_journals.json` 按自己学科修改（设 `"replace_defaults": true` 可完全替换默认清单）。

---

## 2. 阶段一：知网 / 读秀批量导出题录

详细导出步骤见 [`skills/cn-literature-bridge/references/cnki-duxiu-export.md`](../skills/cn-literature-bridge/references/cnki-duxiu-export.md)：
- **知网**：每页调至 50 条，勾选最多 500 条 → 「导出与分析」→「导出文献」→ 优先选 **RefWorks (`.txt`)**；超过 500 条分批导进同一文件夹。
- **读秀 / 图书馆发现系统**：导出 RIS / BibTeX / CSV 书目表一起合并查重；确认要精读的专著再通过机构「文献传递」获取章节 PDF。

---

## 3. 阶段二：自动去重、对照 Zotero 查重与大模型初筛

```bash
# 对整个导出目录合并去重、排除本地 Zotero 已有文献、只保留核心刊并排除无关主题
zotero-bridge screen ~/Downloads/cnki_exports/ \
  --only-missing \
  --core-only \
  --exclude "无关词1 无关词2" \
  --year-from 2010 \
  --out ~/Downloads/cnki_exports/candidates.md
```

在已挂载 MCP 的 Agent（Claude Code / Codex / Antigravity / Cursor）中，直接让模型调用 `zotero_screen_cnki_export` 并结合 [`prompt-templates.md`](../skills/cn-literature-bridge/references/prompt-templates.md) 中的模板 1 筛出最值得下载的 Top 20。

---

## 4. 阶段三：定点下载入库 Zotero

只把筛出的高相关文献下载并收进 Zotero（配合 Zotero Connector 与 Better BibTeX 自动导出 `zotero_library.bib`）：
- 知网 `.caj` 直接作为附件存入 Zotero 即可，无需手动转 PDF；
- 平时在 Zotero PDF 阅读器中做的高亮与批注会被 `zotero-bridge` 自动读取。

---

## 5. 阶段四：大模型检索、CAJ/扫描书精读与引文核查

- **跨库检索**：`zotero_search_items`（元数据/批注/笔记）与 `zotero_search_fulltext`（缓存全文 + Zotero `fulltext.sqlite` + Obsidian `literatures/`）。
- **单篇先看批注**：先调 `zotero_get_item_details`，一次拿到你以前划过的所有高亮与笔记。
- **长论文/专著先定位页码**：用 `zotero_search_in_item` 定位关键词所在页码，再用 `zotero_read_fulltext(start_page=..., end_page=...)` 分段精读。
- **读秀扫描版专著按需 OCR**：
  1. 先 `ocr=False` 查看总页数和扫描页列表；
  2. 先对目录页（如 `1–12` 页）开 `ocr=True`；
  3. 再仅对目标章节页开 `ocr=True`（已识别页会增量缓存，不重复耗时）。

完整 Prompt 模板见 [`skills/cn-literature-bridge/references/prompt-templates.md`](../skills/cn-literature-bridge/references/prompt-templates.md)。
