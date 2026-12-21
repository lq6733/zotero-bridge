from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import pymupdf

from zotero_bridge.config import BridgeConfig
from zotero_bridge.extractor import DocumentExtractor
from zotero_bridge.screening import render_screening_markdown, screen_exports
from zotero_bridge.store import ZoteroStore


def _build_mock_env(root: Path) -> tuple[BridgeConfig, Path]:
    zdir = root / "Zotero"
    storage = zdir / "storage"
    obs = root / "obsidian"
    lits = obs / "literatures"
    cache = root / "cache"
    for d in (storage / "ATTKEY01", storage / "ATTKEY02", lits, cache):
        d.mkdir(parents=True, exist_ok=True)

    # Create a real 2-page text PDF
    pdf_path = storage / "ATTKEY01" / "sample_paper.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Page 1: Chinese linguistics syntax and prosody analysis.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Page 2: Paratactic clause boundary statistics p=0.001.")
    doc.save(str(pdf_path))
    doc.close()

    # Create a fake .caj that starts with %PDF- magic bytes (tests isolated copy + conversion)
    caj_path = storage / "ATTKEY02" / "sample_cnki.caj"
    caj_path.write_bytes(pdf_path.read_bytes())

    # Create minimal Zotero SQLite schema with 2 items, 2 attachments, 1 annotation, 1 note, 1 collection
    db_path = zdir / "zotero.sqlite"
    con = sqlite3.connect(str(db_path))
    cur = con.cursor()
    cur.executescript(
        """
        CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT);
        CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, dateAdded TEXT, key TEXT);
        CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
        CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
        CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
        CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
        CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INTEGER);
        CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, orderIndex INTEGER);
        CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, contentType TEXT, path TEXT);
        CREATE TABLE itemAnnotations (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, type INTEGER, text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT);
        CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, note TEXT, title TEXT);
        CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER);
        CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
        CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);

        INSERT INTO itemTypes VALUES (1, 'journalArticle'), (2, 'attachment'), (3, 'annotation'), (4, 'note');
        INSERT INTO items VALUES
            (10, 1, '2026-01-01', 'ITEM0001'),
            (11, 2, '2026-01-01', 'ATTKEY01'),
            (12, 3, '2026-01-02', 'ANN00001'),
            (13, 4, '2026-01-02', 'NOTE0001'),
            (20, 1, '2026-01-03', 'ITEM0002'),
            (21, 2, '2026-01-03', 'ATTKEY02');
        INSERT INTO fields VALUES (1, 'title'), (2, 'date'), (3, 'publicationTitle'), (4, 'DOI'), (5, 'abstractNote');
        INSERT INTO itemDataValues VALUES
            (1, '汉语口语韵律停顿研究示例'),
            (2, '2024'),
            (3, '中国语文'),
            (4, '10.1000/sample.001'),
            (5, '基于语料库考察口语停顿边界与句法结构的关系。'),
            (6, '知网CAJ文献解析测试示例');
        INSERT INTO itemData VALUES
            (10, 1, 1), (10, 2, 2), (10, 3, 3), (10, 4, 4), (10, 5, 5),
            (20, 1, 6), (20, 2, 2);
        INSERT INTO creators VALUES (1, '', '张三', 1), (2, '', '李四', 1);
        INSERT INTO itemCreators VALUES (10, 1, 0), (20, 2, 0);
        INSERT INTO itemAttachments VALUES
            (11, 10, 'application/pdf', 'storage:sample_paper.pdf'),
            (21, 20, 'application/octet-stream', 'storage:sample_cnki.caj');
        INSERT INTO itemAnnotations VALUES
            (12, 11, 1, '停顿时长显著区分句段边界', '关键方法证据', '#ffd400', '2', '00002|000001');
        INSERT INTO itemNotes VALUES
            (13, 10, '<p>这是一条测试笔记</p>', '读后感');
        INSERT INTO collections VALUES (1, '语料库研究', NULL), (2, '韵律停顿', 1);
        INSERT INTO collectionItems VALUES (2, 10);
        INSERT INTO tags VALUES (1, '核心精读');
        INSERT INTO itemTags VALUES (10, 1);
        """
    )
    con.commit()
    con.close()

    # Better BibTeX file
    bib_path = obs / "zotero_library.bib"
    bib_path.write_text(
        "@article{zhangsan2024,\n"
        "  title = {汉语口语韵律停顿研究示例},\n"
        f"  file = {{{pdf_path}}}\n"
        "}\n",
        encoding="utf-8",
    )

    # Obsidian literature note
    (lits / "zhangsan2024.md").write_text(
        "---\ntitle: 汉语口语韵律停顿研究示例\ncitekey: zhangsan2024\nzotero-key: ITEM0001\nstatus: 已读\n---\n# 笔记\n",
        encoding="utf-8",
    )

    cfg = BridgeConfig(
        zotero_dir=zdir,
        obsidian_vault=obs,
        bib_path=bib_path,
        caj2pdf_dir=None,
        cache_dir=cache,
    )
    cfg.ensure_cache_dirs()
    return cfg, storage


