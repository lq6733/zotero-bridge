---
name: cn-literature-bridge
description: >-
  Read-only Chinese academic literature workflow bridging CNKI (知网), Duxiu (读秀),
  Zotero, and Obsidian. Use when the user wants to screen CNKI/Duxiu exported
  bibliographies (RefWorks/RIS/NoteExpress/BibTeX/CSV) against their local Zotero
  library, search local Zotero metadata/highlights/notes/fulltext, read Chinese
  PDF/CAJ or scanned Duxiu books with page numbers and on-demand OCR, or verify
  citations and synthesize reviews from local literature.
---

# Chinese Literature Bridge (`cn-literature-bridge`)

A cross-platform, strictly read-only workflow for screening, searching, deep-reading, and citation-checking Chinese academic literature (CNKI, Duxiu, NSSD, Zotero, Obsidian).

## 1. Execution Mode Routing (Works Across All Agents & Models)

Choose the highest-capability available interface automatically:

1. **MCP Mode (Preferred)** — If `zotero-bridge` MCP tools (`zotero_search_items`, `zotero_read_fulltext`, `zotero_screen_cnki_export`, etc.) are available in your tool list, call them directly.
2. **CLI Mode (Fallback for terminal agents without MCP)** — Run the `zotero-bridge` command via shell (`zotero-bridge doctor` to verify). Every MCP tool has a 1:1 CLI subcommand.
3. **File/Prompt Mode (Web LLMs without tools)** — Ask the user to run `zotero-bridge screen --out ...` or `zotero-bridge read ... > paper.md` locally and upload the generated Markdown; then apply the same evidence rules below.

See [references/cli-and-mcp-reference.md](references/cli-and-mcp-reference.md) for full tool signatures and flags.

## 2. Non-Negotiable Guardrails

- **Strictly Read-Only on Source Libraries**: Never modify `zotero.sqlite`, files inside `Zotero/storage/`, or Zotlit auto-synced blocks in Obsidian. All CAJ conversions, SQLite snapshots, and Markdown/OCR caches live inside the isolated cache directory (`~/.cache/zotero-bridge/`).
- **No Anti-Bot / Credential Bypass**: Never attempt to scrape CNKI/Duxiu behind logins or bypass CAPTCHAs. Use user-exported bibliographic files for discovery/screening and user-downloaded files in Zotero for deep reading.
- **Explicit Evidence Provenance**:
  - Distinguish **author's reported findings**, **direct quotes**, **OCR-derived text** (`[ocr:...]`), and **assistant analysis**.
  - Explicitly state **reading scope** (`abstract/metadata only`, `selected pages p.X–Y`, or `full text read`). Never present abstract screening as full-text review.
  - For OCR pages (especially scanned Duxiu books, IPA/phonetic symbols, classical Chinese characters, tables, and statistics), warn the user to verify exact quotes and numbers against the original PDF.
- **Always Cite Verifiably**: Attach `citekey` (or Zotero `key`), author-year, page number (`p.N`), and Obsidian `[[wikilink]]` when available. Mark unverifiable claims as `待核实` (needs verification).

## 3. Core Workflows

### Workflow A: Screen CNKI / Duxiu / NSSD Exports (Literature Discovery)

When the user provides a CNKI/Duxiu export file or folder (`.txt` RefWorks, `.ris`, NoteExpress, `.bib`, `.csv`/`.tsv`):

1. Call `zotero_screen_cnki_export(path=..., only_missing=True)` (or CLI `zotero-bridge screen <path> --only-missing`).
   - Automatically merges multiple export batches, deduplicates records, flags items **already in local Zotero**, and labels core journal tiers.
2. Review the returned titles, sources, and abstracts against the user's specific research question.
3. Deliver:
   - Summary stats (raw count, deduplicated count, already in Zotero, net new candidates);
   - Exclusion criteria & grouped sub-themes;
   - Ranked shortlist of top candidates to download into Zotero (with 1-sentence justification each).
4. If the user has not exported yet, guide them using [references/cnki-duxiu-export.md](references/cnki-duxiu-export.md).

### Workflow B: Search Local Zotero + Obsidian Library

1. Use `zotero_list_collections` to scope to a relevant topic collection when the library is large.
2. Use `zotero_search_items` for metadata/author/tag/annotation search, or `zotero_search_fulltext` for cross-library search across cached Markdown, Zotero's `fulltext.sqlite` CJK index, and Obsidian `literatures/`.
3. For top hits, call `zotero_get_item_details` first to inspect existing **Zotero PDF highlights, user comments, Zotero notes, and Obsidian note status** before spending context reading raw pages.

### Workflow C: Deep-Read PDF, `.caj`, and Scanned Duxiu Books

1. **Locate before reading**: For long theses or monographs, run `zotero_search_in_item` first to find exact page numbers of key concepts.
2. **Read in bounded slices**: Call `zotero_read_fulltext(identifier, start_page=1, end_page=8, ocr=False)` (keep slices `<= 15–20` pages per call).
   - `.caj` files are automatically converted in the isolated cache directory.
3. **Scanned PDF / Duxiu Book Protocol (Critical)**:
   - Never run OCR on an entire 300-page book in one shot.
   - First inspect with `ocr=False` to check `total_pages` and `unparsed_scanned_pages`.
   - Next, OCR only the table of contents (e.g., `start_page=1, end_page=12, ocr=True`).
   - Finally, OCR only the target chapter pages needed for the research question. OCR results are incrementally cached per page.

### Workflow D: Synthesis, Comparison & Draft Citation Audit

- Load [references/prompt-templates.md](references/prompt-templates.md) when executing structured single-paper critical review, multi-paper comparison matrices, or sentence-by-sentence draft citation verification.
- Never fabricate citations, page numbers, or statistics not grounded in inspected text.

## 4. Environment Check & Troubleshooting

If any command or MCP call fails due to missing paths or converters, run `zotero-bridge doctor` (CLI) or `zotero_library_stats` (MCP) to diagnose `zotero.sqlite`, `bib_path`, `obsidian_vault`, `caj2pdf`, and `ocr_backend`.
