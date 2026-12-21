from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .config import BridgeConfig


class _HTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        text = "".join(self._parts)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def html_to_text(raw: str | None) -> str:
    if not raw:
        return ""
    parser = _HTMLStripper()
    parser.feed(raw)
    return parser.get_text()


def _norm_title(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", (text or "").lower())


def _extract_year(date_str: str | None) -> str:
    if not date_str:
        return ""
    m = re.search(r"(1[89]\d{2}|20\d{2})", date_str)
    return m.group(1) if m else date_str.strip()[:4]


@dataclass
class AttachmentInfo:
    item_id: int
    key: str
    filename: str
    ext: str
    content_type: str
    path: Path | None
    exists: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "attachment_key": self.key,
            "filename": self.filename,
            "ext": self.ext,
            "content_type": self.content_type,
            "path": str(self.path) if self.path else None,
            "exists": self.exists,
        }


@dataclass
class AnnotationInfo:
    key: str
    attachment_key: str
    annotation_type: int
    page_label: str
    text: str
    comment: str
    color: str
    sort_index: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "attachment_key": self.attachment_key,
            "page": self.page_label,
            "text": self.text,
            "comment": self.comment,
            "color": self.color,
        }


@dataclass
class NoteInfo:
    key: str
    title: str
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "text": self.text,
        }


@dataclass
class ObsidianNoteInfo:
    path: Path
    wikilink: str
    status: str
    citekey: str
    zotero_key: str
    title: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "wikilink": self.wikilink,
            "status": self.status,
            "citekey": self.citekey,
            "zotero_key": self.zotero_key,
        }


@dataclass
class ZoteroItem:
    item_id: int
    key: str
    item_type: str
    title: str
    authors: list[str] = field(default_factory=list)
    year: str = ""
    date: str = ""
    publication: str = ""
    doi: str = ""
    abstract: str = ""
    url: str = ""
    citekey: str = ""
    date_added: str = ""
    collections: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    attachments: list[AttachmentInfo] = field(default_factory=list)
    annotations: list[AnnotationInfo] = field(default_factory=list)
    notes: list[NoteInfo] = field(default_factory=list)
    obsidian_note: ObsidianNoteInfo | None = None
    is_standalone_attachment: bool = False

    def summary_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "citekey": self.citekey,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "publication": self.publication,
            "doi": self.doi,
            "item_type": self.item_type,
            "collections": self.collections,
            "tags": self.tags,
            "attachments": [
                {"key": a.key, "ext": a.ext, "filename": a.filename, "exists": a.exists}
                for a in self.attachments
            ],
            "annotations_count": len(self.annotations),
            "notes_count": len(self.notes),
            "obsidian_note": self.obsidian_note.wikilink if self.obsidian_note else None,
            "obsidian_status": self.obsidian_note.status if self.obsidian_note else None,
        }

    def detail_dict(self) -> dict[str, Any]:
        d = self.summary_dict()
        d.update(
            {
                "date": self.date,
                "date_added": self.date_added,
                "url": self.url,
                "abstract": self.abstract,
                "attachments": [a.to_dict() for a in self.attachments],
                "annotations": [a.to_dict() for a in self.annotations],
                "notes": [n.to_dict() for n in self.notes],
                "obsidian_note_info": self.obsidian_note.to_dict() if self.obsidian_note else None,
                "zotero_uri": f"zotero://select/library/items/{self.key}",
            }
        )
        return d


