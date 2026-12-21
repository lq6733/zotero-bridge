from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from .config import default_config_file, load_config
from .extractor import DocumentExtractor, _OCR
from .screening import render_screening_markdown, screen_exports
from .store import ZoteroStore


def _search_obsidian_literatures(lit_dir: Path, query: str, use_regex: bool = False, limit: int = 15) -> list[dict[str, Any]]:
    if not lit_dir.exists() or not query.strip():
        return []
    pattern = re.compile(query if use_regex else re.escape(query), re.IGNORECASE)
    results: list[dict[str, Any]] = []
    for md in sorted(lit_dir.rglob("*.md")):
        try:
            text = md.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = pattern.search(text)
        if m:
            st = max(0, m.start() - 100)
            ed = min(len(text), m.end() + 100)
            snippet = re.sub(r"\s+", " ", text[st:ed]).strip()
            results.append(
                {
                    "wikilink": f"[[{md.stem}]]",
                    "path": str(md),
                    "snippet": snippet,
                    "source": "obsidian_literature_note",
                }
            )
            if len(results) >= limit:
                break
    return results


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config()
    caj_available = bool(
        shutil.which("caj2pdf") or (cfg.caj2pdf_dir and cfg.caj2pdf_dir.exists())
    )
    report = {
        "config_file": str(default_config_file()),
        "config_file_exists": default_config_file().exists(),
        "zotero_dir": str(cfg.zotero_dir),
        "zotero_db_exists": cfg.zotero_db.exists(),
        "fulltext_db_exists": cfg.fulltext_db.exists(),
        "obsidian_vault": str(cfg.obsidian_vault) if cfg.obsidian_vault else None,
        "obsidian_literatures_exists": cfg.literatures_dir.exists() if cfg.obsidian_vault else False,
        "bib_path": str(cfg.bib_path) if cfg.bib_path else None,
        "bib_exists": bool(cfg.bib_path and cfg.bib_path.exists()),
        "caj_converter_available": caj_available,
        "ocr_backend": _OCR.backend,
        "cache_dir": str(cfg.cache_dir),
        "core_journals_path": str(cfg.core_journals_path) if cfg.core_journals_path else None,
    }
    if args.json:
        _print_json(report)
        return 0
    print("# zotero-bridge 环境诊断 (doctor)")
    for k, v in report.items():
        print(f"- {k}: {v}")
    if not report["zotero_db_exists"]:
        print("\n[!] 未检测到 zotero.sqlite，请运行 `zotero-bridge init --zotero-dir <路径>` 或设置环境变量 ZOTERO_BRIDGE_ZOTERO_DIR。")
        return 1
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    cfg_file = default_config_file()
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    current: dict[str, Any] = {}
    if cfg_file.exists():
        try:
            current = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            current = {}
    if args.zotero_dir:
        current["zotero_dir"] = str(Path(args.zotero_dir).expanduser())
    elif "zotero_dir" not in current:
        current["zotero_dir"] = str(Path.home() / "Zotero")
    if args.obsidian_vault is not None:
        current["obsidian_vault"] = str(Path(args.obsidian_vault).expanduser()) if args.obsidian_vault else ""
    if args.bib_path is not None:
        current["bib_path"] = str(Path(args.bib_path).expanduser()) if args.bib_path else ""
    if args.caj2pdf_dir is not None:
        current["caj2pdf_dir"] = str(Path(args.caj2pdf_dir).expanduser()) if args.caj2pdf_dir else ""
    if args.core_journals is not None:
        current["core_journals_path"] = str(Path(args.core_journals).expanduser()) if args.core_journals else ""
    cfg_file.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入配置: {cfg_file}")
    print(json.dumps(current, ensure_ascii=False, indent=2))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    stats = store.library_stats()
    if args.json:
        _print_json(stats)
        return 0
    print("# Zotero-Obsidian Bridge 统计")
    for k, v in stats.items():
        print(f"- {k}: {v}")
    return 0


