<div align="center">

<img src="./assets/hero-banner.svg" alt="zotero-margin-export hero banner" width="100%"/>

<p align="center">
  <strong>把 Zotero 里的隐藏便签、高亮、下划线、新增文字，一键导出为「打开即见批注」的独立 PDF</strong><br/>
  <sub>Cross-Agent Zotero Annotation Exporter · Read-Only Snapshot · In-Place + Margin Sidebar · Offline & Zero API Key</sub>
</p>

<p align="center">
  🇨🇳 <strong>中文</strong> | <a href="./README_EN.md">🇺🇸 English</a>
</p>

<p align="center">
  <a href="https://github.com/A1rLn/zotero-margin-export/releases"><img src="https://img.shields.io/github/v/release/A1rLn/zotero-margin-export?style=flat-square&color=10B981" alt="Release"/></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg?style=flat-square" alt="License: AGPL-3.0"/></a>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB.svg?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"/>
  <a href="https://github.com/pymupdf/PyMuPDF"><img src="https://img.shields.io/badge/Engine-PyMuPDF-F59E0B.svg?style=flat-square" alt="Engine: PyMuPDF"/></a>
  <img src="https://img.shields.io/badge/Agents-Antigravity%20%7C%20Codex%20%7C%20Claude%20Code%20%7C%20Cursor-8B5CF6.svg?style=flat-square" alt="Cross-Agent"/>
  <img src="https://img.shields.io/badge/API%20Key-Not%20Required-10B981.svg?style=flat-square" alt="No API Key"/>
</p>

<p align="center">
  <a href="#-v110-核心亮点">核心亮点</a> ·
  <a href="#-工作原理动画演示">工作原理</a> ·
  <a href="#-效果预览">效果预览</a> ·
  <a href="#-环境要求与组件说明">依赖组件</a> ·
  <a href="#-安装步骤">安装步骤</a> ·
  <a href="#-使用方式">使用方式</a> ·
  <a href="#-更新日志">更新日志</a>
</p>

</div>

---

## ✨ v1.1.0 核心亮点

Zotero 原生导出的 PDF 批注有一个常见痛点：**便签注释（Sticky Note）默认是折叠图标**，导出发给导师、同学或拷到 iPad / 微信后，不点开根本看不到写的内容。

`zotero-margin-export` 用极简纯本地矢量方案一次解决：

- **🎯 符合直觉的混合排版**：**高亮、下划线、区域框 (`type=3`)、新增文字（含旋转角度 `rotation`）、手绘笔画**全部**原地保留**；**便签注释**与带评论区域框自动展开到右侧白边栏（没有卡片的页面完全不加宽）。
- **📑 自动写入批注页书签目录（TOC）**：长论文打开左侧大纲栏一点直达所有记过批注的页面（保留原 PDF 已有目录；可加 `--no-toc` 关闭）。
- **📝 零成本导出 `*.notes.md` 批注汇总（`--export-md`）**：按页码阅读顺序导出高亮原句、颜色/标签、评论，并附带 `zotero://open-pdf/...` 一键回跳链接！
- **🎨 颜色/标签筛选 + 双列防挤右栏 + 增量跳过**：支持 `--colors red,yellow`、`--tags 重点`；单页便签过于密集（字号 `< 7.5 pt`）时**自动拓展为双列右栏**；批量重跑加 `--skip-unchanged` 秒跳过未改动文件。
- **🔒 100% 只读快照 & 跨平台零配置**：临时复制 `zotero.sqlite`（含 WAL / journal）只读打开，Zotero 运行中随时可导；自动解析 `prefs.js` 与系统中文字体，**唯一依赖 `PyMuPDF`**。

| Zotero 标注类型 | 默认导出位置 | 可选开关 |
| :--- | :---: | :---: |
| **高亮文本 (`type=1`)** | 原文半透明高亮 | `--include-commented-highlights` / `--all-highlights-in-sidebar` |
| **下划线文本 (`type=5`)** | 原文下方清晰彩色下划线 | 同上 |
| **区域截图框 (`type=3`)** | 原位置彩色虚线框 | 附带评论时自动拉出侧边卡片 |
| **新增文字 (`type=6`)** | 原位置、原字号、原颜色、**原旋转角度** | — |
| **手写笔 (`type=4`)** | 原位置原始矢量笔画 | — |
| **便签 / 笔记注释 (`type=2`)** | **右侧自动加宽批注栏卡片**（密集自动双列） | 默认展开，无需点开 |

