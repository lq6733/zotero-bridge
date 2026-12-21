from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from .cli import _search_obsidian_literatures
from .config import load_config
from .extractor import DocumentExtractor
from .screening import render_screening_markdown, screen_exports
from .store import ZoteroStore

mcp = FastMCP(
    "zotero-bridge",
    instructions=(
        "Read-only bridge to the user's local Zotero library (PDF/CAJ/annotations/notes) "
        "and Obsidian literatures/ vault. Never modifies original Zotero files. "
        "Always report citekey, page numbers, and distinguish native text layer from OCR output."
    ),
)

_CONFIG = load_config()
_STORE = ZoteroStore(_CONFIG)
_EXTRACTOR = DocumentExtractor(_CONFIG)


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


@mcp.tool()
def zotero_library_stats() -> str:
    """Return read-only statistics of the local Zotero library, attachments (PDF/CAJ), annotations, Obsidian links, and parsed cache."""
    return _dump(_STORE.library_stats())


@mcp.tool()
def zotero_list_collections() -> str:
    """List all Zotero collections (with hierarchy paths) and their item counts."""
    return _dump(_STORE.list_collections())


@mcp.tool()
def zotero_search_items(
    query: str = "",
    collection: str = "",
    author: str = "",
    tag: str = "",
    year: str = "",
    ext: str = "",
    has_obsidian_note: bool | None = None,
    has_annotations: bool | None = None,
    limit: int = 20,
) -> str:
    """Search Zotero items by Chinese/English keywords across titles, authors, abstracts, citekeys, filenames, Zotero highlights, and notes.

    Args:
        query: Space-separated keywords (AND match).
        collection: Substring filter on Zotero collection path (e.g. 'TopicName').
        author: Author name substring.
        tag: Tag substring.
        year: Publication year substring.
        ext: Attachment extension filter ('pdf' or 'caj').
        has_obsidian_note: True to filter items already linked in Obsidian literatures/.
        has_annotations: True to filter items with Zotero highlights/comments.
        limit: Maximum number of results (1-100).
    """
    lim = max(1, min(100, limit))
    items = _STORE.search_items(
        query=query,
        collection=collection,
        author=author,
        tag=tag,
        year=year,
        ext=ext,
        has_obsidian_note=has_obsidian_note,
        has_annotations=has_annotations,
        limit=lim,
    )
    return _dump([it.summary_dict() for it in items])


@mcp.tool()
def zotero_get_item_details(identifier: str) -> str:
    """Get full metadata, attachments, Zotero PDF highlights/comments, Zotero notes, and Obsidian note link for a single item.

    Args:
        identifier: Zotero item key (e.g. 'ABCD1234'), Better BibTeX citekey, or exact title.
    """
    it = _STORE.get_item(identifier)
    if not it:
        return _dump({"error": f"Item not found: {identifier}"})
    return _dump(it.detail_dict())


@mcp.tool()
def zotero_read_fulltext(
    identifier: str,
    start_page: int = 1,
    end_page: int = 8,
    ocr: bool = False,
    attachment_key: str = "",
) -> str:
    """Read page-anchored text of a Zotero PDF or CAJ attachment (strictly read-only, cached in isolated dir).

    Automatically converts .caj via caj2pdf-easy in a temp cache dir without touching Zotero storage.
    For scanned PDFs (e.g. Duxiu books), first inspect pages with ocr=False to see total_pages and scanned page list,
    then pass ocr=True with a focused start_page..end_page range (e.g., 1..15 for TOC, or target chapter pages).

    Args:
        identifier: Zotero item key, citekey, or title.
        start_page: 1-based inclusive start page.
        end_page: 1-based inclusive end page (keep <= 20 pages per call to preserve context).
        ocr: Set True to run local Chinese OCR on scanned pages within start_page..end_page.
        attachment_key: Optional specific attachment key when an item has multiple files.
    """
    it = _STORE.get_item(identifier)
    if not it:
        return f"Error: Item not found: {identifier}"
    res = _EXTRACTOR.extract(
        it,
        start_page=start_page,
        end_page=end_page,
        ocr=ocr,
        attachment_key=attachment_key,
    )
    return res.render_markdown()


