# Changelog

All notable changes to `zotero-margin-export` are documented in this file.

## [1.1.0] - 2027-01-01

### Added
- **PDF Bookmarks / TOC**: Automatically writes clickable bookmarks for every annotated page via `set_toc()` (preserving any existing source PDF outline under a clean parent group; opt out with `--no-toc`).
- **Markdown Notes Summary (`--export-md`)**: Generates Obsidian/Notion-ready `*.notes.md` with YAML frontmatter, color & tag badges, quoted highlights, and clickable `zotero://open-pdf/library/items/<key>?page=<n>` backlinks.
- **Area / Image Annotations (`type=3`)**: Renders dashed colored selection boxes in place; area boxes with comments automatically expand into the right-margin sidebar.
- **Color & Tag Filters (`--colors`, `--tags`)**: Reads Zotero `itemTags` / `tags` tables and filters both PDF and Markdown exports by color name/hex (e.g. `red,yellow,#ff6666`) or tag.
- **Two-Column Auto-Expansion on Dense Pages**: When single-column font auto-scaling drops below `7.5 pt` (2+ cards), automatically widens that page's sidebar into a balanced two-column grid.
- **Free-Text Rotation (`position.rotation`)**: Respects `0°`, `90°`, `180°`, `270°` (and arbitrary angles via `morph`) for `type=6` added free-text boxes.
- **Incremental Batch Skipping (`--skip-unchanged`)**: Persists deterministic SHA-256 annotation/option signatures (`.zme_state.json` / `.zme.json`) to skip unchanged PDFs on repeated batch runs.

## [1.0.0] - 2027-01-01

### Added
- Pure-stdlib auto-bootstrapping launcher (`scripts/run_export.py`) supporting `ZOTERO_EXPORT_PYTHON`, current Python, cached venv, `uv run` (PEP 723), and fallback `pip` install.
- Read-only SQLite snapshot engine reading `zotero.sqlite` safely even while Zotero is running (supports `storage:`, `attachments:` linked base dir, and absolute paths).
- Cross-platform auto-detection for Zotero data directories (via `prefs.js` on Windows/macOS/Linux) and CJK TTF/TTC fonts (with PyMuPDF built-in `china-ss` fallback).
- Hybrid rendering layout: highlights (`type=1`), underlines (`type=5`), ink strokes (`type=4`), and added free-text boxes (`type=6`) rendered in place; sticky notes (`type=2`) expanded into right-margin callout cards.
- CLI subcommands: `doctor`, `list`, `export`, and `preview`.