---

## 🔄 工作原理（动画演示）

<div align="center">
  <img src="./assets/workflow-demo.svg" alt="zotero-margin-export animated workflow" width="100%"/>
</div>

---

## 👀 效果预览

以下预览图由本仓库脚本 `export_zotero_annotations.py` 对**合成演示论文**端到端渲染生成（无版权与隐私信息），完整展示「黄色高亮 + 蓝色下划线 + 红色原地新增文字 + 黄色/绿色右侧展开便签卡片」效果：

<div align="center">
  <img src="./assets/preview-margin-notes.png" alt="Demo preview of highlight, underline, in-place free text, and sticky notes in right margin sidebar" width="98%"/>
</div>

---

## 🧩 环境要求与组件说明

| 组件 | 是否必需 | 说明 |
| :--- | :---: | :--- |
| **Python `3.10+`** | 必需 | 标准库启动器负责自动引导依赖 |
| **`PyMuPDF >=1.24.0`** | 自动安装 | **唯一核心依赖**（若已装 `uv` 或指定 `ZOTERO_EXPORT_PYTHON` 可直接复用） |
| **Zotero 本地文库** | 必需 | 支持 Windows / macOS / Linux，支持 `storage:` 内置附件与 `attachments:` 链接附件 |
| **支持 Skills 的 AI Agent** | 可选 | **Antigravity / Gemini**、**Codex**、**Claude Code**、**Cursor**；也可纯命令行独立运行 |
| **Zotero 插件 / API Key** | **不需要** | 无需安装任何 Zotero 插件，无需联网或任何付费 Key |

---

## 🚀 安装步骤

### 方式一：一键安装（推荐）

```bash
npx skills add A1rLn/zotero-margin-export -g
```

### 方式二：手动克隆到各 Agent 的全局 Skill 目录

| Agent | Windows 全局目录 | macOS / Linux 全局目录 |
| :--- | :--- | :--- |
| **Antigravity / Gemini** | `%USERPROFILE%\.gemini\config\skills\zotero-margin-export` | `~/.gemini/config/skills/zotero-margin-export` |
| **Codex** | `%USERPROFILE%\.codex\skills\zotero-margin-export` | `~/.codex/skills/zotero-margin-export` |
| **Claude Code** | `%USERPROFILE%\.claude\skills\zotero-margin-export` | `~/.claude/skills/zotero-margin-export` |
| **Cursor** | `%USERPROFILE%\.cursor\skills\zotero-margin-export` | `~/.cursor/skills/zotero-margin-export` |

### ✅ 安装后自检

```bash
python scripts/run_export.py doctor
```

若 Zotero 数据目录在非常规位置，可显式传 `--zotero-data /path/to/ZoteroData` 或设置环境变量 `ZOTERO_DATA_DIR`。

---

## 💻 使用方式

### 在任意 AI Agent 中直接对话触发

```text
用 zotero-margin-export 把 Zotero 里 NeRSP 的批注导出成带侧边栏的 PDF
```

更多常用表达：
- **先看哪些论文有批注**：`帮我列出 Zotero 里所有带批注的 PDF`
- **按分类批量导出**：`把 PolarDepth_GS 分类下所有带批注的论文批量导到 ./exported`
- **把带评论的高亮也拉到侧边栏**：`高亮如果有写评论的话，也帮我放进右侧批注栏`
- **统一页宽方便连续翻页**：`导出时所有页面都统一宽度，别只加宽有便签的页`

### 直接调用命令行 CLI

