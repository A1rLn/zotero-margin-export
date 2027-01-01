#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "PyMuPDF>=1.24.0",
# ]
# ///
"""Export Zotero PDF annotations into standalone PDFs without modifying Zotero data.

Default rendering layout:
  - Highlight (type=1): rendered in place on the original text.
  - Underline (type=5): rendered in place beneath the original text.
  - Free-text / Add Text (type=6): rendered in place at its original box, size, and color.
  - Ink drawing (type=4): rendered in place with original strokes.
  - Sticky Note (type=2): expanded into an auto-widened right-margin sidebar with
    numbered anchor pins, soft elbow connectors, and collision-free callout cards.

Reads a temporary read-only snapshot of zotero.sqlite so it is safe while Zotero is running.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

TYPE_LABELS = {
    1: "高亮",
    2: "便签",
    4: "手绘",
    5: "下划线",
    6: "文字",
}

_NO_LINE_START = set("，。；：！？、）】》」』”’.,;:!?)")
_PREF_RE = re.compile(r'user_pref\(\s*"([^"]+)"\s*,\s*"((?:\\.|[^"\\])*)"\s*\)\s*;')


# ---------------------------------------------------------------------------
# Pure-stdlib utilities (unit-testable without PyMuPDF)
# ---------------------------------------------------------------------------


def hex_to_rgb(hex_color: str | None) -> tuple[float, float, float]:
    if not hex_color or not isinstance(hex_color, str):
        return (0.92, 0.70, 0.03)
    s = hex_color.strip()
    if not s.startswith("#") or len(s) != 7:
        return (0.92, 0.70, 0.03)
    h = s[1:]
    try:
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    except ValueError:
        return (0.92, 0.70, 0.03)


def darken(rgb: tuple[float, float, float], factor: float = 0.72) -> tuple[float, float, float]:
    return (
        max(0.0, min(1.0, rgb[0] * factor)),
        max(0.0, min(1.0, rgb[1] * factor)),
        max(0.0, min(1.0, rgb[2] * factor)),
    )


def sanitize_text(text: str) -> str:
    """Strip non-BMP emoji/OCR symbols unsupported by common CJK TTF fonts."""
    return "".join(ch for ch in text if ord(ch) <= 0xFFFF).strip()


def zotero_rect_to_top_left(
    rect: list[float] | tuple[float, float, float, float],
    page_height: float,
) -> tuple[float, float, float, float]:
    """Convert Zotero bottom-left PDF user-space rect to top-left PyMuPDF rect."""
    x0, y0, x1, y1 = rect
    return (float(x0), float(page_height - y1), float(x1), float(page_height - y0))


def wrap_lines_with_measure(
    text: str,
    measure_fn: Any,
    max_width: float,
) -> list[str]:
    """Character-aware line wrapper with CJK/English no-line-start punctuation rule."""
    cleaned = sanitize_text(text)
    if not cleaned:
        return []
    lines: list[str] = []
    for raw_para in cleaned.splitlines():
        if not raw_para.strip():
            lines.append("")
            continue
        cur = ""
        for ch in raw_para:
            cand = cur + ch
            if measure_fn(cand) <= max_width or not cur or ch in _NO_LINE_START:
                cur = cand
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines or [""]


def parse_zotero_prefs(prefs_path: Path) -> dict[str, str]:
    """Extract string preferences from a Zotero profile prefs.js file."""
    out: dict[str, str] = {}
    if not prefs_path.exists():
        return out
    try:
        raw = prefs_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for m in _PREF_RE.finditer(raw):
        key = m.group(1)
        val = m.group(2).replace("\\\\", "\\").replace('\\"', '"')
        out[key] = val
    return out


def _profile_roots() -> list[Path]:
    home = Path.home()
    roots: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(Path(appdata) / "Zotero" / "Zotero" / "Profiles")
    roots.append(home / "Library" / "Application Support" / "Zotero" / "Profiles")
    roots.append(home / ".zotero" / "zotero")
    return roots


def discover_zotero_prefs() -> dict[str, str]:
    """Read preferences from the newest Zotero profile prefs.js found on this machine."""
    candidates: list[Path] = []
    for root in _profile_roots():
        if root.is_dir():
            candidates.extend(root.glob("*/prefs.js"))
    if not candidates:
        return {}
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return parse_zotero_prefs(candidates[0])


def detect_zotero_data_dir(explicit: str | None = None) -> tuple[Path, str | None]:
    """Return (zotero_data_dir, linked_attachment_base_dir)."""
    prefs = discover_zotero_prefs()
    base_attach = prefs.get("extensions.zotero.baseAttachmentPath") or None

    if explicit:
        return Path(explicit).expanduser().resolve(), base_attach

    env_dir = os.environ.get("ZOTERO_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve(), base_attach

    pref_dir = prefs.get("extensions.zotero.dataDir", "").strip()
    if pref_dir and (Path(pref_dir) / "zotero.sqlite").exists():
        return Path(pref_dir).resolve(), base_attach

    fallback = Path.home() / "Zotero"
    return fallback, base_attach


def detect_cjk_fonts(
    explicit_regular: str | None = None,
    explicit_bold: str | None = None,
) -> tuple[str | None, str | None]:
    """Locate regular and bold CJK TTF/TTC font paths across Windows, macOS, and Linux."""
    if explicit_regular and Path(explicit_regular).exists():
        bold = explicit_bold if (explicit_bold and Path(explicit_bold).exists()) else explicit_regular
        return explicit_regular, bold

    win_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    pairs: list[tuple[Path, Path]] = [
        # Windows
        (win_dir / "msyh.ttc", win_dir / "msyhbd.ttc"),
        (win_dir / "simhei.ttf", win_dir / "simhei.ttf"),
        (win_dir / "simsun.ttc", win_dir / "simhei.ttf"),
        # macOS
        (Path("/System/Library/Fonts/PingFang.ttc"), Path("/System/Library/Fonts/PingFang.ttc")),
        (Path("/System/Library/Fonts/Hiragino Sans GB.ttc"), Path("/System/Library/Fonts/Hiragino Sans GB.ttc")),
        (Path("/System/Library/Fonts/STHeiti Light.ttc"), Path("/System/Library/Fonts/STHeiti Medium.ttc")),
        (Path("/Library/Fonts/Arial Unicode.ttf"), Path("/Library/Fonts/Arial Unicode.ttf")),
        # Linux
        (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")),
        (Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"), Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc")),
        (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")),
        (Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"), Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf")),
    ]
    for reg, bld in pairs:
        if reg.exists():
            return str(reg), str(bld if bld.exists() else reg)
    return None, None


def parse_page_expr(expr: str, total_pages: int) -> list[int]:
    """Parse 1-based page expression like '1,2,4-6' or 'all' into sorted 0-based indices."""
    s = expr.strip().lower()
    if s in ("all", "*"):
        return list(range(total_pages))
    pages: set[int] = set()
    for part in s.split(","):
        tok = part.strip()
        if not tok:
            continue
        if "-" in tok:
            a_s, b_s = tok.split("-", 1)
            a, b = int(a_s.strip()), int(b_s.strip())
            if a > b:
                a, b = b, a
            for p in range(max(1, a), min(total_pages, b) + 1):
                pages.add(p - 1)
        else:
            p = int(tok)
            if 1 <= p <= total_pages:
                pages.add(p - 1)
    return sorted(pages)


def slugify_filename(text: str, max_len: int = 64) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", text)
    cleaned = re.sub(r"[\s_]+", "_", cleaned).strip(" ._")
    return cleaned[:max_len].strip(" ._") or "annotated_paper"


# ---------------------------------------------------------------------------
# Read-only Zotero SQLite helpers
# ---------------------------------------------------------------------------


def snapshot_db(live_db: Path) -> Path:
    if not live_db.exists():
        raise FileNotFoundError(f"Zotero database not found: {live_db}")
    tmp_dir = Path(tempfile.mkdtemp(prefix="zotero_ro_"))
    dst = tmp_dir / "zotero.sqlite"
    shutil.copy2(live_db, dst)
    for suffix in ("-wal", "-shm", "-journal"):
        side = Path(str(live_db) + suffix)
        if side.exists():
            shutil.copy2(side, Path(str(dst) + suffix))
    return dst


def _open_ro(db_copy: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_copy}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _get_item_title_map(con: sqlite3.Connection) -> dict[int, str]:
    rows = con.execute(
        """
        SELECT id.itemID, idv.value AS title
        FROM itemData id
        JOIN fields f ON id.fieldID = f.fieldID
        JOIN itemDataValues idv ON id.valueID = idv.valueID
        WHERE f.fieldName = 'title'
        """
    ).fetchall()
    return {int(r["itemID"]): str(r["title"]) for r in rows}


def _get_collection_paths(con: sqlite3.Connection) -> tuple[dict[int, str], dict[int, list[str]]]:
    col_rows = con.execute(
        "SELECT collectionID, collectionName, parentCollectionID, key FROM collections"
    ).fetchall()
    info = {
        int(r["collectionID"]): (str(r["collectionName"]), r["parentCollectionID"], str(r["key"]))
        for r in col_rows
    }

    def full_path(cid: int) -> str:
        parts: list[str] = []
        seen: set[int] = set()
        cur: int | None = cid
        while cur is not None and cur in info and cur not in seen:
            seen.add(cur)
            name, parent, _key = info[cur]
            parts.append(name)
            cur = int(parent) if parent is not None else None
        return " / ".join(reversed(parts))

    col_path_by_id = {cid: full_path(cid) for cid in info}
    item_cols: dict[int, list[str]] = {}
    for r in con.execute("SELECT collectionID, itemID FROM collectionItems").fetchall():
        cid, iid = int(r["collectionID"]), int(r["itemID"])
        if cid in col_path_by_id:
            item_cols.setdefault(iid, []).append(col_path_by_id[cid])
    return col_path_by_id, item_cols


def resolve_pdf_path(
    raw_path: str | None,
    storage_dir: Path,
    attachment_key: str,
    base_attach_dir: str | None = None,
) -> Path | None:
    if not raw_path:
        return None
    if raw_path.startswith("storage:"):
        fname = raw_path[len("storage:") :]
        return storage_dir / attachment_key / fname
    if raw_path.startswith("attachments:"):
        rel = raw_path[len("attachments:") :]
        if base_attach_dir:
            return Path(base_attach_dir) / rel
        return Path(rel)
    return Path(raw_path)


def list_annotated_attachments(
    db_copy: Path,
    storage_dir: Path,
    *,
    base_attach_dir: str | None = None,
    collection_filter: str | None = None,
    query: str | None = None,
) -> list[dict[str, Any]]:
    con = _open_ro(db_copy)
    try:
        titles = _get_item_title_map(con)
        _col_paths, item_cols = _get_collection_paths(con)
        rows = con.execute(
            """
            SELECT p.itemID AS attachment_id,
                   p.key AS attachment_key,
                   ia.parentItemID AS parent_item_id,
                   ia.path AS raw_path,
                   ia.contentType AS content_type,
                   COUNT(*) AS count,
                   GROUP_CONCAT(DISTINCT a.type) AS types
            FROM itemAnnotations a
            JOIN items i ON a.itemID = i.itemID
            JOIN items p ON a.parentItemID = p.itemID
            LEFT JOIN itemAttachments ia ON p.itemID = ia.itemID
            WHERE i.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND p.itemID NOT IN (SELECT itemID FROM deletedItems)
            GROUP BY p.key
            ORDER BY count DESC
            """
        ).fetchall()
    finally:
        con.close()

    col_q = collection_filter.strip().lower() if collection_filter else None
    text_q = query.strip().lower() if query else None
    results: list[dict[str, Any]] = []

    for r in rows:
        ctype = r["content_type"] or ""
        raw_path = r["raw_path"] or ""
        if ctype and "pdf" not in ctype.lower() and not raw_path.lower().endswith(".pdf"):
            continue
        parent_id = int(r["parent_item_id"]) if r["parent_item_id"] is not None else int(r["attachment_id"])
        title = titles.get(parent_id) or titles.get(int(r["attachment_id"])) or Path(raw_path).stem
        cols = sorted(set(item_cols.get(parent_id, []) + item_cols.get(int(r["attachment_id"]), [])))
        pdf_path = resolve_pdf_path(raw_path, storage_dir, str(r["attachment_key"]), base_attach_dir)
        types_list = sorted(int(x) for x in str(r["types"]).split(",") if x.strip().isdigit())

        if col_q and not any(col_q in c.lower() for c in cols):
            continue
        if text_q and text_q not in title.lower() and text_q not in raw_path.lower() and text_q not in str(r["attachment_key"]).lower():
            continue

        results.append(
            {
                "attachment_key": str(r["attachment_key"]),
                "title": title,
                "collections": cols,
                "count": int(r["count"]),
                "types": types_list,
                "type_names": [TYPE_LABELS.get(t, str(t)) for t in types_list],
                "pdf_path": str(pdf_path) if pdf_path else None,
                "pdf_exists": bool(pdf_path and pdf_path.exists()),
            }
        )
    return results


def load_annotations(db_copy: Path, attachment_key: str) -> list[dict[str, Any]]:
    con = _open_ro(db_copy)
    try:
        rows = con.execute(
            """
            SELECT i.key AS ann_key, a.type, a.text, a.comment, a.color, a.pageLabel, a.sortIndex, a.position
            FROM itemAnnotations a
            JOIN items i ON a.itemID = i.itemID
            JOIN items p ON a.parentItemID = p.itemID
            WHERE p.key = ?
              AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
            ORDER BY a.sortIndex
            """,
            (attachment_key,),
        ).fetchall()
    finally:
        con.close()

    out: list[dict[str, Any]] = []
    for r in rows:
        pos = json.loads(r["position"]) if r["position"] else {}
        ann_type = int(r["type"])
        comment = (r["comment"] or "").strip()
        quote = (r["text"] or "").strip()
        if ann_type in (1, 2, 5, 6) and not comment and not quote:
            continue
        if ann_type == 4 and not pos.get("paths"):
            continue
        out.append(
            {
                "key": str(r["ann_key"]),
                "type": ann_type,
                "quote": quote,
                "comment": comment,
                "color": str(r["color"] or "#ffd400"),
                "page_label": r["pageLabel"],
                "page_index": int(pos.get("pageIndex", 0)),
                "rects": pos.get("rects", []),
                "paths": pos.get("paths", []),
                "stroke_width": float(pos.get("width", 1.8)),
                "font_size": float(pos.get("fontSize", 10.0)),
            }
        )
    return out


# ---------------------------------------------------------------------------
# PyMuPDF rendering engine
# ---------------------------------------------------------------------------


def _load_fonts(pymupdf: Any, regular_path: str | None, bold_path: str | None) -> tuple[Any, Any, str, str]:
    if regular_path and Path(regular_path).exists():
        reg = pymupdf.Font(fontfile=regular_path)
        bld = pymupdf.Font(fontfile=bold_path if (bold_path and Path(bold_path).exists()) else regular_path)
        return reg, bld, "zme_reg", "zme_bld"
    # Fallback built-in CJK font in PyMuPDF if no system font file is discovered
    return pymupdf.Font("china-ss"), pymupdf.Font("china-ss"), "china-ss", "china-ss"


def _draw_on_page_mark(
    pymupdf: Any,
    dpage: Any,
    ann: dict[str, Any],
    orig_h: float,
    rgb: tuple[float, float, float],
    font_reg: Any,
    reg_name: str,
) -> tuple[Any, Any] | None:
    t = ann["type"]
    rects = [pymupdf.Rect(*zotero_rect_to_top_left(r, orig_h)) for r in ann.get("rects", [])]

    if t == 1 and rects:  # Highlight
        for rc in rects:
            dpage.draw_rect(rc, color=None, fill=rgb, fill_opacity=0.28)
        union = rects[0]
        for rc in rects[1:]:
            union |= rc
        return union, pymupdf.Point(union.x1, (union.y0 + union.y1) / 2.0)

    if t == 5 and rects:  # Underline
        line_col = darken(rgb, 0.85)
        for rc in rects:
            y = rc.y1 - 0.5
            dpage.draw_line(pymupdf.Point(rc.x0, y), pymupdf.Point(rc.x1, y), color=line_col, width=1.6)
        union = rects[0]
        for rc in rects[1:]:
            union |= rc
        return union, pymupdf.Point(union.x1, union.y1 - 0.5)

    if t == 2 and rects:  # Sticky note (rendered in right sidebar)
        rc = rects[0]
        return rc, pymupdf.Point(rc.x1, (rc.y0 + rc.y1) / 2.0)

    if t == 6 and rects:  # Added Free-Text (rendered IN PLACE)
        rc = rects[0]
        text = sanitize_text(ann.get("comment", ""))
        if text:
            box_w = max(20.0, rc.width)
            box_h = max(12.0, rc.height)
            fs = max(6.0, min(18.0, float(ann.get("font_size", 10.0))))
            lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), box_w - 2.0)
            line_h = fs * 1.32
            while len(lines) * line_h > box_h + 2.0 and fs > 5.5:
                fs -= 0.4
                line_h = fs * 1.32
                lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), box_w - 2.0)
            dpage.draw_rect(rc, color=None, fill=(1.0, 1.0, 1.0), fill_opacity=0.65)
            cur_y = rc.y0 + fs
            text_col = darken(rgb, 0.90)
            for ln in lines:
                dpage.insert_text(
                    pymupdf.Point(rc.x0 + 1.0, cur_y),
                    ln,
                    fontname=reg_name,
                    fontsize=fs,
                    color=text_col,
                )
                cur_y += line_h
        return rc, pymupdf.Point(rc.x1, (rc.y0 + rc.y1) / 2.0)

    if t == 4 and ann.get("paths"):  # Ink strokes
        sw = max(0.8, float(ann.get("stroke_width", 1.8)))
        pts_all: list[Any] = []
        for path in ann["paths"]:
            if len(path) < 2:
                continue
            pts = [pymupdf.Point(path[i], orig_h - path[i + 1]) for i in range(0, len(path) - 1, 2)]
            pts_all.extend(pts)
            if len(pts) == 1:
                dpage.draw_circle(pts[0], sw * 0.7, color=rgb, fill=rgb)
            else:
                dpage.draw_polyline(pts, color=rgb, width=sw, stroke_opacity=0.85)
        if pts_all:
            xs = [p.x for p in pts_all]
            ys = [p.y for p in pts_all]
            union = pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))
            return union, pymupdf.Point(union.x1, (union.y0 + union.y1) / 2.0)

    return None


def render_annotated_pdf(
    src_pdf: Path,
    out_pdf: Path,
    annotations: list[dict[str, Any]],
    *,
    margin_width: float = 270.0,
    include_commented_highlights: bool = False,
    include_highlights_without_comment: bool = False,
    uniform_width: bool = False,
    compress: bool = True,
    font_regular: str | None = None,
    font_bold: str | None = None,
) -> dict[str, Any]:
    import pymupdf

    reg_path, bld_path = detect_cjk_fonts(font_regular, font_bold)
    font_reg, font_bld, reg_name, bld_name = _load_fonts(pymupdf, reg_path, bld_path)

    by_page: dict[int, list[dict[str, Any]]] = {}
    for ann in annotations:
        by_page.setdefault(int(ann["page_index"]), []).append(ann)

    src = pymupdf.open(src_pdf)
    dst = pymupdf.open()
    sidebar_pages: list[int] = []
    total_cards = 0
    any_sidebar = False

    def _wants_sidebar(ann: dict[str, Any]) -> bool:
        t = ann["type"]
        if t == 2:
            return True
        if t in (1, 5):
            if include_highlights_without_comment:
                return True
            if include_commented_highlights and ann.get("comment"):
                return True
        return False

    if uniform_width:
        any_sidebar = any(_wants_sidebar(a) for a in annotations)

    for pno in range(len(src)):
        spage = src[pno]
        orig_w = spage.rect.width
        orig_h = spage.rect.height
        page_anns = by_page.get(pno, [])
        card_candidates = [a for a in page_anns if _wants_sidebar(a)]
        has_sidebar = len(card_candidates) > 0
        widen = has_sidebar or (uniform_width and any_sidebar)

        out_w = orig_w + margin_width if widen else orig_w
        dpage = dst.new_page(width=out_w, height=orig_h)
        dpage.show_pdf_page(pymupdf.Rect(0, 0, orig_w, orig_h), src, pno)

        if not page_anns and not widen:
            continue

        if reg_path and reg_name == "zme_reg":
            dpage.insert_font(fontname=reg_name, fontfile=reg_path)
            dpage.insert_font(fontname=bld_name, fontfile=bld_path or reg_path)

        # Draw all in-place marks (highlights, underlines, free text, ink)
        anchor_map: dict[str, tuple[Any, Any]] = {}
        for ann in page_anns:
            rgb = hex_to_rgb(ann.get("color"))
            res = _draw_on_page_mark(pymupdf, dpage, ann, orig_h, rgb, font_reg, reg_name)
            if res is not None:
                anchor_map[ann["key"]] = res

        if not has_sidebar:
            if widen:
                sb_rect = pymupdf.Rect(orig_w, 0, orig_w + margin_width, orig_h)
                dpage.draw_rect(sb_rect, color=None, fill=(0.985, 0.988, 0.992))
                dpage.draw_line(pymupdf.Point(orig_w, 0), pymupdf.Point(orig_w, orig_h), color=(0.86, 0.89, 0.92), width=0.8)
            continue

        sidebar_pages.append(pno + 1)

        # Sidebar background and divider
        sb_rect = pymupdf.Rect(orig_w, 0, orig_w + margin_width, orig_h)
        dpage.draw_rect(sb_rect, color=None, fill=(0.973, 0.980, 0.988))
        dpage.draw_line(
            pymupdf.Point(orig_w, 0),
            pymupdf.Point(orig_w, orig_h),
            color=(0.796, 0.835, 0.882),
            width=1.0,
        )

        pad_x = 14.0
        header_y = 26.0
        dpage.insert_text(
            pymupdf.Point(orig_w + pad_x, header_y),
            f"侧边批注 · 第 {pno + 1} 页（共 {len(card_candidates)} 条）",
            fontname=bld_name,
            fontsize=10.8,
            color=(0.118, 0.161, 0.231),
        )
        dpage.draw_line(
            pymupdf.Point(orig_w + pad_x, header_y + 9),
            pymupdf.Point(orig_w + margin_width - pad_x, header_y + 9),
            color=(0.824, 0.855, 0.898),
            width=0.7,
        )

        items: list[dict[str, Any]] = []
        for ann in card_candidates:
            bbox, anchor = anchor_map.get(
                ann["key"],
                (pymupdf.Rect(orig_w - 36, 80, orig_w - 18, 98), pymupdf.Point(orig_w - 18, 89)),
            )
            items.append({"ann": ann, "bbox": bbox, "anchor": anchor})
        items.sort(key=lambda it: (it["bbox"].y0, it["bbox"].x0))

        card_x0 = orig_w + pad_x
        card_x1 = orig_w + margin_width - pad_x
        card_inner_w = (card_x1 - card_x0) - 20.0
        top_limit = header_y + 18.0
        bottom_limit = orig_h - 14.0
        avail_h = bottom_limit - top_limit

        def _layout_cards(base_fs: float) -> list[dict[str, Any]]:
            line_h = base_fs * 1.44
            quote_fs = max(6.4, base_fs - 1.2)
            quote_lh = quote_fs * 1.38
            hdr_h = max(12.5, base_fs * 1.7)
            gap = 8.0 if base_fs >= 8.0 else 5.5
            laid: list[dict[str, Any]] = []
            for idx, it in enumerate(items, start=1):
                ann = it["ann"]
                qlines = (
                    wrap_lines_with_measure(
                        f"「{ann['quote']}」",
                        lambda s: font_reg.text_length(s, fontsize=quote_fs),
                        card_inner_w,
                    )
                    if ann.get("quote")
                    else []
                )
                if len(qlines) > 3:
                    qlines = qlines[:3]
                    qlines[-1] = qlines[-1][:-1] + "…"
                blines = (
                    wrap_lines_with_measure(
                        ann["comment"],
                        lambda s: font_reg.text_length(s, fontsize=base_fs),
                        card_inner_w,
                    )
                    if ann.get("comment")
                    else []
                )
                quote_h = (len(qlines) * quote_lh + 2.5) if qlines else 0.0
                body_h = len(blines) * line_h
                card_h = 7.0 + hdr_h + quote_h + body_h + 7.0
                laid.append(
                    {
                        "idx": idx,
                        "ann": ann,
                        "bbox": it["bbox"],
                        "anchor": it["anchor"],
                        "card_h": card_h,
                        "gap": gap,
                        "quote_lines": qlines,
                        "body_lines": blines,
                        "base_fs": base_fs,
                        "line_h": line_h,
                        "quote_fs": quote_fs,
                        "quote_lh": quote_lh,
                    }
                )
            return laid

        chosen_fs = 9.4
        placed = _layout_cards(chosen_fs)
        while sum(p["card_h"] for p in placed) + placed[0]["gap"] * (len(placed) - 1) > avail_h and chosen_fs > 5.8:
            chosen_fs -= 0.6
            placed = _layout_cards(chosen_fs)

        cursor_y = top_limit
        for p in placed:
            ideal_y = max(cursor_y, p["anchor"].y - p["card_h"] / 2.0)
            p["card_y0"] = ideal_y
            p["card_y1"] = ideal_y + p["card_h"]
            cursor_y = p["card_y1"] + p["gap"]
        if placed[-1]["card_y1"] > bottom_limit:
            shift = placed[-1]["card_y1"] - bottom_limit
            placed[-1]["card_y0"] -= shift
            placed[-1]["card_y1"] -= shift
            for i in range(len(placed) - 2, -1, -1):
                max_y1 = placed[i + 1]["card_y0"] - placed[i]["gap"]
                if placed[i]["card_y1"] > max_y1:
                    delta = placed[i]["card_y1"] - max_y1
                    placed[i]["card_y0"] -= delta
                    placed[i]["card_y1"] -= delta
            if placed[0]["card_y0"] < top_limit:
                push = top_limit - placed[0]["card_y0"]
                for p in placed:
                    p["card_y0"] += push
                    p["card_y1"] += push

        # Soft semi-transparent elbow connectors
        for pl in placed:
            rgb = hex_to_rgb(pl["ann"].get("color"))
            line_col = darken(rgb, 0.78)
            anchor = pl["anchor"]
            card_mid_y = (pl["card_y0"] + pl["card_y1"]) / 2.0
            elbow_x = orig_w + 5.5
            p1 = pymupdf.Point(min(orig_w, anchor.x + 2.0), anchor.y)
            p2 = pymupdf.Point(elbow_x, anchor.y)
            p3 = pymupdf.Point(elbow_x, card_mid_y)
            p4 = pymupdf.Point(card_x0, card_mid_y)
            dpage.draw_line(p1, p2, color=line_col, width=0.75, dashes="[4 3] 0", stroke_opacity=0.38)
            dpage.draw_line(p2, p3, color=line_col, width=0.75, dashes="[4 3] 0", stroke_opacity=0.38)
            dpage.draw_line(p3, p4, color=line_col, width=0.75, dashes="[4 3] 0", stroke_opacity=0.68)
            dpage.draw_circle(p4, 2.2, color=line_col, fill=line_col, stroke_opacity=0.85, fill_opacity=0.85)

        # Pins & cards
        for pl in placed:
            total_cards += 1
            ann = pl["ann"]
            t = ann["type"]
            rgb = hex_to_rgb(ann.get("color"))
            accent = darken(rgb, 0.78)
            pin_r = 7.4
            if t == 2:
                cx = pl["bbox"].x0 + pl["bbox"].width / 2.0
                cy = pl["bbox"].y0 + pl["bbox"].height / 2.0
            else:
                cx = min(orig_w - pin_r - 2.0, pl["bbox"].x1 + 2.0)
                cy = max(pin_r + 2.0, pl["bbox"].y0 + pin_r / 2.0)

            dpage.draw_circle(pymupdf.Point(cx, cy), pin_r, color=accent, fill=rgb, width=1.0, fill_opacity=0.92)
            idx_str = str(pl["idx"])
            tw = font_bld.text_length(idx_str, fontsize=8.2)
            dpage.insert_text(
                pymupdf.Point(cx - tw / 2.0, cy + 2.9),
                idx_str,
                fontname=bld_name,
                fontsize=8.2,
                color=(0.12, 0.12, 0.10),
            )

            c_y0, c_y1 = pl["card_y0"], min(orig_h - 4.0, pl["card_y1"])
            card_rect = pymupdf.Rect(card_x0, c_y0, card_x1, c_y1)
            shadow_rect = pymupdf.Rect(card_x0 + 1.3, c_y0 + 1.3, card_x1 + 1.3, c_y1 + 1.3)
            dpage.draw_rect(shadow_rect, color=None, fill=(0.88, 0.91, 0.94), radius=0.05)
            dpage.draw_rect(card_rect, color=(0.824, 0.855, 0.898), fill=(1.0, 1.0, 1.0), width=0.75, radius=0.05)
            dpage.draw_rect(pymupdf.Rect(card_x0, c_y0, card_x0 + 3.8, c_y1), color=None, fill=rgb)

            tx = card_x0 + 10.5
            ty = c_y0 + 15.0
            label = TYPE_LABELS.get(t, "批注")
            dpage.insert_text(
                pymupdf.Point(tx, ty),
                f"#{pl['idx']}  {label} · 第 {pno + 1} 页",
                fontname=bld_name,
                fontsize=8.0,
                color=darken(rgb, 0.60),
            )

            cur_y = ty + 13.0
            for ql in pl["quote_lines"]:
                dpage.insert_text(
                    pymupdf.Point(tx, cur_y),
                    ql,
                    fontname=reg_name,
                    fontsize=pl["quote_fs"],
                    color=(0.39, 0.45, 0.55),
                )
                cur_y += pl["quote_lh"]
            if pl["quote_lines"]:
                cur_y += 2.5

            for bl in pl["body_lines"]:
                dpage.insert_text(
                    pymupdf.Point(tx, cur_y),
                    bl,
                    fontname=reg_name,
                    fontsize=pl["base_fs"],
                    color=(0.067, 0.094, 0.153),
                )
                cur_y += pl["line_h"]

    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    if compress:
        dst.save(out_pdf, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=True)
    else:
        dst.save(out_pdf)

    meta = {
        "src_pdf": str(src_pdf),
        "out_pdf": str(out_pdf),
        "pages": len(dst),
        "sidebar_pages": sidebar_pages,
        "total_annotations": len(annotations),
        "total_cards": total_cards,
        "font_regular": reg_path or "china-ss (built-in fallback)",
        "bytes": out_pdf.stat().st_size,
    }
    dst.close()
    src.close()
    return meta


def render_preview_pngs(pdf_path: Path, out_dir: Path, pages_expr: str = "1", dpi: int = 140) -> list[str]:
    import pymupdf

    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    saved: list[str] = []
    try:
        indices = parse_page_expr(pages_expr, len(doc))
        for idx in indices:
            pix = doc[idx].get_pixmap(dpi=dpi)
            dest = out_dir / f"page_{idx + 1:03d}.png"
            pix.save(dest)
            saved.append(str(dest))
    finally:
        doc.close()
    return saved


# ---------------------------------------------------------------------------
# CLI subcommands
# ---------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        import pymupdf

        pymupdf_ver = pymupdf.__version__
    except ImportError:
        pymupdf_ver = None

    zdata, base_attach = detect_zotero_data_dir(args.zotero_data)
    db_path = zdata / "zotero.sqlite"
    reg_font, bld_font = detect_cjk_fonts(args.font_regular, args.font_bold)
    annotated_count = 0
    if db_path.exists():
        db_copy = snapshot_db(db_path)
        try:
            annotated_count = len(list_annotated_attachments(db_copy, zdata / "storage", base_attach_dir=base_attach))
        finally:
            shutil.rmtree(db_copy.parent, ignore_errors=True)

    info = {
        "python": sys.executable,
        "python_version": sys.version.split()[0],
        "pymupdf": pymupdf_ver,
        "zotero_data_dir": str(zdata),
        "zotero_sqlite_exists": db_path.exists(),
        "linked_attachment_base": base_attach,
        "annotated_pdfs": annotated_count,
        "font_regular": reg_font,
        "font_bold": bld_font,
    }
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0 if pymupdf_ver else 1


def cmd_list(args: argparse.Namespace) -> int:
    zdata, base_attach = detect_zotero_data_dir(args.zotero_data)
    db_copy = snapshot_db(zdata / "zotero.sqlite")
    try:
        rows = list_annotated_attachments(
            db_copy,
            zdata / "storage",
            base_attach_dir=base_attach,
            collection_filter=args.collection,
            query=args.query,
        )
    finally:
        shutil.rmtree(db_copy.parent, ignore_errors=True)
    print(json.dumps({"count": len(rows), "items": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    zdata, base_attach = detect_zotero_data_dir(args.zotero_data)
    db_copy = snapshot_db(zdata / "zotero.sqlite")
    exported: list[dict[str, Any]] = []
    try:
        storage_dir = zdata / "storage"
        if args.attachment_key:
            targets = list_annotated_attachments(
                db_copy, storage_dir, base_attach_dir=base_attach, query=args.attachment_key
            )
            targets = [t for t in targets if t["attachment_key"] == args.attachment_key]
            if not targets:
                raise FileNotFoundError(f"No annotated PDF attachment found with key {args.attachment_key!r}")
        elif args.query or args.collection or args.all:
            targets = list_annotated_attachments(
                db_copy,
                storage_dir,
                base_attach_dir=base_attach,
                collection_filter=args.collection,
                query=args.query,
            )
        else:
            raise ValueError("Provide --attachment-key, --query, --collection, or --all")

        if not targets:
            print(json.dumps({"exported": [], "message": "No matching annotated PDFs found."}, ensure_ascii=False, indent=2))
            return 0

        if args.out and len(targets) > 1:
            raise ValueError("--out can only be used for a single PDF; use --out-dir for batch exports.")

        for t in targets:
            if not t["pdf_exists"] or not t["pdf_path"]:
                exported.append({"attachment_key": t["attachment_key"], "title": t["title"], "skipped": "PDF file missing"})
                continue
            if args.out:
                out_path = Path(args.out).resolve()
            else:
                out_dir = Path(args.out_dir or ".").resolve()
                out_path = out_dir / f"{slugify_filename(t['title'])}.annotated.pdf"
            anns = load_annotations(db_copy, t["attachment_key"])
            meta = render_annotated_pdf(
                Path(t["pdf_path"]),
                out_path,
                anns,
                margin_width=args.margin_width,
                include_commented_highlights=args.include_commented_highlights,
                include_highlights_without_comment=args.all_highlights_in_sidebar,
                uniform_width=args.uniform_width,
                compress=not args.no_compress,
                font_regular=args.font_regular,
                font_bold=args.font_bold,
            )
            meta["attachment_key"] = t["attachment_key"]
            meta["title"] = t["title"]
            if args.preview_pages:
                pdir = Path(args.preview_dir).resolve() if args.preview_dir else (out_path.parent / "previews" / t["attachment_key"])
                meta["previews"] = render_preview_pngs(out_path, pdir, args.preview_pages, dpi=args.dpi)
            exported.append(meta)
    finally:
        shutil.rmtree(db_copy.parent, ignore_errors=True)

    print(json.dumps({"exported_count": len(exported), "exported": exported}, ensure_ascii=False, indent=2))
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    saved = render_preview_pngs(Path(args.pdf).resolve(), Path(args.out_dir).resolve(), args.pages, dpi=args.dpi)
    print(json.dumps({"pages": saved}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Zotero annotations into standalone annotated PDFs (v1.0.0)")
    parser.add_argument("--zotero-data", default=None, help="Explicit Zotero data directory containing zotero.sqlite")
    parser.add_argument("--font-regular", default=None, help="Override regular CJK TTF/TTC font path")
    parser.add_argument("--font-bold", default=None, help="Override bold CJK TTF/TTC font path")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_doc = sub.add_parser("doctor", help="Check PyMuPDF, Zotero data dir, and CJK fonts")
    p_doc.set_defaults(func=cmd_doctor)

    p_list = sub.add_parser("list", help="List annotated PDF attachments in Zotero")
    p_list.add_argument("--collection", default=None, help="Filter by collection name substring")
    p_list.add_argument("--query", default=None, help="Filter by title, filename, or key")
    p_list.set_defaults(func=cmd_list)

    p_exp = sub.add_parser("export", help="Export annotations for one PDF or a filtered batch")
    p_exp.add_argument("--attachment-key", default=None, help="Exact 8-character Zotero PDF attachment key")
    p_exp.add_argument("--query", default=None, help="Match papers by title/filename substring")
    p_exp.add_argument("--collection", default=None, help="Batch export all annotated PDFs in matching collection")
    p_exp.add_argument("--all", action="store_true", help="Batch export every annotated PDF in the library")
    p_exp.add_argument("--out", default=None, help="Output PDF file path (single export only)")
    p_exp.add_argument("--out-dir", default=None, help="Output directory (single or batch export)")
    p_exp.add_argument("--margin-width", type=float, default=270.0, help="Right sidebar width in pt for sticky-note pages")
    p_exp.add_argument(
        "--include-commented-highlights",
        action="store_true",
        help="Also expand highlights/underlines that carry comments into the sidebar",
    )
    p_exp.add_argument(
        "--all-highlights-in-sidebar",
        action="store_true",
        help="Expand all highlights/underlines into the sidebar even without comments",
    )
    p_exp.add_argument(
        "--uniform-width",
        action="store_true",
        help="Widen all pages uniformly whenever any page has sidebar notes",
    )
    p_exp.add_argument("--no-compress", action="store_true", help="Skip PyMuPDF garbage collection & compression")
    p_exp.add_argument("--preview-pages", default=None, help="Optional PNG QA preview pages, e.g. 1,5 or all")
    p_exp.add_argument("--preview-dir", default=None, help="Optional directory for QA preview PNGs")
    p_exp.add_argument("--dpi", type=int, default=140)
    p_exp.set_defaults(func=cmd_export)

    p_prev = sub.add_parser("preview", help="Render PDF pages to PNG for visual QA")
    p_prev.add_argument("--pdf", required=True)
    p_prev.add_argument("--out-dir", required=True)
    p_prev.add_argument("--pages", default="1", help="Page expression, e.g. 1,2,4-5 or all")
    p_prev.add_argument("--dpi", type=int, default=140)
    p_prev.set_defaults(func=cmd_preview)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
