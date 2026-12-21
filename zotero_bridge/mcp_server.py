from __future__ import annotations

import json
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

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


def _parse_tri_bool(value: str) -> bool | None:
    v = (value or "").strip().lower()
    if v in {"true", "yes", "1", "only"}:
        return True
    if v in {"false", "no", "0", "none"}:
        return False
    return None


@mcp.tool()
def zotero_library_stats(
    force_reload: Annotated[
        bool,
        Field(description="Set true to force refreshing the read-only Zotero SQLite snapshot."),
    ] = False,
) -> str:
    """Return read-only statistics of the local Zotero library, attachments (PDF/CAJ), annotations, Obsidian links, and parsed cache."""
    if force_reload:
        _STORE.load_items(force_reload=True)
    return _dump(_STORE.library_stats())


@mcp.tool()
def zotero_list_collections(
    filter_text: Annotated[
        str,
        Field(description="Optional substring to filter collection paths; leave empty to list all collections."),
    ] = "",
) -> str:
    """List Zotero collections (with hierarchy paths) and their item counts."""
    colls = _STORE.list_collections()
    fq = filter_text.strip().lower()
    if fq:
        colls = [c for c in colls if fq in c["collection"].lower()]
    return _dump(colls)


@mcp.tool()
def zotero_search_items(
    query: Annotated[
        str,
        Field(description="Space-separated keywords (AND match) across title, authors, abstract, citekey, annotations, and notes."),
    ] = "",
    collection: Annotated[
        str,
        Field(description="Substring filter on Zotero collection path (e.g. 'TopicName')."),
    ] = "",
    author: Annotated[
        str,
        Field(description="Author name substring filter."),
    ] = "",
    tag: Annotated[
        str,
        Field(description="Tag substring filter."),
    ] = "",
    year: Annotated[
        str,
        Field(description="Publication year substring filter (e.g. '2024')."),
    ] = "",
    ext: Annotated[
        str,
        Field(description="Attachment extension filter ('pdf' or 'caj')."),
    ] = "",
    has_obsidian_note: Annotated[
        str,
        Field(description="Filter by Obsidian literatures/ note link: 'true', 'false', or '' (any)."),
    ] = "",
    has_annotations: Annotated[
        bool,
        Field(description="Set true to return only items that have Zotero PDF highlights or comments."),
    ] = False,
    limit: Annotated[
        int,
        Field(description="Maximum number of results to return (1-100)."),
    ] = 20,
) -> str:
    """Search Zotero items by Chinese/English keywords across titles, authors, abstracts, citekeys, filenames, Zotero highlights, and notes."""
    lim = max(1, min(100, limit))
    items = _STORE.search_items(
        query=query,
        collection=collection,
        author=author,
        tag=tag,
        year=year,
        ext=ext,
        has_obsidian_note=_parse_tri_bool(has_obsidian_note),
        has_annotations=True if has_annotations else None,
        limit=lim,
    )
    return _dump([it.summary_dict() for it in items])


@mcp.tool()
def zotero_get_item_details(
    identifier: Annotated[
        str,
        Field(description="Zotero item key (e.g. 'ABCD1234'), Better BibTeX citekey, attachment key, or exact title."),
    ],
) -> str:
    """Get full metadata, attachments, Zotero PDF highlights/comments, Zotero notes, and Obsidian note link for a single item."""
    it = _STORE.get_item(identifier)
    if not it:
        return _dump({"error": f"Item not found: {identifier}"})
    return _dump(it.detail_dict())


