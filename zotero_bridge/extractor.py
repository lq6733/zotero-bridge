from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF

from .config import BridgeConfig
from .store import AttachmentInfo, ZoteroItem

# Minimum non-whitespace characters for a page to be treated as having a valid text layer
SCANNED_CHAR_THRESHOLD = 25


class _OCREngine:
    """Lazy-loaded local Chinese OCR engine: prefers RapidOCR (ONNX CPU), falls back to Tesseract chi_sim."""

    def __init__(self) -> None:
        self._rapid: Any = None
        self._backend: str | None = None

    @property
    def backend(self) -> str:
        if self._backend is not None:
            return self._backend
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._rapid = RapidOCR()
            self._backend = "rapidocr"
            return self._backend
        except Exception:
            if shutil.which("tesseract"):
                self._backend = "tesseract"
                return self._backend
            self._backend = "none"
            return self._backend

    def ocr_image_bytes(self, png_bytes: bytes) -> tuple[str, str]:
        engine = self.backend
        if engine == "rapidocr" and self._rapid is not None:
            result, _ = self._rapid(png_bytes)
            if not result:
                return "", "ocr:rapidocr"
            # Sort roughly by vertical position then horizontal
            lines: list[tuple[float, float, str]] = []
            for box, text, _score in result:
                ys = [pt[1] for pt in box]
                xs = [pt[0] for pt in box]
                lines.append((min(ys), min(xs), str(text).strip()))
            lines.sort(key=lambda t: (round(t[0] / 12), t[1]))
            return "\n".join(t[2] for t in lines if t[2]), "ocr:rapidocr"

        if engine == "tesseract":
            proc = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "--psm", "6"],
                input=png_bytes,
                capture_output=True,
                timeout=60,
            )
            text = proc.stdout.decode("utf-8", errors="ignore").strip()
            return text, "ocr:tesseract"

        raise RuntimeError(
            "No local OCR backend available. Install rapidocr-onnxruntime or tesseract-ocr-chi-sim."
        )


_OCR = _OCREngine()


def _extract_page_text_column_aware(page: fitz.Page) -> str:
    """Extract page text with 2-column awareness and same-line fragment merging for CNKI/scanned-layer PDFs."""
    width = float(page.rect.width or 1.0)
    mid = width * 0.5
    pdict = page.get_text("dict")
    lines_data: list[tuple[float, float, float, float, str]] = []
    for blk in pdict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            x0, y0, x1, y1 = ln["bbox"]
            txt = "".join(sp.get("text", "") for sp in ln.get("spans", [])).strip()
            if txt:
                lines_data.append((x0, y0, x1, y1, txt))
    if not lines_data:
        return ""

    def _merge_same_line(items: list[tuple[float, float, float, float, str]]) -> str:
        if not items:
            return ""
        items.sort(key=lambda t: (t[1], t[0]))
        rows: list[list[tuple[float, float, float, float, str]]] = []
        for it in items:
            cy = (it[1] + it[3]) * 0.5
            placed = False
            if rows:
                prev_cy = sum((x[1] + x[3]) * 0.5 for x in rows[-1]) / len(rows[-1])
                prev_h = max(x[3] - x[1] for x in rows[-1])
                if abs(cy - prev_cy) <= max(4.0, prev_h * 0.55):
                    rows[-1].append(it)
                    placed = True
            if not placed:
                rows.append([it])
        out_lines: list[str] = []
        for row in rows:
            row.sort(key=lambda t: t[0])
            line_str = " ".join(t[4] for t in row)
            # Collapse spurious single spaces between CJK characters (common in CNKI OCR layers)
            line_str = re.sub(r"(?<=[\u4e00-\u9fff，。；：、？！（）《》“”])\s+(?=[\u4e00-\u9fff，。；：、？！（）《》“”])", "", line_str)
            line_str = re.sub(r"[ \t]{2,}", " ", line_str).strip()
            if line_str:
                out_lines.append(line_str)
        return "\n".join(out_lines)

    left = [t for t in lines_data if t[2] <= mid + width * 0.03 and (t[2] - t[0]) < width * 0.52]
    right = [t for t in lines_data if t[0] >= mid - width * 0.03 and (t[2] - t[0]) < width * 0.52]
    spanning = [t for t in lines_data if t not in left and t not in right]

    is_two_col = len(left) >= 4 and len(right) >= 4
    if is_two_col:
        col_top = min(t[1] for t in left + right)
        headers = [t for t in spanning if t[3] <= col_top + 12]
        footers = [t for t in spanning if t not in headers]
        parts = [_merge_same_line(headers), _merge_same_line(left), _merge_same_line(right), _merge_same_line(footers)]
        return "\n\n".join(p for p in parts if p).strip()
    return _merge_same_line(lines_data).strip()