class ZoteroStore:
    """Strictly read-only access to Zotero SQLite (via snapshot), BibTeX, and Obsidian notes."""

    def __init__(self, config: BridgeConfig) -> None:
        self.config = config
        self._items_cache: list[ZoteroItem] | None = None
        self._db_sig: str | None = None

    def _source_signature(self, db_path: Path) -> str:
        parts: list[str] = []
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{db_path}{suffix}")
            if p.exists():
                st = p.stat()
                parts.append(f"{suffix}:{st.st_size}:{st.st_mtime_ns}")
        if self.config.bib_path and self.config.bib_path.exists():
            st = self.config.bib_path.stat()
            parts.append(f"bib:{st.st_size}:{st.st_mtime_ns}")
        return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]

    def _ensure_snapshot(self, src_db: Path, prefix: str) -> Path:
        """Copy SQLite (+ WAL/SHM if present) into cache_dir so original Zotero DB is never locked or modified."""
        if not src_db.exists():
            raise FileNotFoundError(f"Database not found: {src_db}")
        sig_parts = []
        for suffix in ("", "-wal"):
            p = Path(f"{src_db}{suffix}")
            if p.exists():
                st = p.stat()
                sig_parts.append(f"{suffix}:{st.st_size}:{st.st_mtime_ns}")
        sig = hashlib.sha1("|".join(sig_parts).encode()).hexdigest()[:12]
        snap_dir = self.config.snapshot_dir / f"{prefix}_{sig}"
        snap_db = snap_dir / src_db.name
        if not snap_db.exists():
            tmp_dir = self.config.snapshot_dir / f".tmp_{prefix}_{os.getpid()}_{sig}"
            if tmp_dir.exists():
                shutil.rmtree(tmp_dir, ignore_errors=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)
            for suffix in ("", "-wal", "-shm"):
                p = Path(f"{src_db}{suffix}")
                if p.exists():
                    shutil.copy2(p, tmp_dir / f"{src_db.name}{suffix}")
            try:
                os.replace(tmp_dir, snap_dir)
            except OSError:
                if snap_db.exists():
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                else:
                    shutil.rmtree(snap_dir, ignore_errors=True)
                    os.replace(tmp_dir, snap_dir)
            # Clean older snapshots for same prefix
            for old in self.config.snapshot_dir.glob(f"{prefix}_*"):
                if old != snap_dir and old.is_dir():
                    shutil.rmtree(old, ignore_errors=True)
        return snap_db

    def _connect_readonly_snapshot(self, src_db: Path, prefix: str) -> sqlite3.Connection:
        snap_db = self._ensure_snapshot(src_db, prefix)
        con = sqlite3.connect(str(snap_db))
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only = ON;")
        return con

    def _parse_bib_citekeys(self) -> tuple[dict[str, str], dict[str, str]]:
        """Return (att_key -> citekey, norm_title -> citekey) from Better BibTeX export."""
        att_to_ck: dict[str, str] = {}
        title_to_ck: dict[str, str] = {}
        if not self.config.bib_path or not self.config.bib_path.exists():
            return att_to_ck, title_to_ck
        raw = self.config.bib_path.read_text(encoding="utf-8", errors="ignore")
        entries = re.split(r"\n(?=@\w+\{)", raw)
        for entry in entries:
            m_head = re.match(r"@\w+\{([^,\s]+)\s*,", entry.strip())
            if not m_head:
                continue
            ck = m_head.group(1).strip()
            for att_key in re.findall(r"/storage/([A-Z0-9]{8})/", entry):
                att_to_ck[att_key] = ck
            m_title = re.search(r"^\s*title\s*=\s*\{(.+?)\}\s*,?\s*$", entry, re.MULTILINE)
            if m_title:
                t_clean = re.sub(r"[{}]", "", m_title.group(1))
                nt = _norm_title(t_clean)
                if nt:
                    title_to_ck.setdefault(nt, ck)
        return att_to_ck, title_to_ck

    def _scan_obsidian_notes(self) -> tuple[dict[str, ObsidianNoteInfo], dict[str, ObsidianNoteInfo], dict[str, ObsidianNoteInfo]]:
        """Scan Obsidian literatures/ for frontmatter links."""
        by_zkey: dict[str, ObsidianNoteInfo] = {}
        by_ck: dict[str, ObsidianNoteInfo] = {}
        by_title: dict[str, ObsidianNoteInfo] = {}
        lit_dir = self.config.literatures_dir
        if not lit_dir.exists():
            return by_zkey, by_ck, by_title
        for md in sorted(lit_dir.rglob("*.md")):
            try:
                head = md.read_text(encoding="utf-8", errors="ignore")[:3000]
            except OSError:
                continue
            fm: dict[str, str] = {}
            m = re.match(r"^---\s*\n(.*?)\n---", head, re.DOTALL)
            if m:
                for line in m.group(1).splitlines():
                    kv = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line.strip())
                    if kv:
                        val = kv.group(2).strip().strip('"').strip("'")
                        fm[kv.group(1).lower()] = val
            info = ObsidianNoteInfo(
                path=md,
                wikilink=f"[[{md.stem}]]",
                status=fm.get("status", ""),
                citekey=fm.get("citekey", ""),
                zotero_key=fm.get("zotero-key", "") or fm.get("zotero_key", ""),
                title=fm.get("title", md.stem),
            )
            if info.zotero_key:
                by_zkey[info.zotero_key] = info
            if info.citekey:
                by_ck[info.citekey] = info
            nt = _norm_title(info.title)
            if nt:
                by_title.setdefault(nt, info)
        return by_zkey, by_ck, by_title

    def _resolve_attachment_path(self, att_key: str, raw_path: str | None) -> tuple[Path | None, str]:
        if not raw_path:
            return None, ""
        if raw_path.startswith("storage:"):
            rel = raw_path[len("storage:") :]
            candidate = self.config.zotero_storage / att_key / rel
            if candidate.exists():
                return candidate, candidate.name
            att_dir = self.config.zotero_storage / att_key
            if att_dir.exists():
                files = [p for p in att_dir.iterdir() if p.is_file() and not p.name.startswith(".")]
                if len(files) == 1:
                    return files[0], files[0].name
                ext = Path(rel).suffix.lower()
                same_ext = [p for p in files if p.suffix.lower() == ext]
                if same_ext:
                    return same_ext[0], same_ext[0].name
            return candidate, Path(rel).name
        p = Path(raw_path).expanduser()
        return p, p.name

    def load_items(self, force_reload: bool = False) -> list[ZoteroItem]:
        sig = self._source_signature(self.config.zotero_db)
        if not force_reload and self._items_cache is not None and self._db_sig == sig:
            return self._items_cache

        att_to_ck, title_to_ck = self._parse_bib_citekeys()
        obs_by_zkey, obs_by_ck, obs_by_title = self._scan_obsidian_notes()

        con = self._connect_readonly_snapshot(self.config.zotero_db, "zotero")
        try:
            cur = con.cursor()
            deleted_ids = {r[0] for r in cur.execute("SELECT itemID FROM deletedItems").fetchall()}

            # Collections tree
            coll_rows = cur.execute(
                "SELECT collectionID, collectionName, parentCollectionID FROM collections"
            ).fetchall()
            coll_map = {r["collectionID"]: (r["collectionName"], r["parentCollectionID"]) for r in coll_rows}

            def coll_full_path(cid: int) -> str:
                parts: list[str] = []
                seen: set[int] = set()
                cur_id: int | None = cid
                while cur_id is not None and cur_id in coll_map and cur_id not in seen:
                    seen.add(cur_id)
                    name, parent = coll_map[cur_id]
                    parts.append(name)
                    cur_id = parent
                return "/".join(reversed(parts))

            item_collections: dict[int, list[str]] = {}
            for r in cur.execute("SELECT collectionID, itemID FROM collectionItems").fetchall():
                item_collections.setdefault(r["itemID"], []).append(coll_full_path(r["collectionID"]))

            # Tags
            item_tags: dict[int, list[str]] = {}
            for r in cur.execute(
                "SELECT it.itemID, t.name FROM itemTags it JOIN tags t ON it.tagID = t.tagID"
            ).fetchall():
                item_tags.setdefault(r["itemID"], []).append(r["name"])

            # Item types & base items
            type_map = {
                r["itemTypeID"]: r["typeName"]
                for r in cur.execute("SELECT itemTypeID, typeName FROM itemTypes").fetchall()
            }
            item_rows = cur.execute(
                "SELECT itemID, itemTypeID, key, dateAdded FROM items"
            ).fetchall()
            item_key_by_id = {r["itemID"]: r["key"] for r in item_rows}
            item_type_by_id = {r["itemID"]: type_map.get(r["itemTypeID"], "") for r in item_rows}
            item_added_by_id = {r["itemID"]: r["dateAdded"] for r in item_rows}

            # Metadata fields
            fields_by_item: dict[int, dict[str, str]] = {}
            for r in cur.execute(
                """
                SELECT d.itemID, f.fieldName, v.value
                FROM itemData d
                JOIN fields f ON d.fieldID = f.fieldID
                JOIN itemDataValues v ON d.valueID = v.valueID
                """
            ).fetchall():
                fields_by_item.setdefault(r["itemID"], {})[r["fieldName"]] = r["value"]

            # Creators
            creators_by_item: dict[int, list[str]] = {}
            for r in cur.execute(
                """
                SELECT ic.itemID, c.firstName, c.lastName, c.fieldMode
                FROM itemCreators ic
                JOIN creators c ON ic.creatorID = c.creatorID
                ORDER BY ic.itemID, ic.orderIndex
                """
            ).fetchall():
                if r["fieldMode"] == 1 or not r["firstName"]:
                    name = (r["lastName"] or "").strip()
                else:
                    first = (r["firstName"] or "").strip()
                    last = (r["lastName"] or "").strip()
                    # Keep CJK names compact without extra space if both CJK
                    if re.search(r"[\u4e00-\u9fff]", last + first):
                        name = f"{last}{first}"
                    else:
                        name = f"{last}, {first}" if last else first
                if name:
                    creators_by_item.setdefault(r["itemID"], []).append(name)

            # Attachments
            attachments_by_parent: dict[int, list[AttachmentInfo]] = {}
            att_parent_map: dict[int, int] = {}  # attachment itemID -> parent literature itemID
            standalone_attachments: list[tuple[int, AttachmentInfo]] = []
            for r in cur.execute(
                "SELECT itemID, parentItemID, contentType, path FROM itemAttachments"
            ).fetchall():
                aid = r["itemID"]
                if aid in deleted_ids:
                    continue
                akey = item_key_by_id.get(aid, "")
                resolved_path, fname = self._resolve_attachment_path(akey, r["path"])
                ext = Path(fname).suffix.lower().lstrip(".") if fname else ""
                att_info = AttachmentInfo(
                    item_id=aid,
                    key=akey,
                    filename=fname,
                    ext=ext,
                    content_type=r["contentType"] or "",
                    path=resolved_path,
                    exists=bool(resolved_path and resolved_path.exists()),
                )
                pid = r["parentItemID"]
                if pid is not None and pid not in deleted_ids:
                    attachments_by_parent.setdefault(pid, []).append(att_info)
                    att_parent_map[aid] = pid
                else:
                    standalone_attachments.append((aid, att_info))
                    att_parent_map[aid] = aid

            # Annotations (parentItemID -> attachment itemID)
            annotations_by_item: dict[int, list[AnnotationInfo]] = {}
            for r in cur.execute(
                """
                SELECT itemID, parentItemID, type, text, comment, color, pageLabel, sortIndex
                FROM itemAnnotations
                ORDER BY sortIndex
                """
            ).fetchall():
                ann_id = r["itemID"]
                if ann_id in deleted_ids:
                    continue
                att_id = r["parentItemID"]
                if att_id in deleted_ids or att_id not in att_parent_map:
                    continue
                lit_id = att_parent_map[att_id]
                annotations_by_item.setdefault(lit_id, []).append(
                    AnnotationInfo(
                        key=item_key_by_id.get(ann_id, ""),
                        attachment_key=item_key_by_id.get(att_id, ""),
                        annotation_type=r["type"] or 0,
                        page_label=r["pageLabel"] or "",
                        text=(r["text"] or "").strip(),
                        comment=(r["comment"] or "").strip(),
                        color=r["color"] or "",
                        sort_index=r["sortIndex"] or "",
                    )
                )

            # Notes
            notes_by_item: dict[int, list[NoteInfo]] = {}
            for r in cur.execute("SELECT itemID, parentItemID, note, title FROM itemNotes").fetchall():
                nid = r["itemID"]
                pid = r["parentItemID"]
                if nid in deleted_ids or pid is None or pid in deleted_ids:
                    continue
                txt = html_to_text(r["note"])
                if not txt:
                    continue
                notes_by_item.setdefault(pid, []).append(
                    NoteInfo(
                        key=item_key_by_id.get(nid, ""),
                        title=(r["title"] or "").strip(),
                        text=txt,
                    )
                )

            items: list[ZoteroItem] = []
            skip_types = {"attachment", "note", "annotation"}
            for r in item_rows:
                iid = r["itemID"]
                if iid in deleted_ids:
                    continue
                itype = item_type_by_id.get(iid, "")
                if itype in skip_types:
                    continue
                fmap = fields_by_item.get(iid, {})
                title = fmap.get("title") or fmap.get("shortTitle") or ""
                atts = attachments_by_parent.get(iid, [])
                # Resolve citekey
                ck = ""
                for a in atts:
                    if a.key in att_to_ck:
                        ck = att_to_ck[a.key]
                        break
                if not ck and title:
                    ck = title_to_ck.get(_norm_title(title), "")
                zkey = r["key"]
                obs = (
                    obs_by_zkey.get(zkey)
                    or (obs_by_ck.get(ck) if ck else None)
                    or (obs_by_title.get(_norm_title(title)) if title else None)
                )
                date_str = fmap.get("date", "")
                items.append(
                    ZoteroItem(
                        item_id=iid,
                        key=zkey,
                        item_type=itype,
                        title=title,
                        authors=creators_by_item.get(iid, []),
                        year=_extract_year(date_str),
                        date=date_str,
                        publication=fmap.get("publicationTitle")
                        or fmap.get("bookTitle")
                        or fmap.get("publisher")
                        or fmap.get("university")
                        or "",
                        doi=fmap.get("DOI", ""),
                        abstract=fmap.get("abstractNote", ""),
                        url=fmap.get("url", ""),
                        citekey=ck,
                        date_added=item_added_by_id.get(iid, ""),
                        collections=sorted(set(item_collections.get(iid, []))),
                        tags=sorted(set(item_tags.get(iid, []))),
                        attachments=atts,
                        annotations=annotations_by_item.get(iid, []),
                        notes=notes_by_item.get(iid, []),
                        obsidian_note=obs,
                    )
                )

            # Include standalone PDF/CAJ attachments (dragged into Zotero without parent metadata)
            for aid, att_info in standalone_attachments:
                if att_info.ext not in {"pdf", "caj", "epub", "html", "md"}:
                    continue
                fmap = fields_by_item.get(aid, {})
                title = fmap.get("title") or Path(att_info.filename).stem or att_info.key
                ck = att_to_ck.get(att_info.key) or title_to_ck.get(_norm_title(title), "")
                obs = (
                    obs_by_zkey.get(att_info.key)
                    or (obs_by_ck.get(ck) if ck else None)
                    or obs_by_title.get(_norm_title(title))
                )
                items.append(
                    ZoteroItem(
                        item_id=aid,
                        key=att_info.key,
                        item_type="standalone_attachment",
                        title=title,
                        citekey=ck,
                        date_added=item_added_by_id.get(aid, ""),
                        collections=sorted(set(item_collections.get(aid, []))),
                        tags=sorted(set(item_tags.get(aid, []))),
                        attachments=[att_info],
                        annotations=annotations_by_item.get(aid, []),
                        notes=notes_by_item.get(aid, []),
                        obsidian_note=obs,
                        is_standalone_attachment=True,
                    )
                )

            items.sort(key=lambda x: (x.date_added or "", x.title), reverse=True)
            self._items_cache = items
            self._db_sig = sig
            return items
        finally:
            con.close()

    def get_item(self, identifier: str) -> ZoteroItem | None:
        ident = identifier.strip()
        if not ident:
            return None
        items = self.load_items()
        # Exact match on Zotero key or citekey or attachment key
        for it in items:
            if it.key.lower() == ident.lower() or (it.citekey and it.citekey.lower() == ident.lower()):
                return it
            for a in it.attachments:
                if a.key.lower() == ident.lower():
                    return it
        # Exact title match
        nt = _norm_title(ident)
        for it in items:
            if _norm_title(it.title) == nt:
                return it
        # Substring fallback if unambiguous
        matches = [it for it in items if ident.lower() in (it.title or "").lower() or ident.lower() in (it.citekey or "").lower()]
        if len(matches) == 1:
            return matches[0]
        return None

    def list_collections(self) -> list[dict[str, Any]]:
        items = self.load_items()
        counts: dict[str, int] = {}
        for it in items:
            for c in it.collections:
                counts[c] = counts.get(c, 0) + 1
        return [
            {"collection": name, "item_count": cnt}
            for name, cnt in sorted(counts.items(), key=lambda kv: kv[0])
        ]

    def search_items(
        self,
        query: str = "",
        collection: str = "",
        author: str = "",
        tag: str = "",
        year: str = "",
        ext: str = "",
        has_obsidian_note: bool | None = None,
        has_annotations: bool | None = None,
        limit: int = 20,
    ) -> list[ZoteroItem]:
        items = self.load_items()
        tokens = [t.lower() for t in re.split(r"\s+", query.strip()) if t]
        coll_q = collection.strip().lower()
        author_q = author.strip().lower()
        tag_q = tag.strip().lower()
        year_q = year.strip()
        ext_q = ext.strip().lower().lstrip(".")

        scored: list[tuple[int, ZoteroItem]] = []
        for it in items:
            if coll_q and not any(coll_q in c.lower() for c in it.collections):
                continue
            if author_q and not any(author_q in a.lower() for a in it.authors):
                continue
            if tag_q and not any(tag_q in t.lower() for t in it.tags):
                continue
            if year_q and year_q not in (it.year or ""):
                continue
            if ext_q and not any(a.ext == ext_q for a in it.attachments):
                continue
            if has_obsidian_note is True and it.obsidian_note is None:
                continue
            if has_obsidian_note is False and it.obsidian_note is not None:
                continue
            if has_annotations is True and not it.annotations:
                continue

            score = 0
            if tokens:
                title_l = (it.title or "").lower()
                ck_l = (it.citekey or "").lower()
                authors_l = " ".join(it.authors).lower()
                pub_l = (it.publication or "").lower()
                abs_l = (it.abstract or "").lower()
                ann_l = " ".join(f"{a.text} {a.comment}" for a in it.annotations).lower()
                note_l = " ".join(n.text for n in it.notes).lower()
                file_l = " ".join(a.filename for a in it.attachments).lower()
                haystack = "\n".join([title_l, ck_l, authors_l, pub_l, abs_l, ann_l, note_l, file_l])
                if not all(tok in haystack for tok in tokens):
                    continue
                for tok in tokens:
                    if tok in title_l:
                        score += 10
                    if tok in ck_l or tok in file_l:
                        score += 6
                    if tok in authors_l:
                        score += 5
                    if tok in abs_l:
                        score += 3
                    if tok in ann_l or tok in note_l:
                        score += 2
            else:
                score = 1
            if it.obsidian_note:
                score += 1
            scored.append((score, it))

        scored.sort(key=lambda pair: (pair[0], len(pair[1].annotations), pair[1].date_added or ""), reverse=True)
        return [it for _, it in scored[:limit]]

    def search_zotero_fulltext_db(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Query Zotero's built-in fulltext.sqlite (read-only snapshot) for matching attachment itemIDs."""
        q = query.strip()
        if not q or not self.config.fulltext_db.exists():
            return []
        con = self._connect_readonly_snapshot(self.config.fulltext_db, "fulltext")
        try:
            cur = con.cursor()
            # Use FTS5 MATCH on both CJK and general tables; quote phrase for safety
            safe_q = '"' + q.replace('"', '""') + '"'
            matched_ids: list[int] = []
            for table in ("fulltextContentCJK", "fulltextContent"):
                try:
                    rows = cur.execute(
                        f"SELECT rowid FROM {table} WHERE {table} MATCH ? LIMIT ?",
                        (safe_q, limit * 2),
                    ).fetchall()
                    for r in rows:
                        if r[0] not in matched_ids:
                            matched_ids.append(r[0])
                except sqlite3.OperationalError:
                    continue
        finally:
            con.close()

        if not matched_ids:
            return []
        items = self.load_items()
        by_att_id: dict[int, tuple[ZoteroItem, AttachmentInfo]] = {}
        for it in items:
            for a in it.attachments:
                by_att_id[a.item_id] = (it, a)
        results: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for aid in matched_ids:
            pair = by_att_id.get(aid)
            if not pair:
                continue
            it, att = pair
            if it.key in seen_keys:
                continue
            seen_keys.add(it.key)
            results.append(
                {
                    "key": it.key,
                    "citekey": it.citekey,
                    "title": it.title,
                    "authors": it.authors,
                    "year": it.year,
                    "attachment_key": att.key,
                    "filename": att.filename,
                    "obsidian_note": it.obsidian_note.wikilink if it.obsidian_note else None,
                    "source": "zotero_fulltext_index",
                }
            )
            if len(results) >= limit:
                break
        return results

    def library_stats(self) -> dict[str, Any]:
        items = self.load_items()
        ext_counts: dict[str, int] = {}
        total_atts = 0
        missing_atts = 0
        with_obs = 0
        total_anns = 0
        total_notes = 0
        standalone = 0
        for it in items:
            if it.obsidian_note:
                with_obs += 1
            if it.is_standalone_attachment:
                standalone += 1
            total_anns += len(it.annotations)
            total_notes += len(it.notes)
            for a in it.attachments:
                total_atts += 1
                if not a.exists:
                    missing_atts += 1
                ext_counts[a.ext or "unknown"] = ext_counts.get(a.ext or "unknown", 0) + 1
        cached_pages_files = list(self.config.pages_cache_dir.glob("*.json"))
        cached_md_files = list(self.config.markdown_cache_dir.glob("*.md"))
        return {
            "total_items": len(items),
            "standalone_attachments": standalone,
            "total_attachments": total_atts,
            "missing_attachments": missing_atts,
            "attachment_types": ext_counts,
            "total_zotero_annotations": total_anns,
            "total_zotero_notes": total_notes,
            "obsidian_linked_notes": with_obs,
            "cached_fulltext_items": len(cached_pages_files),
            "cached_markdown_files": len(cached_md_files),
            "cache_dir": str(self.config.cache_dir),
        }
