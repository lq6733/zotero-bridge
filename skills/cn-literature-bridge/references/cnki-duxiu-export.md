# Exporting Bibliographies from CNKI, Duxiu & NSSD

`zotero-bridge screen` accepts single files or entire directories containing `.txt` (RefWorks / NoteExpress / TSV), `.ris`, `.bib`, `.csv`, or `.tsv`.

## 1. CNKI (中国知网) — Recommended Formats

1. Log in through your institutional network/VPN and run your advanced search.
2. Increase results per page to `50` and select target records (CNKI allows up to **500 records per export**).
3. Click **导出与分析 → 导出文献**:
   - **Option A (Best all-round): RefWorks (`.txt`)** — Reliable multi-field output with title (`T1`), authors (`A1`), journal/school (`JF`), year (`YR`), keywords (`K1`), abstract (`AB`), pages (`OP`), and document type (`RT`).
   - **Option B (When citation counts are needed): Custom Export (Excel/CSV)** — Select fields: `题名`, `作者`, `文献来源`, `发表时间`, `被引`, `关键词`, `摘要`, `文献类型`. Save as UTF-8 `.csv` if exported as `.xls`/`.xlsx`.
4. **More than 500 records?** Export multiple batches (`batch1.txt`, `batch2.txt`, ...) into one folder and pass the folder path to `zotero-bridge screen <folder>`. Batches are merged and deduplicated automatically.

## 2. Duxiu (读秀) / Superstar / University Discovery Portals

- **Catalog screening**: Export book/chapter metadata as RIS, BibTeX, or CSV and run `zotero-bridge screen` to deduplicate against Zotero.
- **Full-text monographs**: Use your library's legitimate document delivery (文献传递) to obtain target chapters/PDFs, add them to Zotero, then use `zotero-bridge read` with **page-scoped OCR** (`--start ... --end ... --ocr`) rather than OCRing an entire book at once.

## 3. NSSD (国家哲学社会科学文献中心)

- Many Chinese social science and humanities journals provide free legal PDFs on NSSD; import downloaded PDFs into Zotero alongside CNKI items.
