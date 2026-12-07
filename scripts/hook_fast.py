#!/usr/bin/env python3
"""Ultra-fast (<25ms) PreInvocation hook for Project Propeller.

Invoked with `python -S -X utf8 hook_fast.py` so Python skips site-packages (.pth) scanning.
Fast path (99% of calls when no unread briefs exist): 0 subprocesses, 0 heavy imports, 1 small file stat/read.
"""
import json
import os
import sys


def _home_dir():
    override = os.environ.get("PROPELLER_HOME", "").strip()
    if override:
        return os.path.realpath(os.path.expanduser(override))
    user_home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
    return os.path.realpath(os.path.join(user_home, ".agents", "propeller"))


def _norm(p):
    return os.path.normcase(os.path.realpath(os.path.expanduser(p)))


def _is_urgent(text):
    if not text:
        return False
    low = text.lower()
    for kw in (
        "报错", "崩溃", "异常", "闪退", "紧急", "救火", "修一下", "挂了", "死锁", "失败",
        "traceback", "exception", "error:", "hotfix", "panic", "segfault",
    ):
        if kw in low:
            return True
    return False


def _verify_anchor_counts(project_root, anchors):
    if not anchors:
        return 0, 0
    import hashlib
    intact_or_shifted = 0
    changed_or_missing = 0
    for a in anchors:
        rel = a.get("path", "")
        fp = rel if os.path.isabs(rel) else os.path.join(project_root, rel)
        if not os.path.isfile(fp):
            changed_or_missing += 1
            continue
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            changed_or_missing += 1
            continue
        file_sha = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
        if file_sha == a.get("file_sha16"):
            intact_or_shifted += 1
            continue
        preview = (a.get("snippet_preview") or "").strip()
        joined = "\n".join(s.strip() for s in lines if s.strip())
        if preview and preview in joined:
            intact_or_shifted += 1
        else:
            changed_or_missing += 1
    return intact_or_shifted, changed_or_missing


def main():
    try:
        idx_path = os.path.join(_home_dir(), "unread_index.json")
        if not os.path.isfile(idx_path):
            sys.stdout.write("{}\n")
            return
        with open(idx_path, "r", encoding="utf-8") as f:
            unread_idx = json.load(f)
        entries = unread_idx.get("entries") or {}
        if not entries:
            sys.stdout.write("{}\n")
            return

        raw = sys.stdin.read().strip()
        if not raw:
            sys.stdout.write("{}\n")
            return
        payload = json.loads(raw)

        candidates = []
        cwd = payload.get("cwd")
        if cwd:
            candidates.append(_norm(cwd))
        for ws in payload.get("workspacePaths") or []:
            if ws:
                candidates.append(_norm(ws))
        if not candidates:
            sys.stdout.write("{}\n")
            return

        matched_meta_path = None
        for norm_root, meta_path in entries.items():
            for cand in candidates:
                # Match exact root, subdirectory inside root, or parent workspace containing root
                if cand == norm_root or cand.startswith(norm_root + os.sep) or norm_root.startswith(cand + os.sep):
                    matched_meta_path = meta_path
                    break
            if matched_meta_path:
                break

        if not matched_meta_path or not os.path.isfile(matched_meta_path):
            sys.stdout.write("{}\n")
            return

        with open(matched_meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        if not meta.get("unread", False):
            sys.stdout.write("{}\n")
            return

        conv_id = str(payload.get("conversationId") or "").strip()
        notified = list(meta.get("notified_conversations") or [])
        if conv_id and conv_id in notified:
            sys.stdout.write("{}\n")
            return

        proj_root = meta.get("project_root", "")
        proj_name = meta.get("project_name") or os.path.basename(proj_root)
        brief_path = str(meta.get("latest_brief_path") or "").replace("\\", "/")
        ok_cnt, chg_cnt = _verify_anchor_counts(proj_root, meta.get("anchors") or [])
        total_cnt = ok_cnt + chg_cnt
        validity = f"锚点有效 {ok_cnt}/{total_cnt}" if total_cnt > 0 else "已就绪"
        esc_cnt = int(meta.get("escalated_anchors_count") or 0)
        esc_tag = f" · 含 {esc_cnt} 处跨轮未清暗雷" if esc_cnt > 0 else ""

        user_input = str(payload.get("lastUserInput") or "").strip()
        if _is_urgent(user_input):
            msg = (
                f"[Project Propeller 静默退让] 当前为紧急排障输入，暂不展开推进简报"
                f"（项目 `{proj_name}` 有 1 份未读简报，{validity}{esc_tag}；排障后说「看推进简报」即可调阅，未读状态已保留）。"
            )
        else:
            proj_posix = proj_root.replace("\\", "/")
            msg = (
                f"[Project Propeller 未读简报提醒] 项目 `{proj_name}` 存有一份未读推进简报（{validity}{esc_tag}）。"
                f"摘要：{meta.get('headline', '')}。请在回复中顺带用 1 句话轻提醒用户可审阅该简报"
                f"（若用户本轮正在问进度或下一步，请直接 read_file `{brief_path}` 呈递并运行 "
                f"`propel.py ack --project \"{proj_posix}\"` 销账）。"
            )

        if conv_id:
            notified.append(conv_id)
            meta["notified_conversations"] = notified[-30:]
            with open(matched_meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)

        out = {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    except Exception:
        sys.stdout.write("{}\n")


if __name__ == "__main__":
    main()
