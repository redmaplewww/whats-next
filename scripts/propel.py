#!/usr/bin/env python3
"""Project Propeller (Portable Universal Edition) — Zero-dependency deterministic repo radar,
project archetype detector (Web / Desktop GUI / CLI-SDK / Agent-Plugin-MCP), MapleMem bridge,
multi-language static probes, 4-bucket worktree triage, mute-list, cross-round P0 escalation,
and cross-OS hook installer + built-in selftest.

100% Python standard library. Strictly READ-ONLY on target repositories.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any
from urllib.parse import unquote, urlparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
    "dist", "build", "target", "data", "output", "outputs", ".agents",
    ".gh-ref", ".gitscope", "vendor", "third_party", "3rdparty", "external",
    ".cache", "coverage", "htmlcov", ".idea", ".vscode",
}

SECRET_REGEX = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
JSON_KEY_SECRET_REGEX = re.compile(
    r"""["'](?:api[_-]?key|apiKey|auth[_-]?token|access[_-]?token|bearer[_-]?token|secret|password)["']\s*:\s*["']([^"'\s]{12,})["']"""
)
BENIGN_SECRET_HINTS = (
    "dummy", "fixture", "example", "sample", "mock", "fake", "placeholder",
    "redacted", "abcdefghijklmnop", "your_", "<", "${", "env.",
)
SYNTHETIC_SECRET_MOTIFS = ("1234567890abcdef", "0123456789abcdef", "abcdef1234567890", "deadbeefdeadbeef")


def _looks_like_synthetic_secret(token: str, window: str = "") -> bool:
    """Recognise hand-written fixture tokens (repeated/sequential bodies) as non-secrets."""
    low = token.lower()
    if low.startswith("-----begin"):
        block = [ln.strip() for ln in window.lower().splitlines() if ln.strip()][:12]
        joined = "".join(block)
        if any(motif in joined for motif in SYNTHETIC_SECRET_MOTIFS):
            return True
        # A hand-written fixture block is tiny; a real RSA/EC key body is hundreds of chars.
        if "-----end" in joined and len(joined) < 160:
            return True
        if len(block) >= 2 and len(block[1]) < 48 and "-----end" not in joined:
            return True
        return False
    body = re.sub(r"^(?:sk-[a-z]+-?|gh[pousr]_|github_pat_|AIza)", "", low)
    if not body:
        return False
    if any(motif in body for motif in SYNTHETIC_SECRET_MOTIFS):
        return True
    for size in range(1, min(17, len(body) // 2 + 1)):
        block = body[:size]
        if block and body == block * (len(body) // size):
            return True
    return False
CONFLICT_REGEX = re.compile(r"^(?:<{7} |={7}$|>{7} )", re.MULTILINE)
MD_LINK_REGEX = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
FILE_URI_LINK_REGEX = re.compile(r"\[([^\]]+)\]\((file:///[^)\n]+?)\)")
TODO_MARKER_REGEX = re.compile(r"\b(?:TODO|FIXME|HACK|XXX|NotImplementedError)\b")

RUNTIME_ARTIFACT_EXTS = {".err", ".log", ".out", ".pid", ".tmp", ".sqlite", ".sqlite3", ".db", ".db-wal", ".db-shm"}
LOCAL_CONFIG_NAME_RX = re.compile(r"(?:^|/)(?:test-[^/]*\.config\.json|[^/]*\.local\.[^/]+|local\.config\.[^/]+)$", re.IGNORECASE)
NON_SOURCE_BULK_PREFIXES = (".gh-ref/", ".gitscope/", "data/", "output/", "outputs/", "logs/", "tmp/")

PY_ROUTE_DECORATOR_RX = re.compile(
    r"@(?P<obj>[A-Za-z_][A-Za-z0-9_]*)\.(?P<method>get|post|put|delete|patch|api_route)\(\s*[\"'](?P<path>/[^\"']*)[\"']"
)
PY_ROUTER_PREFIX_RX = re.compile(
    r"(?P<var>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*APIRouter\([^)]*?prefix\s*=\s*[\"'](?P<prefix>/[^\"']+)[\"']",
    re.DOTALL,
)
PY_INCLUDE_PREFIX_RX = re.compile(
    r"include_router\([^)]*?prefix\s*=\s*[\"'](?P<prefix>/[^\"']+)[\"']"
)
JS_EXPRESS_ROUTE_RX = re.compile(
    r"\b(?:app|router)\.(?:get|post|put|delete|patch)\(\s*[\"'](?P<path>/api/[^\"']+)[\"']"
)
FE_API_CALL_RX = re.compile(
    r"(?:\b(?:fetch|api)\s*\(\s*|\baxios\.(?:get|post|put|delete|patch)\s*\(\s*)(?P<q>[`\"'])(?P<url>/api/[^`\"'\s)]+)(?P=q)"
)
HTML_ASSET_VER_RX = re.compile(
    r"""(?:src|href)\s*=\s*["']/?(?P<asset>(?:static|assets|web)/[^"'?#]+\.(?:js|mjs|css))\?v=(?P<ver>[^"']+)["']"""
)
PY_BARE_EXCEPT_SWALLOW_RX = re.compile(
    r"^[ \t]*except(?:\s+[A-Za-z0-9_., ()]+)?\s*:\s*(?:#.*)?\n[ \t]*(?:pass|continue)\b",
    re.MULTILINE,
)
JS_EMPTY_CATCH_RX = re.compile(
    r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://[^\n]*\n\s*|/\*[\s\S]*?\*/\s*)*\}",
    re.MULTILINE,
)
ZOMBIE_GUARD_COMMENT_RX = re.compile(
    r"(?:#|//)[^\n]*(?:no longer required|deprecated|已解耦|不再需要|已废弃)[^\n]*\n(?:[ \t]*[^\n]+\n){0,2}?[ \t]*(?:return\b|[\w.]+\.disabled\s*=)",
    re.IGNORECASE,
)
HARDCODED_USER_PATH_RX = re.compile(
    r"""(?:[A-Za-z]:\\{1,2}Users\\{1,2}[A-Za-z0-9_.-]+|[A-Za-z]:/Users/[A-Za-z0-9_.-]+|/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/|[A-Za-z]:[/\\][^"'`\s]*Syncdisk)"""
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def state_home() -> Path:
    override = os.environ.get("PROPELLER_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".agents" / "propeller").resolve()


def shadow_memory_db_path() -> Path:
    override = os.environ.get("SHADOW_MEMORY_HOME", "").strip()
    base = Path(override).expanduser() if override else (Path.home() / ".shadow-memory")
    return (base / "memory.sqlite").resolve()


def run_git(cwd: Path, args: list[str], timeout: int = 12) -> tuple[int, str, str]:
    cmd = ["git", "-c", "core.quotePath=false", "-C", str(cwd), *args]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def normalize_project_root(raw_path: str | Path) -> Path:
    candidate = Path(raw_path).expanduser().resolve()
    if candidate.is_file():
        candidate = candidate.parent
    cur = candidate
    while True:
        if (cur / ".git").exists() or (cur / ".anchorline").is_dir():
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    rc, out, _ = run_git(candidate, ["rev-parse", "--show-toplevel"])
    if rc == 0 and out.strip():
        return Path(out.strip()).resolve()
    return candidate


def resolve_project_or_error(raw_path: str | Path) -> Path | None:
    """Normalize --project; return None after emitting a JSON error when the path is absent."""
    root = normalize_project_root(raw_path)
    if not root.exists() or not root.is_dir():
        print(json.dumps({"error": "project_not_found", "project_root": str(root)}, ensure_ascii=False), file=sys.stderr)
        return None
    return root


def project_state_dir(project_root: Path) -> Path:
    norm = os.path.normcase(str(project_root.resolve()))
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:8]
    slug = re.sub(r"[^\w.-]+", "-", project_root.name, flags=re.UNICODE).strip("-_") or "workspace"
    return state_home() / f"{slug}-{digest}"


def update_unread_index(project_root: Path, meta_path: Path | None, *, is_unread: bool) -> None:
    home = state_home()
    home.mkdir(parents=True, exist_ok=True)
    idx_file = home / "unread_index.json"
    data: dict[str, Any] = {"entries": {}}
    if idx_file.is_file():
        try:
            data = json.loads(idx_file.read_text(encoding="utf-8"))
            if not isinstance(data.get("entries"), dict):
                data["entries"] = {}
        except Exception:
            data = {"entries": {}}

    norm_key = os.path.normcase(str(project_root.resolve()))
    if is_unread and meta_path is not None:
        data["entries"][norm_key] = str(meta_path.resolve())
    else:
        data["entries"].pop(norm_key, None)

    data["entries"] = {k: v for k, v in data["entries"].items() if Path(v).is_file()}
    data["updated_at"] = utc_now_iso()
    idx_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _is_skippable_dir(name: str) -> bool:
    low = name.lower()
    if name in SKIP_DIRS:
        return True
    # Portable virtualenv / vendored dependency trees (e.g. .build-venv, twin-build-venv, site-packages)
    return low.endswith("venv") or low.endswith("site-packages")


def iter_workspace_files(root: Path, max_files: int = 8000) -> list[Path]:
    results: list[Path] = []
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = [
            d
            for d in dirnames
            if not _is_skippable_dir(d)
            and not (rel_dir == Path(".") and d in {".project-to-act", ".anchorline"})
            and not str(rel_dir / d).replace("\\", "/").startswith(".project-to-act/local")
        ]
        for fname in filenames:
            results.append(Path(dirpath) / fname)
            count += 1
            if count >= max_files:
                return results
    return results


def detect_project_archetype(root: Path, all_files: list[Path]) -> dict[str, Any]:
    stacks: list[str] = []
    manifest_text = ""
    for mf in ("pyproject.toml", "requirements.txt", "setup.py", "package.json", "Cargo.toml", "go.mod", "CMakeLists.txt", "plugin.json"):
        p = root / mf
        if p.is_file():
            try:
                manifest_text += "\n" + p.read_text(encoding="utf-8", errors="ignore").lower()
            except OSError:
                pass

    rels = [str(fp.relative_to(root)).replace("\\", "/") for fp in all_files]
    exts = {fp.suffix.lower() for fp in all_files}

    if (root / "pyproject.toml").is_file() or (root / "requirements.txt").is_file() or ".py" in exts:
        stacks.append("python")
    if (root / "package.json").is_file() or any(e in exts for e in (".js", ".mjs", ".ts", ".tsx")):
        stacks.append("node_js_ts")
    if (root / "Cargo.toml").is_file() or ".rs" in exts:
        stacks.append("rust")
    if (root / "go.mod").is_file() or ".go" in exts:
        stacks.append("go")
    if (root / "CMakeLists.txt").is_file() or any(e in exts for e in (".cpp", ".cc", ".cu", ".h", ".hpp")):
        stacks.append("cpp_native")

    is_plugin_or_mcp = (
        (root / "plugin.json").is_file()
        or (root / "mcp_config.json").is_file()
        or (root / "SKILL.md").is_file()
        or any(r.endswith("mcp_server.py") for r in rels)
        or "fastmcp" in manifest_text
    )
    is_desktop_gui = any(
        kw in manifest_text for kw in ("pyside6", "pyside2", "pyqt5", "pyqt6", "wxpython", "customtkinter", "electron", "tauri")
    ) or any("/ui/" in f"/{r}" and r.endswith(".py") for r in rels)

    has_web_surface = (
        any(
            ("/static/" in f"/{r}" or "/frontend/" in f"/{r}" or "/public/" in f"/{r}" or "/web/" in f"/{r}")
            and r.endswith((".html", ".vue", ".tsx", ".jsx", ".svelte"))
            for r in rels
        )
        or any(r.endswith(("web_hub.py", "capsule_ui.py")) for r in rels)
        or any(kw in manifest_text for kw in ("fastapi", "flask", "django", "next", "vite", "react", "vue", "svelte"))
    )

    if is_plugin_or_mcp:
        surface = "agent_plugin_or_mcp_with_ui" if has_web_surface else "agent_plugin_or_mcp"
        verification_hint = (
            "MCP 协议/工具实调 + 已部署插件目录同步校验 + Web/Capsule 界面真实回环走查"
            if has_web_surface
            else "MCP 协议/Skill 指令链实调 + 已部署目录一致性校验"
        )
    elif is_desktop_gui and has_web_surface:
        surface = "hybrid_desktop_and_web"
        verification_hint = "桌面真实窗口/OpenGL 抓图走查 + 内嵌 Web 视图联验"
    elif is_desktop_gui:
        surface = "desktop_gui"
        verification_hint = "桌面 GUI 真实窗口渲染与信号槽交互走查（避免仅跑 offscreen/headless 单测）"
    elif has_web_surface:
        surface = "web_app"
        verification_hint = "真实浏览器 DOM/CSS 与流式接口联调走查（避免仅跑进程内 TestClient/jsdom）"
    else:
        surface = "cli_sdk_or_daemon"
        verification_hint = "真实子进程/CLI 端到端链路与真实外部依赖联验（无需浏览器 UI 走查）"

    return {
        "stacks": stacks,
        "surface_kind": surface,
        "recommended_real_surface_check": verification_hint,
    }


def compute_state_fingerprint(root: Path) -> dict[str, Any]:
    is_git = (root / ".git").exists()
    if not is_git:
        rc, _, _ = run_git(root, ["rev-parse", "--git-dir"])
        is_git = rc == 0

    if not is_git:
        entries: list[str] = []
        for fp in sorted(iter_workspace_files(root, max_files=3000)):
            try:
                st = fp.stat()
                rel = str(fp.relative_to(root)).replace("\\", "/")
                entries.append(f"{rel}|{st.st_size}|{st.st_mtime_ns}")
            except OSError:
                continue
        digest = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
        return {"is_git": False, "head_sha": None, "branch": None, "file_count": len(entries), "state_fingerprint": digest}

    rc_head, head_sha, _ = run_git(root, ["rev-parse", "HEAD"])
    rc_branch, branch, _ = run_git(root, ["branch", "--show-current"])
    rc_upstream, upstream_sha, _ = run_git(root, ["rev-parse", "@{u}"])
    _, porcelain, _ = run_git(root, ["status", "--porcelain=v1", "-uall"])

    lines = [ln for ln in porcelain.splitlines() if ln.strip()]
    sig_parts = [
        f"HEAD={head_sha.strip() if rc_head == 0 else ''}",
        f"BRANCH={branch.strip() if rc_branch == 0 else ''}",
        f"UPSTREAM={upstream_sha.strip() if rc_upstream == 0 else ''}",
    ]
    for ln in sorted(lines):
        raw_rel = ln[3:].strip().strip('"')
        if " -> " in raw_rel:
            raw_rel = raw_rel.split(" -> ", 1)[1].strip('"')
        fp = root / raw_rel
        if fp.is_file():
            try:
                st = fp.stat()
                sig_parts.append(f"{ln[:2]}|{raw_rel}|{st.st_size}|{int(st.st_mtime)}")
                continue
            except OSError:
                pass
        sig_parts.append(f"{ln[:2]}|{raw_rel}|missing")

    digest = hashlib.sha256("\n".join(sig_parts).encode("utf-8")).hexdigest()
    branch_clean = branch.strip() if rc_branch == 0 else ""
    return {
        "is_git": True,
        "head_sha": (head_sha.strip() or None) if rc_head == 0 else None,
        "branch": branch_clean or "DETACHED",
        "upstream_sha": (upstream_sha.strip() or None) if rc_upstream == 0 else None,
        "dirty_count": len(lines),
        "state_fingerprint": digest,
    }


def load_brief_meta(root: Path) -> dict[str, Any] | None:
    meta_file = project_state_dir(root) / "brief_meta.json"
    if not meta_file.is_file():
        return None
    try:
        return json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception:
        return None


def load_mutes(root: Path) -> list[dict[str, Any]]:
    mute_file = project_state_dir(root) / "mutes.json"
    if not mute_file.is_file():
        return []
    try:
        data = json.loads(mute_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_mutes(root: Path, mutes: list[dict[str, Any]]) -> Path:
    sdir = project_state_dir(root)
    sdir.mkdir(parents=True, exist_ok=True)
    mute_file = sdir / "mutes.json"
    mute_file.write_text(json.dumps(mutes, ensure_ascii=False, indent=2), encoding="utf-8")
    return mute_file


def _clean_or_reject_session_digest(title: str, outcome: str) -> str | None:
    t = (title or "").strip()
    o = (outcome or "").strip()
    if not t and not o:
        return None
    if o.startswith('{"kept":') or "Waiting for a message that calls on you" in o:
        return None
    if o.startswith("Created At:") and ("Created the following subagent:" in o or "Command exited with code" in o):
        return None
    if t.startswith("【注意：禁止调用 Agent 或 Skill") and o.startswith("【注意：禁止调用 Agent 或 Skill"):
        return None
    return o


def query_maplemem_context(root: Path, lookback_hours: float = 72.0) -> dict[str, Any]:
    db_file = shadow_memory_db_path()
    result: dict[str, Any] = {
        "available": False,
        "db_path": str(db_file),
        "active_decisions_and_constraints": [],
        "pending_learned_candidates": [],
        "recent_sessions": [],
    }
    if not db_file.is_file():
        return result

    try:
        norm_root = os.path.normcase(os.path.realpath(str(root)))
    except OSError:
        norm_root = os.path.normcase(str(root))
    smem_pid = hashlib.sha256(norm_root.encode("utf-8")).hexdigest()[:12]
    parent_norm = os.path.normcase(str(root.parent.resolve()))
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    try:
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        try:
            result["available"] = True
            proj_rows = conn.execute(
                "SELECT project_id, name, root FROM project WHERE project_id = ? OR LOWER(root) = ?",
                (smem_pid, norm_root.lower()),
            ).fetchall()
            pids = list({smem_pid, *(r["project_id"] for r in proj_rows)})
            placeholders = ",".join("?" for _ in pids)

            facts = conn.execute(
                f"""
                SELECT fact_id, kind, content, pinned, user_authored, updated_at
                FROM memory_fact
                WHERE project_id IN ({placeholders}) AND status = 'active'
                  AND kind IN ('decision', 'constraint', 'preference', 'handoff')
                ORDER BY pinned DESC, user_authored DESC, updated_at DESC
                LIMIT 15
                """,
                pids,
            ).fetchall()
            result["active_decisions_and_constraints"] = [
                {
                    "short_id": str(r["fact_id"])[:6],
                    "kind": r["kind"],
                    "content": str(r["content"])[:260],
                    "pinned": bool(r["pinned"]),
                    "user_authored": bool(r["user_authored"]),
                    "updated_at": r["updated_at"],
                }
                for r in facts
            ]

            pending = conn.execute(
                f"""
                SELECT fact_id, kind, content, source_agent, updated_at
                FROM memory_fact
                WHERE project_id IN ({placeholders}) AND status = 'pending' AND updated_at >= ?
                ORDER BY updated_at DESC
                LIMIT 12
                """,
                [*pids, cutoff_iso],
            ).fetchall()
            result["pending_learned_candidates"] = [
                {
                    "short_id": str(r["fact_id"])[:6],
                    "kind": r["kind"],
                    "content": str(r["content"])[:260],
                    "source_agent": r["source_agent"],
                    "updated_at": r["updated_at"],
                }
                for r in pending
            ]

            sessions = conn.execute(
                f"""
                SELECT agent, session_id, cwd, clean_title, summary, outcome, next_steps, updated_at
                FROM session_digest
                WHERE updated_at >= ?
                  AND (
                    project_id IN ({placeholders})
                    OR LOWER(cwd) LIKE ?
                    OR (LOWER(cwd) = ? AND (LOWER(clean_title) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(touched_files) LIKE ?))
                  )
                ORDER BY updated_at DESC
                LIMIT 35
                """,
                [
                    cutoff_iso,
                    *pids,
                    norm_root.lower().replace("\\", "%") + "%",
                    parent_norm.lower(),
                    f"%{root.name.lower()}%",
                    f"%{root.name.lower()}%",
                    f"%{root.name.lower()}%",
                ],
            ).fetchall()

            cleaned_sessions: list[dict[str, Any]] = []
            seen_outcomes: set[str] = set()
            for r in sessions:
                title = str(r["clean_title"] or "").strip()
                raw_outcome = str(r["outcome"] or r["summary"] or "").strip()
                outcome = _clean_or_reject_session_digest(title, raw_outcome)
                if outcome is None:
                    continue
                dedup_sig = (title[:50] + "|" + outcome[:80]).lower()
                if dedup_sig in seen_outcomes:
                    continue
                seen_outcomes.add(dedup_sig)
                cleaned_sessions.append({
                    "agent": r["agent"],
                    "session_id": str(r["session_id"])[:12],
                    "title": title[:120],
                    "outcome": outcome[:300],
                    "next_steps": str(r["next_steps"] or "")[:200],
                    "updated_at": r["updated_at"],
                })
                if len(cleaned_sessions) >= 10:
                    break
            result["recent_sessions"] = cleaned_sessions
        finally:
            conn.close()
    except sqlite3.Error as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def _normalize_api_route(raw_url: str) -> str:
    clean = raw_url.split("?", 1)[0].split("#", 1)[0].strip()
    clean = re.sub(r"\$\{[^}]+\}", "{param}", clean)
    clean = re.sub(r"\{[^{}/]+\}", "{param}", clean)
    clean = re.sub(r"<[^>/{}]+>", "{param}", clean)
    clean = re.sub(r"/:([A-Za-z_][A-Za-z0-9_]*)", "/{param}", clean)
    clean = re.sub(r"//+", "/", clean)
    return clean.rstrip("/") if len(clean) > 1 else clean


def _matches_stem_on_boundary(stem: str, test_filename_lower: str) -> bool:
    if not stem or len(stem) < 3:
        return False
    return bool(re.search(rf"(?:^|[_.-]){re.escape(stem)}(?:$|[_.-])", test_filename_lower))


def run_deep_code_probes(root: Path, all_files: list[Path], dirty_paths: set[str], is_git: bool) -> dict[str, Any]:
    now = time.time()
    recent_paths = set(dirty_paths)
    if is_git:
        rc, recent_out, _ = run_git(root, ["log", "-n", "3", "--name-only", "--pretty=format:"])
        if rc == 0:
            for ln in recent_out.splitlines():
                if ln.strip():
                    recent_paths.add(ln.strip().replace("\\", "/"))

    # Fallback for non-Git workspaces (or clean single-commit repos): inspect source files modified in last 72h
    if not recent_paths:
        timed_sources: list[tuple[float, str]] = []
        for fp in all_files:
            if fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".rs", ".go"}:
                try:
                    mt = fp.stat().st_mtime
                except OSError:
                    continue
                if (now - mt) <= 72 * 3600:
                    timed_sources.append((mt, str(fp.relative_to(root)).replace("\\", "/")))
        timed_sources.sort(reverse=True)
        recent_paths = {rel for _, rel in timed_sources[:40]}

    backend_routes: dict[str, list[str]] = {}
    frontend_calls: dict[str, list[str]] = {}
    all_include_prefixes: set[str] = set()
    all_test_files_lower: list[tuple[str, float]] = []
    prod_candidates: list[tuple[str, str, float, int]] = []
    smell_hits: list[dict[str, Any]] = []
    html_asset_versions: list[tuple[str, str, str]] = []
    py_route_raw: list[tuple[str, str, str, dict[str, str]]] = []

    for fp in all_files:
        rel = str(fp.relative_to(root)).replace("\\", "/")
        low_name = fp.name.lower()
        try:
            st = fp.stat()
        except OSError:
            continue

        is_test = (
            rel.startswith(("tests/", "test/"))
            or "/tests/" in rel
            or "/__tests__/" in rel
            or low_name.startswith("test_")
            or low_name.endswith(("_test.py", "_test.go", "_e2e.py", "_smoke.py", "_live.py"))
            or ".test." in low_name
            or ".spec." in low_name
        )
        if is_test:
            all_test_files_lower.append((low_name, st.st_mtime))

        if "vendor/" in rel or rel.startswith("docs/") or st.st_size > 800_000:
            continue

        if fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".html"}:
            try:
                txt = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            if fp.suffix == ".py" and not is_test:
                for inc_m in PY_INCLUDE_PREFIX_RX.finditer(txt):
                    all_include_prefixes.add(inc_m.group("prefix").rstrip("/"))
                router_prefixes = {
                    rm.group("var"): rm.group("prefix").rstrip("/")
                    for rm in PY_ROUTER_PREFIX_RX.finditer(txt)
                }
                for dm in PY_ROUTE_DECORATOR_RX.finditer(txt):
                    py_route_raw.append((rel, dm.group("obj"), dm.group("path"), router_prefixes))

            if fp.suffix in {".js", ".mjs", ".cjs", ".ts"} and not is_test:
                for em in JS_EXPRESS_ROUTE_RX.finditer(txt):
                    backend_routes.setdefault(_normalize_api_route(em.group("path")), []).append(rel)

            if fp.suffix in {".js", ".mjs", ".ts", ".tsx", ".vue", ".html"} and not is_test:
                for fm in FE_API_CALL_RX.finditer(txt):
                    norm_u = _normalize_api_route(fm.group("url"))
                    if norm_u.startswith("/api/"):
                        frontend_calls.setdefault(norm_u, []).append(rel)

            if fp.suffix == ".html":
                for hm in HTML_ASSET_VER_RX.finditer(txt):
                    html_asset_versions.append((rel, hm.group("asset"), hm.group("ver")))

            if not is_test and rel in recent_paths and fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx"}:
                if fp.suffix == ".py":
                    for sm in PY_BARE_EXCEPT_SWALLOW_RX.finditer(txt):
                        lineno = txt.count("\n", 0, sm.start()) + 1
                        smell_hits.append({
                            "kind": "silent_exception_swallow",
                            "path": rel,
                            "line": lineno,
                            "snippet": " ".join(sm.group(0).split())[:120],
                        })
                else:
                    for cm in JS_EMPTY_CATCH_RX.finditer(txt):
                        lineno = txt.count("\n", 0, cm.start()) + 1
                        smell_hits.append({
                            "kind": "silent_exception_swallow",
                            "path": rel,
                            "line": lineno,
                            "snippet": " ".join(cm.group(0).split())[:120],
                        })

                for zm in ZOMBIE_GUARD_COMMENT_RX.finditer(txt):
                    lineno = txt.count("\n", 0, zm.start()) + 1
                    smell_hits.append({
                        "kind": "zombie_guard_after_deprecated_comment",
                        "path": rel,
                        "line": lineno,
                        "snippet": " | ".join(s.strip() for s in zm.group(0).splitlines())[:150],
                    })
                for pm in HARDCODED_USER_PATH_RX.finditer(txt):
                    lineno = txt.count("\n", 0, pm.start()) + 1
                    smell_hits.append({
                        "kind": "hardcoded_machine_path",
                        "path": rel,
                        "line": lineno,
                        "snippet": pm.group(0)[:100],
                    })

            if not is_test and fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx"} and st.st_size >= 1500:
                prod_candidates.append((rel, fp.stem.lower(), st.st_mtime, st.st_size))

    for rel, obj_name, raw_path, local_prefixes in py_route_raw:
        candidates_full = set()
        local_pref = local_prefixes.get(obj_name, "")
        if raw_path.startswith("/api/"):
            candidates_full.add(_normalize_api_route(raw_path))
        if local_pref:
            candidates_full.add(_normalize_api_route(local_pref + "/" + raw_path.lstrip("/")))
        for inc_p in all_include_prefixes:
            combined = inc_p + "/" + (local_pref.lstrip("/") + "/" if local_pref else "") + raw_path.lstrip("/")
            candidates_full.add(_normalize_api_route(combined))
        for norm_r in candidates_full:
            if norm_r.startswith("/api/"):
                backend_routes.setdefault(norm_r, []).append(rel)

    fe_missing_be: list[dict[str, Any]] = []
    if backend_routes:
        for fe_route, callers in sorted(frontend_calls.items()):
            if fe_route in backend_routes:
                continue
            fe_missing_be.append({
                "normalized_endpoint": fe_route,
                "frontend_callers": sorted(set(callers))[:5],
            })

    cache_ver_warnings: list[dict[str, str]] = []
    for html_rel, asset_rel, ver_str in html_asset_versions:
        if asset_rel in dirty_paths and html_rel not in dirty_paths:
            cache_ver_warnings.append({
                "html_file": html_rel,
                "modified_asset": asset_rel,
                "current_version_query": ver_str,
                "detail": "静态资源已修改但 HTML 缓存版本号未同步刷新，浏览器可能命中旧缓存",
            })

    stale_test_modules: list[dict[str, Any]] = []
    generic_stems = {"app", "main", "index", "utils", "common", "base", "types", "config", "cli", "init", "__init__"}
    for rel, stem, code_mtime, _sz in prod_candidates:
        if (now - code_mtime) > 7 * 86400 or stem in generic_stems:
            continue
        clean_stem = re.sub(r"[-_](?:ui|api|routes|service|services)$", "", stem)
        matched_test_mtime = 0.0
        matched_test_names: list[str] = []
        for tname, tmtime in all_test_files_lower:
            if _matches_stem_on_boundary(stem, tname) or (
                clean_stem not in generic_stems and len(clean_stem) >= 4 and _matches_stem_on_boundary(clean_stem, tname)
            ):
                matched_test_mtime = max(matched_test_mtime, tmtime)
                matched_test_names.append(tname)
        if matched_test_names and (code_mtime - matched_test_mtime) > 6 * 3600 and rel in recent_paths:
            stale_test_modules.append({
                "module_path": rel,
                "code_newer_by_hours": round((code_mtime - matched_test_mtime) / 3600.0, 1),
                "paired_tests": sorted(set(matched_test_names))[:4],
            })

    stale_test_modules.sort(key=lambda x: -x["code_newer_by_hours"])

    by_kind: dict[str, list[dict[str, Any]]] = {}
    for hit in smell_hits:
        by_kind.setdefault(hit["kind"], []).append(hit)
    balanced_smells = (
        by_kind.get("zombie_guard_after_deprecated_comment", [])[:10]
        + by_kind.get("hardcoded_machine_path", [])[:10]
        + by_kind.get("silent_exception_swallow", [])[:10]
    )

    return {
        "api_wiring": {
            "backend_api_routes_count": len(backend_routes),
            "frontend_api_endpoints_count": len(frontend_calls),
            "frontend_calls_missing_backend_route": fe_missing_be[:15],
        },
        "recent_code_smells": balanced_smells,
        "static_cache_version_drift": cache_ver_warnings[:10],
        "code_newer_than_paired_tests": stale_test_modules[:12],
    }


def _is_untracked_runtime_or_local_artifact(norm_rel: str, status_code: str) -> bool:
    if status_code != "??":
        return False
    if norm_rel.startswith(NON_SOURCE_BULK_PREFIXES):
        return True
    p = Path(norm_rel)
    ext = p.suffix.lower()
    if ext in RUNTIME_ARTIFACT_EXTS:
        return True
    if ext == ".jsonl" and not norm_rel.startswith(("tests/", "test/", "testdata/", "fixtures/")):
        return True
    if LOCAL_CONFIG_NAME_RX.search(norm_rel):
        return True
    return False


def classify_dirty_worktree(root: Path, wip_minutes: float = 15.0) -> tuple[dict[str, Any], set[str]]:
    rc, porcelain, _ = run_git(root, ["status", "--porcelain=v1", "-uall"])
    if rc != 0:
        return {"supported": False}, set()

    now = time.time()
    landed: list[dict[str, Any]] = []
    runtime_artifacts: list[dict[str, Any]] = []
    wip: list[dict[str, Any]] = []
    hazards: list[dict[str, Any]] = []
    module_buckets: dict[str, int] = {}
    dirty_paths: set[str] = set()

    try:
        for child in root.iterdir():
            if child.name.startswith("-") and child.name not in {"-"}:
                hazards.append({
                    "path": child.name + ("/" if child.is_dir() else ""),
                    "kind": "stray_flag_artifact",
                    "detail": "疑似命令行参数误创建的目录或文件（如 mkdir -p）",
                })
    except OSError:
        pass

    for ln in porcelain.splitlines():
        if not ln.strip():
            continue
        status_code = ln[:2]
        rel = ln[3:].strip().strip('"')
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip('"')
        norm_rel = rel.replace("\\", "/")
        dirty_paths.add(norm_rel)
        top_bucket = norm_rel.split("/", 1)[0] if "/" in norm_rel else "(root)"
        module_buckets[top_bucket] = module_buckets.get(top_bucket, 0) + 1

        fp = root / norm_rel
        if norm_rel.startswith("-") or "/-" in norm_rel:
            hazards.append({"path": norm_rel, "kind": "stray_flag_artifact", "status": status_code})
            continue

        if _is_untracked_runtime_or_local_artifact(norm_rel, status_code):
            sz = fp.stat().st_size if fp.is_file() else 0
            # Still inspect small untracked local config JSONs for accidental live API keys
            if fp.is_file() and sz <= 200_000 and fp.suffix == ".json":
                txt = fp.read_text(encoding="utf-8", errors="ignore")
                for jm in JSON_KEY_SECRET_REGEX.finditer(txt):
                    val = jm.group(1)
                    if not any(h in val.lower() for h in BENIGN_SECRET_HINTS):
                        hazards.append({
                            "path": norm_rel,
                            "kind": "potential_secret_leak",
                            "preview": val[:5] + "***",
                            "detail": "未跟踪本地配置文件含疑似密钥，严禁 git add（应入 .gitignore）",
                        })
                        break
            runtime_artifacts.append({
                "path": norm_rel,
                "size_bytes": sz,
                "advice": "运行数据/外部参考仓/本地配置产物，勿直接 git add -A，应清理或加入 .gitignore",
            })
            continue

        if not fp.is_file():
            landed.append({"path": norm_rel, "status": status_code, "note": "deleted_or_dir"})
            continue

        try:
            st = fp.stat()
        except OSError:
            continue

        age_min = (now - st.st_mtime) / 60.0
        syntax_error: str | None = None
        if st.st_size <= 2_000_000 and fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".md", ".html", ".css", ".yaml", ".yml", ".toml", ".env"}:
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            if CONFLICT_REGEX.search(txt):
                hazards.append({"path": norm_rel, "kind": "merge_conflict_marker", "detail": "含未解决的 Git 冲突标记"})
                continue
            leaked_preview = None
            for m in SECRET_REGEX.finditer(txt):
                token = m.group(0)
                line_start = txt.rfind("\n", 0, m.start()) + 1
                line_end = txt.find("\n", m.end())
                line_ctx = txt[line_start : (len(txt) if line_end == -1 else line_end)].lower()
                if not any(h in line_ctx or h in token.lower() for h in BENIGN_SECRET_HINTS) and not _looks_like_synthetic_secret(token, txt[m.start() : m.start() + 800]):
                    leaked_preview = token[:8] + "***"
                    break
            if not leaked_preview and fp.suffix == ".json":
                for jm in JSON_KEY_SECRET_REGEX.finditer(txt):
                    val = jm.group(1)
                    if not any(h in val.lower() for h in BENIGN_SECRET_HINTS) and not _looks_like_synthetic_secret(val):
                        leaked_preview = val[:5] + "***"
                        break
            if leaked_preview:
                hazards.append({
                    "path": norm_rel,
                    "kind": "potential_secret_leak",
                    "preview": leaked_preview,
                    "detail": "疑似硬编码密钥/凭据，严禁直接提交",
                })
            if fp.suffix == ".py":
                try:
                    ast.parse(txt)
                except SyntaxError as exc:
                    syntax_error = f"L{exc.lineno}: {exc.msg}"

        if st.st_size > 1_048_576 and "vendor/" not in norm_rel:
            hazards.append({
                "path": norm_rel,
                "kind": "oversized_uncommitted_file",
                "size_bytes": st.st_size,
                "detail": "超过 1MB 的未提交业务文件，需核实是否应入 .gitignore",
            })

        if age_min < wip_minutes or syntax_error:
            wip.append({
                "path": norm_rel,
                "status": status_code,
                "age_minutes": round(age_min, 1),
                "syntax_error": syntax_error,
                "protection": "PROTECT_WIP_DO_NOT_FALSE_ALARM",
            })
        else:
            landed.append({
                "path": norm_rel,
                "status": status_code,
                "age_minutes": round(age_min, 1),
                "size_bytes": st.st_size,
            })

    _, shortstat, _ = run_git(root, ["diff", "HEAD", "--shortstat"])
    return (
        {
            "supported": True,
            "diff_shortstat_vs_head": shortstat.strip(),
            "landed_uncommitted_count": len(landed),
            "landed_uncommitted_sample": landed[:40],
            "untracked_runtime_or_local_artifacts_count": len(runtime_artifacts),
            "untracked_runtime_or_local_artifacts_sample": runtime_artifacts[:20],
            "wip_in_flight_count": len(wip),
            "wip_in_flight": wip[:30],
            "hygiene_hazards_count": len(hazards),
            "hygiene_hazards": hazards,
            "dirty_by_top_dir": dict(sorted(module_buckets.items(), key=lambda kv: -kv[1])),
        },
        dirty_paths,
    )


def discover_governance_and_drift(root: Path) -> dict[str, Any]:
    now = time.time()

    def info(rel_path: str) -> dict[str, Any] | None:
        p = root / rel_path
        if not p.is_file():
            return None
        st = p.stat()
        return {
            "path": rel_path,
            "mtime_iso": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            "age_hours": round((now - st.st_mtime) / 3600.0, 1),
            "size_bytes": st.st_size,
        }

    tier1 = [
        x for x in (
            info("AGENTS.md"), info("GEMINI.md"), info("CLAUDE.md"), info("CONTRIBUTING_AI.md"),
            info(".anchorline/baseline.json"), info(".anchorline/docs/README.md"),
            info(".agents/decisions.md"), info(".agents/MAP.md"),
        ) if x
    ]

    tier2_fixed = [
        "HANDOFF.md", "PROGRESS.md", "STATUS.md", "CHANGELOG.md",
        ".vibecollab/roadmap.md",
        ".project-to-act/PROJECT_OVERVIEW.md",
        ".project-to-act/PROJECT_PROGRESS.md",
        ".project-to-act/PROJECT_ACCEPTANCE.md",
        "team/PROJECT_PROGRESS.md",
        "docs/handoff/README.md",
        "docs/handoff/project-development/FRONTEND-MODULE-MIGRATION.md",
        "docs/handoff/project-development/WRITING-HANDOFF-REMEDIATION.md",
    ]
    tier2_seen: set[str] = set()
    tier2: list[dict[str, Any]] = []
    for rel in tier2_fixed:
        item = info(rel)
        if item and rel not in tier2_seen:
            tier2_seen.add(rel)
            tier2.append(item)

    # Numbered root design/QA docs (e.g., 01-xxx.md .. 09-xxx.md)
    for root_doc in sorted(root.glob("[0-9][0-9]-*.*")):
        if root_doc.is_file() and root_doc.suffix.lower() in {".md", ".html"}:
            rel = root_doc.name
            if rel not in tier2_seen:
                item = info(rel)
                if item:
                    tier2_seen.add(rel)
                    tier2.append(item)

    if (root / "docs").is_dir():
        for pattern in ("*HANDOFF*.md", "*PROGRESS*.md", "*ROADMAP*.md", "*PLAN*.md", "*AUDIT*.md", "[0-9][0-9]-*.md", "handoff/*/README.md", "*showcase*/SUMMARY.md"):
            for matched in sorted((root / "docs").glob(pattern)):
                if matched.is_file():
                    rel = str(matched.relative_to(root)).replace("\\", "/")
                    if rel not in tier2_seen:
                        item = info(rel)
                        if item:
                            tier2_seen.add(rel)
                            tier2.append(item)

    tier4 = [x for x in (info("README.md"), info("TODO.md"), info("ROADMAP.md")) if x]

    ledger_texts = ""
    for item in [*tier1, *tier2]:
        if item["path"].startswith(".agents/"):
            continue
        try:
            ledger_texts += "\n" + (root / item["path"]).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            pass

    recent_task_dirs: list[dict[str, Any]] = []
    ledger_lag_candidates: list[dict[str, Any]] = []
    for task_parent in ("docs/codex-tasks", "docs/zcode-tasks", "docs/tasks", "docs/specs"):
        base = root / task_parent
        if not base.is_dir():
            continue
        for sub in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not sub.is_dir():
                continue
            rel_sub = str(sub.relative_to(root)).replace("\\", "/")
            st = sub.stat()
            has_qa = (sub / "qa-report.md").is_file()
            mentioned = (sub.name in ledger_texts) or (rel_sub in ledger_texts)
            entry = {
                "task_dir": rel_sub,
                "name": sub.name,
                "mtime_iso": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                "age_hours": round((now - st.st_mtime) / 3600.0, 1),
                "has_qa_report": has_qa,
                "mentioned_in_tier2_ledgers": mentioned,
            }
            recent_task_dirs.append(entry)
            if not mentioned and tier2:
                ledger_lag_candidates.append(entry)

    dead_links: list[dict[str, str]] = []
    docs_to_check = [
        root / x["path"]
        for x in [*tier1, *tier2]
        if x["path"].endswith(".md") and not x["path"].startswith(".agents/")
    ]
    for md_file in docs_to_check:
        try:
            content = md_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for match in MD_LINK_REGEX.finditer(content):
            target = match.group(2).strip()
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "conversation://", "sidecar://", "ui://")):
                continue
            if target.startswith("file:///"):
                parsed = urlparse(target)
                raw_p = unquote(parsed.path)
                if parsed.netloc and parsed.netloc.lower() not in {"", "localhost"}:
                    # UNC share form: file://server/share/path
                    raw_p = f"//{parsed.netloc}{raw_p}"
                elif os.name == "nt" and raw_p.startswith("/") and len(raw_p) >= 3 and raw_p[2] == ":":
                    # file:///C:/dir -> C:/dir (keep POSIX absolute paths untouched)
                    raw_p = raw_p.lstrip("/")
                resolved = Path(raw_p)
            else:
                clean_target = target.split("#", 1)[0].split("?", 1)[0]
                if not clean_target:
                    continue
                resolved = (md_file.parent / clean_target).resolve()
            if not resolved.exists():
                dead_links.append({
                    "source_doc": str(md_file.relative_to(root)).replace("\\", "/"),
                    "label": match.group(1),
                    "broken_target": target,
                })

    anchorline_summary: dict[str, Any] | None = None
    al_path = root / ".anchorline" / "baseline.json"
    if al_path.is_file():
        try:
            al = json.loads(al_path.read_text(encoding="utf-8"))
            meta_obj = al.get("meta") or {}
            anns = [a for a in (al.get("annotations") or []) if a.get("active", True)]
            pamd = [p for p in (al.get("pending_amendments") or []) if p.get("status") == "pending"]
            all_nodes = [
                *(al.get("product_nodes") or []),
                *(al.get("function_nodes") or []),
                *(al.get("code_nodes") or []),
            ]
            verified_cnt = sum(1 for n in all_nodes if isinstance(n, dict) and n.get("status") == "verified")
            anchorline_summary = {
                "version": meta_obj.get("version") or al.get("version"),
                "locked": meta_obj.get("locked"),
                "nodes_verified": f"{verified_cnt}/{len(all_nodes)}" if all_nodes else "0/0",
                "active_annotations_count": len(anns),
                "must_obey_annotations": [
                    {"id": a.get("id"), "summary": str(a.get("content") or a.get("title") or "")[:120]}
                    for a in anns if a.get("severity") == "must_obey"
                ],
                "pending_amendments_count": len(pamd),
                "amendments_count": len(al.get("amendments") or []),
                "evidence_count": len(al.get("evidence") or []),
                "current_focus": al.get("current_focus") if "current_focus" in al else al.get("focus"),
            }
        except Exception:
            anchorline_summary = {"error": "failed_to_parse_baseline_json"}

    return {
        "tier1_live_constraints": tier1,
        "tier2_active_ledgers": tier2,
        "tier4_macro_docs": tier4,
        "anchorline": anchorline_summary,
        "recent_task_packages": recent_task_dirs[:12],
        "ledger_lag_candidates": ledger_lag_candidates[:10],
        "dead_doc_links_count": len(dead_links),
        "dead_doc_links": dead_links[:20],
    }


def analyze_verification_and_hotspots(root: Path, all_files: list[Path], archetype: dict[str, Any]) -> dict[str, Any]:
    unit_or_offline_tests = 0
    e2e_live_or_gui_tests = 0
    surface_files_count = 0
    newest_surface_mtime = 0.0
    newest_surface_file = ""
    todo_hotspots: list[dict[str, Any]] = []
    large_code_files: list[dict[str, Any]] = []
    surface_kind = archetype.get("surface_kind", "cli_sdk_or_daemon")

    for fp in all_files:
        rel = str(fp.relative_to(root)).replace("\\", "/")
        name = fp.name.lower()
        try:
            st = fp.stat()
        except OSError:
            continue

        is_test = (
            rel.startswith(("tests/", "test/"))
            or "/tests/" in rel
            or "/__tests__/" in rel
            or name.startswith("test_")
            or ".test." in name
            or ".spec." in name
            or name.endswith(("_e2e.py", "_smoke.py", "_live.py"))
        )
        if is_test and fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".rs", ".go"}:
            if any(k in name for k in ("browser_", "playwright", "cypress", "selenium", "e2e", "_live", "real_")):
                e2e_live_or_gui_tests += 1
            else:
                unit_or_offline_tests += 1

        is_surface_file = False
        if "vendor/" not in rel and not is_test:
            if surface_kind in {"web_app", "hybrid_desktop_and_web", "agent_plugin_or_mcp_with_ui"} and (
                any(seg in f"/{rel}" for seg in ("/static/", "/frontend/", "/public/", "/web/"))
                and fp.suffix in {".js", ".mjs", ".ts", ".tsx", ".vue", ".svelte", ".css", ".html"}
                or rel.endswith(("web_hub.py", "capsule_ui.py"))
            ):
                is_surface_file = True
            if surface_kind in {"desktop_gui", "hybrid_desktop_and_web"} and ("/ui/" in f"/{rel}" or rel.endswith((".ui", ".qml"))) and fp.suffix in {".py", ".cpp", ".ts", ".tsx", ".ui", ".qml"}:
                is_surface_file = True

        if is_surface_file:
            surface_files_count += 1
            if st.st_mtime > newest_surface_mtime:
                newest_surface_mtime = st.st_mtime
                newest_surface_file = rel

        if "vendor/" not in rel and not rel.startswith(("docs/", "tests/", "test/")) and fp.suffix in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".rs", ".go", ".cpp"}:
            try:
                txt = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            line_count = txt.count("\n") + 1
            if line_count >= 900:
                large_code_files.append({"path": rel, "lines": line_count})
            markers = len(TODO_MARKER_REGEX.findall(txt))
            if markers >= 2:
                todo_hotspots.append({"path": rel, "marker_count": markers})

    large_code_files.sort(key=lambda x: -x["lines"])
    todo_hotspots.sort(key=lambda x: -x["marker_count"])

    return {
        "surface_kind": surface_kind,
        "unit_or_offline_test_files_count": unit_or_offline_tests,
        "e2e_or_live_test_files_count": e2e_live_or_gui_tests,
        "interactive_surface_files_count": surface_files_count,
        "newest_surface_file": newest_surface_file or None,
        "newest_surface_mtime_iso": datetime.fromtimestamp(newest_surface_mtime, tz=timezone.utc).isoformat()
        if newest_surface_mtime > 0 else None,
        "high_coupling_large_files": large_code_files[:12],
        "todo_fixme_hotspots": todo_hotspots[:12],
    }


