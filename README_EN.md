<div align="center">

<img src="./assets/hero-banner.svg" alt="zotero-margin-export hero banner" width="100%"/>

<p align="center">
  <strong>Turn hidden Zotero sticky notes into always-visible margin callout cards while keeping highlights, underlines, and free-text right in place</strong><br/>
  <sub>Cross-Agent Zotero Annotation Exporter · Read-Only Snapshot · In-Place + Margin Sidebar · Offline & Zero API Key</sub>
</p>

<p align="center">
  <a href="./README.md">🇨🇳 中文</a> | 🇺🇸 <strong>English</strong>
</p>

<p align="center">
  <a href="https://github.com/A1rLn/zotero-margin-export/releases"><img src="https://img.shields.io/github/v/release/A1rLn/zotero-margin-export?style=flat-square&color=10B981" alt="Release"/></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg?style=flat-square" alt="License: AGPL-3.0"/></a>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB.svg?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"/>
  <a href="https://github.com/pymupdf/PyMuPDF"><img src="https://img.shields.io/badge/Engine-PyMuPDF-F59E0B.svg?style=flat-square" alt="Engine: PyMuPDF"/></a>
  <img src="https://img.shields.io/badge/Agents-Antigravity%20%7C%20Codex%20%7C%20Claude%20Code%20%7C%20Cursor-8B5CF6.svg?style=flat-square" alt="Cross-Agent"/>
  <img src="https://img.shields.io/badge/API%20Key-Not%20Required-10B981.svg?style=flat-square" alt="No API Key"/>
</p>

</div>

---

## ✨ v1.1.0 Highlights

Zotero's native PDF export embeds sticky-note comments as collapsed pop-up icons — invisible on mobile, tablets, browsers, or printed handouts unless you hover or click each one.

`zotero-margin-export` solves this cleanly offline with a single dependency (`PyMuPDF`):

- **🎯 Intuitive hybrid layout**: **Highlights (`type=1`)**, **underlines (`type=5`)**, **area boxes (`type=3`)**, **added free-text (`type=6`, with `rotation`)**, and **ink drawings (`type=4`)** stay **in place**. **Sticky notes (`type=2`)** (and commented area boxes) expand into an auto-widened right-margin sidebar.
- **📑 Automatic PDF Bookmarks / TOC**: Adds clickable outline entries for every annotated page via `set_toc()` (preserving existing source PDF outlines; opt out with `--no-toc`).
- **📝 Zero-cost Markdown notes (`--export-md`)**: Exports Obsidian/Notion-ready `*.notes.md` with YAML frontmatter, color/tag badges, quotes, comments, and `zotero://open-pdf/...` backlinks.
- **🎨 Filtering, two-column auto-expansion & incremental sync**: Filter by `--colors` / `--tags`; dense pages (`font < 7.5 pt`) automatically widen to a balanced **two-column sidebar**; `--skip-unchanged` skips unchanged PDFs in repeated batch runs.
- **🔒 Safe read-only snapshot & zero config**: Copies `zotero.sqlite` (+ WAL/journal) read-only, works while Zotero is running, auto-detects `prefs.js` and system CJK fonts on Windows/macOS/Linux.

---

## 🔄 How It Works

<div align="center">
  <img src="./assets/workflow-demo.svg" alt="zotero-margin-export animated workflow" width="100%"/>
</div>

---

## 👀 Preview

End-to-end render produced by `scripts/export_zotero_annotations.py` on a synthetic, copyright-free bilingual paper showing yellow highlights, blue underlines, red in-place free-text, and yellow/green sticky notes expanded into the right sidebar:

<div align="center">
  <img src="./assets/preview-margin-notes.png" alt="Demo preview of highlight, underline, in-place free text, and sticky notes in right margin sidebar" width="98%"/>
</div>

---

## 🚀 Installation

```bash
# Recommended one-command install
npx skills add A1rLn/zotero-margin-export -g
```

Manual global install folders:
- **Antigravity / Gemini**: `~/.gemini/config/skills/zotero-margin-export`
- **Codex**: `~/.codex/skills/zotero-margin-export`
- **Claude Code**: `~/.claude/skills/zotero-margin-export`
- **Cursor**: `~/.cursor/skills/zotero-margin-export`

Verify anytime:

```bash
python scripts/run_export.py doctor
```

---

## 💻 CLI Reference

```bash
python scripts/run_export.py doctor
python scripts/run_export.py list --collection "MyCollection"
python scripts/run_export.py export --query "NeRSP" --out "./NeRSP.annotated.pdf" --export-md --preview-pages "1"
python scripts/run_export.py export --collection "Tier 1" --out-dir "./exported" --export-md --skip-unchanged
python scripts/run_export.py export --query "NeRSP" --out "./red.pdf" --colors red,yellow --tags important --include-commented-highlights --uniform-width
python scripts/run_export.py preview --pdf "./out.pdf" --out-dir "./previews" --pages 1,2 --dpi 140
```

See [CHANGELOG.md](./CHANGELOG.md) and [GitHub Releases](https://github.com/A1rLn/zotero-margin-export/releases) for version history.

## 🙏 Acknowledgments

- [`PyMuPDF`](https://github.com/pymupdf/PyMuPDF) — fast vector PDF rendering and compression engine.
- [`Zotero`](https://www.zotero.org/) — open-source research reference manager.

## 📄 License

Released under [GNU Affero General Public License v3.0 (AGPL-3.0)](./LICENSE), matching `PyMuPDF`.
