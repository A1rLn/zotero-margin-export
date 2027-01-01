---
name: zotero-margin-export
description: >-
  Export Zotero PDF annotations into standalone, universally readable PDFs without modifying the live Zotero database. Keeps highlights, underlines, ink strokes, and added free-text boxes rendered in place on the PDF page, and expands sticky-note annotations (type=2) into an auto-widened right-margin sidebar with numbered pins and callout cards. Use when the user asks to export Zotero annotations/notes/sticky notes to PDF, bake Zotero margin comments into a PDF for sharing or iPad reading, or batch-export annotated PDFs from a Zotero collection.
---

# Zotero Margin Export (v1.1.0)

A lightweight, offline, cross-agent skill (Antigravity / Gemini, Codex, Claude Code, Cursor) that turns Zotero's database-backed PDF annotations into permanent, always-visible vector marks and right-margin callout cards inside a standalone PDF.

- **Zero API keys, zero network access, zero lock risk** (uses a temporary read-only snapshot of `zotero.sqlite`).
- **Does not depend on Zotero MCP plugins** (`get_annotations` bugs do not affect it).
- **Single Python dependency**: `PyMuPDF>=1.24.0`.

## Locate the Skill Scripts

Resolve `<SKILL_DIR>` to the directory containing this `SKILL.md`, and run all commands via:

```text
<SKILL_DIR>/scripts/run_export.py
```

`run_export.py` uses Python's standard library only and resolves `PyMuPDF` automatically in this order:

1. `$ZOTERO_EXPORT_PYTHON` environment variable.
2. Current Python interpreter (if `import pymupdf` succeeds).
3. `$BABELDOC_PYTHON` environment variable (if set and has `PyMuPDF`).
4. Cached skill venv (`~/.cache/zotero-margin-export/venv`).
5. `uv run scripts/export_zotero_annotations.py` (PEP 723 inline dependency).
6. Fallback auto-bootstrap into `~/.cache/zotero-margin-export/venv` via `pip`.

## Default Annotation Layout

| Zotero Annotation Type | Default Output Position |
| :--- | :--- |
| Highlight (`type=1`) | **In place** on original text (semi-transparent) |
| Underline (`type=5`) | **In place** beneath original text |
| Area / Image (`type=3`) | **In place** colored dashed frame (expands to sidebar if commented) |
| Added Free-Text (`type=6`) | **In place** at original box, font size, color, and **rotation** (with CJK punctuation wrapping) |
| Ink Drawing (`type=4`) | **In place** with original stroke paths and width |
| Sticky Note (`type=2`) | **Right-margin sidebar** (widened only on pages that have cards; auto-expands to **two columns** on dense pages) |

Additional built-in features:
- **PDF Bookmarks / TOC** for all annotated pages (disable with `--no-toc`).
- **Markdown notes summary** (`--export-md`) with clickable `zotero://` backlinks.
- **Color & tag filters** (`--colors red,yellow`, `--tags 重点`).
- **Incremental batch skipping** (`--skip-unchanged`).

## Step 0: Check Environment (Optional)

```bash
python "<SKILL_DIR>/scripts/run_export.py" doctor
```

Auto-detects Zotero data dir (via `prefs.js`, `$ZOTERO_DATA_DIR`, or `~/Zotero`) and system CJK fonts (Windows / macOS / Linux). Pass `--zotero-data <path>` if Zotero uses a non-standard folder.

## Step 1: List Annotated PDFs

```bash
python "<SKILL_DIR>/scripts/run_export.py" list
python "<SKILL_DIR>/scripts/run_export.py" list --collection "<collection-name>"
python "<SKILL_DIR>/scripts/run_export.py" list --query "<title-keyword>"
```

## Step 2: Export Single PDF or Collection Batch

Single paper (by title keyword or exact 8-char attachment key):

```bash
python "<SKILL_DIR>/scripts/run_export.py" export \
  --query "<paper-title>" \
  --out "<output.annotated.pdf>" \
  --preview-pages "1"
```

Batch export an entire Zotero collection (or all annotated PDFs with `--all`):

```bash
python "<SKILL_DIR>/scripts/run_export.py" export \
  --collection "<collection-name>" \
  --out-dir "<output-dir>"
```

Useful optional flags:

- `--margin-width 270`: adjust base right sidebar width (in PDF points).
- `--export-md` (and optional `--md-out <file>`): also write Obsidian/Notion-ready `*.notes.md` with `zotero://` backlinks.
- `--colors red,yellow,#ff6666`: filter annotations by color name or hex.
- `--tags 重点,复习`: filter annotations by Zotero annotation tags.
- `--skip-unchanged`: skip re-rendering PDFs whose annotations and export flags have not changed since last run.
- `--no-toc`: disable automatic PDF bookmarks for annotated pages.
- `--include-commented-highlights`: also expand highlights/underlines that carry comments into the sidebar.
- `--all-highlights-in-sidebar`: expand every highlight/underline into the sidebar even without comments.
- `--uniform-width`: widen every page uniformly whenever any page has sidebar notes.
- `--no-compress`: skip PyMuPDF `garbage=4 + deflate` lossless optimization.
- `--preview-pages 1,5` + `--preview-dir <dir>` + `--dpi 140`: generate PNG previews for visual QA.

## Step 3: Visual QA & Delivery

Inspect generated preview PNGs (if requested or on a new layout) with your image-reading tool to verify:
- Highlights, underlines, and in-place free-text align accurately with original text.
- Sticky-note cards in the right sidebar show readable CJK glyphs with zero clipping or overlap.

Deliver clickable paths to the exported PDF(s), annotation/card counts, and sidebar page numbers. Never overwrite the original PDF inside Zotero's `storage/` folder.