LANDSCAPE_SOURCE_EXTS = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".rs", ".go", ".cpp", ".cc", ".c", ".h", ".hpp"}
LANDSCAPE_REF_EXTS = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx"}
LANDSCAPE_SKIP_SEGMENTS = ("vendor/", "docs/", "examples/", "archive/", "benchmarks/")
UNWIRED_STEM_EXCLUSIONS = {
    "__init__", "main", "__main__", "app", "cli", "server", "index", "wsgi", "asgi",
    "setup", "conftest", "config", "settings", "types", "models", "schemas",
    "constants", "exceptions", "errors", "utils", "helpers", "base",
}
UNWIRED_PATH_SEGMENT_EXCLUSIONS = {"bin", "scripts", "migrations"}

PY_IMPORT_RX = re.compile(
    r"^[ \t]*(?:from[ \t]+(?P<from>[.\w]+)[ \t]+import[ \t]+(?P<names>[^\n#]+)"
    r"|import[ \t]+(?P<mods>[^\n#]+))",
    re.MULTILINE,
)
JS_IMPORT_RX = re.compile(
    r"""(?:\bimport\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]|\brequire\s*\(\s*['"]([^'"]+)['"]\s*\))"""
)


def _landscape_is_test(rel: str, low_name: str) -> bool:
    return (
        rel.startswith(("tests/", "test/"))
        or "/tests/" in rel
        or "/__tests__/" in rel
        or low_name.startswith("test_")
        or low_name.endswith(("_test.py", "_test.go", "_e2e.py", "_smoke.py", "_live.py"))
        or ".test." in low_name
        or ".spec." in low_name
    )


