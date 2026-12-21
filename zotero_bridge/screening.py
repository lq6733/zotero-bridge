from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import BridgeConfig
from .store import ZoteroItem, ZoteroStore

# Default Chinese linguistics journal tiers (reference list, customizable via ~/.config/zotero-bridge/core_journals.json)
DEFAULT_T1_JOURNALS = {
    "中国语文",
    "当代语言学",
    "世界汉语教学",
    "语言教学与研究",
    "语言科学",
    "语言研究",
    "语言文字应用",
    "汉语学报",
    "方言",
    "民族语文",
    "古汉语研究",
    "当代修辞学",
    "中文信息学报",
    "外语教学与研究",
    "外国语",
    "外国语(上海外国语大学学报)",
    "现代外语",
    "外语界",
    "中国翻译",
    "外语与外语教学",
    "解放军外国语学院学报",
}

DEFAULT_T2_JOURNALS = {
    "汉语学习",
    "语言学论丛",
    "语言研究集刊",
    "语法研究和探索",
    "中国语言学报",
    "历史语言学研究",
    "韵律语法研究",
    "语料库语言学",
    "辞书研究",
    "语言战略研究",
    "华文教学与研究",
    "对外汉语研究",
    "国际汉语教学研究",
    "外语电化教学",
    "外语教学",
    "外语学刊",
    "中国外语",
    "外语研究",
    "外语教学理论与实践",
    "外语导刊",
    "上海翻译",
    "中国科技翻译",
    "民俗典籍文字研究",
    "中国文字研究",
}