```bash
# 0. 环境与字体自检
python scripts/run_export.py doctor

# 1. 列出带批注的 PDF（支持按分类或标题筛选）
python scripts/run_export.py list
python scripts/run_export.py list --collection "PolarDepth_GS"
python scripts/run_export.py list --query "NeRSP"

# 2. 导出单篇 PDF + Markdown 批注汇总（含 Zotero 回跳链接）+ 预览图
python scripts/run_export.py export --query "NeRSP" --out "./NeRSP.annotated.pdf" --export-md --preview-pages "1"

# 3. 按分类批量增量导出（跳过未改动文件）
python scripts/run_export.py export --collection "Tier 1" --out-dir "./exported" --export-md --skip-unchanged

# 4. 按颜色/标签筛选 + 带评论高亮展开 + 统一全页宽度
python scripts/run_export.py export --query "NeRSP" --out "./red.pdf" --colors red,yellow --tags 重点 --include-commented-highlights --uniform-width
```

| 子命令 | 作用 |
| :--- | :--- |
| `doctor` | 检查 Python、`PyMuPDF`、Zotero 数据目录与中文字体 |
| `list` | 列出所有带批注 PDF（含分类路径、批注数量与类型） |
| `export` | 单篇或批量导出为独立可阅读 PDF（默认无损压缩） |
| `preview` | 将导出 PDF 指定页渲染为 PNG 便于视觉抽检 |

---

## 📁 仓库结构

```text
zotero-margin-export/
├── SKILL.md                          # 跨 Agent 通用技能规范（v1.0.0）
├── AGENTS.md                         # 本地工作区约定
├── README.md                         # 中文主文档
├── README_EN.md                      # English documentation
├── CHANGELOG.md                      # 版本更新日志
├── LICENSE                           # GNU AGPL-3.0 开源协议
├── .github/workflows/ci.yml          # GitHub Actions CI
├── tests/
│   └── test_exporter.py              # 单元测试（免装 PyMuPDF 亦可跑通核心用例）
├── assets/
│   ├── hero-banner.svg               # 顶部动态架构 Banner
│   ├── workflow-demo.svg             # 三阶段动画流程图
│   └── preview-margin-notes.png      # 合成论文四类批注混合导出实测图
└── scripts/
    ├── run_export.py                 # 纯标准库启动器（自动引导 PyMuPDF）
    └── export_zotero_annotations.py  # 只读快照 + PyMuPDF 矢量导出核心
```

---

## ❓ 常见问题

<details>
<summary><b>Q1: Zotero 开着的时候能直接运行吗？会不会损坏数据库？</b></summary>
<p>完全可以。脚本每次都会把 <code>zotero.sqlite</code> 连同 <code>-wal</code> / <code>-shm</code> / <code>-journal</code> 复制到系统临时目录并只读打开，结束自动清理，全程不触碰原库和原 PDF。</p>
</details>

<details>
<summary><b>Q2: 和 <code>paper-bilingual-skill</code> 可以搭配使用吗？</b></summary>
<p>非常适合串联：先用 <a href="https://github.com/A1rLn/paper-bilingual-skill"><code>paper-bilingual-skill</code></a> 把英文论文翻译成双语 PDF 并导入 Zotero 精读批注，读完后再用本工具一键导出带侧边批注的分享版 PDF！</p>
</details>

<details>
<summary><b>Q3: 为什么我用某些插件导出的 Zotero 批注有乱码方块 <code>□</code>？</b></summary>
<p>Zotero 文本高亮偶尔携带非 BMP Emoji / OCR 标记符号（如 <code>🔤</code>），普通中文字体不包含这些字形。本脚本已内置 <code>sanitize_text()</code> 自动过滤。</p>
</details>

---

## 📜 更新日志

完整变更记录请查看 [CHANGELOG.md](./CHANGELOG.md) 与 [GitHub Releases](https://github.com/A1rLn/zotero-margin-export/releases)。

## 🙏 致谢

- [`PyMuPDF`](https://github.com/pymupdf/PyMuPDF)：高速矢量 PDF 解析、字体排版与无损压缩引擎。
- [`Zotero`](https://www.zotero.org/)：优秀的开源文献管理工具。

## 📄 开源协议

本项目基于 [GNU Affero General Public License v3.0 (AGPL-3.0)](./LICENSE) 开源发布（与核心依赖 `PyMuPDF` 保持一致）。