def _is_landscape_skipped(rel: str) -> bool:
    probe = f"/{rel}"
    return any(seg in probe for seg in LANDSCAPE_SKIP_SEGMENTS)


def _logical_module_key(rel: str) -> str:
    """Bucket a relative source path into a coarse logical module prefix."""
    parts = [p for p in rel.split("/") if p]
    if not parts:
        return "(root)"
    # parts[-1] is the file name; everything before it is directory structure.
    dirs = parts[:-1]
    if not dirs:
        return "(root)"
    if dirs[0] in {"src", "lib", "app", "packages"}:
        if len(dirs) >= 3:
            return "/".join(dirs[:3])
        return "/".join(dirs[:2]) if len(dirs) == 2 else dirs[0]
    return dirs[0]


def _add_py_module_token(tokens: set[str], mod: str) -> None:
    clean = mod.strip().strip("'\"").strip()
    if not clean or clean == "*":
        return
    tokens.add(clean.lower())
    last_seg = clean.split(".")[-1].strip()
    if last_seg and last_seg != "*":
        tokens.add(last_seg.lower())


def _extract_import_tokens(text: str, suffix: str) -> set[str]:
    """Extract referenced module identifiers (Python imports / JS-TS relative import stems).

    Only the full dotted module path and its last segment are emitted (not every
    intermediate package segment), so importing a sibling module never falsely
    marks the whole package as referenced.
    """
    tokens: set[str] = set()
    if suffix == ".py":
        for match in PY_IMPORT_RX.finditer(text):
            from_mod = match.group("from")
            if from_mod:
                _add_py_module_token(tokens, from_mod)
                names = match.group("names") or ""
            else:
                names = match.group("mods") or ""
            cleaned = names.replace("(", " ").replace(")", " ").replace("\\", " ").replace("[", " ").replace("]", " ")
            for raw in cleaned.split(","):
                item = raw.strip().split(" as ")[0].strip()
                if not item or item == "*":
                    continue
                item = item.split()[0].strip("'\"")
                if item:
                    tokens.add(item.lower().split(".")[-1])
    else:
        for match in JS_IMPORT_RX.finditer(text):
            spec = (match.group(1) or match.group(2) or "").strip()
            if not spec.startswith("."):
                continue
            base = spec.rsplit("/", 1)[-1]
            base = re.sub(r"\.(?:js|mjs|cjs|ts|tsx|json)$", "", base, flags=re.IGNORECASE)
            if base:
                tokens.add(base.lower())
    return tokens


