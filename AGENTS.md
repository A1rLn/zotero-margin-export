# ZoteroMarginExport Workspace Rules (v1.0.0)

This folder contains the `zotero-margin-export` cross-agent skill.

## Core Principles

- Always read Zotero data through a temporary read-only snapshot (`zotero.sqlite` + WAL/journal sidecars); never modify the live Zotero database.
- Keep `SKILL.md`, `scripts/*.py`, and `README*.md` free of personal absolute paths or private PDFs.
- Follow [SKILL.md](./SKILL.md) using `./scripts/run_export.py`: `doctor` → `list` → `export [--preview-pages ...]`.
- Default layout: highlights, underlines, added free-text, and ink stay **in place**; **only sticky notes (`type=2`)** expand into the right-margin sidebar (unless `--include-commented-highlights` or `--all-highlights-in-sidebar` is requested).
