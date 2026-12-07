#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Project Propeller pre-packaging adversarial QA suite (TC-01 .. TC-10).

Every case drives the *real* CLI through subprocess:
  * propel.py  ->  python -B -X utf8 propel.py <cmd> ...
  * hook_fast  ->  python -S -B -X utf8 hook_fast.py   (stdin JSON)

Isolation red lines
-------------------
* PROPELLER_HOME / SHADOW_MEMORY_HOME always point inside pytest tmp_path.
* install-hook always uses --config-dir inside tmp_path.
* Real repositories are only ever read; git status is byte-compared before/after.
* GIT_OPTIONAL_LOCKS=0 keeps `git status` from refreshing the real repos' index.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
SKILL_DIR = Path(__file__).resolve().parents[1]
PROPEL = SKILL_DIR / "scripts" / "propel.py"
HOOK = SKILL_DIR / "scripts" / "hook_fast.py"
PY = sys.executable

SIX_SURFACES = {
    "web_app",
    "desktop_gui",
    "hybrid_desktop_and_web",
    "agent_plugin_or_mcp",
    "agent_plugin_or_mcp_with_ui",
    "cli_sdk_or_daemon",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
@pytest.fixture()
def iso(tmp_path):
    """Fully isolated propeller / shadow-memory homes + env."""
    prop = tmp_path / "propeller_home"
    smem = tmp_path / "smem_home"
    prop.mkdir(parents=True, exist_ok=True)
    smem.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "PROPELLER_HOME": str(prop),
            "SHADOW_MEMORY_HOME": str(smem),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_OPTIONAL_LOCKS": "0",
        }
    )
    return {"tmp": tmp_path, "prop": prop, "smem": smem, "env": env}


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def run_cli(args, env, stdin: str | None = None, cwd: Path | None = None, timeout: int = 180):
    cmd = [PY, "-B", "-X", "utf8", str(PROPEL), *[str(a) for a in args]]
    return subprocess.run(
        cmd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        check=False,
    )


def run_hook(payload, env, cwd: Path | None = None, timeout: int = 60):
    stdin = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    cmd = [PY, "-S", "-B", "-X", "utf8", str(HOOK)]
    return subprocess.run(
        cmd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        check=False,
    )


def cli_json(res):
    assert res.returncode == 0, f"rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}"
    return json.loads(res.stdout)


def cli_err(res):
    assert res.returncode == 2, f"expected rc=2, got rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}"
    return json.loads(res.stderr)


def hook_json(res):
    assert res.returncode == 0, f"hook rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}"
    body = (res.stdout or "").strip()
    assert body, "hook produced empty stdout (must fail-open with {})"
    return json.loads(body)


def scan_of(iso, project: Path) -> dict:
    return cli_json(run_cli(["scan", "--project", str(project)], iso["env"]))


def git(repo: Path, *args: str):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def git_init(repo: Path) -> Path:
    repo.mkdir(parents=True, exist_ok=True)
    assert git(repo, "init").returncode == 0
    git(repo, "config", "user.email", "qa@example.invalid")
    git(repo, "config", "user.name", "QA")
    git(repo, "config", "commit.gpgsign", "false")
    return repo


def git_commit_all(repo: Path, msg: str = "baseline") -> None:
    assert git(repo, "add", "-A").returncode == 0
    res = git(repo, "commit", "-m", msg)
    assert res.returncode == 0, f"git commit failed: {res.stdout}\n{res.stderr}"


def git_status_porcelain(repo: Path) -> str:
    cmd = [
        "git",
        "-C",
        str(repo),
        "-c",
        "core.quotePath=false",
        "status",
        "--porcelain=v1",
        "-uall",
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert res.returncode == 0, f"git status failed in {repo}: {res.stderr}"
    return res.stdout


def write_anchor_brief(path: Path, items: list[tuple[str, Path, int, int]]) -> Path:
    lines = ["# QA anchor brief", ""]
    for label, target, start, end in items:
        lines.append(f"- [{label}]({target.resolve().as_uri()}#L{start}-L{end})")
    lines.append("")
    return write(path, "\n".join(lines))


def make_simple_project(root: Path, name: str = "core.py", body: str | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    write(root / name, body or "def run():\n    return 1\n\n# tail\n")
    return root


# --------------------------------------------------------------------------- #
# TC-01  CLI contract, argument validation, exit codes
# --------------------------------------------------------------------------- #
def test_tc01_scan_missing_project_contract(iso):
    missing = iso["tmp"] / "definitely-not-here"
    cases = [
        ["scan", "--project", str(missing)],
        ["save-brief", "--project", str(missing)],
        ["brief", "--project", str(missing)],
        ["ack", "--project", str(missing)],
        ["mute", "anything", "--project", str(missing)],
        ["unmute", "anything", "--project", str(missing)],
        ["list-mutes", "--project", str(missing)],
    ]
    for args in cases:
        res = run_cli(args, iso["env"], stdin="")
        err = cli_err(res)
        assert err.get("error") == "project_not_found", args
        assert "project_root" in err, args
        assert res.stdout.strip() == "", f"{args[0]} polluted stdout: {res.stdout!r}"


def test_tc01_save_brief_error_contracts(iso):
    proj = make_simple_project(iso["tmp"] / "contract-proj")
    missing_md = iso["tmp"] / "no-such-brief.md"
    res = run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(missing_md)], iso["env"])
    err = cli_err(res)
    assert err["error"] == "markdown_file_not_found"

    res2 = run_cli(["save-brief", "--project", str(proj)], iso["env"], stdin="   \n\n")
    err2 = cli_err(res2)
    assert err2["error"] == "empty_brief_content"


def test_tc01_mute_unmute_list_contracts(iso):
    proj = make_simple_project(iso["tmp"] / "mute-proj")

    empty = run_cli(["mute", "", "--project", str(proj)], iso["env"])
    assert cli_err(empty)["error"] == "empty_topic"

    first = cli_json(run_cli(["mute", "engine.py", "--reason", "known", "--project", str(proj)], iso["env"]))
    assert first["ok"] is True
    assert len(first["mute_id"]) == 6
    assert first["total_mutes"] == 1

    dup = cli_json(run_cli(["mute", "engine.py", "--project", str(proj)], iso["env"]))
    assert dup["total_mutes"] == 1, "duplicate mute must be idempotent"

    listed = cli_json(run_cli(["list-mutes", "--project", str(proj)], iso["env"]))
    assert [m["topic"] for m in listed["mutes"]] == ["engine.py"]

    removed = cli_json(run_cli(["unmute", "engine", "--project", str(proj)], iso["env"]))
    assert removed["ok"] is True and removed["removed"] == 1 and removed["remaining"] == []

    nothing = cli_json(run_cli(["unmute", "engine", "--project", str(proj)], iso["env"]))
    assert nothing["removed"] == 0


