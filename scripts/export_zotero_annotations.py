#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "PyMuPDF>=1.24.0",
# ]
# ///
"""Export Zotero PDF annotations into standalone PDFs without modifying Zotero data.

Default rendering layout (v1.1.0):
  - Highlight (type=1): rendered in place on the original text.
  - Underline (type=5): rendered in place beneath the original text.
  - Area / Image box (type=3): rendered in place as a dashed frame (comment expands to sidebar).
  - Free-text / Add Text (type=6): rendered in place at its original box, size, color, and rotation.
  - Ink drawing (type=4): rendered in place with original strokes.
  - Sticky Note (type=2): expanded into an auto-widened right-margin sidebar with
    numbered anchor pins, soft elbow connectors, collision-free callout cards, and
    automatic two-column expansion on very dense pages.

Also supports:
  - Automatic PDF bookmarks / TOC for all annotated pages (enabled by default).
  - Optional Markdown summary export (--export-md) with zotero:// backlinks.
  - Optional color (--colors) and tag (--tags) filtering.
  - Optional incremental batch skipping (--skip-unchanged).

Reads a temporary read-only snapshot of zotero.sqlite so it is safe while Zotero is running.
"""

from __future__ import annotations

import argparse
import hashlib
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
    3: "区域框",
    4: "手绘",
    5: "下划线",
    6: "文字",
}

ZOTERO_COLOR_PALETTE: dict[str, tuple[str, str]] = {
    "yellow": ("#ffd400", "🟡 黄色"),
    "red": ("#ff6666", "🔴 红色"),
    "green": ("#5fb236", "🟢 绿色"),
    "blue": ("#2ea8e5", "🔵 蓝色"),
    "purple": ("#a28ae5", "🟣 紫色"),
    "magenta": ("#e56eee", "🩷 玫红"),
    "orange": ("#f19837", "🟠 橙色"),
    "gray": ("#aaaaaa", "⚪ 灰色"),
}
_COLOR_ALIASES = {"grey": "gray", "pink": "magenta", "cyan": "blue"}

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


def nearest_color_name(hex_color: str | None) -> str:
    rgb = hex_to_rgb(hex_color)
    best_name = "yellow"
    best_dist = 1e9
    for name, (pal_hex, _label) in ZOTERO_COLOR_PALETTE.items():
        prgb = hex_to_rgb(pal_hex)
        d = sum((a - b) ** 2 for a, b in zip(rgb, prgb))
        if d < best_dist:
            best_dist = d
            best_name = name
    return best_name


def color_display_label(hex_color: str | None) -> str:
    if hex_color:
        low = hex_color.strip().lower()
        for _name, (pal_hex, label) in ZOTERO_COLOR_PALETTE.items():
            if low == pal_hex:
                return label
    name = nearest_color_name(hex_color)
    return f"{ZOTERO_COLOR_PALETTE[name][1]} ({hex_color})" if hex_color else ZOTERO_COLOR_PALETTE[name][1]


def parse_csv_arg(expr: str | None) -> list[str]:
    if not expr:
        return []
    return [tok.strip() for tok in expr.split(",") if tok.strip()]


