"""Unit tests for zotero-margin-export v1.1.0 (stdlib core + optional PyMuPDF smoke tests)."""

from __future__ import annotations

import importlib.util
import shutil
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
        self.assertEqual(mod.darken((1.0, 0.5, 0.0), 0.5), (0.5, 0.25, 0.0))

    def test_sanitize_strips_non_bmp_emoji(self) -> None:
        self.assertEqual(mod.sanitize_text("ABC🔤DEF学习。"), "ABCDEF学习。")

    def test_zotero_rect_to_top_left(self) -> None:
        self.assertEqual(mod.zotero_rect_to_top_left([100, 200, 150, 260], 792), (100.0, 532.0, 150.0, 592.0))

    def test_wrap_lines_kinsoku_keeps_period_with_prev_line(self) -> None:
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

    def test_filter_annotations_by_color_and_tag(self) -> None:
        anns = [
            {"key": "A", "color": "#ffd400", "tags": ["复习"]},
            {"key": "B", "color": "#ff6666", "tags": ["重点", "公式"]},
            {"key": "C", "color": "#2ea8e5", "tags": []},
        ]
        self.assertEqual([a["key"] for a in mod.filter_annotations(anns, colors=["red"])], ["B"])
        self.assertEqual([a["key"] for a in mod.filter_annotations(anns, colors=["yellow", "#2ea8e5"])], ["A", "C"])
        self.assertEqual([a["key"] for a in mod.filter_annotations(anns, tags=["重点"])], ["B"])
        self.assertEqual([a["key"] for a in mod.filter_annotations(anns, colors=["red"], tags=["复习"])], [])

    def test_export_signature_changes_on_edit(self) -> None:
        anns1 = [{"key": "A", "type": 2, "date_modified": "2027-01-01 00:00:00", "comment": "hi", "tags": []}]
        anns2 = [{"key": "A", "type": 2, "date_modified": "2027-01-01 00:01:00", "comment": "hi!", "tags": []}]
        s1 = mod.compute_export_signature(anns1, {"margin_width": 270})
        s2 = mod.compute_export_signature(anns1, {"margin_width": 270})
        s3 = mod.compute_export_signature(anns2, {"margin_width": 270})
        self.assertEqual(s1, s2)
        self.assertNotEqual(s1, s3)

    def test_build_notes_markdown_with_backlinks(self) -> None:
        md = mod.build_notes_markdown(
            title="Demo Paper",
            attachment_key="ATTACH01",
            source_pdf="F:/ZoteroData/storage/ATTACH01/demo.pdf",
            annotations=[
                {"type": 1, "page_index": 0, "color": "#ffd400", "quote": "key sentence", "comment": "nice", "tags": ["重点"]},
                {"type": 3, "page_index": 2, "color": "#2ea8e5", "quote": "", "comment": "Fig 2 check", "tags": []},
            ],
        )
        self.assertIn("zotero://open-pdf/library/items/ATTACH01?page=1", md)
        self.assertIn("zotero://open-pdf/library/items/ATTACH01?page=3", md)
        self.assertIn("`#重点`", md)
        self.assertIn("> key sentence", md)
        self.assertIn("区域框", md)