def test_tc01_brief_ack_without_brief(iso):
    proj = make_simple_project(iso["tmp"] / "empty-brief-proj")
    brief = cli_json(run_cli(["brief", "--project", str(proj), "--mode", "summary"], iso["env"]))
    assert brief["has_brief"] is False
    assert Path(brief["project_root"]).resolve() == proj.resolve()

    ack = cli_json(run_cli(["ack", "--project", str(proj)], iso["env"]))
    assert ack["acknowledged"] is False
    assert ack["reason"] == "no_brief"


def test_tc01_install_hook_contracts(iso):
    # 1) 0-byte hooks.json must be treated as fresh config (no bare json.loads crash).
    cfg = iso["tmp"] / "gemini_cfg_empty"
    cfg.mkdir()
    hooks_file = cfg / "hooks.json"
    hooks_file.write_text("", encoding="utf-8")
    res = cli_json(run_cli(["install-hook", "--config-dir", str(cfg)], iso["env"]))
    assert res["installed"] is True
    written = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert written["project-propeller-brief"]["enabled"] is True
    assert "-S -X utf8" in written["project-propeller-brief"]["PreInvocation"][0]["command"]
    assert "hook_fast.py" in written["project-propeller-brief"]["PreInvocation"][0]["command"]

    # 2) Malformed JSON -> rc 2 with JSON error, original file untouched.
    cfg2 = iso["tmp"] / "gemini_cfg_bad"
    cfg2.mkdir()
    bad_file = cfg2 / "hooks.json"
    bad_text = "{ this is not valid json "
    bad_file.write_text(bad_text, encoding="utf-8")
    bad_res = run_cli(["install-hook", "--config-dir", str(cfg2)], iso["env"])
    assert cli_err(bad_res)["error"] == "invalid_hooks_json"
    assert bad_file.read_text(encoding="utf-8") == bad_text, "malformed user hooks.json must not be overwritten"

    # 3) Existing unrelated keys are preserved; --disable flips enabled to False.
    cfg3 = iso["tmp"] / "gemini_cfg_existing"
    cfg3.mkdir()
    (cfg3 / "hooks.json").write_text(json.dumps({"existing": {"enabled": True}}), encoding="utf-8")
    cli_json(run_cli(["install-hook", "--config-dir", str(cfg3), "--disable"], iso["env"]))
    merged = json.loads((cfg3 / "hooks.json").read_text(encoding="utf-8"))
    assert merged["existing"] == {"enabled": True}
    assert merged["project-propeller-brief"]["enabled"] is False


def test_tc01_selftest_passes(iso):
    res = run_cli(["selftest"], iso["env"], timeout=300)
    body = cli_json(res)
    assert body["selftest"] == "PASS", body
    assert body["python"]


# --------------------------------------------------------------------------- #
# TC-02  Extreme repository topologies
# --------------------------------------------------------------------------- #
def test_tc02_unborn_head_full_chain(iso):
    repo = git_init(iso["tmp"] / "unborn-repo")
    write(repo / "engine.py", "def run():\n    return 1\n" + ("# pad\n" * 12))
    write(repo / "notes.md", "# notes\n")

    data = scan_of(iso, repo)
    fp = data["fingerprint"]
    assert fp["is_git"] is True
    assert fp["head_sha"] is None, "unborn HEAD must not fabricate a commit sha"
    assert fp["dirty_count"] >= 2, fp
    triage = data["worktree_triage"]
    assert triage["supported"] is True
    assert triage["diff_shortstat_vs_head"] == "" or isinstance(triage["diff_shortstat_vs_head"], str)
    assert triage["wip_in_flight_count"] + triage["landed_uncommitted_count"] >= 2

    md = write_anchor_brief(iso["tmp"] / "unborn-brief.md", [("engine", repo / "engine.py", 1, 2)])
    saved = cli_json(run_cli(["save-brief", "--project", str(repo), "--markdown-file", str(md)], iso["env"]))
    assert saved["saved"] is True and saved["anchors_recorded"] == 1

    brief = cli_json(run_cli(["brief", "--project", str(repo), "--mode", "summary"], iso["env"]))
    assert brief["has_brief"] is True
    assert brief["anchor_verification"]["counts"]["intact"] == 1

    ack = cli_json(run_cli(["ack", "--project", str(repo)], iso["env"]))
    assert ack["acknowledged"] is True


def test_tc02_detached_head_scan(iso):
    repo = git_init(iso["tmp"] / "detached-repo")
    write(repo / "main.py", "def main():\n    return 0\n")
    git_commit_all(repo)
    detached = git(repo, "checkout", "--detach", "HEAD")
    assert detached.returncode == 0, detached.stderr

    data = scan_of(iso, repo)
    fp = data["fingerprint"]
    assert fp["is_git"] is True
    assert fp["head_sha"], "detached HEAD still has a resolvable sha"
    assert fp["branch"] == "DETACHED", fp
    assert fp["dirty_count"] == 0

    md = write_anchor_brief(iso["tmp"] / "detached-brief.md", [("main", repo / "main.py", 1, 1)])
    cli_json(run_cli(["save-brief", "--project", str(repo), "--markdown-file", str(md)], iso["env"]))
    brief = cli_json(run_cli(["brief", "--project", str(repo)], iso["env"]))
    assert brief["has_brief"] is True
    assert brief["anchor_verification"]["counts"]["intact"] == 1


def test_tc02_chinese_space_dir_and_subfile_resolution(iso):
    repo = git_init(iso["tmp"] / "项目 甲 (v2)")
    write(repo / "src" / "main.py", "x = 1\ny = 2\nz = 3\n")
    git_commit_all(repo)

    data = scan_of(iso, repo)
    assert Path(data["project_root"]).resolve() == repo.resolve()
    state_dir = data["propeller_state_dir"]
    assert "项目" in state_dir, state_dir
    assert str(Path(state_dir).resolve()).startswith(str(iso["prop"].resolve()))

    # --project pointing at a concrete *file* must walk up to the repo root.
    sub = scan_of(iso, repo / "src" / "main.py")
    assert Path(sub["project_root"]).resolve() == repo.resolve()

    md = write_anchor_brief(iso["tmp"] / "cn-brief.md", [("main", repo / "src" / "main.py", 1, 2)])
    saved = cli_json(run_cli(["save-brief", "--project", str(repo), "--markdown-file", str(md)], iso["env"]))
    assert saved["anchors_recorded"] == 1