def _safe_filename(name: str) -> str:
    s = re.sub(r"[/\\:*?\"<>|\s]+", "_", name).strip("_")
    return s[:90] or "item"


@dataclass
class ExtractionResult:
    item_key: str
    citekey: str
    title: str
    attachment_key: str
    source_path: str
    converted_pdf_path: str | None
    total_pages: int
    start_page: int
    end_page: int
    text_pages: int
    ocr_pages: int
    unparsed_scanned_pages: list[int]
    markdown_cache_path: str
    pages: list[dict[str, Any]]

    def render_markdown(self) -> str:
        header = [
            f"# {self.title}",
            f"- Zotero Key: `{self.item_key}` | Citekey: `{self.citekey or 'N/A'}`",
            f"- 源文件: `{self.source_path}`",
            f"- 页码范围: 第 {self.start_page}–{self.end_page} 页（共 {self.total_pages} 页）",
            f"- 解析概况: 文字层 {self.text_pages} 页 | OCR {self.ocr_pages} 页 | 未OCR扫描页 {len(self.unparsed_scanned_pages)} 页",
        ]
        if self.unparsed_scanned_pages:
            preview = ", ".join(str(p) for p in self.unparsed_scanned_pages[:20])
            suffix = "..." if len(self.unparsed_scanned_pages) > 20 else ""
            header.append(
                f"- 提示: 以下页为扫描图片且尚未 OCR: [{preview}{suffix}]，传 `ocr=True` 并指定页码范围即可按需识别。"
            )
        body = ["\n".join(header), ""]
        for p in self.pages:
            src = p["source"]
            badge = f" `[{src}]`" if src != "text" else ""
            body.append(f"<!-- page: {p['page']} -->\n### 第 {p['page']} 页{badge}\n")
            if p["text"]:
                body.append(p["text"])
            elif src == "scanned_unparsed":
                body.append("*(扫描图片页，尚未执行 OCR；如需精读请开启 OCR)*")
            else:
                body.append("*(空白页)*")
            body.append("")
        return "\n".join(body).strip()