@mcp.tool()
def zotero_search_in_item(
    identifier: str,
    query: str,
    use_regex: bool = False,
    limit: int = 20,
    attachment_key: str = "",
) -> str:
    """Search inside a single Zotero item's fulltext (and its Zotero annotations) to locate exact page numbers before deep reading.

    Args:
        identifier: Zotero item key, citekey, or title.
        query: Keyword or regex pattern to locate.
        use_regex: Treat query as a regular expression.
        limit: Max hits to return.
        attachment_key: Optional specific attachment key.
    """
    it = _STORE.get_item(identifier)
    if not it:
        return _dump({"error": f"Item not found: {identifier}"})
    return _dump(
        _EXTRACTOR.search_in_pages(
            it,
            query=query,
            use_regex=use_regex,
            limit=max(1, min(100, limit)),
            attachment_key=attachment_key,
        )
    )


@mcp.tool()
def zotero_search_fulltext(
    query: str,
    use_regex: bool = False,
    limit: int = 20,
) -> str:
    """Search fulltext across: (1) cached page-anchored Markdown files, (2) Zotero's built-in fulltext.sqlite CJK index, and (3) Obsidian literatures/ notes.

    Args:
        query: Chinese/English keyword or phrase.
        use_regex: Applies to cached Markdown and Obsidian notes (Zotero index uses phrase match).
        limit: Max items per source.
    """
    lim = max(1, min(50, limit))
    return _dump(
        {
            "query": query,
            "cached_markdown_hits": _EXTRACTOR.search_cached_corpus(query, use_regex=use_regex, limit=lim),
            "zotero_fulltext_index_hits": _STORE.search_zotero_fulltext_db(query, limit=lim),
            "obsidian_note_hits": _search_obsidian_literatures(
                _CONFIG.literatures_dir, query, use_regex=use_regex, limit=lim
            ),
        }
    )


@mcp.tool()
def zotero_screen_cnki_export(
    path: str,
    only_missing: bool = True,
    core_only: bool = False,
    include_keywords: str = "",
    exclude_keywords: str = "",
    year_from: int | None = None,
    year_to: int | None = None,
    sort_by: str = "tier_year",
    limit: int = 50,
    include_abstract: bool = True,
    as_markdown: bool = True,
    journals_path: str = "",
) -> str:
    """Parse CNKI/Duxiu exported bibliographic files (RefWorks .txt, RIS .ris, NoteExpress, BibTeX .bib, CSV/TSV; single file or folder), deduplicate against the local Zotero library, classify core journals, and return candidates for screening.

    Args:
        path: File path or directory containing exported bibliography files.
        only_missing: If True (default), exclude papers already present in local Zotero.
        core_only: If True, keep only T1/T2 core journals.
        include_keywords: Space-separated keywords that must all appear in title/abstract/keywords.
        exclude_keywords: Space-separated keywords to exclude (any match drops the record).
        year_from: Optional minimum publication year.
        year_to: Optional maximum publication year.
        sort_by: 'tier_year' (default), 'year', or 'citations'.
        limit: Max candidate records to return (1-200).
        include_abstract: Include full abstracts for LLM semantic screening.
        as_markdown: Return compact Markdown report (True) or structured JSON (False).
        journals_path: Optional path to a custom core_journals.json file.
    """
    res = screen_exports(
        _CONFIG,
        _STORE,
        input_path=path,
        only_missing=only_missing,
        core_only=core_only,
        include_keywords=include_keywords,
        exclude_keywords=exclude_keywords,
        year_from=year_from,
        year_to=year_to,
        sort_by=sort_by,
        limit=max(1, min(200, limit)),
        include_abstract=include_abstract,
        journals_path=journals_path or None,
    )
    return render_screening_markdown(res) if as_markdown else _dump(res)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