def test_tc02_non_git_gitignore_warning_threshold(iso):
    big = iso["tmp"] / "big-no-git"
    write(big / ".gitignore", "*.log\n")
    for i in range(10):
        write(big / f"mod_{i}.py", f"VALUE_{i} = {i}\n")
    big_scan = scan_of(iso, big)
    topo = big_scan["git_topology"]
    assert topo["is_git"] is False
    assert topo["has_gitignore_without_git_repo"] is True
    assert "warning" in topo and "Git" in topo["warning"]

    small = iso["tmp"] / "small-no-git"
    write(small / ".gitignore", "*.log\n")
    write(small / "a.py", "a = 1\n")
    write(small / "b.py", "b = 2\n")
    small_topo = scan_of(iso, small)["git_topology"]
    assert small_topo["has_gitignore_without_git_repo"] is True
    assert "warning" not in small_topo, "tiny non-git dirs must not be nagged"


# --------------------------------------------------------------------------- #
# TC-03  Dirty-worktree four-bucket triage
# --------------------------------------------------------------------------- #
def test_tc03_runtime_and_local_artifacts_bucket(iso):
    repo = git_init(iso["tmp"] / "triage-runtime")
    for rel, text in {
        "run.err": "trace\n",
        "app.log": "log\n",
        "trace.jsonl": "{}\n",
        "cache.db": "binary-ish\n",
        ".gh-ref/ref.md": "ref\n",
        "test-svc.config.json": '{"flag": true}\n',
    }.items():
        write(repo / rel, text)
    write(repo / "src" / "app.py", "def app():\n    return 1\n")

    triage = scan_of(iso, repo)["worktree_triage"]
    assert triage["supported"] is True
    sample = {item["path"] for item in triage["untracked_runtime_or_local_artifacts_sample"]}
    expected = {"run.err", "app.log", "trace.jsonl", "cache.db", ".gh-ref/ref.md", "test-svc.config.json"}
    assert expected <= sample, f"missing artifacts: {expected - sample}"
    assert "src/app.py" not in sample
    assert triage["untracked_runtime_or_local_artifacts_count"] >= 6


def test_tc03_wip_syntax_and_fresh_protection(iso):
    repo = git_init(iso["tmp"] / "triage-wip")
    fresh = write(repo / "fresh.py", "def fresh():\n    return 'ok'\n")
    broken = write(repo / "broken.py", "def broken(:\n    pass\n")
    old = write(repo / "old.py", "def old():\n    return 'old'\n")

    now = time.time()
    os.utime(fresh, (now, now))
    os.utime(broken, (now - 3600, now - 3600))
    os.utime(old, (now - 7200, now - 7200))

    triage = scan_of(iso, repo)["worktree_triage"]
    wip = {item["path"]: item for item in triage["wip_in_flight"]}
    landed = {item["path"] for item in triage["landed_uncommitted_sample"]}

    assert "fresh.py" in wip, "freshly modified file must be WIP-protected"
    assert "broken.py" in wip, "syntactically broken file must stay WIP even if older than window"
    assert wip["broken.py"]["syntax_error"], wip["broken.py"]
    assert wip["broken.py"]["protection"] == "PROTECT_WIP_DO_NOT_FALSE_ALARM"
    assert "old.py" in landed, "old valid file must fall into landed bucket"


def test_tc03_hygiene_hazards_and_secret_discrimination(iso):
    repo = git_init(iso["tmp"] / "triage-hazards")
    (repo / "-p").mkdir()  # mkdir -p accident
    write(repo / "merge.py", "<<<<<<< HEAD\nx = 1\n=======\nx = 2\n>>>>>>> branch\n")
    write(repo / "blob.json", '{"payload": "' + ("a" * 1_200_000) + '"}')
    write(repo / "leak.py", 'API_KEY = "sk-liveA1b2C3d4E5f6G7h8I9j0K1"\n')
    write(repo / "dummy.py", 'TOKEN = "sk-dummy1234567890abcdefghij"\n')
    write(repo / "local.config.json", '{"apiKey": "${API_KEY}"}\n')

    triage = scan_of(iso, repo)["worktree_triage"]
    hazards = triage["hygiene_hazards"]
    kinds = {h["kind"] for h in hazards}
    assert {
        "stray_flag_artifact",
        "merge_conflict_marker",
        "potential_secret_leak",
        "oversized_uncommitted_file",
    } <= kinds, kinds

    secret_paths = {h["path"] for h in hazards if h["kind"] == "potential_secret_leak"}
    assert "leak.py" in secret_paths
    assert "dummy.py" not in secret_paths, "dummy fixture token must not be reported"
    assert "local.config.json" not in secret_paths, "${ENV} placeholder must not be reported"


def test_tc03_landed_bucket_and_module_buckets(iso):
    repo = git_init(iso["tmp"] / "triage-landed")
    src = write(repo / "src" / "legacy.py", "def legacy():\n    return 1\n")
    doc = write(repo / "docs" / "legacy.md", "# legacy\n")
    now = time.time()
    os.utime(src, (now - 7200, now - 7200))
    os.utime(doc, (now - 7200, now - 7200))

    triage = scan_of(iso, repo)["worktree_triage"]
    landed = {item["path"] for item in triage["landed_uncommitted_sample"]}
    assert {"src/legacy.py", "docs/legacy.md"} <= landed
    assert triage["dirty_by_top_dir"].get("src") == 1
    assert triage["dirty_by_top_dir"].get("docs") == 1