def cmd_collections(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    colls = store.list_collections()
    if args.json:
        _print_json(colls)
        return 0
    for c in colls:
        print(f"- {c['collection']} ({c['item_count']})")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    has_obs = True if args.has_note else None
    has_ann = True if args.has_annotations else None
    items = store.search_items(
        query=args.query,
        collection=args.collection,
        author=args.author,
        tag=args.tag,
        year=args.year,
        ext=args.ext,
        has_obsidian_note=has_obs,
        has_annotations=has_ann,
        limit=args.limit,
    )
    if args.json:
        _print_json([it.summary_dict() for it in items])
        return 0
    if not items:
        print("未找到匹配条目。")
        return 0
    for idx, it in enumerate(items, 1):
        authors = ", ".join(it.authors[:3]) + (" 等" if len(it.authors) > 3 else "")
        atts = ", ".join(f"{a.ext}{'' if a.exists else '(缺失)'}" for a in it.attachments) or "无附件"
        obs = f" | Obsidian: {it.obsidian_note.wikilink}({it.obsidian_note.status or '未标状态'})" if it.obsidian_note else ""
        ann = f" | 批注:{len(it.annotations)}" if it.annotations else ""
        print(
            f"{idx}. [{it.key}] {it.title or '(无标题)'}\n"
            f"   作者: {authors or '未知'} | 年份: {it.year or '未知'} | 来源: {it.publication or '未知'}\n"
            f"   Citekey: {it.citekey or 'N/A'} | 附件: {atts}{ann}{obs}"
        )
    return 0


def cmd_item(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    it = store.get_item(args.identifier)
    if not it:
        print(f"未找到条目: {args.identifier}", file=sys.stderr)
        return 1
    if args.json:
        _print_json(it.detail_dict())
        return 0
    d = it.detail_dict()
    print(f"# {d['title']}")
    print(f"- Zotero Key: `{d['key']}` | Citekey: `{d['citekey'] or 'N/A'}`")
    print(f"- 作者: {', '.join(d['authors']) or '未知'} | 年份: {d['year'] or '未知'} | 来源: {d['publication'] or '未知'}")
    if d["doi"]:
        print(f"- DOI: {d['doi']}")
    if d["collections"]:
        print(f"- 集合: {', '.join(d['collections'])}")
    if d["obsidian_note_info"]:
        oi = d["obsidian_note_info"]
        print(f"- Obsidian 笔记: {oi['wikilink']} (状态: {oi['status'] or '未标'}) -> {oi['path']}")
    print("\n## 附件")
    for a in d["attachments"]:
        print(f"- [{a['attachment_key']}] `{a['filename']}` ({a['ext']}, exists={a['exists']}) -> {a['path']}")
    if d["abstract"]:
        print(f"\n## 摘要\n{d['abstract']}")
    if d["annotations"]:
        print(f"\n## Zotero 高亮与批注 ({len(d['annotations'])} 条)")
        for a in d["annotations"]:
            p = f"p.{a['page']}" if a["page"] else "p.?"
            txt = a["text"]
            cmt = f"  [批注: {a['comment']}]" if a["comment"] else ""
            print(f"- ({p}) {txt}{cmt}")
    if d["notes"]:
        print(f"\n## Zotero 笔记 ({len(d['notes'])} 条)")
        for n in d["notes"]:
            print(f"### {n['title'] or n['key']}\n{n['text']}\n")
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    it = store.get_item(args.identifier)
    if not it:
        print(f"未找到条目: {args.identifier}", file=sys.stderr)
        return 1
    extractor = DocumentExtractor(cfg)
    end_page = None if args.all else args.end
    res = extractor.extract(
        it,
        start_page=args.start,
        end_page=end_page,
        ocr=args.ocr,
        ocr_dpi=args.dpi,
        attachment_key=args.attachment,
        force=args.force,
    )
    if args.json:
        _print_json(
            {
                "item_key": res.item_key,
                "citekey": res.citekey,
                "title": res.title,
                "attachment_key": res.attachment_key,
                "total_pages": res.total_pages,
                "start_page": res.start_page,
                "end_page": res.end_page,
                "text_pages": res.text_pages,
                "ocr_pages": res.ocr_pages,
                "unparsed_scanned_pages": res.unparsed_scanned_pages,
                "markdown_cache_path": res.markdown_cache_path,
                "pages": res.pages,
            }
        )
        return 0
    print(res.render_markdown())
    return 0


def cmd_grep(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    extractor = DocumentExtractor(cfg)
    if args.item:
        it = store.get_item(args.item)
        if not it:
            print(f"未找到条目: {args.item}", file=sys.stderr)
            return 1
        res = extractor.search_in_pages(
            it,
            query=args.query,
            use_regex=args.regex,
            limit=args.limit,
            attachment_key=args.attachment,
        )
        if args.json:
            _print_json(res)
            return 0
        print(f"# 文内检索: `{args.query}` — {res['title']} [{res['key']}] (共 {res['total_pages']} 页)")
        if res["unparsed_scanned_pages_count"]:
            print(f"*(注: 该文献尚有 {res['unparsed_scanned_pages_count']} 页未 OCR 的扫描页)*")
        for h in res["fulltext_hits"]:
            print(f"- **p.{h['page']}** (`{h['source']}`): ...{h['snippet']}...")
        if res["annotation_hits"]:
            print("\n## 命中的 Zotero 批注")
            for a in res["annotation_hits"]:
                print(f"- (p.{a['page'] or '?'}) {a['text']} {a['comment']}")
        return 0

    cached_hits = extractor.search_cached_corpus(args.query, use_regex=args.regex, limit=args.limit)
    zotero_ft_hits = store.search_zotero_fulltext_db(args.query, limit=args.limit)
    obs_hits = _search_obsidian_literatures(cfg.literatures_dir, args.query, use_regex=args.regex, limit=args.limit)
    payload = {
        "query": args.query,
        "cached_markdown_hits": cached_hits,
        "zotero_fulltext_index_hits": zotero_ft_hits,
        "obsidian_note_hits": obs_hits,
    }
    if args.json:
        _print_json(payload)
        return 0
    print(f"# 跨库全文检索: `{args.query}`")
    print(f"\n## 1. 已缓存全文命中 ({len(cached_hits)} 篇)")
    for item_hit in cached_hits:
        print(f"- [{item_hit['key']}] **{item_hit['title']}** (`{item_hit['citekey'] or 'N/A'}`)")
        for h in item_hit["hits"]:
            print(f"  - p.{h['page']} (`{h['source']}`): ...{h['snippet']}...")
    print(f"\n## 2. Zotero 内置全文索引命中 ({len(zotero_ft_hits)} 篇)")
    for z in zotero_ft_hits:
        obs = f" | Obsidian: {z['obsidian_note']}" if z["obsidian_note"] else ""
        print(f"- [{z['key']}] {z['title']} ({z['year'] or '?'}) `{z['filename']}`{obs}")
    print(f"\n## 3. Obsidian literatures/ 笔记命中 ({len(obs_hits)} 篇)")
    for o in obs_hits:
        print(f"- {o['wikilink']}: ...{o['snippet']}...")
    return 0


def cmd_warm(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    extractor = DocumentExtractor(cfg)
    items = store.search_items(collection=args.collection, limit=args.limit)
    ok, scanned_only, skipped, failed = 0, 0, 0, 0
    for it in items:
        existing = [a for a in it.attachments if a.exists and a.ext in ({"pdf", "caj"} if args.include_caj else {"pdf"})]
        if not existing:
            skipped += 1
            continue
        try:
            res = extractor.extract(it, start_page=1, end_page=1, ocr=False)
            ok += 1
            if res.text_pages == 0 and res.unparsed_scanned_pages:
                scanned_only += 1
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {it.key} {it.title}: {exc}", file=sys.stderr)
    summary = {
        "processed": ok,
        "pure_scanned_detected": scanned_only,
        "skipped_no_target_att": skipped,
        "failed": failed,
        "cache_dir": str(cfg.markdown_cache_dir),
    }
    if args.json:
        _print_json(summary)
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_screen(args: argparse.Namespace) -> int:
    cfg = load_config()
    store = ZoteroStore(cfg)
    result = screen_exports(
        cfg,
        store,
        input_path=args.path,
        only_missing=args.only_missing,
        core_only=args.core_only,
        include_keywords=args.include,
        exclude_keywords=args.exclude,
        year_from=args.year_from,
        year_to=args.year_to,
        sort_by=args.sort,
        limit=args.limit,
        include_abstract=not args.no_abstract,
        journals_path=args.journals or None,
    )
    if args.out:
        out_p = Path(args.out).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        content = (
            json.dumps(result, ensure_ascii=False, indent=2)
            if out_p.suffix.lower() == ".json"
            else render_screening_markdown(result)
        )
        out_p.write_text(content, encoding="utf-8")
        print(f"已导出筛选报告: {out_p} (共命中 {result['summary']['matched_after_filters']} 条，输出 {result['summary']['returned_count']} 条)")
        return 0
    if args.json:
        _print_json(result)
        return 0
    print(render_screening_markdown(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zotero-bridge",
        description="Read-only Zotero + Obsidian Chinese literature search and reading CLI.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_doctor = sub.add_parser("doctor", help="Check local Zotero, Obsidian, CAJ converter, and OCR setup")
    p_doctor.add_argument("--json", action="store_true")
    p_doctor.set_defaults(func=cmd_doctor)

    p_init = sub.add_parser("init", help="Write user config to ~/.config/zotero-bridge/config.json")
    p_init.add_argument("--zotero-dir", default="")
    p_init.add_argument("--obsidian-vault", default=None)
    p_init.add_argument("--bib-path", default=None)
    p_init.add_argument("--caj2pdf-dir", default=None)
    p_init.add_argument("--core-journals", default=None)
    p_init.set_defaults(func=cmd_init)

    p_stats = sub.add_parser("stats", help="Show library and cache statistics")
    p_stats.add_argument("--json", action="store_true")
    p_stats.set_defaults(func=cmd_stats)

    p_colls = sub.add_parser("collections", help="List Zotero collections")
    p_colls.add_argument("--json", action="store_true")
    p_colls.set_defaults(func=cmd_collections)

    p_search = sub.add_parser("search", help="Search metadata, annotations, and notes")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--collection", default="")
    p_search.add_argument("--author", default="")
    p_search.add_argument("--tag", default="")
    p_search.add_argument("--year", default="")
    p_search.add_argument("--ext", default="", help="Filter by attachment extension (pdf, caj)")
    p_search.add_argument("--has-note", action="store_true", help="Only items with Obsidian note")
    p_search.add_argument("--has-annotations", action="store_true", help="Only items with Zotero highlights")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=cmd_search)

    p_item = sub.add_parser("item", help="Inspect item details, highlights, notes, and Obsidian link")
    p_item.add_argument("identifier", help="Zotero key, citekey, or title")
    p_item.add_argument("--json", action="store_true")
    p_item.set_defaults(func=cmd_item)

    p_read = sub.add_parser("read", help="Read page-anchored text (PDF & CAJ, optional on-demand OCR)")
    p_read.add_argument("identifier", help="Zotero key, citekey, or title")
    p_read.add_argument("--start", type=int, default=1)
    p_read.add_argument("--end", type=int, default=8)
    p_read.add_argument("--all", action="store_true", help="Read all pages (caution on large books)")
    p_read.add_argument("--ocr", action="store_true", help="Run local Chinese OCR on scanned pages in range")
    p_read.add_argument("--dpi", type=int, default=200)
    p_read.add_argument("--attachment", default="")
    p_read.add_argument("--force", action="store_true")
    p_read.add_argument("--json", action="store_true")
    p_read.set_defaults(func=cmd_read)

    p_grep = sub.add_parser("grep", help="Search fulltext inside one item or across the library")
    p_grep.add_argument("query")
    p_grep.add_argument("--item", default="", help="Limit search to a specific Zotero key/citekey")
    p_grep.add_argument("--attachment", default="")
    p_grep.add_argument("--regex", action="store_true")
    p_grep.add_argument("--limit", type=int, default=20)
    p_grep.add_argument("--json", action="store_true")
    p_grep.set_defaults(func=cmd_grep)

    p_warm = sub.add_parser("warm", help="Pre-extract text-layer PDFs (and optionally CAJs) into cache")
    p_warm.add_argument("--collection", default="")
    p_warm.add_argument("--include-caj", action="store_true")
    p_warm.add_argument("--limit", type=int, default=300)
    p_warm.add_argument("--json", action="store_true")
    p_warm.set_defaults(func=cmd_warm)

    p_screen = sub.add_parser(
        "screen",
        help="Parse CNKI/Duxiu export files (RefWorks/RIS/NoteExpress/BibTeX/CSV), deduplicate against local Zotero, and filter by core journals",
    )
    p_screen.add_argument("path", help="Path to an export file or a directory of export files")
    p_screen.add_argument("--only-missing", action="store_true", help="Exclude items already in local Zotero")
    p_screen.add_argument("--core-only", action="store_true", help="Keep only T1/T2 linguistics core journals")
    p_screen.add_argument("--include", default="", help="Space-separated required keywords (AND)")
    p_screen.add_argument("--exclude", default="", help="Space-separated excluded keywords (OR)")
    p_screen.add_argument("--year-from", type=int, default=None)
    p_screen.add_argument("--year-to", type=int, default=None)
    p_screen.add_argument("--sort", choices=["tier_year", "year", "citations"], default="tier_year")
    p_screen.add_argument("--limit", type=int, default=100)
    p_screen.add_argument("--no-abstract", action="store_true")
    p_screen.add_argument("--journals", default="", help="Optional custom core_journals.json path")
    p_screen.add_argument("--out", default="", help="Optional output file path (.md or .json)")
    p_screen.add_argument("--json", action="store_true")
    p_screen.set_defaults(func=cmd_screen)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
