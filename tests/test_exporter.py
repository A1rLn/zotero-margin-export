"""Unit tests for zotero-margin-export (stdlib-only core tests + optional PyMuPDF smoke test)."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "export_zotero_annotations.py"

spec = importlib.util.spec_from_file_location("export_zotero_annotations", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules["export_zotero_annotations"] = mod
spec.loader.exec_module(mod)


class TestPureUtilities(unittest.TestCase):
    def test_hex_to_rgb_and_fallback(self) -> None:
        r, g, b = mod.hex_to_rgb("#ffd400")
        self.assertAlmostEqual(r, 1.0, places=3)
        self.assertAlmostEqual(g, 212 / 255.0, places=3)
        self.assertAlmostEqual(b, 0.0, places=3)
        self.assertEqual(mod.hex_to_rgb("bad"), (0.92, 0.70, 0.03))
        self.assertEqual(mod.hex_to_rgb(None), (0.92, 0.70, 0.03))

    def test_darken_bounds(self) -> None:
        d = mod.darken((1.0, 0.5, 0.0), 0.5)
        self.assertEqual(d, (0.5, 0.25, 0.0))

    def test_sanitize_strips_non_bmp_emoji(self) -> None:
        self.assertEqual(mod.sanitize_text("ABC🔤DEF学习。"), "ABCDEF学习。")

    def test_zotero_rect_to_top_left(self) -> None:
        rect = mod.zotero_rect_to_top_left([100, 200, 150, 260], 792)
        self.assertEqual(rect, (100.0, 532.0, 150.0, 592.0))

    def test_wrap_lines_kinsoku_keeps_period_with_prev_line(self) -> None:
        # Each char has width 10; max_width=50 fits 5 chars, so 6th char '。' should stay on line 1.
        lines = mod.wrap_lines_with_measure("深度估计法。", lambda s: len(s) * 10.0, 50.0)
        self.assertEqual(lines, ["深度估计法。"])

    def test_parse_page_expr(self) -> None:
        self.assertEqual(mod.parse_page_expr("1,3-4", 6), [0, 2, 3])
        self.assertEqual(mod.parse_page_expr("all", 3), [0, 1, 2])
        self.assertEqual(mod.parse_page_expr("6-4, 99", 5), [3, 4])

    def test_parse_zotero_prefs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            prefs = Path(td) / "prefs.js"
            prefs.write_text(
                'user_pref("extensions.zotero.dataDir", "D:\\\\MyZotero");\n'
                'user_pref("extensions.zotero.baseAttachmentPath", "D:\\\\Papers");\n',
                encoding="utf-8",
            )
            parsed = mod.parse_zotero_prefs(prefs)
            self.assertEqual(parsed["extensions.zotero.dataDir"], r"D:\MyZotero")
            self.assertEqual(parsed["extensions.zotero.baseAttachmentPath"], r"D:\Papers")

    def test_slugify_filename(self) -> None:
        self.assertEqual(mod.slugify_filename('NeRSP: Sparse/3D? "Test"'), "NeRSP_Sparse_3D_Test")


class TestSyntheticSqlite(unittest.TestCase):
    def _build_db(self, db_path: Path) -> None:
        con = sqlite3.connect(db_path)
        con.executescript(
            """
            CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT);
            CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
            CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
            CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
            CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
            CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER, key TEXT);
            CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
            CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, path TEXT, contentType TEXT, linkMode INTEGER);
            CREATE TABLE itemAnnotations (
                itemID INTEGER PRIMARY KEY, parentItemID INTEGER, type INTEGER,
                text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT, position TEXT
            );

            INSERT INTO fields VALUES (1, 'title');
            INSERT INTO itemDataValues VALUES (10, 'Demo Paper Title');
            INSERT INTO items VALUES (1, 'PARENT01'), (2, 'ATTACH01'), (3, 'ANNOT001'), (4, 'ANNOT002');
            INSERT INTO itemData VALUES (1, 1, 10);
            INSERT INTO collections VALUES (10, 'RootCol', NULL, 'COLROOT1'), (11, 'SubCol', 10, 'COLSUB01');
            INSERT INTO collectionItems VALUES (11, 1);
            INSERT INTO itemAttachments VALUES (2, 1, 'storage:demo.pdf', 'application/pdf', 0);
            INSERT INTO itemAnnotations VALUES
                (3, 2, 1, 'highlighted phrase', NULL, '#ffd400', '1', '00000|0001', '{"pageIndex":0,"rects":[[50,700,150,715]]}'),
                (4, 2, 2, NULL, 'Check equation (3)', '#ffd400', '1', '00000|0002', '{"pageIndex":0,"rects":[[160,600,182,622]]}');
            """
        )
        con.commit()
        con.close()

    def test_list_and_load_annotations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "zotero.sqlite"
            self._build_db(db)
            storage = root / "storage"
            (storage / "ATTACH01").mkdir(parents=True)
            (storage / "ATTACH01" / "demo.pdf").write_bytes(b"%PDF-1.4")

            snap = mod.snapshot_db(db)
            try:
                rows = mod.list_annotated_attachments(snap, storage, collection_filter="SubCol")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["attachment_key"], "ATTACH01")
                self.assertEqual(rows[0]["collections"], ["RootCol / SubCol"])
                self.assertTrue(rows[0]["pdf_exists"])

                anns = mod.load_annotations(snap, "ATTACH01")
                self.assertEqual(len(anns), 2)
                self.assertEqual([a["type"] for a in anns], [1, 2])
            finally:
                import shutil
                shutil.rmtree(snap.parent, ignore_errors=True)


class TestOptionalPyMuPDFRender(unittest.TestCase):
    def test_render_end_to_end_if_available(self) -> None:
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PyMuPDF not installed in this environment")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "src.pdf"
            out = root / "out.pdf"
            doc = pymupdf.open()
            p1 = doc.new_page(width=612, height=792)
            p1.insert_text((72, 120), "Hello synthetic demo paper.", fontsize=12)
            doc.new_page(width=612, height=792)
            doc.save(src)
            doc.close()

            anns = [
                {"key": "H1", "type": 1, "quote": "synthetic", "comment": "", "color": "#ffd400", "page_index": 0, "rects": [[100, 668, 170, 682]]},
                {"key": "U1", "type": 5, "quote": "demo", "comment": "", "color": "#2ea8e5", "page_index": 0, "rects": [[175, 668, 220, 682]]},
                {"key": "T1", "type": 6, "quote": "", "comment": "原地红字批注示例。", "color": "#ff6666", "page_index": 0, "rects": [[360, 620, 520, 685]], "font_size": 10},
                {"key": "N1", "type": 2, "quote": "", "comment": "侧边栏便签测试。", "color": "#ffd400", "page_index": 0, "rects": [[240, 580, 262, 602]]},
            ]
            meta = mod.render_annotated_pdf(src, out, anns, margin_width=240.0)
            self.assertEqual(meta["pages"], 2)
            self.assertEqual(meta["sidebar_pages"], [1])
            self.assertEqual(meta["total_cards"], 1)

            rendered = pymupdf.open(out)
            try:
                self.assertGreater(rendered[0].rect.width, rendered[1].rect.width)
            finally:
                rendered.close()


if __name__ == "__main__":
    unittest.main()