def _read_text_auto_encoding(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _norm_title(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"[《》〈〉「」『』“”‘’\"'（）()【】\[\]—\-–:：;；,，.。?？!！\s_]+", "", t)
    return t


def _norm_journal(name: str) -> str:
    j = (name or "").strip()
    j = re.sub(r"\s+", "", j)
    j = j.replace("（", "(").replace("）", ")")
    return j


def _extract_year(val: str) -> str:
    m = re.search(r"(1[89]\d{2}|20\d{2})", str(val or ""))
    return m.group(1) if m else ""


def _split_list(val: str) -> list[str]:
    if not val:
        return []
    parts = re.split(r"[;；,，/]+", val)
    return [p.strip() for p in parts if p.strip()]


@dataclass
class ScreeningRecord:
    title: str
    authors: list[str] = field(default_factory=list)
    year: str = ""
    source: str = ""
    doc_type: str = ""
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    doi: str = ""
    pages: str = ""
    citations: int | None = None
    origin_file: str = ""
    # Enriched fields
    journal_tier: str = "other"
    in_zotero: bool = False
    zotero_match_key: str = ""
    zotero_match_citekey: str = ""
    zotero_match_obsidian: str = ""
    zotero_match_reason: str = ""

    def to_dict(self, include_abstract: bool = True) -> dict[str, Any]:
        d: dict[str, Any] = {
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "source": self.source,
            "doc_type": self.doc_type,
            "journal_tier": self.journal_tier,
            "keywords": self.keywords,
            "doi": self.doi,
            "pages": self.pages,
            "citations": self.citations,
            "in_zotero": self.in_zotero,
            "zotero_match_key": self.zotero_match_key or None,
            "zotero_match_citekey": self.zotero_match_citekey or None,
            "zotero_match_obsidian": self.zotero_match_obsidian or None,
            "zotero_match_reason": self.zotero_match_reason or None,
            "origin_file": self.origin_file,
        }
        if include_abstract:
            d["abstract"] = self.abstract
        return d


def _load_journal_tiers(custom_journals_path: Path | None = None) -> tuple[set[str], set[str]]:
    t1 = {_norm_journal(j) for j in DEFAULT_T1_JOURNALS}
    t2 = {_norm_journal(j) for j in DEFAULT_T2_JOURNALS}
    candidates = [custom_journals_path, Path.home() / ".config" / "zotero-bridge" / "core_journals.json"]
    for path in candidates:
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("replace_defaults"):
                    t1 = {_norm_journal(j) for j in data.get("T1_top", [])}
                    t2 = {_norm_journal(j) for j in data.get("T2_core", [])}
                else:
                    t1.update(_norm_journal(j) for j in data.get("T1_top", []))
                    t2.update(_norm_journal(j) for j in data.get("T2_core", []))
                break
            except Exception:
                pass
    return t1, t2


def _classify_tier(source: str, doc_type: str, t1: set[str], t2: set[str]) -> str:
    nj = _norm_journal(source)
    nj_base = re.sub(r"\(.*?\)", "", nj)
    dt_l = (doc_type or "").lower()
    if nj in t1 or nj_base in t1:
        return "T1_top"
    if nj in t2 or nj_base in t2:
        return "T2_core"
    if any(k in dt_l for k in ("dissertation", "thesis", "硕士", "博士", "学位")):
        return "thesis"
    if any(k in dt_l for k in ("book", "图书", "专著")):
        return "book"
    if re.search(r"(大学|学院|研究院|研究所)$", nj) and not re.search(r"学报", nj):
        return "thesis"
    return "other"


def _parse_refworks(text: str, origin: str) -> list[ScreeningRecord]:
    records: list[ScreeningRecord] = []
    # Split on RT tag or blank lines between records
    blocks = re.split(r"\n(?=\s*RT\s+)", text.strip())
    for blk in blocks:
        blk = blk.strip()
        if not blk:
            continue
        fields: dict[str, list[str]] = {}
        last_tag: str | None = None
        for line in blk.splitlines():
            m = re.match(r"^([A-Z0-9]{2})\s+(.*)$", line)
            if m:
                tag, val = m.group(1), m.group(2).strip()
                fields.setdefault(tag, []).append(val)
                last_tag = tag
            elif last_tag and line.strip():
                fields[last_tag][-1] = (fields[last_tag][-1] + " " + line.strip()).strip()
        title = " ".join(fields.get("T1", []) or fields.get("TI", [])).strip()
        if not title:
            continue
        authors: list[str] = []
        for a in fields.get("A1", []) + fields.get("AU", []):
            authors.extend(_split_list(a))
        keywords: list[str] = []
        for k in fields.get("K1", []) + fields.get("KW", []):
            keywords.extend(_split_list(k))
        source = (fields.get("JF") or fields.get("JO") or fields.get("PB") or [""])[0]
        year = _extract_year((fields.get("YR") or fields.get("FD") or [""])[0])
        doc_type = (fields.get("RT") or [""])[0]
        abstract = "\n".join(fields.get("AB", [])).strip()
        doi = (fields.get("DO") or [""])[0]
        pages = (fields.get("OP") or fields.get("SP") or [""])[0]
        records.append(
            ScreeningRecord(
                title=title,
                authors=authors,
                year=year,
                source=source,
                doc_type=doc_type,
                abstract=abstract,
                keywords=keywords,
                doi=doi,
                pages=pages,
                origin_file=origin,
            )
        )
    return records


def _parse_ris(text: str, origin: str) -> list[ScreeningRecord]:
    records: list[ScreeningRecord] = []
    blocks = re.split(r"\nER\s*-\s*", text)
    for blk in blocks:
        fields: dict[str, list[str]] = {}
        last_tag: str | None = None
        for line in blk.splitlines():
            m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s*(.*)$", line)
            if m:
                tag, val = m.group(1), m.group(2).strip()
                fields.setdefault(tag, []).append(val)
                last_tag = tag
            elif last_tag and line.strip():
                fields[last_tag][-1] = (fields[last_tag][-1] + " " + line.strip()).strip()
        title = " ".join(fields.get("TI", []) or fields.get("T1", [])).strip()
        if not title:
            continue
        authors: list[str] = []
        for a in fields.get("AU", []) + fields.get("A1", []):
            authors.extend(_split_list(a))
        keywords: list[str] = []
        for k in fields.get("KW", []):
            keywords.extend(_split_list(k))
        source = (fields.get("JO") or fields.get("JF") or fields.get("T2") or fields.get("PB") or [""])[0]
        year = _extract_year((fields.get("PY") or fields.get("Y1") or [""])[0])
        doc_type = (fields.get("TY") or [""])[0]
        abstract = "\n".join(fields.get("AB", []) or fields.get("N2", [])).strip()
        doi = (fields.get("DO") or [""])[0]
        sp = (fields.get("SP") or [""])[0]
        ep = (fields.get("EP") or [""])[0]
        pages = f"{sp}-{ep}" if sp and ep else sp
        records.append(
            ScreeningRecord(
                title=title,
                authors=authors,
                year=year,
                source=source,
                doc_type=doc_type,
                abstract=abstract,
                keywords=keywords,
                doi=doi,
                pages=pages,
                origin_file=origin,
            )
        )
    return records


def _parse_noteexpress(text: str, origin: str) -> list[ScreeningRecord]:
    records: list[ScreeningRecord] = []
    blocks = re.split(r"\n(?=\{Reference Type\}:)", text.strip())
    for blk in blocks:
        fields: dict[str, list[str]] = {}
        last_tag: str | None = None
        for line in blk.splitlines():
            m = re.match(r"^\{([^}]+)\}:\s*(.*)$", line.strip())
            if m:
                tag, val = m.group(1).strip().lower(), m.group(2).strip()
                fields.setdefault(tag, []).append(val)
                last_tag = tag
            elif last_tag and line.strip():
                fields[last_tag][-1] = (fields[last_tag][-1] + " " + line.strip()).strip()
        title = " ".join(fields.get("title", [])).strip()
        if not title:
            continue
        authors: list[str] = []
        for a in fields.get("author", []):
            authors.extend(_split_list(a))
        keywords: list[str] = []
        for k in fields.get("keywords", []):
            keywords.extend(_split_list(k))
        records.append(
            ScreeningRecord(
                title=title,
                authors=authors,
                year=_extract_year((fields.get("year") or [""])[0]),
                source=(fields.get("journal") or fields.get("publisher") or [""])[0],
                doc_type=(fields.get("reference type") or [""])[0],
                abstract="\n".join(fields.get("abstract", [])).strip(),
                keywords=keywords,
                doi=(fields.get("doi") or [""])[0],
                pages=(fields.get("pages") or [""])[0],
                origin_file=origin,
            )
        )
    return records


def _parse_bibtex(text: str, origin: str) -> list[ScreeningRecord]:
    records: list[ScreeningRecord] = []
    entries = re.split(r"\n(?=@\w+\{)", text.strip())
    for entry in entries:
        m_type = re.match(r"@(\w+)\{", entry.strip())
        if not m_type:
            continue
        doc_type = m_type.group(1)

        def _get_field(name: str) -> str:
            m = re.search(
                rf"^\s*{name}\s*=\s*(?:\{{(.*?)\}}|\"(.*?)\")\s*,?\s*$",
                entry,
                re.IGNORECASE | re.MULTILINE | re.DOTALL,
            )
            if not m:
                return ""
            val = (m.group(1) or m.group(2) or "").strip()
            return re.sub(r"[{}]", "", val)

        title = _get_field("title")
        if not title:
            continue
        author_raw = _get_field("author")
        authors = [a.strip() for a in re.split(r"\s+and\s+|[;；]", author_raw) if a.strip()]
        records.append(
            ScreeningRecord(
                title=title,
                authors=authors,
                year=_extract_year(_get_field("year") or _get_field("date")),
                source=_get_field("journal") or _get_field("booktitle") or _get_field("school") or _get_field("publisher"),
                doc_type=doc_type,
                abstract=_get_field("abstract"),
                keywords=_split_list(_get_field("keywords")),
                doi=_get_field("doi"),
                pages=_get_field("pages"),
                origin_file=origin,
            )
        )
    return records


def _parse_delimited(text: str, origin: str, delimiter: str) -> list[ScreeningRecord]:
    records: list[ScreeningRecord] = []
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    if not reader.fieldnames:
        return records

    def _pick(row: dict[str, Any], candidates: tuple[str, ...]) -> str:
        for k, v in row.items():
            if not k or v is None:
                continue
            kl = k.strip().lower()
            for c in candidates:
                if kl == c or c in kl:
                    s = str(v).strip()
                    if s:
                        return s
        return ""

    for row in reader:
        title = _pick(row, ("题名", "篇名", "标题", "title"))
        if not title:
            continue
        authors = _split_list(_pick(row, ("作者", "author")))
        year = _extract_year(_pick(row, ("发表时间", "出版年", "年份", "年", "year", "pubtime", "date")))
        source = _pick(row, ("来源", "期刊", "文献来源", "出版物", "学位授予单位", "source", "journal"))
        doc_type = _pick(row, ("文献类型", "srcdatabase", "类型", "type", "数据库"))
        abstract = _pick(row, ("摘要", "abstract", "summary"))
        keywords = _split_list(_pick(row, ("关键词", "keyword")))
        doi = _pick(row, ("doi",))
        pages = _pick(row, ("页码", "pages"))
        cite_str = _pick(row, ("被引", "citations", "cited"))
        cites = int(re.search(r"\d+", cite_str).group(0)) if re.search(r"\d+", cite_str) else None
        records.append(
            ScreeningRecord(
                title=title,
                authors=authors,
                year=year,
                source=source,
                doc_type=doc_type,
                abstract=abstract,
                keywords=keywords,
                doi=doi,
                pages=pages,
                citations=cites,
                origin_file=origin,
            )
        )
    return records


def parse_export_file(path: Path) -> list[ScreeningRecord]:
    text = _read_text_auto_encoding(path)
    ext = path.suffix.lower()
    origin = path.name
    head = text[:2000]
    if ext == ".ris" or re.search(r"^TY\s{1,2}-", head, re.MULTILINE):
        return _parse_ris(text, origin)
    if ext == ".bib" or re.search(r"^@\w+\{", head, re.MULTILINE):
        return _parse_bibtex(text, origin)
    if "{Reference Type}:" in head:
        return _parse_noteexpress(text, origin)
    if re.search(r"^RT\s+", head, re.MULTILINE) and re.search(r"^T1\s+", head, re.MULTILINE):
        return _parse_refworks(text, origin)
    if ext == ".tsv":
        return _parse_delimited(text, origin, "\t")
    if ext == ".csv":
        return _parse_delimited(text, origin, ",")
    # Fallback sniff for tab-separated CNKI text exports
    first_line = head.splitlines()[0] if head.splitlines() else ""
    if "\t" in first_line and any(w in first_line for w in ("题名", "篇名", "Title")):
        return _parse_delimited(text, origin, "\t")
    return _parse_refworks(text, origin)


def _match_against_zotero(
    rec: ScreeningRecord,
    z_by_doi: dict[str, ZoteroItem],
    z_by_title: dict[str, ZoteroItem],
    z_items: list[tuple[str, set[str], ZoteroItem]],
) -> None:
    if rec.doi:
        d_clean = rec.doi.strip().lower()
        if d_clean in z_by_doi:
            it = z_by_doi[d_clean]
            rec.in_zotero = True
            rec.zotero_match_key = it.key
            rec.zotero_match_citekey = it.citekey
            rec.zotero_match_obsidian = it.obsidian_note.wikilink if it.obsidian_note else ""
            rec.zotero_match_reason = "doi"
            return

    nt = _norm_title(rec.title)
    if not nt:
        return
    if nt in z_by_title:
        it = z_by_title[nt]
        rec.in_zotero = True
        rec.zotero_match_key = it.key
        rec.zotero_match_citekey = it.citekey
        rec.zotero_match_obsidian = it.obsidian_note.wikilink if it.obsidian_note else ""
        rec.zotero_match_reason = "exact_title"
        return

    # High-precision containment match (handles standalone PDF filenames like 'Title_Author')
    if len(nt) >= 6:
        rec_surnames = {a[:1] for a in rec.authors if a}
        for z_nt, z_surnames, it in z_items:
            if len(z_nt) < 6:
                continue
            if nt in z_nt or z_nt in nt:
                # Confirm via author surname or standalone filename containing author
                raw_hint = (it.title + " " + " ".join(it.authors)).lower()
                author_ok = bool(rec_surnames & z_surnames) or any(a.lower() in raw_hint for a in rec.authors[:2])
                if author_ok or abs(len(nt) - len(z_nt)) <= 3:
                    rec.in_zotero = True
                    rec.zotero_match_key = it.key
                    rec.zotero_match_citekey = it.citekey
                    rec.zotero_match_obsidian = it.obsidian_note.wikilink if it.obsidian_note else ""
                    rec.zotero_match_reason = "fuzzy_title_author"
                    return


def screen_exports(
    config: BridgeConfig,
    store: ZoteroStore,
    input_path: str | Path,
    only_missing: bool = False,
    core_only: bool = False,
    include_keywords: str = "",
    exclude_keywords: str = "",
    year_from: int | None = None,
    year_to: int | None = None,
    sort_by: str = "tier_year",
    limit: int = 100,
    include_abstract: bool = True,
    journals_path: str | Path | None = None,
) -> dict[str, Any]:
    p = Path(input_path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"Export path not found: {p}")

    if p.is_dir():
        files = sorted(
            f for f in p.iterdir() if f.is_file() and f.suffix.lower() in {".txt", ".ris", ".bib", ".csv", ".tsv"}
        )
    else:
        files = [p]
    if not files:
        raise FileNotFoundError(f"No supported export files (.txt/.ris/.bib/.csv/.tsv) found in: {p}")

    raw_records: list[ScreeningRecord] = []
    for f in files:
        raw_records.extend(parse_export_file(f))

    # Deduplicate within the imported batch by normalized title (prefer richer abstract/metadata)
    dedup_map: dict[str, ScreeningRecord] = {}
    for rec in raw_records:
        key = _norm_title(rec.title)
        if not key:
            continue
        prev = dedup_map.get(key)
        if prev is None or len(rec.abstract) > len(prev.abstract):
            dedup_map[key] = rec
    deduped = list(dedup_map.values())

    # Build Zotero lookup tables
    z_all = store.load_items()
    z_by_doi: dict[str, ZoteroItem] = {}
    z_by_title: dict[str, ZoteroItem] = {}
    z_fuzzy: list[tuple[str, set[str], ZoteroItem]] = []
    for it in z_all:
        if it.doi:
            z_by_doi[it.doi.strip().lower()] = it
        nt = _norm_title(it.title)
        if nt:
            z_by_title.setdefault(nt, it)
            surnames = {a[:1] for a in it.authors if a}
            z_fuzzy.append((nt, surnames, it))

    jp = Path(journals_path).expanduser() if journals_path else config.core_journals_path
    t1, t2 = _load_journal_tiers(jp)
    for rec in deduped:
        rec.journal_tier = _classify_tier(rec.source, rec.doc_type, t1, t2)
        _match_against_zotero(rec, z_by_doi, z_by_title, z_fuzzy)

    # Stats before filtering
    total_raw = len(raw_records)
    total_unique = len(deduped)
    already_in_zotero = sum(1 for r in deduped if r.in_zotero)
    tier_counts_all = dict(Counter(r.journal_tier for r in deduped))

    # Filtering
    inc_tokens = [t.lower() for t in re.split(r"\s+", include_keywords.strip()) if t]
    exc_tokens = [t.lower() for t in re.split(r"\s+", exclude_keywords.strip()) if t]

    filtered: list[ScreeningRecord] = []
    for rec in deduped:
        if only_missing and rec.in_zotero:
            continue
        if core_only and rec.journal_tier not in {"T1_top", "T2_core"}:
            continue
        y_int = int(rec.year) if rec.year.isdigit() else None
        if year_from is not None and (y_int is None or y_int < year_from):
            continue
        if year_to is not None and (y_int is None or y_int > year_to):
            continue
        blob = " ".join([rec.title, rec.source, rec.abstract, " ".join(rec.keywords), " ".join(rec.authors)]).lower()
        if inc_tokens and not all(tok in blob for tok in inc_tokens):
            continue
        if exc_tokens and any(tok in blob for tok in exc_tokens):
            continue
        filtered.append(rec)

    tier_rank = {"T1_top": 0, "T2_core": 1, "thesis": 2, "book": 3, "other": 4}
    if sort_by == "citations":
        filtered.sort(key=lambda r: (r.citations or -1, r.year or "0000"), reverse=True)
    elif sort_by == "year":
        filtered.sort(key=lambda r: (r.year or "0000", -tier_rank.get(r.journal_tier, 9)), reverse=True)
    else:
        filtered.sort(
            key=lambda r: (
                tier_rank.get(r.journal_tier, 9),
                -(int(r.year) if r.year.isdigit() else 0),
                -(r.citations or 0),
            )
        )

    return {
        "input_files": [str(f) for f in files],
        "summary": {
            "total_raw_records": total_raw,
            "unique_records": total_unique,
            "batch_duplicates_removed": total_raw - total_unique,
            "already_in_zotero": already_in_zotero,
            "not_in_zotero": total_unique - already_in_zotero,
            "tier_breakdown_unique": tier_counts_all,
            "matched_after_filters": len(filtered),
            "returned_count": min(len(filtered), limit),
        },
        "records": [r.to_dict(include_abstract=include_abstract) for r in filtered[:limit]],
    }


def render_screening_markdown(result: dict[str, Any]) -> str:
    s = result["summary"]
    lines = [
        "# 中文题录批量初筛与 Zotero 查重报告",
        f"- 输入文件: `{', '.join(result['input_files'])}`",
        f"- 总条数: {s['total_raw_records']} | 批内去重后: {s['unique_records']} | **Zotero 已入库: {s['already_in_zotero']}** | **待筛未入库: {s['not_in_zotero']}**",
        f"- 期刊/类型分布（去重后）: `{s['tier_breakdown_unique']}`",
        f"- 当前筛选命中: {s['matched_after_filters']} 条（展示前 {s['returned_count']} 条）",
        "",
    ]
    tier_label = {
        "T1_top": "顶刊/T1",
        "T2_core": "核心/T2",
        "thesis": "硕博论文",
        "book": "图书/专著",
        "other": "其他",
    }
    for idx, r in enumerate(result["records"], 1):
        status = (
            f"已入库:{r['zotero_match_key']}" + (f" {r['zotero_match_obsidian']}" if r["zotero_match_obsidian"] else "")
            if r["in_zotero"]
            else "未入库"
        )
        authors = "、".join(r["authors"][:3]) + (" 等" if len(r["authors"]) > 3 else "")
        cite_str = f" | 被引:{r['citations']}" if r["citations"] is not None else ""
        lines.append(
            f"### {idx}. {r['title']}  `[{tier_label.get(r['journal_tier'], r['journal_tier'])}]` `[{status}]`"
        )
        lines.append(
            f"- 作者: {authors or '未知'} | 年份: {r['year'] or '未知'} | 来源: {r['source'] or '未知'}{cite_str}"
        )
        if r.get("keywords"):
            lines.append(f"- 关键词: {'；'.join(r['keywords'])}")
        if r.get("abstract"):
            abs_preview = re.sub(r"\s+", " ", r["abstract"]).strip()
            lines.append(f"- 摘要: {abs_preview}")
        lines.append("")
    return "\n".join(lines).strip()
