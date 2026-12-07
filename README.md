# `project-propeller` · 项目推进器

**Zero-dependency strategic advisor & architecture radar Agent Skill — step out of coding tunnel vision to see what to build, optimize, test, and fix next.**  
**零第三方依赖的跨栈「项目推进器」Agent Skill：跳出编码隧道态，结合模块全景雷达与五层准确率护栏，给出有源码实证的新增功能、模块优化、模块测试与隐性暗雷诊断。**

Works across **Antigravity · Claude Code · Codex CLI · Cursor · Windsurf · OpenCode · ZCode · Cline / Roo Code · Gemini CLI**.

---

## Why `project-propeller`?

When you pause mid-project and ask an AI coding agent *"what should I do next?"*, generic prompts usually fail in one of three ways:

1. **The "Git Security Guard" trap** — spending half the answer nagging you to run `git commit` or update `.gitignore` instead of pushing the actual product forward.
2. **Textbook fluff ("万金油废话")** — suggesting *"add monitoring, improve performance, write more docs"* that could apply to any repo on Earth, or proposing features that already exist half-wired in a subdirectory.
3. **Green-unit-test illusion** — missing silent structural traps hidden behind passing unit tests: unwired "tested-only" modules (`tested_only_unwired_in_prod`), frontend/backend `/api/...` route mismatches, half-decoupled zombie guards, bare `except: pass` / empty `catch {}`, stale `?v=` static cache tags, or code modified hours after its paired tests.

`project-propeller` solves this with **two engines**:
- **Deterministic zero-dependency radar (`scripts/propel.py`)**: 100% Python 3.10+ stdlib, strictly read-only on your repository, zero background polling daemons.
- **Five-layer accuracy guardrail & directional briefing protocol (`SKILL.md` + `references/diagnostic-playbook.md`)**: grounds every recommendation in real files, prevents reinventing existing modules, filters out generic fluff, and ends with **2–3 natural, conversational starter prompts** instead of rigid micro-managed command checklists.

---

## Core Capabilities

### 1. Deterministic Cross-Stack Radar (`scripts/propel.py scan`)
One read-only command gathers 10 structured dimensions across **Python / Node / JS-TS / Rust / Go / C++** repositories:

- **`module_landscape` (v3 Module Panorama)**
  - `module_capability_map`: logical module sizes, largest coupling files, paired test counts, and `covered` / `untested` / `minimal` signals.
  - `unwired_module_candidates`: detects substantial modules that are only imported by tests (`tested_only_unwired_in_prod`) or completely unreferenced in production — catching "implemented & tested, never wired to users" gaps automatically.
  - `maturity_stage`: classifies the project into `prototype_early` / `core_building` / `integration_and_qa` / `mature_iteration` to keep advice stage-appropriate.