# --------------------------------------------------------------------------- #
# TC-04  Six surface kinds + five language stacks
# --------------------------------------------------------------------------- #
def test_tc04_surface_kind_matrix(iso):
    cases: list[tuple[str, dict[str, str], str]] = [
        (
            "web",
            {"requirements.txt": "fastapi\nuvicorn\n", "static/index.html": "<html></html>\n"},
            "web_app",
        ),
        (
            "desktop",
            {"requirements.txt": "PySide6\n", "ui_main.py": "x = 1\n"},
            "desktop_gui",
        ),
        (
            "hybrid",
            {"requirements.txt": "PySide6\nfastapi\n", "static/index.html": "<html></html>\n"},
            "hybrid_desktop_and_web",
        ),
        (
            "plugin",
            {"SKILL.md": "---\nname: demo\n---\n", "mcp_server.py": "def main():\n    return 0\n"},
            "agent_plugin_or_mcp",
        ),
        (
            "plugin_ui",
            {
                "SKILL.md": "---\nname: demo\n---\n",
                "mcp_server.py": "def main():\n    return 0\n",
                "static/index.html": "<html></html>\n",
            },
            "agent_plugin_or_mcp_with_ui",
        ),
        (
            "cli",
            {"main.py": "def main():\n    print('hi')\n"},
            "cli_sdk_or_daemon",
        ),
    ]
    for name, files, expected in cases:
        root = iso["tmp"] / f"arch-{name}"
        for rel, text in files.items():
            write(root / rel, text)
        archetype = scan_of(iso, root)["project_archetype"]
        assert archetype["surface_kind"] == expected, (name, archetype)
        assert archetype["surface_kind"] in SIX_SURFACES
        assert "python" in archetype["stacks"], (name, archetype["stacks"])


def test_tc04_multilanguage_stack_detection(iso):
    root = iso["tmp"] / "polyglot"
    write(root / "app.py", "print('py')\n")
    write(root / "package.json", "{}\n")
    write(root / "Cargo.toml", "[package]\nname = \"demo\"\n")
    write(root / "go.mod", "module demo\n")
    write(root / "CMakeLists.txt", "project(demo)\n")
    write(root / "native.cpp", "int main() { return 0; }\n")

    stacks = set(scan_of(iso, root)["project_archetype"]["stacks"])
    assert {"python", "node_js_ts", "rust", "go", "cpp_native"} <= stacks, stacks


# --------------------------------------------------------------------------- #
# TC-05  Static probes: wiring / smells / cache drift / stale paired tests
# --------------------------------------------------------------------------- #
def test_tc05_api_wiring_python_fastapi(iso):
    root = iso["tmp"] / "api-py"
    write(
        root / "routers" / "users.py",
        "from fastapi import APIRouter\n"
        "router = APIRouter(prefix=\"/api/users\")\n\n"
        "@router.get(\"/list\")\n"
        "def list_users():\n"
        "    return []\n",
    )
    write(
        root / "main.py",
        "from fastapi import FastAPI\n"
        "from routers.users import router as users_router\n"
        "app = FastAPI()\n"
        "app.include_router(users_router, prefix=\"/api\")\n",
    )
    write(root / "static" / "front.js", "fetch('/api/users/list').then(r => r.json());\nfetch('/api/missing/thing');\n")

    wiring = scan_of(iso, root)["deep_code_probes"]["api_wiring"]
    assert wiring["backend_api_routes_count"] >= 1
    assert wiring["frontend_api_endpoints_count"] >= 2
    missing = {item["normalized_endpoint"] for item in wiring["frontend_calls_missing_backend_route"]}
    assert "/api/missing/thing" in missing
    assert "/api/users/list" not in missing, "matched router prefix must not be reported as broken"


def test_tc05_api_wiring_express(iso):
    root = iso["tmp"] / "api-js"
    write(root / "server.js", "app.get(\"/api/items\", (req, res) => res.json([]));\n")
    write(root / "public" / "app.js", "fetch('/api/items');\nfetch('/api/ghost');\n")

    wiring = scan_of(iso, root)["deep_code_probes"]["api_wiring"]
    assert wiring["backend_api_routes_count"] >= 1
    missing = {item["normalized_endpoint"] for item in wiring["frontend_calls_missing_backend_route"]}
    assert "/api/ghost" in missing
    assert "/api/items" not in missing


def test_tc05_silent_swallow_python_and_js(iso):
    root = iso["tmp"] / "smells-swallow"
    write(
        root / "service.py",
        "def risky():\n"
        "    try:\n"
        "        return 1\n"
        "    except:\n"
        "        pass\n",
    )
    write(
        root / "widget.js",
        "function run() {\n"
        "  try { doThing(); } catch (e) {}\n"
        "}\n",
    )

    smells = scan_of(iso, root)["deep_code_probes"]["recent_code_smells"]
    swallow = {item["path"] for item in smells if item["kind"] == "silent_exception_swallow"}
    assert "service.py" in swallow
    assert "widget.js" in swallow


def test_tc05_zombie_guard_and_hardcoded_paths(iso):
    root = iso["tmp"] / "smells-zombie"
    write(
        root / "engine.py",
        "def run():\n"
        "    # Mode is no longer required.\n"
        "    return None\n"
        "\n"
        "WIN = \"C:\\\\Users\\\\alice\\\\secret.txt\"\n"
        "MAC = \"/Users/alice/project/app.py\"\n"
        "LINUX = \"/home/alice/app/main.py\"\n"
        "SYNC = \"D:/CloudSyncdisk/demo/project\"\n",
    )

    smells = scan_of(iso, root)["deep_code_probes"]["recent_code_smells"]
    kinds = {item["kind"] for item in smells}
    assert "zombie_guard_after_deprecated_comment" in kinds, smells
    assert "hardcoded_machine_path" in kinds, smells
    hard_paths = [item for item in smells if item["kind"] == "hardcoded_machine_path"]
    snippets = " | ".join(item["snippet"] for item in hard_paths)
    assert "Users" in snippets, snippets
    assert "/Users/" in snippets or "Users\\" in snippets, snippets
    assert "/home/" in snippets, snippets
    assert "Syncdisk" in snippets, snippets


def test_tc05_html_cache_version_drift(iso):
    repo = git_init(iso["tmp"] / "cache-drift")
    write(repo / "index.html", "<script src=\"/static/app.js?v=1\"></script>\n")
    write(repo / "static" / "app.js", "console.log(1);\n")
    git_commit_all(repo)

    # asset changes, HTML cache-busting version stays stale
    write(repo / "static" / "app.js", "console.log(1);\nconsole.log(2);\n")

    drift = scan_of(iso, repo)["deep_code_probes"]["static_cache_version_drift"]
    assert drift, "modified static asset with stale ?v= must be reported"
    hit = drift[0]
    assert hit["html_file"] == "index.html"
    assert hit["modified_asset"] == "static/app.js"
    assert hit["current_version_query"] == "1"


