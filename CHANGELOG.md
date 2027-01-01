# Changelog

All notable changes to `zotero-margin-export` are documented in this file.

## [1.0.0] - 2027-01-01

### Added
- Pure-stdlib auto-bootstrapping launcher (`scripts/run_export.py`) supporting `ZOTERO_EXPORT_PYTHON`, current Python, cached venv, `uv run` (PEP 723), and fallback `pip` install.
- Read-only SQLite snapshot engine reading `zotero.sqlite` safely even while Zotero is running (supports `storage:`, `attachments:` linked base dir, and absolute paths).
- Cross-platform auto-detection for Zotero data directories (via `prefs.js` on Windows/macOS/Linux) and CJK TTF/TTC fonts (with PyMuPDF built-in `china-ss` fallback).
- Exact hybrid rendering layout:
  - Highlights (`type=1`), underlines (`type=5`), ink strokes (`type=4`), and added free-text boxes (`type=6`) rendered **in place** with original colors and box geometry.
  - Only sticky notes (`type=2`) expand into an auto-widened right-margin sidebar (optional `--include-commented-highlights` and `--all-highlights-in-sidebar` flags).
  - Numbered anchor pins, soft semi-transparent elbow connectors, collision avoidance, backward push-up, dynamic font scaling, emoji/non-BMP stripping, and CJK no-line-start punctuation wrapping.
- CLI subcommands: `doctor`, `list`, `export` (single or batch by `--collection` / `--all`), and `preview`.
- Bilingual docs (`README.md` + `README_EN.md`), animated SVG banners, synthetic demo preview image, stdlib unit test suite, and GitHub Actions CI.