class TestSyntheticSqlite(unittest.TestCase):
    def _build_db(self, db_path: Path) -> None:
        con = sqlite3.connect(db_path)
        con.executescript(
            """
            CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT, dateModified TEXT);
            CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
            CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
            CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
            CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER);
            CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INTEGER, key TEXT);
            CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER);
            CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER);
            CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, path TEXT, contentType TEXT, linkMode INTEGER);
            CREATE TABLE itemAnnotations (
                itemID INTEGER PRIMARY KEY, parentItemID INTEGER, type INTEGER,
                text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT, position TEXT
            );

            INSERT INTO fields VALUES (1, 'title');
            INSERT INTO itemDataValues VALUES (10, 'Demo Paper Title');
            INSERT INTO items VALUES
                (1, 'PARENT01', '2027-01-01'),
                (2, 'ATTACH01', '2027-01-01'),
                (3, 'ANNOT001', '2027-01-01'),
                (4, 'ANNOT002', '2027-01-02'),
                (5, 'ANNOT003', '2027-01-03');
            INSERT INTO itemData VALUES (1, 1, 10);
            INSERT INTO collections VALUES (10, 'RootCol', NULL, 'COLROOT1'), (11, 'SubCol', 10, 'COLSUB01');
            INSERT INTO collectionItems VALUES (11, 1);
            INSERT INTO tags VALUES (1, '重点');
            INSERT INTO itemTags VALUES (4, 1);
            INSERT INTO itemAttachments VALUES (2, 1, 'storage:demo.pdf', 'application/pdf', 0);
            INSERT INTO itemAnnotations VALUES
                (3, 2, 1, 'highlighted phrase', NULL, '#ffd400', '1', '00000|0001', '{"pageIndex":0,"rects":[[50,700,150,715]]}'),
                (4, 2, 2, NULL, 'Check equation (3)', '#ff6666', '1', '00000|0002', '{"pageIndex":0,"rects":[[160,600,182,622]]}'),
                (5, 2, 3, NULL, 'Important figure', '#2ea8e5', '1', '00000|0003', '{"pageIndex":0,"rects":[[50,400,200,520]]}');
            """
        )
        con.commit()
        con.close()

    def test_list_load_tags_and_area_type(self) -> None:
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
                self.assertEqual(rows[0]["types"], [1, 2, 3])

                anns = mod.load_annotations(snap, "ATTACH01")
                self.assertEqual(len(anns), 3)
                self.assertEqual(anns[1]["tags"], ["重点"])
                self.assertEqual(anns[2]["type"], 3)
            finally:
                shutil.rmtree(snap.parent, ignore_errors=True)


class TestOptionalPyMuPDFRender(unittest.TestCase):
    def test_toc_area_rotation_and_two_column_dense_sidebar(self) -> None:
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
            p1.insert_text((72, 120), "Synthetic v1.1.0 test page.", fontsize=12)
            doc.new_page(width=612, height=792)
            doc.new_page(width=612, height=400)  # Short page to trigger 2-column dense sidebar easily
            doc.save(src)
            doc.close()

            anns = [
                {"key": "H1", "type": 1, "quote": "test", "comment": "", "color": "#ffd400", "tags": [], "page_index": 0, "rects": [[100, 668, 170, 682]]},
                {"key": "U1", "type": 5, "quote": "page", "comment": "", "color": "#2ea8e5", "tags": [], "page_index": 0, "rects": [[175, 668, 220, 682]]},
                {"key": "A1", "type": 3, "quote": "", "comment": "区域框附带说明。", "color": "#5fb236", "tags": ["图"], "page_index": 0, "rects": [[80, 480, 260, 600]]},
                {"key": "T1", "type": 6, "quote": "", "comment": "旋转 90° 文字示例", "color": "#ff6666", "tags": [], "page_index": 0, "rects": [[520, 500, 560, 660]], "font_size": 10, "rotation": 90},
            ]
            # Add 10 long sticky notes on short page 3 (index 2) to guarantee 2-column auto expansion
            for i in range(10):
                anns.append(
                    {
                        "key": f"N{i}",
                        "type": 2,
                        "quote": "",
                        "comment": f"第 {i + 1} 条密集便签测试：当单页便签非常多且文字较长时自动展开为双列右栏避免字号过小。",
                        "color": "#ffd400",
                        "tags": ["密集"] if i == 0 else [],
                        "page_index": 2,
                        "rects": [[80 + (i % 5) * 80, 340 - (i // 5) * 140, 100 + (i % 5) * 80, 360 - (i // 5) * 140]],
                    }
                )

            meta = mod.render_annotated_pdf(src, out, anns, margin_width=250.0, add_toc=True)
            self.assertEqual(meta["pages"], 3)
            self.assertEqual(meta["toc_entries"], 2)
            self.assertIn(1, meta["sidebar_pages"])
            self.assertIn(3, meta["two_column_pages"])

            rendered = pymupdf.open(out)
            try:
                toc = rendered.get_toc()
                self.assertEqual(len(toc), 2)
                # Page 3 (2-col) should be wider than Page 1 (1-col), which is wider than Page 2 (no sidebar)
                self.assertGreater(rendered[2].rect.width, rendered[0].rect.width)
                self.assertGreater(rendered[0].rect.width, rendered[1].rect.width)
            finally:
                rendered.close()


if __name__ == "__main__":
    unittest.main()