@mcp.tool()
def zotero_read_fulltext(
    identifier: Annotated[
        str,
        Field(description="Zotero item key, Better BibTeX citekey, or title."),
    ],
    start_page: Annotated[
        int,
        Field(description="1-based inclusive start page."),
    ] = 1,
    end_page: Annotated[
        int,
        Field(description="1-based inclusive end page (keep <= 20 pages per call)."),
    ] = 8,
    ocr: Annotated[
        bool,
        Field(description="Set true to run local Chinese OCR on scanned pages within start_page..end_page."),
    ] = False,
    attachment_key: Annotated[
        str,
        Field(description="Optional specific attachment key when an item has multiple files."),
    ] = "",
) -> str:
    """Read page-anchored text of a Zotero PDF or CAJ attachment (strictly read-only, cached in isolated dir).

    Automatically converts .caj in an isolated cache dir without touching Zotero storage.
    For scanned PDFs (e.g. Duxiu books), inspect with ocr=false first to see total_pages and scanned pages,
    then pass ocr=true with a focused start_page..end_page range.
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
    identifier: Annotated[
        str,
        Field(description="Zotero item key, Better BibTeX citekey, or title."),
    ],
    query: Annotated[
        str,
        Field(description="Keyword or regex pattern to locate inside the item."),
    ],
    use_regex: Annotated[
        bool,
        Field(description="Treat query as a regular expression."),
    ] = False,
    limit: Annotated[
        int,
        Field(description="Maximum number of hits to return (1-100)."),
    ] = 20,
    attachment_key: Annotated[
        str,
        Field(description="Optional specific attachment key."),
    ] = "",
) -> str:
    """Search inside a single Zotero item's fulltext and Zotero annotations to locate exact page numbers before deep reading."""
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
    query: Annotated[
        str,
        Field(description="Chinese/English keyword or phrase to search across the library."),
    ],
    use_regex: Annotated[
        bool,
        Field(description="Use regular expression matching on cached Markdown and Obsidian notes."),
    ] = False,
    limit: Annotated[
        int,
        Field(description="Maximum number of items to return per source (1-50)."),
    ] = 20,
) -> str:
    """Search fulltext across cached page-anchored Markdown files, Zotero's built-in fulltext.sqlite CJK index, and Obsidian literatures/ notes."""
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
    path: Annotated[
        str,
        Field(description="File path or directory containing CNKI/Duxiu exported bibliography files (.txt/.ris/.bib/.csv/.tsv)."),
    ],
    only_missing: Annotated[
        bool,
        Field(description="Set true to exclude papers already present in the local Zotero library."),
    ] = True,
    core_only: Annotated[
        bool,
        Field(description="Set true to keep only T1/T2 core journals."),
    ] = False,
    include_keywords: Annotated[
        str,
        Field(description="Space-separated keywords that must all appear in title, abstract, or keywords (AND)."),
    ] = "",
    exclude_keywords: Annotated[
        str,
        Field(description="Space-separated keywords to exclude if any match (OR)."),
    ] = "",
    year_from: Annotated[
        int,
        Field(description="Minimum publication year filter (set 0 for no lower bound)."),
    ] = 0,
    year_to: Annotated[
        int,
        Field(description="Maximum publication year filter (set 0 for no upper bound)."),
    ] = 0,
    sort_by: Annotated[
        str,
        Field(description="Sort order: 'tier_year', 'year', or 'citations'."),
    ] = "tier_year",
    limit: Annotated[
        int,
        Field(description="Maximum number of candidate records to return (1-200)."),
    ] = 50,
    include_abstract: Annotated[
        bool,
        Field(description="Include full abstracts in output for semantic screening."),
    ] = True,
    as_markdown: Annotated[
        bool,
        Field(description="Return compact Markdown report (true) or structured JSON (false)."),
    ] = True,
    journals_path: Annotated[
        str,
        Field(description="Optional path to a custom core_journals.json file."),
    ] = "",
) -> str:
    """Parse CNKI/Duxiu exported bibliographic files, deduplicate against the local Zotero library, classify core journals, and return candidates for screening."""
    res = screen_exports(
        _CONFIG,
        _STORE,
        input_path=path,
        only_missing=only_missing,
        core_only=core_only,
        include_keywords=include_keywords,
        exclude_keywords=exclude_keywords,
        year_from=year_from if year_from > 0 else None,
        year_to=year_to if year_to > 0 else None,
        sort_by=sort_by,
        limit=max(1, min(200, limit)),
        include_abstract=include_abstract,
        journals_path=journals_path or None,
    )
    return render_screening_markdown(res) if as_markdown else _dump(res)


_GEMINI_ALLOWED_SCHEMA_KEYS = {
    "type",
    "description",
    "enum",
    "properties",
    "required",
    "items",
    "format",
    "nullable",
}


def _clean_schema_for_gemini(node: Any) -> Any:
    """Strip Pydantic JSON Schema keywords unsupported by Gemini FunctionDeclaration API."""
    if not isinstance(node, dict):
        return node
    cleaned: dict[str, Any] = {}
    for k, v in node.items():
        if k not in _GEMINI_ALLOWED_SCHEMA_KEYS:
            continue
        if k == "properties" and isinstance(v, dict):
            cleaned[k] = {pk: _clean_schema_for_gemini(pv) for pk, pv in v.items()}
        elif k == "items":
            cleaned[k] = _clean_schema_for_gemini(v)
        else:
            cleaned[k] = v
    return cleaned


def _sanitize_registered_tool_schemas() -> None:
    tool_mgr = getattr(mcp, "_tool_manager", None)
    tools_dict = getattr(tool_mgr, "_tools", None)
    if not isinstance(tools_dict, dict):
        return
    for tool in tools_dict.values():
        params = getattr(tool, "parameters", None)
        if isinstance(params, dict):
            tool.parameters = _clean_schema_for_gemini(params)


_sanitize_registered_tool_schemas()


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