def _is_self_entry_source(text: str) -> bool:
    if re.search(r"__name__\s*==\s*['\"]__main__['\"]", text):
        return True
    if re.search(r"@(?:app|router)\.", text):
        return True
    return bool(re.search(r"\bapp\.(?:get|post|put|delete|patch)\s*\(", text))


def analyze_module_landscape(
    root: Path,
    all_files: list[Path],
    hotspots: dict[str, Any],
    archetype: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic module-level landscape: capability map, orphan capabilities, maturity stage.

    One light read pass over source files (skips vendor/docs/examples/archive/benchmarks and
    >500KB files) keeps total `scan` latency under the 5s budget on large real repositories.
    """
    _ = archetype  # kept for interface symmetry with the other analyzers
    max_file_bytes = 500_000
    test_names_lower: list[str] = []
    prod_tokens: list[tuple[str, set[str]]] = []
    test_token_sets: list[set[str]] = []
    modules: dict[str, dict[str, Any]] = {}
    candidate_meta: list[dict[str, Any]] = []
    source_files_count = 0
    total_prod_lines = 0

    for fp in all_files:
        try:
            rel = str(fp.relative_to(root)).replace("\\", "/")
        except ValueError:
            continue
        low_name = fp.name.lower()
        is_test = _landscape_is_test(rel, low_name)
        if is_test:
            test_names_lower.append(low_name)
        if _is_landscape_skipped(rel):
            continue
        suffix = fp.suffix.lower()
        if suffix not in LANDSCAPE_SOURCE_EXTS:
            continue
        try:
            st = fp.stat()
        except OSError:
            continue
        if st.st_size > max_file_bytes:
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        if is_test:
            if suffix in LANDSCAPE_REF_EXTS:
                test_token_sets.append(_extract_import_tokens(text, suffix))
            continue

        line_count = text.count("\n") + 1
        source_files_count += 1
        total_prod_lines += line_count
        key = _logical_module_key(rel)
        entry = modules.get(key)
        if entry is None:
            entry = {
                "module": key,
                "source_files": 0,
                "total_lines": 0,
                "largest_file": {"path": "", "lines": 0},
                "_newest_mtime": 0.0,
                "_stems": set(),
            }
            modules[key] = entry
        entry["source_files"] += 1
        entry["total_lines"] += line_count
        if line_count > entry["largest_file"]["lines"]:
            entry["largest_file"] = {"path": rel, "lines": line_count}
        entry["_newest_mtime"] = max(entry["_newest_mtime"], st.st_mtime)
        entry["_stems"].add(fp.stem.lower())

        if suffix not in LANDSCAPE_REF_EXTS:
            continue
        tokens = _extract_import_tokens(text, suffix)
        # Package barrels are export surfaces, not wiring consumers: a module that is
        # merely re-exported by its __init__.py has not been wired into any real flow.
        # Barrel contents still feed _parent_package_exports() for package-level imports.
        if low_name != "__init__.py":
            prod_tokens.append((rel, tokens))
        path_segments = set(rel.split("/")[:-1])
        if (
            line_count >= 40
            and low_name.split(".")[0] not in UNWIRED_STEM_EXCLUSIONS
            and fp.stem.lower() not in UNWIRED_STEM_EXCLUSIONS
            and not (path_segments & UNWIRED_PATH_SEGMENT_EXCLUSIONS)
        ):
            candidate_meta.append({
                "path": rel,
                "stem": fp.stem.lower(),
                "lines": line_count,
                "self_entry": _is_self_entry_source(text),
                "parent_dir": str(fp.parent),
            })

    # --- module_capability_map -------------------------------------------------
    capability_map: list[dict[str, Any]] = []
    for key, entry in modules.items():
        matched_tests: set[str] = set()
        match_stems = set(entry["_stems"])
        if key != "(root)":
            last_seg = key.rsplit("/", 1)[-1].lower()
            if len(last_seg) >= 3:
                match_stems.add(last_seg)
        for test_name in test_names_lower:
            if any(_matches_stem_on_boundary(stem, test_name) for stem in match_stems):
                matched_tests.add(test_name)
        paired = len(matched_tests)
        total_lines = int(entry["total_lines"])
        if paired > 0:
            signal = "covered"
        elif total_lines >= 60:
            signal = "untested"
        else:
            signal = "minimal"
        capability_map.append({
            "module": key,
            "source_files": int(entry["source_files"]),
            "total_lines": total_lines,
            "largest_file": dict(entry["largest_file"]),
            "paired_test_files": paired,
            "test_coverage_signal": signal,
            "newest_mtime_iso": datetime.fromtimestamp(entry["_newest_mtime"], tz=timezone.utc).isoformat()
            if entry["_newest_mtime"] > 0 else None,
        })
    capability_map.sort(key=lambda item: (-item["total_lines"], item["module"]))
    capability_map = capability_map[:16]

    # --- unwired_module_candidates --------------------------------------------
    init_exports_cache: dict[str, set[str]] = {}

    def _parent_package_exports(parent_dir: str) -> set[str]:
        cached = init_exports_cache.get(parent_dir)
        if cached is not None:
            return cached
        init_file = Path(parent_dir) / "__init__.py"
        exported: set[str] = set()
        if init_file.is_file():
            try:
                init_text = init_file.read_text(encoding="utf-8", errors="ignore")
                exported = _extract_import_tokens(init_text, ".py")
            except OSError:
                exported = set()
        init_exports_cache[parent_dir] = exported
        return exported

    unwired_all: list[dict[str, Any]] = []
    for meta in candidate_meta:
        if meta["self_entry"]:
            continue
        identifiers = {meta["stem"]}
        parent_exports = _parent_package_exports(meta["parent_dir"])
        if meta["stem"] in parent_exports:
            parent_name = Path(meta["parent_dir"]).name.lower()
            if parent_name:
                identifiers.add(parent_name)
        prod_refs = 0
        for rel, tokens in prod_tokens:
            if rel == meta["path"]:
                continue
            if identifiers & tokens:
                prod_refs += 1
                break
        if prod_refs > 0:
            continue
        test_refs = sum(1 for tokens in test_token_sets if identifiers & tokens)
        status = "tested_only_unwired_in_prod" if test_refs > 0 else "unreferenced_candidate"
        unwired_all.append({
            "path": meta["path"],
            "lines": int(meta["lines"]),
            "prod_refs": 0,
            "test_refs": test_refs,
            "status": status,
        })
    unwired_all.sort(
        key=lambda item: (0 if item["status"] == "tested_only_unwired_in_prod" else 1, -item["lines"], item["path"])
    )
    unwired_candidates = unwired_all[:15]

    # --- maturity_stage --------------------------------------------------------
    test_files_count = int(hotspots.get("unit_or_offline_test_files_count") or 0) + int(
        hotspots.get("e2e_or_live_test_files_count") or 0
    )
    major_modules = [m for m in capability_map if m["total_lines"] >= 120]
    untested_major = [m for m in major_modules if m["test_coverage_signal"] == "untested"]
    untested_major_count = len(untested_major)
    unwired_count = len(unwired_candidates)
    high_coupling_count = len(hotspots.get("high_coupling_large_files") or [])
    e2e_count = int(hotspots.get("e2e_or_live_test_files_count") or 0)

    if source_files_count < 8 or total_prod_lines < 600:
        stage = "prototype_early"
        guidance = "项目仍在原型早期：优先补齐最小可运行主链路与关键入口，暂缓测试体系与架构治理投入。"
    elif test_files_count < 3 or (
        len(major_modules) >= 2 and untested_major_count / len(major_modules) > 0.6
    ):
        stage = "core_building"
        guidance = "核心模块尚在搭建且测试覆盖不足：先把主力模块的关键路径与反例单测补上，再谈集成。"
    elif unwired_count > 0 or e2e_count == 0 or high_coupling_count > 0:
        stage = "integration_and_qa"
        guidance = "能力基本成形但存在接线/联调/耦合欠账：优先把未接线模块接入生产链路并补真实端到端验证。"
    else:
        stage = "mature_iteration"
        guidance = "底盘成熟且护栏齐备：可按用户价值排序推进新功能与体验优化，保持测试覆盖同步增长。"

    return {
        "module_capability_map": capability_map,
        "unwired_module_candidates": unwired_candidates,
        "maturity_stage": {
            "stage": stage,
            "source_files_count": source_files_count,
            "total_prod_lines": total_prod_lines,
            "test_files_count": test_files_count,
            "untested_major_modules_count": untested_major_count,
            "unwired_candidates_count": unwired_count,
            "stage_guidance": guidance,
        },
    }


def git_topology(root: Path, source_file_count: int) -> dict[str, Any]:
    if not (root / ".git").exists():
        rc, _, _ = run_git(root, ["rev-parse", "--git-dir"])
        if rc != 0:
            has_gitignore = (root / ".gitignore").is_file()
            out: dict[str, Any] = {"is_git": False, "has_gitignore_without_git_repo": has_gitignore}
            if has_gitignore and source_file_count >= 10:
                out["warning"] = "目录含 .gitignore 且代码规模较大，但尚未初始化 Git 仓库（无版本回滚保护）"
            return out

    _, status_sb, _ = run_git(root, ["status", "-sb"])
    _, recent_commits, _ = run_git(root, ["log", "-n", "8", "--pretty=format:%h|%ad|%s", "--date=iso"])
    _, worktrees_raw, _ = run_git(root, ["worktree", "list", "--porcelain"])
    _, branches_raw, _ = run_git(root, ["branch", "-vv"])

    worktrees = [ln.split(" ", 1)[1].strip() for ln in worktrees_raw.splitlines() if ln.startswith("worktree ")]
    commits = []
    for ln in recent_commits.splitlines():
        parts = ln.split("|", 2)
        if len(parts) == 3:
            commits.append({"sha": parts[0], "date": parts[1], "subject": parts[2]})

    return {
        "is_git": True,
        "status_headline": status_sb.splitlines()[0] if status_sb.splitlines() else "",
        "worktree_count": len(worktrees),
        "worktrees": worktrees,
        "branches": [b.strip() for b in branches_raw.splitlines() if b.strip()],
        "recent_commits": commits,
    }


def extract_anchors_from_markdown(root: Path, markdown_text: str, prev_anchors: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    prev_rounds_by_key: dict[tuple[str, str], int] = {}
    for pa in prev_anchors or []:
        if pa.get("path") and pa.get("snippet_sha16"):
            prev_rounds_by_key[(pa["path"], pa["snippet_sha16"])] = int(pa.get("consecutive_rounds") or 1)

    anchors: list[dict[str, Any]] = []
    seen: set[tuple[str, int, int]] = set()
    root_norm = os.path.normcase(str(root.resolve()))

    for m in FILE_URI_LINK_REGEX.finditer(markdown_text):
        uri = m.group(2)
        parsed = urlparse(uri)
        raw_p = unquote(parsed.path)
        if os.name == "nt" and raw_p.startswith("/") and len(raw_p) >= 3 and raw_p[2] == ":":
            raw_p = raw_p.lstrip("/")
        fp = Path(raw_p)
        if not fp.is_file():
            continue
        try:
            fp_resolved = fp.resolve()
        except OSError:
            continue

        rel_or_abs = str(fp_resolved)
        if os.path.normcase(str(fp_resolved)).startswith(root_norm):
            try:
                rel_or_abs = str(fp_resolved.relative_to(root.resolve())).replace("\\", "/")
            except ValueError:
                pass

        frag = parsed.fragment or ""
        start_line = 1
        end_line = 0
        lm = re.match(r"^L(\d+)(?:-L?(\d+))?$", frag)
        if lm:
            start_line = int(lm.group(1))
            end_line = int(lm.group(2) or lm.group(1))

        key = (rel_or_abs, start_line, end_line)
        if key in seen:
            continue
        seen.add(key)

        try:
            lines = fp_resolved.read_text(encoding="utf-8", errors="replace").splitlines()
            file_sha = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
            if end_line > 0 and start_line <= len(lines):
                snippet_lines = lines[max(0, start_line - 1) : min(len(lines), end_line)]
                snippet = "\n".join(s.strip() for s in snippet_lines if s.strip())[:240]
            else:
                snippet = ""
            snippet_sha = hashlib.sha256(snippet.encode("utf-8")).hexdigest()[:16] if snippet else ""
        except OSError:
            continue

        rounds = (prev_rounds_by_key.get((rel_or_abs, snippet_sha), 0) + 1) if snippet_sha else 1
        anchors.append({
            "label": m.group(1),
            "path": rel_or_abs,
            "start_line": start_line,
            "end_line": end_line,
            "file_sha16": file_sha,
            "snippet_preview": snippet[:120],
            "snippet_sha16": snippet_sha,
            "consecutive_rounds": rounds,
        })
    return anchors


def verify_anchors(root: Path, anchors: list[dict[str, Any]], mutes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    mute_terms = [str(m.get("topic") or "").lower() for m in (mutes or []) if m.get("topic")]
    checked: list[dict[str, Any]] = []
    persistent_escalations: list[dict[str, Any]] = []
    counts = {"intact": 0, "shifted": 0, "changed": 0, "missing": 0}

    for a in anchors:
        p_str = a.get("path", "")
        fp = Path(p_str) if Path(p_str).is_absolute() else (root / p_str)
        status = "missing"
        if fp.is_file():
            lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            cur_file_sha = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
            if cur_file_sha == a.get("file_sha16"):
                status = "intact"
            else:
                snippet_preview = a.get("snippet_preview", "").strip()
                start_line = int(a.get("start_line") or 1)
                end_line = int(a.get("end_line") or 0)
                if end_line > 0 and start_line <= len(lines):
                    cur_slice = "\n".join(
                        s.strip() for s in lines[max(0, start_line - 1) : min(len(lines), end_line)] if s.strip()
                    )[:240]
                    cur_sha = hashlib.sha256(cur_slice.encode("utf-8")).hexdigest()[:16] if cur_slice else ""
                    if a.get("snippet_sha16") and cur_sha == a.get("snippet_sha16"):
                        status = "intact"
                if status == "missing":
                    joined_norm = "\n".join(s.strip() for s in lines if s.strip())
                    status = "shifted" if (snippet_preview and snippet_preview in joined_norm) else "changed"

        counts[status] += 1
        rounds = int(a.get("consecutive_rounds") or 1)
        is_muted = any(t in p_str.lower() or t in str(a.get("snippet_preview") or "").lower() for t in mute_terms)
        entry = {**a, "status": status, "muted": is_muted}
        if status in {"intact", "shifted"} and rounds >= 2 and not is_muted:
            badge = f"[跨 {rounds} 轮未清 · 风险放大]"
            entry["escalation_badge"] = badge
            persistent_escalations.append({
                "path": p_str,
                "lines": f"L{a.get('start_line')}-L{a.get('end_line')}",
                "consecutive_rounds": rounds,
                "badge": badge,
                "snippet_preview": a.get("snippet_preview"),
            })
        checked.append(entry)

    return {"counts": counts, "persistent_escalations": persistent_escalations, "anchors": checked}


def build_previous_brief_delta(root: Path, prev_meta: dict[str, Any] | None, cur_fp: dict[str, Any], mutes: list[dict[str, Any]]) -> dict[str, Any]:
    if not prev_meta:
        return {"exists": False}

    old_head = prev_meta.get("head_sha")
    cur_head = cur_fp.get("head_sha")
    commits_since: list[str] = []
    if old_head and cur_head and old_head != cur_head:
        rc, out, _ = run_git(root, ["log", f"{old_head}..{cur_head}", "--oneline", "-n", "15"])
        if rc == 0:
            commits_since = [ln.strip() for ln in out.splitlines() if ln.strip()]

    anchor_check = verify_anchors(root, prev_meta.get("anchors") or [], mutes)
    carryover_warnings = [
        {
            "path": a["path"],
            "lines": f"L{a.get('start_line')}-L{a.get('end_line')}",
            "next_round_count": int(a.get("consecutive_rounds") or 1) + 1,
            "badge": f"[跨 {int(a.get('consecutive_rounds') or 1) + 1} 轮未清 · 风险放大]",
            "snippet_preview": a.get("snippet_preview"),
        }
        for a in anchor_check["anchors"]
        if a["status"] in {"intact", "shifted"} and not a.get("muted")
    ]

    return {
        "exists": True,
        "created_at": prev_meta.get("created_at"),
        "unread": prev_meta.get("unread", False),
        "headline": prev_meta.get("headline"),
        "head_sha_at_brief": old_head,
        "same_fingerprint": prev_meta.get("state_fingerprint") == cur_fp.get("state_fingerprint"),
        "commits_since_last_brief": commits_since,
        "unfixed_anchors_from_previous_rounds": carryover_warnings[:10],
        "latest_brief_path": prev_meta.get("latest_brief_path"),
    }


def cmd_scan(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project)
    if root is None:
        return 2

    all_files = iter_workspace_files(root)
    archetype = detect_project_archetype(root, all_files)
    fp_info = compute_state_fingerprint(root)
    topo = git_topology(root, len(all_files))
    is_git = bool(topo.get("is_git"))
    worktree, dirty_paths = classify_dirty_worktree(root, wip_minutes=args.wip_minutes) if is_git else ({"supported": False}, set())
    governance = discover_governance_and_drift(root)
    hotspots = analyze_verification_and_hotspots(root, all_files, archetype)
    module_landscape = analyze_module_landscape(root, all_files, hotspots, archetype)
    deep_probes = run_deep_code_probes(root, all_files, dirty_paths, is_git)
    maplemem = query_maplemem_context(root, lookback_hours=args.session_lookback_hours)
    mutes = load_mutes(root)
    prev_meta = load_brief_meta(root)

    report = {
        "scanned_at": utc_now_iso(),
        "project_root": str(root),
        "project_name": root.name,
        "project_archetype": archetype,
        "propeller_state_dir": str(project_state_dir(root)),
        "muted_topics_do_not_nag": mutes,
        "fingerprint": fp_info,
        "git_topology": topo,
        "worktree_triage": worktree,
        "governance_and_drift": governance,
        "maplemem_recent_context": maplemem,
        "deep_code_probes": deep_probes,
        "verification_and_hotspots": hotspots,
        "module_landscape": module_landscape,
        "previous_brief": build_previous_brief_delta(root, prev_meta, fp_info, mutes),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def extract_headline(markdown_text: str) -> str:
    for line in markdown_text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith(("#", "---", ">", "```")):
            continue
        return re.sub(r"\*\*|`", "", clean)[:180]
    return "推进简报已就绪"


def cmd_save_brief(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project)
    if root is None:
        return 2

    if args.markdown_file:
        md_path = Path(args.markdown_file).expanduser()
        if not md_path.is_file():
            print(json.dumps({"error": "markdown_file_not_found", "markdown_file": str(md_path)}, ensure_ascii=False), file=sys.stderr)
            return 2
        try:
            md_text = md_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(json.dumps({"error": "markdown_file_unreadable", "detail": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
            return 2
    else:
        md_text = sys.stdin.read()
    if not md_text.strip():
        print(json.dumps({"error": "empty_brief_content"}, ensure_ascii=False), file=sys.stderr)
        return 2

    prev_meta = load_brief_meta(root)
    prev_anchors = (prev_meta.get("anchors") or []) if prev_meta else []
    fp_info = compute_state_fingerprint(root)
    anchors = extract_anchors_from_markdown(root, md_text, prev_anchors=prev_anchors)
    mutes = load_mutes(root)
    verified = verify_anchors(root, anchors, mutes)

    sdir = project_state_dir(root)
    hist_dir = sdir / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)

    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    hist_file = hist_dir / f"{ts_slug}_{fp_info['state_fingerprint'][:8]}.md"
    latest_file = sdir / "latest_brief.md"
    meta_file = sdir / "brief_meta.json"

    latest_file.write_text(md_text, encoding="utf-8")
    hist_file.write_text(md_text, encoding="utf-8")

    is_unread = not bool(args.mark_read)
    meta = {
        "project_name": root.name,
        "project_root": str(root),
        "created_at": utc_now_iso(),
        "created_epoch": time.time(),
        "unread": is_unread,
        "notified_conversations": [],
        "headline": args.headline.strip() if args.headline else extract_headline(md_text),
        **fp_info,
        "anchors_count": len(anchors),
        "escalated_anchors_count": len(verified["persistent_escalations"]),
        "anchors": anchors,
        "latest_brief_path": str(latest_file),
        "history_brief_path": str(hist_file),
    }
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    update_unread_index(root, meta_file, is_unread=is_unread)

    print(json.dumps({
        "saved": True,
        "latest_brief_path": str(latest_file),
        "unread": is_unread,
        "anchors_recorded": len(anchors),
        "escalated_anchors_count": len(verified["persistent_escalations"]),
        "state_fingerprint": fp_info["state_fingerprint"],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_brief(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project or os.getcwd())
    if root is None:
        return 2
    meta = load_brief_meta(root)
    latest_file = project_state_dir(root) / "latest_brief.md"
    if not meta or not latest_file.is_file():
        print(json.dumps({"has_brief": False, "project_root": str(root)}, ensure_ascii=False, indent=2))
        return 0

    mutes = load_mutes(root)
    anchor_check = verify_anchors(root, meta.get("anchors") or [], mutes)
    cur_fp = compute_state_fingerprint(root)
    out: dict[str, Any] = {
        "has_brief": True,
        "project_name": root.name,
        "project_root": str(root),
        "created_at": meta.get("created_at"),
        "unread": meta.get("unread", False),
        "headline": meta.get("headline"),
        "same_state_fingerprint": cur_fp["state_fingerprint"] == meta.get("state_fingerprint"),
        "muted_topics": mutes,
        "anchor_verification": anchor_check,
        "latest_brief_path": str(latest_file),
    }
    if args.mode == "full":
        out["markdown"] = latest_file.read_text(encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_ack(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project or os.getcwd())
    if root is None:
        return 2
    meta_file = project_state_dir(root) / "brief_meta.json"
    if not meta_file.is_file():
        update_unread_index(root, None, is_unread=False)
        print(json.dumps({"acknowledged": False, "reason": "no_brief"}, ensure_ascii=False))
        return 0
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("brief_meta is not a JSON object")
    except Exception as exc:
        # Corrupt/truncated meta must never crash the hook chain: fail open, clear unread index.
        update_unread_index(root, None, is_unread=False)
        print(json.dumps({
            "acknowledged": False,
            "reason": "corrupt_brief_meta",
            "detail": f"{type(exc).__name__}: {exc}",
            "project_root": str(root),
        }, ensure_ascii=False))
        return 0
    meta["unread"] = False
    meta["acknowledged_at"] = utc_now_iso()
    meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    update_unread_index(root, meta_file, is_unread=False)
    print(json.dumps({"acknowledged": True, "project_root": str(root)}, ensure_ascii=False))
    return 0


def cmd_mute(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project or os.getcwd())
    if root is None:
        return 2
    topic = args.topic.strip()
    if not topic:
        print(json.dumps({"error": "empty_topic"}, ensure_ascii=False), file=sys.stderr)
        return 2
    mutes = load_mutes(root)
    mute_id = hashlib.sha1(topic.lower().encode("utf-8")).hexdigest()[:6]
    if all(m.get("id") != mute_id for m in mutes):
        mutes.append({"id": mute_id, "topic": topic, "reason": args.reason.strip(), "created_at": utc_now_iso()})
        save_mutes(root, mutes)
    print(json.dumps({"ok": True, "mute_id": mute_id, "total_mutes": len(mutes), "mutes": mutes}, ensure_ascii=False, indent=2))
    return 0


def cmd_unmute(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project or os.getcwd())
    if root is None:
        return 2
    target = args.query.strip().lower()
    before = load_mutes(root)
    after = [m for m in before if m.get("id") != target and target not in str(m.get("topic") or "").lower()]
    save_mutes(root, after)
    print(json.dumps({"ok": True, "removed": len(before) - len(after), "remaining": after}, ensure_ascii=False, indent=2))
    return 0


def cmd_list_mutes(args: argparse.Namespace) -> int:
    root = resolve_project_or_error(args.project or os.getcwd())
    if root is None:
        return 2
    print(json.dumps({"project_root": str(root), "mutes": load_mutes(root)}, ensure_ascii=False, indent=2))
    return 0


def cmd_install_hook(args: argparse.Namespace) -> int:
    cfg_dir = Path(args.config_dir).expanduser().resolve() if args.config_dir else (Path.home() / ".gemini" / "config").resolve()
    hooks_file = cfg_dir / "hooks.json"
    hook_py = (Path(__file__).resolve().parent / "hook_fast.py").resolve()
    py_exe = Path(sys.executable).resolve()

    if os.name == "nt":
        cmd_str = f'"{py_exe}" -S -X utf8 "{hook_py}"'
    else:
        cmd_str = f'"{py_exe.as_posix()}" -S -X utf8 "{hook_py.as_posix()}"'

    hooks_data: dict[str, Any] = {}
    if hooks_file.is_file():
        try:
            raw_hooks = hooks_file.read_text(encoding="utf-8")
        except OSError as exc:
            print(json.dumps({"error": "hooks_file_unreadable", "hooks_file": str(hooks_file), "detail": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
            return 2
        if raw_hooks.strip():
            try:
                parsed_hooks = json.loads(raw_hooks)
            except json.JSONDecodeError as exc:
                print(json.dumps({
                    "error": "invalid_hooks_json",
                    "hooks_file": str(hooks_file),
                    "detail": f"{type(exc).__name__}: {exc} (line {exc.lineno} col {exc.colno})",
                }, ensure_ascii=False), file=sys.stderr)
                return 2
            if not isinstance(parsed_hooks, dict):
                print(json.dumps({"error": "invalid_hooks_json", "hooks_file": str(hooks_file), "detail": "top-level JSON value is not an object"}, ensure_ascii=False), file=sys.stderr)
                return 2
            hooks_data = parsed_hooks
        # Empty (0-byte/whitespace-only) hooks.json is treated as a fresh config.

    hooks_data["project-propeller-brief"] = {
        "enabled": not bool(args.disable),
        "PreInvocation": [{"type": "command", "command": cmd_str, "timeout": 5}],
    }
    cfg_dir.mkdir(parents=True, exist_ok=True)
    hooks_file.write_text(json.dumps(hooks_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"installed": True, "hooks_file": str(hooks_file), "command": cmd_str}, ensure_ascii=False, indent=2))
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    hook_py = (Path(__file__).resolve().parent / "hook_fast.py").resolve()
    this_py = Path(__file__).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        env = {**os.environ, "PROPELLER_HOME": str(tmp_p / "prop"), "SHADOW_MEMORY_HOME": str(tmp_p / "smem")}
        repo = tmp_p / "中文测试项目"
        repo.mkdir()
        (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
        src = repo / "engine.py"
        src.write_text("def run():\n    # Mode is no longer required.\n    return\n" + ("# x\n" * 80), encoding="utf-8")

        def run_sub(*cmd_args: str, stdin_obj: Any = None) -> dict[str, Any]:
            p = subprocess.run(
                [sys.executable, "-X", "utf8", *cmd_args],
                input=(json.dumps(stdin_obj) if stdin_obj is not None else None),
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            return json.loads(p.stdout)

        scan = run_sub(str(this_py), "scan", "--project", str(repo))
        assert "中文测试项目-" in scan["propeller_state_dir"], scan["propeller_state_dir"]
        assert scan["module_landscape"]["maturity_stage"]["stage"], scan["module_landscape"]
        assert any(s["kind"] == "zombie_guard_after_deprecated_comment" for s in scan["deep_code_probes"]["recent_code_smells"])

        md = tmp_p / "b.md"
        md.write_text(f"阻塞点：[engine.py]({src.resolve().as_uri()}#L2-L3)\n", encoding="utf-8")
        run_sub(str(this_py), "save-brief", "--project", str(repo), "--markdown-file", str(md), "--mark-read")
        r2 = run_sub(str(this_py), "save-brief", "--project", str(repo), "--markdown-file", str(md))
        assert r2["escalated_anchors_count"] == 1

        h1 = run_sub("-S", str(hook_py), stdin_obj={"conversationId": "c1", "cwd": str(repo), "lastUserInput": "下一步做什么"})
        assert "未读简报提醒" in h1["injectSteps"][0]["systemMessage"]["systemMessage"]
        h1_dup = run_sub("-S", str(hook_py), stdin_obj={"conversationId": "c1", "cwd": str(repo), "lastUserInput": "继续"})
        assert h1_dup == {}

        run_sub(str(this_py), "mute", "engine.py", "--project", str(repo))
        b_muted = run_sub(str(this_py), "brief", "--project", str(repo), "--mode", "summary")
        assert b_muted["anchor_verification"]["persistent_escalations"] == []
        run_sub(str(this_py), "ack", "--project", str(repo))
        assert run_sub("-S", str(hook_py), stdin_obj={"conversationId": "c2", "cwd": str(repo), "lastUserInput": "hi"}) == {}

    print(json.dumps({"selftest": "PASS", "python": sys.version.split()[0], "platform": sys.platform}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Project Propeller portable cross-stack repo radar & brief manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Run read-only multi-dimensional repo radar + MapleMem + cross-stack probes.")
    p_scan.add_argument("--project", default=".", help="Target project root path.")
    p_scan.add_argument("--wip-minutes", type=float, default=15.0, help="Window to protect in-flight WIP files.")
    p_scan.add_argument("--session-lookback-hours", type=float, default=72.0, help="MapleMem session digest lookback window.")
    p_scan.set_defaults(func=cmd_scan)

    p_save = sub.add_parser("save-brief", help="Persist Markdown brief, track cross-round P0 anchors, and update unread index.")
    p_save.add_argument("--project", default=".", help="Target project root path.")
    p_save.add_argument("--markdown-file", default="", help="Path to Markdown brief file (reads stdin if omitted).")
    p_save.add_argument("--headline", default="", help="Optional one-line headline summary.")
    p_save.add_argument("--mark-read", action="store_true", help="Save as already read (default for interactive runs).")
    p_save.set_defaults(func=cmd_save_brief)

    p_brief = sub.add_parser("brief", help="Read brief and re-verify code anchors & escalations against disk.")
    p_brief.add_argument("--project", default="")
    p_brief.add_argument("--mode", choices=("full", "summary"), default="summary")
    p_brief.set_defaults(func=cmd_brief)

    p_ack = sub.add_parser("ack", help="Mark current project brief as read and clear from fast unread index.")
    p_ack.add_argument("--project", default="")
    p_ack.set_defaults(func=cmd_ack)

    p_mute = sub.add_parser("mute", help="Permanently mute a rejected recommendation or topic for this project.")
    p_mute.add_argument("topic", help="Topic keyword, file path, or rejected recommendation summary.")
    p_mute.add_argument("--project", default=".")
    p_mute.add_argument("--reason", default="")
    p_mute.set_defaults(func=cmd_mute)

    p_unmute = sub.add_parser("unmute", help="Remove a muted topic by ID or substring.")
    p_unmute.add_argument("query", help="Mute ID or topic substring.")
    p_unmute.add_argument("--project", default=".")
    p_unmute.set_defaults(func=cmd_unmute)

    p_lm = sub.add_parser("list-mutes", help="List muted topics for this project.")
    p_lm.add_argument("--project", default=".")
    p_lm.set_defaults(func=cmd_list_mutes)

    p_ih = sub.add_parser("install-hook", help="Idempotently wire hook_fast.py into ~/.gemini/config/hooks.json.")
    p_ih.add_argument("--config-dir", default="", help="Override ~/.gemini/config directory.")
    p_ih.add_argument("--disable", action="store_true", help="Set hook enabled=false.")
    p_ih.set_defaults(func=cmd_install_hook)

    p_st = sub.add_parser("selftest", help="Run isolated cross-platform self-test suite.")
    p_st.set_defaults(func=cmd_selftest)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