def test_tc05_stale_paired_tests_word_boundary(iso):
    repo = git_init(iso["tmp"] / "stale-tests")
    pad = "".join(f"def fn_{i}():\n    return {i}\n" for i in range(80))  # > 1500 bytes
    write(repo / "src" / "router.py", pad)
    write(repo / "app.py", pad)
    write(repo / "tests" / "test_router.py", "def test_router():\n    assert True\n")
    write(repo / "tests" / "test_approval.py", "def test_approval():\n    assert True\n")
    git_commit_all(repo)

    # touch both production files (dirty -> recent_paths) and age their paired tests
    write(repo / "src" / "router.py", pad + "# newer change\n")
    write(repo / "app.py", pad + "# newer change\n")
    now = time.time()
    os.utime(repo / "src" / "router.py", (now, now))
    os.utime(repo / "app.py", (now, now))
    os.utime(repo / "tests" / "test_router.py", (now - 12 * 3600, now - 12 * 3600))
    os.utime(repo / "tests" / "test_approval.py", (now - 12 * 3600, now - 12 * 3600))

    stale = scan_of(iso, repo)["deep_code_probes"]["code_newer_than_paired_tests"]
    router_hits = [item for item in stale if item["module_path"] == "src/router.py"]
    assert router_hits, stale
    assert "test_router.py" in router_hits[0]["paired_tests"]
    assert not any("test_approval.py" in item["paired_tests"] for item in stale), (
        "app.py must never be paired with test_approval.py (word-boundary rule)"
    )


# --------------------------------------------------------------------------- #
# TC-06  Governance ledgers, lag candidates, Anchorline, dead links
# --------------------------------------------------------------------------- #
def test_tc06_governance_ledger_discovery_and_lag(iso):
    root = iso["tmp"] / "gov"
    write(root / "AGENTS.md", "# agents\n")
    write(root / "HANDOFF.md", "# handoff\n[gone](docs/not-there.md)\n")
    write(root / "01-architecture.md", "# architecture\n")
    write(root / "docs" / "codex-tasks" / "20261201-task-a" / "README.md", "# task a\n")

    gov = scan_of(iso, root)["governance_and_drift"]
    tier1 = {item["path"] for item in gov["tier1_live_constraints"]}
    tier2 = {item["path"] for item in gov["tier2_active_ledgers"]}
    assert "AGENTS.md" in tier1
    assert "HANDOFF.md" in tier2
    assert "01-architecture.md" in tier2

    lag = {item["task_dir"]: item for item in gov["ledger_lag_candidates"]}
    key = "docs/codex-tasks/20261201-task-a"
    assert key in lag, gov["ledger_lag_candidates"]
    assert lag[key]["mentioned_in_tier2_ledgers"] is False


def test_tc06_anchorline_summary_and_dead_links(iso):
    root = iso["tmp"] / "gov-anchorline"
    baseline = {
        "meta": {"version": "2.1", "locked": True},
        "product_nodes": [{"status": "verified"}],
        "function_nodes": [{"status": "pending"}, {"status": "verified"}],
        "code_nodes": [],
        "annotations": [
            {"id": "A1", "content": "must keep wire format", "severity": "must_obey", "active": True},
            {"id": "A2", "severity": "soft", "active": True},
        ],
        "pending_amendments": [{"status": "pending"}],
        "amendments": [{}],
        "evidence": [{}],
        "current_focus": "finish M2",
    }
    write(root / ".anchorline" / "baseline.json", json.dumps(baseline))
    write(
        root / "HANDOFF.md",
        "# handoff\n[broken](docs/missing.md)\n[external](https://example.invalid/doc)\n",
    )

    gov = scan_of(iso, root)["governance_and_drift"]
    al = gov["anchorline"]
    assert al is not None
    assert al["version"] == "2.1"
    assert al["locked"] is True
    assert al["nodes_verified"] == "2/3"
    assert al["pending_amendments_count"] == 1
    assert any(a["id"] == "A1" for a in al["must_obey_annotations"])
    assert al["current_focus"] == "finish M2"

    assert gov["dead_doc_links_count"] >= 1
    broken = [link for link in gov["dead_doc_links"] if link["broken_target"] == "docs/missing.md"]
    assert broken, gov["dead_doc_links"]
    assert broken[0]["source_doc"] == "HANDOFF.md"


# --------------------------------------------------------------------------- #
# TC-07  MapleMem tolerance + machine-noise filtering
# --------------------------------------------------------------------------- #
def test_tc07_maplemem_missing_and_corrupt_db(iso):
    proj = make_simple_project(iso["tmp"] / "smem-proj")

    missing = scan_of(iso, proj)["maplemem_recent_context"]
    assert missing["available"] is False

    (iso["smem"] / "memory.sqlite").write_text("this is definitely not a sqlite database", encoding="utf-8")
    res = run_cli(["scan", "--project", str(proj)], iso["env"])
    data = cli_json(res)
    mem = data["maplemem_recent_context"]
    assert mem["available"] is False or "error" in mem, mem
    assert "project_archetype" in data and "deep_code_probes" in data