def filter_annotations(
    annotations: list[dict[str, Any]],
    *,
    colors: list[str] | None = None,
    tags: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Filter annotations by color names/hex codes and/or tags (case-insensitive)."""
    norm_colors: set[str] = set()
    for c in colors or []:
        low = c.strip().lower()
        low = _COLOR_ALIASES.get(low, low)
        if low:
            norm_colors.add(low)
    norm_tags = {t.strip().lower() for t in (tags or []) if t.strip()}

    if not norm_colors and not norm_tags:
        return list(annotations)

    out: list[dict[str, Any]] = []
    for ann in annotations:
        if norm_colors:
            raw_hex = str(ann.get("color") or "").strip().lower()
            cname = nearest_color_name(raw_hex)
            if raw_hex not in norm_colors and cname not in norm_colors:
                continue
        if norm_tags:
            ann_tags = {str(t).strip().lower() for t in ann.get("tags", [])}
            if not (ann_tags & norm_tags):
                continue
        out.append(ann)
    return out


def compute_export_signature(annotations: list[dict[str, Any]], options: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 signature for incremental --skip-unchanged exports."""
    payload = {
        "options": options,
        "annotations": [
            {
                "key": a.get("key"),
                "type": a.get("type"),
                "date_modified": a.get("date_modified"),
                "quote": a.get("quote"),
                "comment": a.get("comment"),
                "color": a.get("color"),
                "tags": sorted(a.get("tags", [])),
                "page_index": a.get("page_index"),
                "rects": a.get("rects"),
                "rotation": a.get("rotation", 0),
                "font_size": a.get("font_size", 10.0),
            }
            for a in annotations
        ],
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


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
    candidates: list[Path] = []
    for root in _profile_roots():
        if root.is_dir():
            candidates.extend(root.glob("*/prefs.js"))
    if not candidates:
        return {}
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return parse_zotero_prefs(candidates[0])


def detect_zotero_data_dir(explicit: str | None = None) -> tuple[Path, str | None]:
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

    return Path.home() / "Zotero", base_attach


def detect_cjk_fonts(
    explicit_regular: str | None = None,
    explicit_bold: str | None = None,
) -> tuple[str | None, str | None]:
    if explicit_regular and Path(explicit_regular).exists():
        bold = explicit_bold if (explicit_bold and Path(explicit_bold).exists()) else explicit_regular
        return explicit_regular, bold

    win_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    pairs: list[tuple[Path, Path]] = [
        (win_dir / "msyh.ttc", win_dir / "msyhbd.ttc"),
        (win_dir / "simhei.ttf", win_dir / "simhei.ttf"),
        (win_dir / "simsun.ttc", win_dir / "simhei.ttf"),
        (Path("/System/Library/Fonts/PingFang.ttc"), Path("/System/Library/Fonts/PingFang.ttc")),
        (Path("/System/Library/Fonts/Hiragino Sans GB.ttc"), Path("/System/Library/Fonts/Hiragino Sans GB.ttc")),
        (Path("/System/Library/Fonts/STHeiti Light.ttc"), Path("/System/Library/Fonts/STHeiti Medium.ttc")),
        (Path("/Library/Fonts/Arial Unicode.ttf"), Path("/Library/Fonts/Arial Unicode.ttf")),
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


def build_notes_markdown(
    *,
    title: str,
    attachment_key: str,
    source_pdf: str,
    annotations: list[dict[str, Any]],
) -> str:
    """Build Obsidian/Notion-ready Markdown summary with clickable zotero:// backlinks."""
    by_page: dict[int, list[dict[str, Any]]] = {}
    for ann in annotations:
        by_page.setdefault(int(ann["page_index"]) + 1, []).append(ann)

    lines: list[str] = [
        "---",
        f'title: "{title.replace(chr(34), chr(39))}"',
        f'attachment_key: "{attachment_key}"',
        f'source_pdf: "{source_pdf.replace(chr(92), "/")}"',
        f"annotations_exported: {len(annotations)}",
        'generated_by: "zotero-margin-export v1.1.0"',
        "---",
        "",
        f"# {title}",
        "",
    ]
    if not annotations:
        lines.append("*（当前筛选条件下无匹配批注）*")
        return "\n".join(lines) + "\n"

    for pnum in sorted(by_page):
        page_anns = by_page[pnum]
        jump_url = f"zotero://open-pdf/library/items/{attachment_key}?page={pnum}"
        lines.extend([f"## Page {pnum} ([打开 Zotero 第 {pnum} 页]({jump_url}))", ""])
        for ann in page_anns:
            t = int(ann["type"])
            tlabel = TYPE_LABELS.get(t, str(t))
            clabel = color_display_label(ann.get("color"))
            tags_str = ""
            if ann.get("tags"):
                tags_str = " · " + " ".join(f"`#{tg}`" for tg in ann["tags"])
            lines.append(f"### {clabel} · {tlabel}{tags_str} · [跳转]({jump_url})")
            lines.append("")
            quote = (ann.get("quote") or "").strip()
            comment = (ann.get("comment") or "").strip()
            if quote:
                for qline in quote.splitlines():
                    lines.append(f"> {qline}")
                lines.append("")
            if comment:
                lines.extend([comment, ""])
            elif t == 4:
                lines.extend(["*（手绘笔画标注）*", ""])
            elif t == 3 and not quote:
                lines.extend(["*（区域截图框标注）*", ""])
    return "\n".join(lines).rstrip() + "\n"


def _load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(state_path)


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


def _table_exists(con: sqlite3.Connection, table_name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table_name,)
    ).fetchone()
    return row is not None


def _column_exists(con: sqlite3.Connection, table_name: str, column_name: str) -> bool:
    rows = con.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(str(r["name"]) == column_name for r in rows)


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


def _get_item_tags_map(con: sqlite3.Connection) -> dict[int, list[str]]:
    if not (_table_exists(con, "itemTags") and _table_exists(con, "tags")):
        return {}
    rows = con.execute(
        """
        SELECT it.itemID, t.name
        FROM itemTags it
        JOIN tags t ON it.tagID = t.tagID
        ORDER BY t.name
        """
    ).fetchall()
    out: dict[int, list[str]] = {}
    for r in rows:
        out.setdefault(int(r["itemID"]), []).append(str(r["name"]))
    return out


def resolve_pdf_path(
    raw_path: str | None,
    storage_dir: Path,
    attachment_key: str,
    base_attach_dir: str | None = None,
) -> Path | None:
    if not raw_path:
        return None
    if raw_path.startswith("storage:"):
        return storage_dir / attachment_key / raw_path[len("storage:") :]
    if raw_path.startswith("attachments:"):
        rel = raw_path[len("attachments:") :]
        return (Path(base_attach_dir) / rel) if base_attach_dir else Path(rel)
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
        if (
            text_q
            and text_q not in title.lower()
            and text_q not in raw_path.lower()
            and text_q not in str(r["attachment_key"]).lower()
        ):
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
        tags_map = _get_item_tags_map(con)
        has_mod = _column_exists(con, "items", "dateModified")
        mod_col = "i.dateModified" if has_mod else "''"
        rows = con.execute(
            f"""
            SELECT i.itemID AS ann_id, i.key AS ann_key, {mod_col} AS date_modified,
                   a.type, a.text, a.comment, a.color, a.pageLabel, a.sortIndex, a.position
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
        rects = pos.get("rects", [])
        if ann_type in (1, 2, 5, 6) and not comment and not quote:
            continue
        if ann_type == 3 and not rects and not comment:
            continue
        if ann_type == 4 and not pos.get("paths"):
            continue
        out.append(
            {
                "key": str(r["ann_key"]),
                "date_modified": str(r["date_modified"] or ""),
                "type": ann_type,
                "quote": quote,
                "comment": comment,
                "color": str(r["color"] or "#ffd400"),
                "tags": tags_map.get(int(r["ann_id"]), []),
                "page_label": r["pageLabel"],
                "page_index": int(pos.get("pageIndex", 0)),
                "rects": rects,
                "paths": pos.get("paths", []),
                "stroke_width": float(pos.get("width", 1.8)),
                "font_size": float(pos.get("fontSize", 10.0)),
                "rotation": int(pos.get("rotation", 0) or 0),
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
    return pymupdf.Font("china-ss"), pymupdf.Font("china-ss"), "china-ss", "china-ss"


def _draw_rotated_free_text(
    pymupdf: Any,
    dpage: Any,
    rc: Any,
    text: str,
    font_reg: Any,
    reg_name: str,
    font_size: float,
    text_col: tuple[float, float, float],
    rotation: int,
) -> None:
    rot = rotation % 360
    dpage.draw_rect(rc, color=None, fill=(1.0, 1.0, 1.0), fill_opacity=0.65)
    if rot not in (0, 90, 180, 270):
        # Snap unusual arbitrary angles with morph around box center
        box_w, box_h = max(20.0, rc.width), max(12.0, rc.height)
        fs = max(6.0, min(18.0, font_size))
        lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), box_w - 2.0)
        line_h = fs * 1.32
        while len(lines) * line_h > box_h + 2.0 and fs > 5.5:
            fs -= 0.4
            line_h = fs * 1.32
            lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), box_w - 2.0)
        pivot = pymupdf.Point((rc.x0 + rc.x1) / 2.0, (rc.y0 + rc.y1) / 2.0)
        mat = pymupdf.Matrix(-rot)
        cur_y = rc.y0 + fs
        for ln in lines:
            dpage.insert_text(
                pymupdf.Point(rc.x0 + 1.0, cur_y),
                ln,
                fontname=reg_name,
                fontsize=fs,
                color=text_col,
                morph=(pivot, mat),
            )
            cur_y += line_h
        return

    swapped = rot in (90, 270)
    flow_w = max(20.0, rc.height if swapped else rc.width)
    flow_h = max(12.0, rc.width if swapped else rc.height)
    fs = max(6.0, min(18.0, font_size))
    lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), flow_w - 2.0)
    line_h = fs * 1.32
    while len(lines) * line_h > flow_h + 2.0 and fs > 5.5:
        fs -= 0.4
        line_h = fs * 1.32
        lines = wrap_lines_with_measure(text, lambda s: font_reg.text_length(s, fontsize=fs), flow_w - 2.0)

    for idx, ln in enumerate(lines):
        offset = fs + idx * line_h
        if rot == 0:
            pt = pymupdf.Point(rc.x0 + 1.0, rc.y0 + offset)
        elif rot == 90:
            # Reads upward along left->right stacked columns (PyMuPDF rotate=90 goes CCW upward)
            pt = pymupdf.Point(rc.x0 + offset, rc.y1 - 1.0)
        elif rot == 180:
            pt = pymupdf.Point(rc.x1 - 1.0, rc.y1 - offset)
        else:  # 270: reads downward
            pt = pymupdf.Point(rc.x1 - offset, rc.y0 + 1.0)
        dpage.insert_text(
            pt,
            ln,
            fontname=reg_name,
            fontsize=fs,
            color=text_col,
            rotate=rot,
        )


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

    if t == 3 and rects:  # Area / Image selection box
        border_col = darken(rgb, 0.85)
        for rc in rects:
            dpage.draw_rect(
                rc,
                color=border_col,
                fill=rgb,
                width=1.4,
                fill_opacity=0.06,
                stroke_opacity=0.88,
                dashes="[4 2] 0",
            )
        union = rects[0]
        for rc in rects[1:]:
            union |= rc
        return union, pymupdf.Point(union.x1, (union.y0 + union.y1) / 2.0)

    if t == 2 and rects:  # Sticky note (rendered in right sidebar)
        rc = rects[0]
        return rc, pymupdf.Point(rc.x1, (rc.y0 + rc.y1) / 2.0)

    if t == 6 and rects:  # Added Free-Text (rendered IN PLACE with rotation)
        rc = rects[0]
        text = sanitize_text(ann.get("comment", ""))
        if text:
            _draw_rotated_free_text(
                pymupdf,
                dpage,
                rc,
                text,
                font_reg,
                reg_name,
                float(ann.get("font_size", 10.0)),
                darken(rgb, 0.90),
                int(ann.get("rotation", 0) or 0),
            )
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


def _layout_sidebar_column(
    items: list[dict[str, Any]],
    font_reg: Any,
    card_x0: float,
    card_x1: float,
    top_limit: float,
    bottom_limit: float,
    base_fs: float,
) -> list[dict[str, Any]]:
    card_inner_w = (card_x1 - card_x0) - 20.0
    line_h = base_fs * 1.44
    quote_fs = max(6.4, base_fs - 1.2)
    quote_lh = quote_fs * 1.38
    hdr_h = max(12.5, base_fs * 1.7)
    gap = 8.0 if base_fs >= 8.0 else 5.5

    laid: list[dict[str, Any]] = []
    for it in items:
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
                "idx": it["idx"],
                "ann": ann,
                "bbox": it["bbox"],
                "anchor": it["anchor"],
                "card_x0": card_x0,
                "card_x1": card_x1,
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

    if not laid:
        return []

    cursor_y = top_limit
    for p in laid:
        ideal_y = max(cursor_y, p["anchor"].y - p["card_h"] / 2.0)
        p["card_y0"] = ideal_y
        p["card_y1"] = ideal_y + p["card_h"]
        cursor_y = p["card_y1"] + p["gap"]

    if laid[-1]["card_y1"] > bottom_limit:
        shift = laid[-1]["card_y1"] - bottom_limit
        laid[-1]["card_y0"] -= shift
        laid[-1]["card_y1"] -= shift
        for i in range(len(laid) - 2, -1, -1):
            max_y1 = laid[i + 1]["card_y0"] - laid[i]["gap"]
            if laid[i]["card_y1"] > max_y1:
                delta = laid[i]["card_y1"] - max_y1
                laid[i]["card_y0"] -= delta
                laid[i]["card_y1"] -= delta
        if laid[0]["card_y0"] < top_limit:
            push = top_limit - laid[0]["card_y0"]
            for p in laid:
                p["card_y0"] += push
                p["card_y1"] += push
    return laid


def _fit_column_cards(
    items: list[dict[str, Any]],
    font_reg: Any,
    card_x0: float,
    card_x1: float,
    top_limit: float,
    bottom_limit: float,
    start_fs: float = 9.4,
    min_fs: float = 5.8,
) -> tuple[float, list[dict[str, Any]]]:
    avail_h = bottom_limit - top_limit
    fs = start_fs
    laid = _layout_sidebar_column(items, font_reg, card_x0, card_x1, top_limit, bottom_limit, fs)
    while (
        laid
        and (sum(p["card_h"] for p in laid) + laid[0]["gap"] * (len(laid) - 1) > avail_h)
        and fs > min_fs
    ):
        fs = round(fs - 0.5, 2)
        laid = _layout_sidebar_column(items, font_reg, card_x0, card_x1, top_limit, bottom_limit, fs)
    return fs, laid


def _split_balanced_two_columns(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    weights = [max(1, len(it["ann"].get("comment", "")) + len(it["ann"].get("quote", ""))) + 28 for it in items]
    half = sum(weights) / 2.0
    acc = 0.0
    split_idx = 1
    for i, w in enumerate(weights[:-1], start=1):
        acc += w
        if acc >= half:
            split_idx = i
            break
    return items[:split_idx], items[split_idx:]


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
    add_toc: bool = True,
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
    two_column_pages: list[int] = []
    toc_pages: list[tuple[int, int, str]] = []
    total_cards = 0

    def _wants_sidebar(ann: dict[str, Any]) -> bool:
        t = ann["type"]
        if t == 2:
            return True
        if t == 3 and ann.get("comment"):
            return True
        if t in (1, 5):
            if include_highlights_without_comment:
                return True
            if include_commented_highlights and ann.get("comment"):
                return True
        return False

    uniform_extra_w = 0.0
    if uniform_width:
        for pno, p_anns in by_page.items():
            cands = [a for a in p_anns if _wants_sidebar(a)]
            if not cands:
                continue
            orig_h = src[pno].rect.height
            dummy_items = [
                {"idx": i, "ann": a, "bbox": pymupdf.Rect(0, 0, 10, 10), "anchor": pymupdf.Point(10, 5)}
                for i, a in enumerate(cands, start=1)
            ]
            fs1, _ = _fit_column_cards(dummy_items, font_reg, 14.0, margin_width - 14.0, 44.0, orig_h - 14.0)
            needed = margin_width * 1.88 if (fs1 < 7.5 and len(cands) >= 2) else margin_width
            uniform_extra_w = max(uniform_extra_w, needed)

    for pno in range(len(src)):
        spage = src[pno]
        orig_w = spage.rect.width
        orig_h = spage.rect.height
        page_anns = by_page.get(pno, [])

        if page_anns:
            types_str = "/".join(TYPE_LABELS.get(t, str(t)) for t in sorted({int(a["type"]) for a in page_anns}))
            toc_pages.append((pno + 1, len(page_anns), types_str))

        card_candidates = [a for a in page_anns if _wants_sidebar(a)]
        has_sidebar = len(card_candidates) > 0

        # Precompute card layout to decide 1-col vs 2-col sidebar width BEFORE creating destination page
        effective_margin_w = 0.0
        placed: list[dict[str, Any]] = []
        use_two_cols = False
        pad_x = 14.0
        header_y = 26.0
        top_limit = header_y + 18.0
        bottom_limit = orig_h - 14.0
        col_gap = 12.0

        if has_sidebar:
            # Build temporary anchors for sizing
            tmp_items: list[dict[str, Any]] = []
            for ann in card_candidates:
                if ann.get("rects"):
                    rc = pymupdf.Rect(*zotero_rect_to_top_left(ann["rects"][0], orig_h))
                    anchor = pymupdf.Point(rc.x1, (rc.y0 + rc.y1) / 2.0)
                else:
                    rc = pymupdf.Rect(orig_w - 36, 80, orig_w - 18, 98)
                    anchor = pymupdf.Point(orig_w - 18, 89)
                tmp_items.append({"ann": ann, "bbox": rc, "anchor": anchor})
            tmp_items.sort(key=lambda it: (it["bbox"].y0, it["bbox"].x0))
            for idx, it in enumerate(tmp_items, start=1):
                it["idx"] = idx

            fs1, laid1 = _fit_column_cards(
                tmp_items, font_reg, orig_w + pad_x, orig_w + margin_width - pad_x, top_limit, bottom_limit
            )
            if fs1 < 7.5 and len(tmp_items) >= 2:
                use_two_cols = True
                two_column_pages.append(pno + 1)
                effective_margin_w = max(uniform_extra_w, margin_width * 1.88)
                col_w = (effective_margin_w - 2 * pad_x - col_gap) / 2.0
                left_items, right_items = _split_balanced_two_columns(tmp_items)
                l_fs, l_laid = _fit_column_cards(
                    left_items, font_reg, orig_w + pad_x, orig_w + pad_x + col_w, top_limit, bottom_limit
                )
                r_x0 = orig_w + pad_x + col_w + col_gap
                r_fs, r_laid = _fit_column_cards(
                    right_items, font_reg, r_x0, r_x0 + col_w, top_limit, bottom_limit
                )
                # Keep column fonts balanced visually
                if abs(l_fs - r_fs) > 1.0:
                    target_fs = min(l_fs, r_fs)
                    l_laid = _layout_sidebar_column(left_items, font_reg, orig_w + pad_x, orig_w + pad_x + col_w, top_limit, bottom_limit, target_fs)
                    r_laid = _layout_sidebar_column(right_items, font_reg, r_x0, r_x0 + col_w, top_limit, bottom_limit, target_fs)
                placed = l_laid + r_laid
            else:
                effective_margin_w = max(uniform_extra_w, margin_width)
                placed = laid1
        elif uniform_width and uniform_extra_w > 0:
            effective_margin_w = uniform_extra_w

        out_w = orig_w + effective_margin_w
        dpage = dst.new_page(width=out_w, height=orig_h)
        dpage.show_pdf_page(pymupdf.Rect(0, 0, orig_w, orig_h), src, pno)

        if not page_anns and effective_margin_w <= 0:
            continue

        if reg_path and reg_name == "zme_reg":
            dpage.insert_font(fontname=reg_name, fontfile=reg_path)
            dpage.insert_font(fontname=bld_name, fontfile=bld_path or reg_path)

        # Draw all in-place marks (highlights, underlines, area frames, rotated free text, ink)
        anchor_map: dict[str, tuple[Any, Any]] = {}
        for ann in page_anns:
            rgb = hex_to_rgb(ann.get("color"))
            res = _draw_on_page_mark(pymupdf, dpage, ann, orig_h, rgb, font_reg, reg_name)
            if res is not None:
                anchor_map[ann["key"]] = res

        if not has_sidebar:
            if effective_margin_w > 0:
                sb_rect = pymupdf.Rect(orig_w, 0, orig_w + effective_margin_w, orig_h)
                dpage.draw_rect(sb_rect, color=None, fill=(0.985, 0.988, 0.992))
                dpage.draw_line(pymupdf.Point(orig_w, 0), pymupdf.Point(orig_w, orig_h), color=(0.86, 0.89, 0.92), width=0.8)
            continue

        sidebar_pages.append(pno + 1)
        # Update precise anchors from rendered marks
        for pl in placed:
            if pl["ann"]["key"] in anchor_map:
                pl["bbox"], pl["anchor"] = anchor_map[pl["ann"]["key"]]

        # Sidebar background and divider
        sb_rect = pymupdf.Rect(orig_w, 0, orig_w + effective_margin_w, orig_h)
        dpage.draw_rect(sb_rect, color=None, fill=(0.973, 0.980, 0.988))
        dpage.draw_line(
            pymupdf.Point(orig_w, 0),
            pymupdf.Point(orig_w, orig_h),
            color=(0.796, 0.835, 0.882),
            width=1.0,
        )

        col_suffix = " · 双列展开" if use_two_cols else ""
        dpage.insert_text(
            pymupdf.Point(orig_w + pad_x, header_y),
            f"侧边批注 · 第 {pno + 1} 页（共 {len(placed)} 条{col_suffix}）",
            fontname=bld_name,
            fontsize=10.8,
            color=(0.118, 0.161, 0.231),
        )
        dpage.draw_line(
            pymupdf.Point(orig_w + pad_x, header_y + 9),
            pymupdf.Point(orig_w + effective_margin_w - pad_x, header_y + 9),
            color=(0.824, 0.855, 0.898),
            width=0.7,
        )

        # Soft semi-transparent elbow connectors
        for pl in placed:
            rgb = hex_to_rgb(pl["ann"].get("color"))
            line_col = darken(rgb, 0.78)
            anchor = pl["anchor"]
            card_mid_y = (pl["card_y0"] + pl["card_y1"]) / 2.0
            is_right_col = use_two_cols and (pl["card_x0"] > orig_w + effective_margin_w * 0.4)
            line_op = 0.22 if is_right_col else 0.38
            elbow_x = orig_w + (8.0 if is_right_col else 5.5)
            p1 = pymupdf.Point(min(orig_w, anchor.x + 2.0), anchor.y)
            p2 = pymupdf.Point(elbow_x, anchor.y)
            p3 = pymupdf.Point(elbow_x, card_mid_y)
            p4 = pymupdf.Point(pl["card_x0"], card_mid_y)
            dpage.draw_line(p1, p2, color=line_col, width=0.72, dashes="[4 3] 0", stroke_opacity=line_op)
            dpage.draw_line(p2, p3, color=line_col, width=0.72, dashes="[4 3] 0", stroke_opacity=line_op)
            dpage.draw_line(p3, p4, color=line_col, width=0.72, dashes="[4 3] 0", stroke_opacity=0.45 if is_right_col else 0.68)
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

            cx0, cx1 = pl["card_x0"], pl["card_x1"]
            c_y0, c_y1 = pl["card_y0"], min(orig_h - 4.0, pl["card_y1"])
            card_rect = pymupdf.Rect(cx0, c_y0, cx1, c_y1)
            shadow_rect = pymupdf.Rect(cx0 + 1.3, c_y0 + 1.3, cx1 + 1.3, c_y1 + 1.3)
            dpage.draw_rect(shadow_rect, color=None, fill=(0.88, 0.91, 0.94), radius=0.05)
            dpage.draw_rect(card_rect, color=(0.824, 0.855, 0.898), fill=(1.0, 1.0, 1.0), width=0.75, radius=0.05)
            dpage.draw_rect(pymupdf.Rect(cx0, c_y0, cx0 + 3.8, c_y1), color=None, fill=rgb)

            tx = cx0 + 10.5
            ty = c_y0 + max(12.5, pl["base_fs"] * 1.55)
            label = TYPE_LABELS.get(t, "批注")
            hdr_txt = f"#{pl['idx']}  {label} · 第 {pno + 1} 页"
            if ann.get("tags"):
                hdr_txt += "  [" + ", ".join(ann["tags"][:2]) + "]"
            dpage.insert_text(
                pymupdf.Point(tx, ty),
                sanitize_text(hdr_txt),
                fontname=bld_name,
                fontsize=max(6.8, pl["base_fs"] - 1.0),
                color=darken(rgb, 0.60),
            )

            cur_y = ty + max(11.0, pl["base_fs"] * 1.35)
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

    # Automatic PDF TOC / bookmarks for annotated pages
    if add_toc and toc_pages:
        existing_toc = src.get_toc(simple=True) or []
        if existing_toc:
            new_toc = list(existing_toc)
            new_toc.append([1, f"批注页索引（共 {len(toc_pages)} 页）", toc_pages[0][0]])
            for pnum, cnt, tstr in toc_pages:
                new_toc.append([2, f"p.{pnum} · {cnt} 条（{tstr}）", pnum])
        else:
            new_toc = [[1, f"p.{pnum} · {cnt} 条（{tstr}）", pnum] for pnum, cnt, tstr in toc_pages]
        dst.set_toc(new_toc)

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
        "two_column_pages": two_column_pages,
        "toc_entries": len(toc_pages) if add_toc else 0,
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
        for idx in parse_page_expr(pages_expr, len(doc)):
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

    print(
        json.dumps(
            {
                "python": sys.executable,
                "python_version": sys.version.split()[0],
                "pymupdf": pymupdf_ver,
                "zotero_data_dir": str(zdata),
                "zotero_sqlite_exists": db_path.exists(),
                "linked_attachment_base": base_attach,
                "annotated_pdfs": annotated_count,
                "font_regular": reg_font,
                "font_bold": bld_font,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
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
    colors = parse_csv_arg(args.colors)
    tags = parse_csv_arg(args.tags)
    render_opts = {
        "v": "1.1.0",
        "margin_width": args.margin_width,
        "include_commented_highlights": args.include_commented_highlights,
        "all_highlights_in_sidebar": args.all_highlights_in_sidebar,
        "uniform_width": args.uniform_width,
        "add_toc": not args.no_toc,
        "export_md": args.export_md,
        "colors": sorted(colors),
        "tags": sorted(tags),
    }

    db_copy = snapshot_db(zdata / "zotero.sqlite")
    exported: list[dict[str, Any]] = []
    skipped_unchanged = 0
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
        if args.md_out and len(targets) > 1:
            raise ValueError("--md-out can only be used for a single PDF; use --export-md with --out-dir for batch exports.")

        state_path = (
            Path(args.out).resolve().with_suffix(".zme.json")
            if args.out
            else (Path(args.out_dir or ".").resolve() / ".zme_state.json")
        )
        state = _load_state(state_path) if args.skip_unchanged else {}

        for t in targets:
            if not t["pdf_exists"] or not t["pdf_path"]:
                exported.append({"attachment_key": t["attachment_key"], "title": t["title"], "skipped": "PDF file missing"})
                continue
            out_path = (
                Path(args.out).resolve()
                if args.out
                else (Path(args.out_dir or ".").resolve() / f"{slugify_filename(t['title'])}.annotated.pdf")
            )
            md_path = (
                Path(args.md_out).resolve()
                if args.md_out
                else out_path.with_suffix(".notes.md")
            )

            all_anns = load_annotations(db_copy, t["attachment_key"])
            anns = filter_annotations(all_anns, colors=colors, tags=tags)
            if (colors or tags) and not anns:
                exported.append(
                    {
                        "attachment_key": t["attachment_key"],
                        "title": t["title"],
                        "skipped": "no annotations matched filters",
                    }
                )
                continue

            sig = compute_export_signature(anns, render_opts)
            prev = state.get(t["attachment_key"])
            if (
                args.skip_unchanged
                and prev
                and prev.get("signature") == sig
                and out_path.exists()
                and (not args.export_md or md_path.exists())
            ):
                skipped_unchanged += 1
                exported.append(
                    {
                        "attachment_key": t["attachment_key"],
                        "title": t["title"],
                        "out_pdf": str(out_path),
                        "status": "skipped_unchanged",
                    }
                )
                continue

            meta = render_annotated_pdf(
                Path(t["pdf_path"]),
                out_path,
                anns,
                margin_width=args.margin_width,
                include_commented_highlights=args.include_commented_highlights,
                include_highlights_without_comment=args.all_highlights_in_sidebar,
                uniform_width=args.uniform_width,
                compress=not args.no_compress,
                add_toc=not args.no_toc,
                font_regular=args.font_regular,
                font_bold=args.font_bold,
            )
            meta["attachment_key"] = t["attachment_key"]
            meta["title"] = t["title"]
            meta["status"] = "exported"

            if args.export_md or args.md_out:
                md_text = build_notes_markdown(
                    title=t["title"],
                    attachment_key=t["attachment_key"],
                    source_pdf=t["pdf_path"],
                    annotations=anns,
                )
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text(md_text, encoding="utf-8")
                meta["notes_md"] = str(md_path)

            if args.preview_pages:
                pdir = Path(args.preview_dir).resolve() if args.preview_dir else (out_path.parent / "previews" / t["attachment_key"])
                meta["previews"] = render_preview_pngs(out_path, pdir, args.preview_pages, dpi=args.dpi)

            state[t["attachment_key"]] = {"signature": sig, "out_pdf": str(out_path)}
            exported.append(meta)

        if args.skip_unchanged:
            _save_state(state_path, state)
    finally:
        shutil.rmtree(db_copy.parent, ignore_errors=True)

    print(
        json.dumps(
            {
                "exported_count": len(exported),
                "skipped_unchanged": skipped_unchanged,
                "exported": exported,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    saved = render_preview_pngs(Path(args.pdf).resolve(), Path(args.out_dir).resolve(), args.pages, dpi=args.dpi)
    print(json.dumps({"pages": saved}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Zotero annotations into standalone annotated PDFs (v1.1.0)")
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
    p_exp.add_argument("--margin-width", type=float, default=270.0, help="Base right sidebar width in pt")
    p_exp.add_argument("--colors", default=None, help="Comma-separated color filter (e.g. red,yellow,#ff6666)")
    p_exp.add_argument("--tags", default=None, help="Comma-separated annotation tag filter")
    p_exp.add_argument("--export-md", action="store_true", help="Also write *.notes.md with zotero:// backlinks")
    p_exp.add_argument("--md-out", default=None, help="Explicit output path for Markdown notes (single export)")
    p_exp.add_argument("--skip-unchanged", action="store_true", help="Skip PDFs whose annotations & flags are unchanged")
    p_exp.add_argument("--no-toc", action="store_true", help="Disable automatic PDF bookmarks for annotated pages")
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