- **`project_archetype`**: auto-detects `web_app`, `desktop_gui`, `hybrid_desktop_and_web`, `agent_plugin_or_mcp`, `agent_plugin_or_mcp_with_ui`, or `cli_sdk_or_daemon` so verification advice matches your real runtime surface.
- **`deep_code_probes`**: FastAPI/Express `/api/...` wiring gaps, Python `except: pass` & JS empty `catch {}`, zombie guards after deprecated comments, hardcoded personal paths across Windows/macOS/Linux, HTML `?v=` cache drift, and word-boundary stale paired tests.
- **`worktree_triage` (4-bucket safety)** — protects in-flight WIP (`<15m` or mid-edit syntax error) from false alarms, separates runtime artifacts (`.log/.err/.sqlite`) from real business changes, and flags real merge conflicts or high-entropy secrets (while filtering synthetic hex/dummy test fixtures).
- **`governance_and_drift` + optional `MapleMem` bridge** — aligns live constraints (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.anchorline/baseline.json`, `HANDOFF.md`) and optional local [MapleMem](https://github.com/redmaplewww/MapleMeM) recent 72h session digests so the agent never re-proposes rejected ideas.

### 2. Five-Layer Accuracy Guardrails
1. **Read `module_landscape` first** — understand module coverage, orphan capabilities, and maturity stage before proposing anything.
2. **Two proofs per recommendation ("两张证")** — every optimization/test/pitfall needs a verified `file:///...#L` line anchor; every new-feature idea must pass deduplication against existing modules and unwired candidates.
3. **Three-way truth alignment** — recent human decisions & mute list (`mutes.json`) always override stale `README.md` / `TODO.md`.
4. **Three-question fluff filter ("万金油淘汰三问")** — *Swap-Project-Name test*, *Concrete User-Value test*, and *Stage-Fit test*.
5. **Cross-round memory & mute loop** — tracks code snippet hashes across rounds (`intact` / `shifted` / `changed` / `missing`), escalates persistent blockers (`[跨 N 轮未清 · 风险放大]`), and permanently silences rejected topics via `mute`.

### 3. Ultra-Fast Optional Return-Back Hook (`scripts/hook_fast.py`)
- Zero background polling daemons.
- Runs under `python -S -X utf8` (~40ms empty-path latency, zero `git` subprocesses).
- Notifies at most once per `conversationId` when you leave an unread brief before stepping away, and quietly steps aside (without acknowledging) if your first message is an urgent firefighting/error prompt.

---

## Strict Read-Only Safety Guarantees ("五零安全铁律")

1. **Zero repo writes** — never edits, creates, or deletes files inside the inspected project.
2. **Zero Git mutations** — read-only `status`/`diff`/`log`/`worktree list` only (never `commit`, `reset`, `checkout`, `stash`, or `push`).
3. **Zero service/GUI disruption** — never starts or stops servers, Docker containers, databases, or browsers.
4. **Zero external tracker mutation** — brief snapshots and mute lists live strictly outside the repo under `~/.agents/propeller/<slug>-<hash8>/`.
5. **Zero secret reads & WIP protection** — never opens `.env` or credential vaults; protects `<15m` in-flight edits from false alarms.

---

## Installation

### Option 1: One-Command Universal Skill Install (`npx skills`)
```bash
npx skills add redmaplewww/project-propeller
```

### Option 2: Manual Clone (Antigravity / Claude Code / Codex CLI / Cursor / ZCode)
Clone into your global or project skills directory (e.g. `~/.agents/skills/project-propeller` or `~/.claude/skills/project-propeller`):

```bash
git clone https://github.com/redmaplewww/project-propeller.git ~/.agents/skills/project-propeller
```

### Verify & (Optional) Wire the Fast Hook
```bash
# 1. Run built-in isolated cross-platform self-test (Python 3.10+ stdlib only)
python -B -X utf8 ~/.agents/skills/project-propeller/scripts/propel.py selftest

# 2. (Optional, for Antigravity / Gemini hooks.json) Idempotently wire hook_fast.py
python -B -X utf8 ~/.agents/skills/project-propeller/scripts/propel.py install-hook
```

---

## Usage

Simply ask your AI agent inside any project:

- *"用项目推进器复盘一下当前项目，思考下一步该做什么"*
- *"帮我查一下这个项目的隐性隐患和模块短板，给出推进建议"*
- *"给当前项目生成一份推进简报留待下次开工看"*
- *"把「XX 建议」静音掉，以后别再提了"*

### CLI Quick Reference

```bash
# Deterministic multi-dimensional radar scan (JSON stdout, 100% read-only)
python scripts/propel.py scan --project /path/to/repo

# Persist a brief with automatic code-anchor hashing & cross-round tracking
python scripts/propel.py save-brief --project /path/to/repo --markdown-file brief.md --mark-read

# Re-verify anchor health (intact / shifted / changed / missing) & read latest brief
python scripts/propel.py brief --project /path/to/repo --mode full

# Acknowledge brief & clear fast unread index
python scripts/propel.py ack --project /path/to/repo

# Permanently mute / unmute / list rejected directions for a project
python scripts/propel.py mute "topic keyword" --project /path/to/repo --reason "out of scope"
python scripts/propel.py list-mutes --project /path/to/repo
python scripts/propel.py unmute "topic keyword" --project /path/to/repo
```

---

## Output Format (v3)

Every propulsion brief stays concise (~1.5 screens) and structured into 4 clear sections:

1. **一、当前阶段判断** — maturity stage, ready capabilities, real structural gaps, and obsolete plan items to cut.
2. **二、项目推进建议（新增功能 · 模块优化 · 模块测试）** — forward-looking proposals grounded in source anchors and concrete user value.
3. **三、顺手避坑（Top 1–2 真实暗雷）** — only real runtime/wiring traps (Git hygiene is demoted to at most 1 optional footnote line).
4. **四、可选开工提示词（方向型，挑一个直接发）** — 2–3 natural, conversational starter prompts you can copy straight into chat without rigid boilerplate.

---

## Repository Structure

```text
project-propeller/
├── SKILL.md                              # Main protocol, 5-layer accuracy guardrails & v3 template
├── scripts/
│   ├── propel.py                         # Zero-dependency cross-stack radar, landscape & brief CLI
│   └── hook_fast.py                      # ~40ms python -S PreInvocation unread-brief hook
├── references/
│   ├── diagnostic-playbook.md            # Module landscape, fluff filter & deep probe playbook
│   └── brief-and-hook-guide.md           # Hook deployment, mute-list & anchor verification guide
├── tests/
│   └── test_propeller.py                 # Portable cross-platform pytest suite (tmp_path isolated)
├── .github/workflows/ci.yml              # Windows / Linux / macOS CI (Python 3.10 & 3.12)
├── LICENSE                               # MIT License
└── README.md
```

---

## Running Tests Locally

```bash
python -B -X utf8 scripts/propel.py selftest
python -B -X utf8 -m pytest -v -p no:cacheprovider tests/test_propeller.py
```

---

## License

[MIT](./LICENSE)