class ZoteroBridgeTest(unittest.TestCase):
    def test_store_extractor_and_screening(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg, storage = _build_mock_env(root)
            store = ZoteroStore(cfg)

            # 1. Library stats & collections
            stats = store.library_stats()
            self.assertEqual(stats["total_items"], 2)
            self.assertEqual(stats["total_zotero_annotations"], 1)
            self.assertEqual(stats["obsidian_linked_notes"], 1)

            colls = store.list_collections()
            self.assertEqual(colls[0]["collection"], "语料库研究/韵律停顿")

            # 2. Search & item detail with citekey + Obsidian + highlights
            hits = store.search_items(query="停顿", collection="语料库")
            self.assertEqual(len(hits), 1)
            it = store.get_item("zhangsan2024")
            self.assertIsNotNone(it)
            assert it is not None
            self.assertEqual(it.key, "ITEM0001")
            self.assertEqual(it.obsidian_note.wikilink, "[[zhangsan2024]]")
            self.assertEqual(it.annotations[0].comment, "关键方法证据")

            # 3. Extract PDF & isolated CAJ conversion (original storage untouched)
            ext = DocumentExtractor(cfg)
            res_pdf = ext.extract(it, start_page=1, end_page=2)
            self.assertEqual(res_pdf.total_pages, 2)
            self.assertIn("Paratactic clause boundary", res_pdf.render_markdown())

            in_item = ext.search_in_pages(it, "p=0.001")
            self.assertEqual(in_item["fulltext_hits"][0]["page"], 2)

            it_caj = store.get_item("ITEM0002")
            assert it_caj is not None
            res_caj = ext.extract(it_caj, start_page=1, end_page=1)
            self.assertEqual(res_caj.total_pages, 2)
            self.assertEqual(list((storage / "ATTKEY02").iterdir()), [storage / "ATTKEY02" / "sample_cnki.caj"])

            # 4. Multi-format CNKI screening (RefWorks + RIS + CSV) & Zotero dedup
            export_dir = root / "exports"
            export_dir.mkdir()
            (export_dir / "batch1.txt").write_text(
                "RT Journal Article\nA1 张三;\nT1 汉语口语韵律停顿研究示例\nJF 中国语文\nYR 2024\nAB 已在本地库。\n\n"
                "RT Journal Article\nA1 王五;\nT1 新的核心期刊论文测试\nJF 当代语言学\nYR 2025\nAB 探讨句法边界与停顿。\n",
                encoding="utf-8-sig",
            )
            (export_dir / "batch2.ris").write_text(
                "TY  - JOUR\nTI  - 新的核心期刊论文测试\nAU  - 王五\nJO  - 当代语言学\nPY  - 2025\nAB  - 短摘要\nER  -\n"
                "TY  - THES\nTI  - 某高校博士论文示例\nAU  - 赵六\nPB  - 示例大学\nPY  - 2023\nAB  - 讨论翻译策略。\nER  -\n",
                encoding="utf-8",
            )
            (export_dir / "batch3.csv").write_text(
                "题名,作者,文献来源,发表时间,被引,摘要\n自定义期刊论文测试,周七,自定义顶刊,2026-01-01,15,测试自定义核心期刊表。\n",
                encoding="utf-8-sig",
            )
            custom_j = root / "journals.json"
            custom_j.write_text(json.dumps({"T1_top": ["自定义顶刊"]}, ensure_ascii=False), encoding="utf-8")

            res_screen = screen_exports(
                cfg,
                store,
                export_dir,
                only_missing=True,
                core_only=True,
                exclude_keywords="翻译策略",
                journals_path=custom_j,
            )
            self.assertEqual(res_screen["summary"]["total_raw_records"], 5)
            self.assertEqual(res_screen["summary"]["unique_records"], 4)
            self.assertEqual(res_screen["summary"]["already_in_zotero"], 1)
            self.assertEqual(res_screen["summary"]["matched_after_filters"], 2)
            md = render_screening_markdown(res_screen)
            self.assertIn("自定义期刊论文测试", md)
            self.assertIn("新的核心期刊论文测试", md)
            self.assertNotIn("某高校博士论文示例", md)

    def test_mcp_schemas_gemini_compatible(self) -> None:
        import asyncio
        from zotero_bridge.mcp_server import mcp

        forbidden_keys = {"anyOf", "oneOf", "allOf", "$defs", "$ref", "default", "title", "additionalProperties"}
        allowed_types = {"string", "integer", "number", "boolean", "array", "object"}

        def _walk(node: object, tool_name: str) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    self.assertNotIn(k, forbidden_keys, f"{tool_name} contains Gemini-incompatible key '{k}'")
                    if k == "type":
                        self.assertIn(v, allowed_types, f"{tool_name} has invalid type '{v}'")
                    _walk(v, tool_name)
            elif isinstance(node, list):
                for item in node:
                    _walk(item, tool_name)

        tools = asyncio.run(mcp.list_tools())
        self.assertEqual(len(tools), 8)
        for t in tools:
            schema = t.inputSchema
            self.assertEqual(schema.get("type"), "object")
            props = schema.get("properties")
            self.assertIsInstance(props, dict)
            self.assertGreater(len(props), 0, f"{t.name} should not have empty properties for Gemini compatibility")
            for pname, pspec in props.items():
                self.assertIn("description", pspec, f"{t.name}.{pname} missing description")
            _walk(schema, t.name)


if __name__ == "__main__":
    unittest.main()