class DocumentExtractor:
    """Extracts page-anchored Markdown from Zotero PDFs and CAJ files into an isolated cache dir."""

    def __init__(self, config: BridgeConfig) -> None:
        self.config = config

    def pick_primary_attachment(self, item: ZoteroItem, attachment_key: str = "") -> AttachmentInfo:
        if not item.attachments:
            raise FileNotFoundError(f"Item {item.key} ({item.title}) has no attachments.")
        if attachment_key:
            for a in item.attachments:
                if a.key.lower() == attachment_key.lower():
                    if not a.exists or a.path is None:
                        raise FileNotFoundError(f"Attachment file missing on disk: {a.path}")
                    return a
            raise FileNotFoundError(f"Attachment key {attachment_key} not found on item {item.key}")
        # Prefer existing PDF, then CAJ, then other existing files
        priority = {"pdf": 0, "caj": 1, "md": 2, "html": 3}
        existing = [a for a in item.attachments if a.exists and a.path is not None]
        if not existing:
            raise FileNotFoundError(f"No existing attachment files on disk for item {item.key}")
        existing.sort(key=lambda a: priority.get(a.ext, 9))
        return existing[0]

    def _convert_caj_to_cached_pdf(self, att: AttachmentInfo) -> Path:
        assert att.path is not None
        work_dir = self.config.caj_work_dir / att.key
        work_dir.mkdir(parents=True, exist_ok=True)
        src_mtime = att.path.stat().st_mtime_ns
        meta_path = work_dir / "meta.json"
        target_pdf = work_dir / "input.pdf"
        if target_pdf.exists() and meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("src_mtime") == src_mtime:
                    return target_pdf
            except Exception:
                pass

        # Copy original CAJ into isolated cache directory; never write inside Zotero/storage
        copied_caj = work_dir / "input.caj"
        shutil.copy2(att.path, copied_caj)

        # Quick magic check: some CNKI .caj files are actually raw PDFs
        with copied_caj.open("rb") as f:
            head = f.read(5)
        if head == b"%PDF-":
            shutil.copy2(copied_caj, target_pdf)
        else:
            caj_cmd = os.environ.get("ZOTERO_BRIDGE_CAJ2PDF_CMD", "").strip()
            if caj_cmd:
                proc = subprocess.run(
                    [caj_cmd, "convert", str(copied_caj), "-o", str(target_pdf)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            elif self.config.caj2pdf_dir and self.config.caj2pdf_dir.exists():
                caj_py = self.config.caj2pdf_dir / ".venv" / "bin" / "python"
                if not caj_py.exists():
                    caj_py = self.config.caj2pdf_dir / ".venv" / "Scripts" / "python.exe"
                py_exec = str(caj_py) if caj_py.exists() else shutil.which("python3") or "python3"
                proc = subprocess.run(
                    [py_exec, "-m", "app", "--headless", str(copied_caj)],
                    cwd=str(self.config.caj2pdf_dir),
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            elif shutil.which("caj2pdf"):
                proc = subprocess.run(
                    ["caj2pdf", "convert", str(copied_caj), "-o", str(target_pdf)],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
            else:
                raise RuntimeError(
                    "CAJ converter not found. Install caj2pdf-easy (and set ZOTERO_BRIDGE_CAJ2PDF_DIR) "
                    "or install `caj2pdf` on PATH."
                )
            if not target_pdf.exists():
                # Check if caj2pdf produced any PDF in work_dir
                pdfs = sorted(work_dir.glob("*.pdf"))
                if pdfs:
                    pdfs[0].rename(target_pdf)
                else:
                    raise RuntimeError(
                        f"CAJ conversion failed (exit={proc.returncode}): {proc.stderr[-500:] or proc.stdout[-500:]}"
                    )

        meta_path.write_text(
            json.dumps({"src_path": str(att.path), "src_mtime": src_mtime}, ensure_ascii=False),
            encoding="utf-8",
        )
        return target_pdf

    def _cache_paths(self, item: ZoteroItem, att: AttachmentInfo) -> tuple[Path, Path]:
        pages_json = self.config.pages_cache_dir / f"{item.key}_{att.key}.json"
        md_name = _safe_filename(item.citekey or f"{item.title}_{item.key}") + f"__{att.key}.md"
        md_path = self.config.markdown_cache_dir / md_name
        return pages_json, md_path

    def _write_markdown_snapshot(
        self,
        item: ZoteroItem,
        att: AttachmentInfo,
        cache_data: dict[str, Any],
        md_path: Path,
    ) -> None:
        lines = [
            "---",
            f"zotero_key: {item.key}",
            f"attachment_key: {att.key}",
            f"citekey: {item.citekey}",
            f"title: {json.dumps(item.title, ensure_ascii=False)}",
            f"source_path: {json.dumps(str(att.path), ensure_ascii=False)}",
            f"total_pages: {cache_data['total_pages']}",
            "---",
            "",
            f"# {item.title}",
            "",
        ]
        for p in cache_data["pages"]:
            src = p["source"]
            badge = f" `[{src}]`" if src != "text" else ""
            lines.append(f"<!-- page: {p['page']} -->")
            lines.append(f"## 第 {p['page']} 页{badge}")
            lines.append("")
            lines.append(p["text"] if p["text"] else f"*({src})*")
            lines.append("")
        md_path.write_text("\n".join(lines), encoding="utf-8")

    def extract(
        self,
        item: ZoteroItem,
        start_page: int = 1,
        end_page: int | None = None,
        ocr: bool = False,
        ocr_dpi: int = 200,
        attachment_key: str = "",
        force: bool = False,
    ) -> ExtractionResult:
        att = self.pick_primary_attachment(item, attachment_key=attachment_key)
        assert att.path is not None
        src_mtime = att.path.stat().st_mtime_ns
        pages_json, md_path = self._cache_paths(item, att)

        converted_pdf: Path | None = None
        if att.ext == "caj":
            pdf_path = self._convert_caj_to_cached_pdf(att)
            converted_pdf = pdf_path
        elif att.ext == "pdf":
            pdf_path = att.path
        else:
            # Plain text / markdown / html attachment
            raw_text = att.path.read_text(encoding="utf-8", errors="ignore")
            pages = [{"page": 1, "text": raw_text, "source": "text", "chars": len(raw_text.strip())}]
            cache_data = {
                "item_key": item.key,
                "citekey": item.citekey,
                "title": item.title,
                "attachment_key": att.key,
                "source_path": str(att.path),
                "source_mtime": src_mtime,
                "total_pages": 1,
                "updated_at": int(time.time()),
                "pages": pages,
            }
            pages_json.write_text(json.dumps(cache_data, ensure_ascii=False), encoding="utf-8")
            self._write_markdown_snapshot(item, att, cache_data, md_path)
            return ExtractionResult(
                item_key=item.key,
                citekey=item.citekey,
                title=item.title,
                attachment_key=att.key,
                source_path=str(att.path),
                converted_pdf_path=None,
                total_pages=1,
                start_page=1,
                end_page=1,
                text_pages=1,
                ocr_pages=0,
                unparsed_scanned_pages=[],
                markdown_cache_path=str(md_path),
                pages=pages,
            )

        cache_data: dict[str, Any] | None = None
        if not force and pages_json.exists():
            try:
                loaded = json.loads(pages_json.read_text(encoding="utf-8"))
                if loaded.get("source_mtime") == src_mtime and loaded.get("pages"):
                    cache_data = loaded
            except Exception:
                cache_data = None

        doc = fitz.open(str(pdf_path))
        try:
            total_pages = doc.page_count
            if cache_data is None:
                # Extract text layer for all pages quickly (pymupdf takes milliseconds per page)
                pages_list: list[dict[str, Any]] = []
                for idx in range(total_pages):
                    page = doc.load_page(idx)
                    txt = _extract_page_text_column_aware(page)
                    compact_len = len(re.sub(r"\s+", "", txt))
                    if compact_len >= SCANNED_CHAR_THRESHOLD:
                        source = "text"
                    else:
                        has_img = bool(page.get_images(full=False))
                        source = "scanned_unparsed" if (has_img or compact_len == 0) else "text"
                    pages_list.append(
                        {
                            "page": idx + 1,
                            "text": txt,
                            "source": source,
                            "chars": compact_len,
                        }
                    )
                cache_data = {
                    "item_key": item.key,
                    "citekey": item.citekey,
                    "title": item.title,
                    "attachment_key": att.key,
                    "source_path": str(att.path),
                    "source_mtime": src_mtime,
                    "total_pages": total_pages,
                    "updated_at": int(time.time()),
                    "pages": pages_list,
                }
                dirty = True
            else:
                dirty = False

            s_page = max(1, start_page)
            e_page = min(total_pages, end_page if end_page is not None else total_pages)
            if s_page > e_page:
                s_page = e_page

            # On-demand OCR ONLY for requested page range
            if ocr:
                scale = ocr_dpi / 72.0
                mat = fitz.Matrix(scale, scale)
                for pno in range(s_page, e_page + 1):
                    p_entry = cache_data["pages"][pno - 1]
                    if p_entry["source"] == "scanned_unparsed" or force:
                        if p_entry["source"] == "text" and not force:
                            continue
                        page = doc.load_page(pno - 1)
                        pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
                        ocr_text, engine_tag = _OCR.ocr_image_bytes(pix.tobytes("png"))
                        p_entry["text"] = ocr_text
                        p_entry["source"] = engine_tag
                        p_entry["chars"] = len(re.sub(r"\s+", "", ocr_text))
                        dirty = True

            if dirty or not md_path.exists():
                cache_data["updated_at"] = int(time.time())
                pages_json.write_text(json.dumps(cache_data, ensure_ascii=False), encoding="utf-8")
                self._write_markdown_snapshot(item, att, cache_data, md_path)
        finally:
            doc.close()

        all_pages = cache_data["pages"]
        text_pages = sum(1 for p in all_pages if p["source"] == "text")
        ocr_pages = sum(1 for p in all_pages if str(p["source"]).startswith("ocr:"))
        unparsed = [p["page"] for p in all_pages if p["source"] == "scanned_unparsed"]
        sliced = all_pages[s_page - 1 : e_page]

        return ExtractionResult(
            item_key=item.key,
            citekey=item.citekey,
            title=item.title,
            attachment_key=att.key,
            source_path=str(att.path),
            converted_pdf_path=str(converted_pdf) if converted_pdf else None,
            total_pages=cache_data["total_pages"],
            start_page=s_page,
            end_page=e_page,
            text_pages=text_pages,
            ocr_pages=ocr_pages,
            unparsed_scanned_pages=unparsed,
            markdown_cache_path=str(md_path),
            pages=sliced,
        )

    def search_in_pages(
        self,
        item: ZoteroItem,
        query: str,
        use_regex: bool = False,
        context_chars: int = 120,
        limit: int = 20,
        attachment_key: str = "",
    ) -> dict[str, Any]:
        res = self.extract(item, start_page=1, end_page=None, ocr=False, attachment_key=attachment_key)
        flags = re.IGNORECASE
        pattern = re.compile(query if use_regex else re.escape(query), flags)
        hits: list[dict[str, Any]] = []
        for p in res.pages:
            txt = p["text"] or ""
            for m in pattern.finditer(txt):
                st = max(0, m.start() - context_chars)
                ed = min(len(txt), m.end() + context_chars)
                snippet = re.sub(r"\s+", " ", txt[st:ed]).strip()
                hits.append(
                    {
                        "page": p["page"],
                        "source": p["source"],
                        "match": m.group(0),
                        "snippet": snippet,
                    }
                )
                if len(hits) >= limit:
                    break
            if len(hits) >= limit:
                break
        # Also search annotations
        ann_hits: list[dict[str, Any]] = []
        for a in item.annotations:
            combined = f"{a.text} {a.comment}".strip()
            if pattern.search(combined):
                ann_hits.append(a.to_dict())
        return {
            "key": item.key,
            "citekey": item.citekey,
            "title": item.title,
            "total_pages": res.total_pages,
            "unparsed_scanned_pages_count": len(res.unparsed_scanned_pages),
            "fulltext_hits": hits,
            "annotation_hits": ann_hits[:limit],
        }

    def search_cached_corpus(
        self,
        query: str,
        use_regex: bool = False,
        context_chars: int = 100,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        pattern = re.compile(query if use_regex else re.escape(query), re.IGNORECASE)
        results: list[dict[str, Any]] = []
        for jf in sorted(self.config.pages_cache_dir.glob("*.json")):
            try:
                data = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            item_hits: list[dict[str, Any]] = []
            for p in data.get("pages", []):
                txt = p.get("text") or ""
                m = pattern.search(txt)
                if m:
                    st = max(0, m.start() - context_chars)
                    ed = min(len(txt), m.end() + context_chars)
                    item_hits.append(
                        {
                            "page": p["page"],
                            "source": p["source"],
                            "snippet": re.sub(r"\s+", " ", txt[st:ed]).strip(),
                        }
                    )
                    if len(item_hits) >= 3:
                        break
            if item_hits:
                results.append(
                    {
                        "key": data.get("item_key", ""),
                        "citekey": data.get("citekey", ""),
                        "title": data.get("title", ""),
                        "hits": item_hits,
                        "source": "cached_markdown",
                    }
                )
                if len(results) >= limit:
                    break
        return results