def test_tc07_maplemem_machine_noise_filtering(iso):
    proj = make_simple_project(iso["tmp"] / "smem-noise")
    db = iso["smem"] / "memory.sqlite"
    norm_root = os.path.normcase(os.path.realpath(str(proj)))
    smem_pid = hashlib.sha256(norm_root.encode("utf-8")).hexdigest()[:12]
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    conn = sqlite3.connect(str(db))
    try:
        conn.executescript(
            """
            CREATE TABLE project (project_id TEXT PRIMARY KEY, name TEXT, root TEXT);
            CREATE TABLE memory_fact (
                fact_id TEXT PRIMARY KEY, project_id TEXT, kind TEXT, content TEXT,
                status TEXT, pinned INTEGER, user_authored INTEGER, source_agent TEXT, updated_at TEXT
            );
            CREATE TABLE session_digest (
                session_id TEXT PRIMARY KEY, agent TEXT, project_id TEXT, cwd TEXT,
                clean_title TEXT, summary TEXT, outcome TEXT, next_steps TEXT,
                touched_files TEXT, updated_at TEXT
            );
            """
        )
        rows = [
            ("s-legit", "zcode", smem_pid, str(proj), "M2 收口",
             "M2 wrap-up", "完成 freeze_pack 并补齐两端反例测试", "commit", "src/x.py", now_iso),
            ("s-noise-1", "zcode", smem_pid, str(proj), "noise-a",
             "raw", '{"kept": 3}', "", "", now_iso),
            ("s-noise-2", "zcode", smem_pid, str(proj), "noise-b",
             "raw", "Waiting for a message that calls on you", "", "", now_iso),
            ("s-noise-3", "zcode", smem_pid, str(proj), "noise-c",
             "raw", "Created At: 2026-12-02T00:00:00Z Created the following subagent: grader", "", "", now_iso),
        ]
        conn.executemany(
            "INSERT INTO session_digest VALUES (?,?,?,?,?,?,?,?,?,?)", rows
        )
        conn.commit()
    finally:
        conn.close()

    mem = scan_of(iso, proj)["maplemem_recent_context"]
    assert mem["available"] is True, mem
    sessions = mem["recent_sessions"]
    assert sessions, mem
    blob = json.dumps(sessions, ensure_ascii=False)
    assert "M2 收口" in blob
    for marker in ('{"kept":', "Waiting for a message that calls on you", "Created the following subagent"):
        assert marker not in blob, f"machine noise leaked through: {marker}"


# --------------------------------------------------------------------------- #
# TC-08  Anchor extraction (encoded/raw file URI), 4-state, escalation, mute/ack
# --------------------------------------------------------------------------- #
def test_tc08_encoded_and_raw_file_uri_anchor_extraction(iso):
    proj = iso["tmp"] / "anchor-uri"
    target = proj / "中文 目录" / "module.py"
    write(target, "VALUE = 1\nOTHER = 2\nEXTRA = 3\n")
    f = target.resolve()

    md = write(
        iso["tmp"] / "anchor-uri.md",
        "# anchors\n"
        f"- [encoded]({f.as_uri()}#L1-L2)\n"
        f"- [raw](file://{'' if f.as_posix().startswith('/') else '/'}{f.as_posix()}#L2-L3)\n",
    )

    saved = cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))
    assert saved["anchors_recorded"] == 2, saved

    brief = cli_json(run_cli(["brief", "--project", str(proj)], iso["env"]))
    counts = brief["anchor_verification"]["counts"]
    assert counts["intact"] == 2, counts
    paths = {a["path"] for a in brief["anchor_verification"]["anchors"]}
    assert paths == {"中文 目录/module.py"}, paths


def test_tc08_anchor_four_states(iso):
    proj = iso["tmp"] / "anchor-states"
    files = {}
    for name, value in (("f1", "alpha-unique-1"), ("f2", "beta-unique-2"), ("f3", "gamma-unique-3"), ("f4", "delta-unique-4")):
        files[name] = write(proj / f"{name}.py", f'ALPHA = "{value}"\n# pad\n')

    md = write(
        iso["tmp"] / "states.md",
        "# states\n" + "".join(
            f"- [{name}]({p.resolve().as_uri()}#L1-L1)\n" for name, p in files.items()
        ),
    )
    saved = cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))
    assert saved["anchors_recorded"] == 4

    # intact: untouched
    # shifted: same snippet, moved down by two lines
    write(files["f2"], "# preamble\n# second\n" + files["f2"].read_text(encoding="utf-8"))
    # changed: snippet destroyed
    write(files["f3"], 'BETA = "changed-away"\n# no match\n')
    # missing: file deleted
    files["f4"].unlink()

    brief = cli_json(run_cli(["brief", "--project", str(proj)], iso["env"]))
    counts = brief["anchor_verification"]["counts"]
    assert counts == {"intact": 1, "shifted": 1, "changed": 1, "missing": 1}, counts


def test_tc08_cross_round_escalation_mute_unmute_ack(iso):
    proj = iso["tmp"] / "escalation"
    target = write(proj / "core" / "module.py", "def core():\n    return 1\n")
    md = write(iso["tmp"] / "escalation.md", f"- [core]({target.resolve().as_uri()}#L1-L1)\n")

    first = cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))
    assert first["escalated_anchors_count"] == 0

    second = cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))
    assert second["escalated_anchors_count"] == 1

    brief2 = cli_json(run_cli(["brief", "--project", str(proj)], iso["env"]))
    badges = [item["badge"] for item in brief2["anchor_verification"]["persistent_escalations"]]
    assert "[跨 2 轮未清 · 风险放大]" in badges, badges

    cli_json(run_cli(["mute", "core/module.py", "--project", str(proj)], iso["env"]))
    brief_muted = cli_json(run_cli(["brief", "--project", str(proj)], iso["env"]))
    assert brief_muted["anchor_verification"]["persistent_escalations"] == []
    assert brief_muted["anchor_verification"]["anchors"][0]["muted"] is True

    third = cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))
    assert third["escalated_anchors_count"] == 0, "muted topics must not escalate"

    removed = cli_json(run_cli(["unmute", "core/module.py", "--project", str(proj)], iso["env"]))
    assert removed["removed"] == 1
    brief_unmuted = cli_json(run_cli(["brief", "--project", str(proj)], iso["env"]))
    badges3 = [item["badge"] for item in brief_unmuted["anchor_verification"]["persistent_escalations"]]
    assert "[跨 3 轮未清 · 风险放大]" in badges3, badges3

    idx_file = iso["prop"] / "unread_index.json"
    assert json.loads(idx_file.read_text(encoding="utf-8"))["entries"], "brief should be unread before ack"
    ack = cli_json(run_cli(["ack", "--project", str(proj)], iso["env"]))
    assert ack["acknowledged"] is True
    assert json.loads(idx_file.read_text(encoding="utf-8"))["entries"] == {}


