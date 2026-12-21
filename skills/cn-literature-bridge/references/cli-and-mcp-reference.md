# CLI & MCP Reference (`zotero-bridge`)

Every MCP tool maps directly to a `zotero-bridge` CLI subcommand so the same workflow works identically in MCP-enabled and terminal-only agents.

## 1. Environment & Configuration

Resolution order: **Environment Variables > `~/.config/zotero-bridge/config.json` > Cross-platform Defaults**.

| Environment Variable | Config JSON Key | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `ZOTERO_BRIDGE_ZOTERO_DIR` | `zotero_dir` | `~/Zotero` | Zotero data directory (`zotero.sqlite`, `storage/`) |
| `ZOTERO_BRIDGE_OBSIDIAN_VAULT` | `obsidian_vault` | `~/obsidian_vault` (if exists) | Optional Obsidian vault with `literatures/` |
| `ZOTERO_BRIDGE_BIB_PATH` | `bib_path` | `<vault>/zotero_library.bib` | Optional Better BibTeX export for citekeys |
| `ZOTERO_BRIDGE_CAJ2PDF_DIR` | `caj2pdf_dir` | `~/caj2pdf-easy` (if exists) | Optional `caj2pdf-easy` folder |
| `ZOTERO_BRIDGE_CAJ2PDF_CMD` | — | auto-detect `caj2pdf` on `PATH` | Optional `caj2pdf` executable |
| `ZOTERO_BRIDGE_CACHE_DIR` | `cache_dir` | `~/.cache/zotero-bridge` | Isolated derived cache (snapshots, Markdown, OCR) |
| `ZOTERO_BRIDGE_CORE_JOURNALS` | `core_journals_path` | `~/.config/zotero-bridge/core_journals.json` | Optional custom core journal tiers |

Quick setup & diagnostics:
```bash
zotero-bridge init --zotero-dir ~/Zotero --obsidian-vault ~/obsidian_vault
zotero-bridge doctor
```

## 2. MCP Tools <-> CLI Mapping

| MCP Tool | CLI Equivalent | Key Arguments |
| :--- | :--- | :--- |
| `zotero_library_stats` | `zotero-bridge stats` | `--json` |
| `zotero_list_collections` | `zotero-bridge collections` | `--json` |
| `zotero_search_items` | `zotero-bridge search "<q>"` | `--collection`, `--author`, `--tag`, `--year`, `--ext pdf\|caj`, `--has-note`, `--has-annotations`, `--limit` |
| `zotero_get_item_details` | `zotero-bridge item <id>` | `identifier` = Zotero key, citekey, attachment key, or title |
| `zotero_read_fulltext` | `zotero-bridge read <id>` | `--start 1`, `--end 8`, `--ocr`, `--dpi 200`, `--attachment <key>`, `--force` |
| `zotero_search_in_item` | `zotero-bridge grep "<q>" --item <id>` | `--regex`, `--limit`, `--attachment` |
| `zotero_search_fulltext` | `zotero-bridge grep "<q>"` | `--regex`, `--limit` |
| `zotero_screen_cnki_export` | `zotero-bridge screen <path>` | `--only-missing`, `--core-only`, `--include`, `--exclude`, `--year-from`, `--year-to`, `--sort tier_year\|year\|citations`, `--journals <file>`, `--out <file>` |
| *(CLI only)* | `zotero-bridge warm` | `--collection`, `--include-caj`, `--limit` (pre-extract text-layer PDFs into cache) |

## 3. Customizing Core Journals (`core_journals.json`)

Create `~/.config/zotero-bridge/core_journals.json` (or pass `--journals`):
```json
{
  "replace_defaults": false,
  "T1_top": ["中国语文", "当代语言学", "外语教学与研究"],
  "T2_core": ["汉语学习", "语料库语言学"]
}
```
Set `"replace_defaults": true` to replace the built-in reference list entirely for other disciplines (e.g., sociology, psychology, computer science, education).