# --------------------------------------------------------------------------- #
# TC-09  hook_fast: latency, fail-open, dedupe, urgent, cwd matching
# --------------------------------------------------------------------------- #
def test_tc09_hook_latency_empty_index(iso):
    # No unread_index.json at all -> fast path must stay under 80 ms median.
    times_ms: list[float] = []
    for _ in range(9):
        start = time.perf_counter()
        res = run_hook({"conversationId": "lat", "cwd": str(iso["tmp"]), "lastUserInput": "hi"}, iso["env"])
        times_ms.append((time.perf_counter() - start) * 1000.0)
        assert hook_json(res) == {}
    median = sorted(times_ms)[len(times_ms) // 2]
    limit_ms = 250.0 if os.environ.get("CI") else 120.0
    assert median < limit_ms, f"hook median latency {median:.1f}ms exceeds {limit_ms:.0f}ms"


def test_tc09_hook_fail_open_malformed_inputs(iso):
    proj = make_simple_project(iso["tmp"] / "hook-failopen")
    key = os.path.normcase(os.path.realpath(str(proj)))
    idx_file = iso["prop"] / "unread_index.json"
    meta_file = iso["prop"] / "brief_meta.json"

    # valid-but-corrupt JSON in unread_index
    idx_file.write_text("{bad", encoding="utf-8")
    assert hook_json(run_hook({"conversationId": "c1", "cwd": str(proj)}, iso["env"])) == {}

    # index points at a missing brief_meta.json
    idx_file.write_text(json.dumps({"entries": {key: str(iso["prop"] / "missing_meta.json")}}), encoding="utf-8")
    assert hook_json(run_hook({"conversationId": "c1", "cwd": str(proj)}, iso["env"])) == {}

    # valid meta but malformed stdin JSON
    meta_file.write_text(
        json.dumps({"unread": True, "project_root": str(proj), "project_name": proj.name, "anchors": []}),
        encoding="utf-8",
    )
    idx_file.write_text(json.dumps({"entries": {key: str(meta_file)}}), encoding="utf-8")
    assert hook_json(run_hook("{bad", iso["env"])) == {}

    # empty stdin
    assert hook_json(run_hook("", iso["env"])) == {}

    # corrupt brief_meta.json
    meta_file.write_text("{bad", encoding="utf-8")
    assert hook_json(run_hook({"conversationId": "c9", "cwd": str(proj)}, iso["env"])) == {}


def test_tc09_hook_dedupe_urgent_and_parent_child_match(iso):
    proj = make_simple_project(iso["tmp"] / "hook-live", name="core.py")
    (proj / "src").mkdir()
    target = proj / "core.py"

    md = write_anchor_brief(iso["tmp"] / "hook-live.md", [("core", target, 1, 2)])
    cli_json(run_cli(["save-brief", "--project", str(proj), "--markdown-file", str(md)], iso["env"]))

    idx = json.loads((iso["prop"] / "unread_index.json").read_text(encoding="utf-8"))
    meta_path = Path(idx["entries"][os.path.normcase(os.path.realpath(str(proj)))])
    meta_before = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta_before["unread"] is True

    urgent = hook_json(
        run_hook(
            {"conversationId": "urgent-1", "cwd": str(proj), "lastUserInput": "报错 traceback 崩溃，先救火"},
            iso["env"],
        )
    )
    urgent_msg = urgent["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "静默退让" in urgent_msg
    assert json.loads(meta_path.read_text(encoding="utf-8"))["unread"] is True, "urgent run must not acknowledge"

    normal = hook_json(
        run_hook({"conversationId": "c-normal", "cwd": str(proj), "lastUserInput": "下一步做什么"}, iso["env"])
    )
    assert "未读简报提醒" in normal["injectSteps"][0]["systemMessage"]["systemMessage"]

    dup = hook_json(
        run_hook({"conversationId": "c-normal", "cwd": str(proj), "lastUserInput": "继续"}, iso["env"])
    )
    assert dup == {}, "same conversationId must be deduped"

    second_conv = hook_json(
        run_hook({"conversationId": "c-normal-2", "cwd": str(proj), "lastUserInput": "继续"}, iso["env"])
    )
    assert "未读简报提醒" in second_conv["injectSteps"][0]["systemMessage"]["systemMessage"]

    subdir = hook_json(
        run_hook({"conversationId": "c-sub", "cwd": str(proj / "src"), "lastUserInput": "hi"}, iso["env"])
    )
    assert "未读简报提醒" in subdir["injectSteps"][0]["systemMessage"]["systemMessage"]

    parent = hook_json(
        run_hook({"conversationId": "c-parent", "cwd": str(iso["tmp"]), "lastUserInput": "hi"}, iso["env"])
    )
    assert "未读简报提醒" in parent["injectSteps"][0]["systemMessage"]["systemMessage"]

    assert json.loads(meta_path.read_text(encoding="utf-8"))["unread"] is True


# --------------------------------------------------------------------------- #


# --------------------------------------------------------------------------- #
# TC-10  Portable v3 documentation contract & core package integrity
# --------------------------------------------------------------------------- #
def test_tc11a_docs_contract_anti_git_guardrail_and_feature_test_axis():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    playbook = (SKILL_DIR / "references" / "diagnostic-playbook.md").read_text(encoding="utf-8")

    # The new hard rule must be present and unambiguous in both documents.
    assert "拒绝沦为" in skill and "Git 保安" in skill
    assert "核心功能补齐" in skill
    assert "测试补强" in skill
    assert "Git 保安" in playbook
    assert "严禁" in playbook and "第 1 步" in playbook

    # The superseded "git snapshot first" clause must be gone.
    assert "强制将「打阶段 Git 快照」排在第 1 步" not in playbook


def _pad_file(root: Path, rel: str, lines: int, body: str = "VALUE = 1\n") -> Path:
    return write(root / rel, body * lines)


def test_tc12a_module_landscape_capability_map_and_unwired(iso):
    root = iso["tmp"] / "landscape-map"
    # Covered module: engine has a correctly paired test.
    _pad_file(root, "src/core/engine.py", 80)
    _pad_file(root, "src/core/pipeline.py", 45)
    write(
        root / "src" / "app" / "main.py",
        "from src.core.pipeline import run\n"
        "from src.core.engine import go\n"
        "\n"
        "def main():\n"
        "    return run(), go()\n",
    )
    # Large module with no matching test -> untested.
    _pad_file(root, "app/services/billing.py", 140)
    # Tested-only orphan (Python), test-only orphan (JS) and a true unreferenced file.
    _pad_file(root, "src/workers/scheduler.py", 50)
    _pad_file(root, "src/workers/role-worker.js", 45, "function work() { return 1; }\n")
    _pad_file(root, "lib/adapters/legacy_adapter.py", 60)
    # Self-entry via __main__ guard must never be reported as an orphan.
    cron = _pad_file(root, "src/jobs/cron_job.py", 50, "def tick():\n    return 1\n")
    cron.write_text(
        cron.read_text(encoding="utf-8") + 'if __name__ == "__main__":\n    tick()\n',
        encoding="utf-8",
    )
    # Route-decorator entry must never be reported as an orphan either.
    surface = _pad_file(root, "src/server/api_surface.py", 45)
    surface.write_text(
        surface.read_text(encoding="utf-8") + '@app.get("/api/health")\ndef handle():\n    return 1\n',
        encoding="utf-8",
    )
    # Tiny source file -> minimal.
    _pad_file(root, "tiny.js", 3, "const x = 1;\n")
    # Tests: engine covered, scheduler tested-only, JS role-worker tested-only.
    write(
        root / "tests" / "test_engine.py",
        "from src.core.engine import go\n\ndef test_go():\n    assert go\n",
    )
    write(
        root / "tests" / "test_scheduler.py",
        "from src.workers import scheduler\n\ndef test_scheduler():\n    assert scheduler\n",
    )
    write(
        root / "tests" / "role.test.js",
        "const worker = require('../src/workers/role-worker.js');\ntest('worker', () => worker);\n",
    )

    landscape = scan_of(iso, root)["module_landscape"]
    capability = {item["module"]: item for item in landscape["module_capability_map"]}
    unwired = {item["path"]: item for item in landscape["unwired_module_candidates"]}

    assert capability["src/core"]["test_coverage_signal"] == "covered", capability
    assert capability["src/core"]["paired_test_files"] >= 1
    assert capability["app/services"]["test_coverage_signal"] == "untested", capability
    assert capability["app/services"]["total_lines"] >= 120
    assert capability["(root)"]["test_coverage_signal"] == "minimal", capability

    assert unwired["src/workers/scheduler.py"]["status"] == "tested_only_unwired_in_prod"
    assert unwired["src/workers/scheduler.py"]["prod_refs"] == 0
    assert unwired["src/workers/scheduler.py"]["test_refs"] == 1
    assert unwired["src/workers/role-worker.js"]["status"] == "tested_only_unwired_in_prod"
    assert unwired["lib/adapters/legacy_adapter.py"]["status"] == "unreferenced_candidate"

    assert "src/core/pipeline.py" not in unwired, "production-imported module must not be an orphan"
    assert "src/core/engine.py" not in unwired
    assert "src/jobs/cron_job.py" not in unwired, "__main__ entry must not be reported"
    assert "src/server/api_surface.py" not in unwired, "route decorator entry must not be reported"
    assert landscape["unwired_module_candidates"], "expected real candidates"
    assert landscape["unwired_module_candidates"][0]["status"] == "tested_only_unwired_in_prod"
    assert len(landscape["unwired_module_candidates"]) <= 15
    assert len(landscape["module_capability_map"]) <= 16


def test_tc12a_maturity_stage_matrix(iso):
    # Prototype: tiny surface, almost no code.
    proto = iso["tmp"] / "stage-prototype"
    _pad_file(proto, "main.py", 5, "def run():\n    return 1\n")

    # Core building: enough source volume but almost no tests.
    core = iso["tmp"] / "stage-core"
    for index in range(8):
        _pad_file(core, f"src/m{index}/mod{index}.py", 100)

    # Mature: eight covered major modules + an end-to-end test + full wiring.
    mature = iso["tmp"] / "stage-mature"
    imports: list[str] = []
    for index in range(8):
        _pad_file(mature, f"src/k{index}/mod{index}.py", 130)
        write(
            mature / "tests" / f"test_mod{index}.py",
            f"from src.k{index}.mod{index} import run\n\n"
            f"def test_run{index}():\n    assert run\n",
        )
        imports.append(f"from src.k{index}.mod{index} import run\n")
    write(
        mature / "app.py",
        "".join(imports) + '\nif __name__ == "__main__":\n    pass\n',
    )
    write(
        mature / "tests" / "test_browser_e2e.py",
        "def test_end_to_end():\n    assert True\n",
    )

    proto_stage = scan_of(iso, proto)["module_landscape"]["maturity_stage"]
    core_stage = scan_of(iso, core)["module_landscape"]["maturity_stage"]
    mature_stage = scan_of(iso, mature)["module_landscape"]["maturity_stage"]

    assert proto_stage["stage"] == "prototype_early", proto_stage
    assert proto_stage["source_files_count"] < 8 or proto_stage["total_prod_lines"] < 600
    assert core_stage["stage"] == "core_building", core_stage
    assert core_stage["test_files_count"] < 3
    assert mature_stage["stage"] == "mature_iteration", mature_stage
    assert mature_stage["unwired_candidates_count"] == 0
    assert mature_stage["test_files_count"] >= 3

    for stage in (proto_stage, core_stage, mature_stage):
        assert isinstance(stage["stage_guidance"], str) and stage["stage_guidance"].strip()


def test_tc12b_v3_docs_contract_and_core_integrity():
    import ast
    import re

    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    playbook = (SKILL_DIR / "references" / "diagnostic-playbook.md").read_text(encoding="utf-8")

    for token in (
        "module_landscape",
        "两张证",
        "万金油",
        "新增功能",
        "模块优化",
        "模块测试",
        "可选开工提示词",
        "### 一、当前阶段判断",
        "### 二、项目推进建议",
        "### 三、顺手避坑",
        "### 四、可选开工提示词",
    ):
        assert token in skill, f"SKILL.md missing v3 contract token {token!r}"

    for token in ("unwired_module_candidates", "换项目名"):
        assert token in playbook, f"diagnostic-playbook.md missing v3 token {token!r}"

    core_files = [
        "SKILL.md",
        "references/brief-and-hook-guide.md",
        "references/diagnostic-playbook.md",
        "scripts/hook_fast.py",
        "scripts/propel.py",
    ]
    personal_path_rx = re.compile(r"(?:[A-Za-z]:[/\\]Users[/\\][A-Za-z0-9_.-]+|Syncdisk)", re.IGNORECASE)
    for rel in core_files:
        fp = SKILL_DIR / rel
        assert fp.is_file(), f"missing core skill file: {rel}"
        content = fp.read_text(encoding="utf-8")
        if rel.endswith(".py"):
            ast.parse(content)
        # Exclude regex definitions / placeholder docs like C:\Users\<user>
        for line in content.splitlines():
            if "HARDCODED_USER_PATH_RX" in line or "<user>" in line or "Syncdisk)" in line or "Syncdisk`" in line:
                continue
            assert not personal_path_rx.search(line), f"hardcoded user path leaked in {rel}: {line}"
