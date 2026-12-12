"""OpenAI Codex sessions as local transcripts.

Codex keeps every session as a rollout file in ``~/.codex/sessions/YYYY/MM/DD/*.jsonl``
(and ``~/.codex/archived_sessions``). Each run converts new or grown rollouts into the
Claude Code transcript shape under ``DATA_DIR/codex/<slug of cwd>/<id>.jsonl``, so the
indexer and the project mapping treat them like any other session. Nothing leaves the
machine. Off with ``codex = false`` in the config.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import config

CODEX_HOME = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()
OUT_DIR = config.CODEX_DIR
STATE_FILE = OUT_DIR / "state.json"
SHELL_TOOLS = {"shell", "exec_command", "local_shell", "container.exec", "shell_command"}
_INJECTED = ("<environment_context>", "<user_instructions>", "# AGENTS.md instructions", "<permissions instructions>")


def _texts(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(x.get("text", "") for x in content or [] if isinstance(x, dict) and isinstance(x.get("text"), str))


def _tool_input(name: str, raw) -> tuple[str, dict]:
    args = raw
    if isinstance(raw, str):
        try:
            args = json.loads(raw)
        except ValueError:
            args = {"input": raw}
    if not isinstance(args, dict):
        args = {"input": args}
    if name in SHELL_TOOLS:
        cmd = args.get("cmd") or args.get("command") or ""
        if isinstance(cmd, list):
            cmd = " ".join(str(c) for c in cmd)
        return "Bash", {"command": str(cmd), "description": "codex " + name}
    return name, args


def convert(path: Path) -> tuple[str | None, str | None, str]:
    """(session id, cwd, transcript text) of one rollout file."""
    sid = cwd = None
    out = []
    with open(path, errors="replace") as fh:
        for raw in fh:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            p = d.get("payload") or {}
            ts = d.get("timestamp", "")
            if d.get("type") == "session_meta":
                sid = p.get("id") or p.get("session_id") or sid
                cwd = p.get("cwd") or cwd
                continue
            if d.get("type") != "response_item":
                continue
            kind = p.get("type")
            if kind == "message" and p.get("role") in ("user", "assistant"):
                text = _texts(p.get("content")).strip()
                if not text or (p["role"] == "user" and text.startswith(_INJECTED)):
                    continue
                msg = {"role": p["role"], "content": [{"type": "text", "text": text}]}
                t = p["role"]
            elif kind in ("function_call", "custom_tool_call"):
                name, inp = _tool_input(p.get("name", ""), p.get("arguments", p.get("input")))
                msg = {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": inp}]}
                t = "assistant"
            elif kind in ("function_call_output", "custom_tool_call_output"):
                o = p.get("output")
                text = _texts(o) if isinstance(o, list) else str(o or "")
                msg = {"role": "user", "content": [{"type": "tool_result", "content": text}]}
                t = "user"
            else:
                continue
            out.append({"type": t, "message": msg, "timestamp": ts, "uuid": p.get("id", ""), "codex": True})
    lines = []
    for d in out:
        d["sessionId"] = sid or path.stem
        if cwd:
            d["cwd"] = cwd
        lines.append(json.dumps(d, ensure_ascii=False))
    return sid, cwd, "\n".join(lines) + ("\n" if lines else "")


def sync(log=print) -> dict:
    if not CODEX_HOME.is_dir():
        return {"rollouts": 0, "written": 0}
    try:
        state = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        state = {}
    files = [f for d in ("sessions", "archived_sessions") for f in (CODEX_HOME / d).rglob("rollout-*.jsonl")]
    written = 0
    for f in files:
        st = f.stat()
        mark = f"{st.st_size}:{int(st.st_mtime)}"
        if state.get(str(f)) == mark:
            continue
        sid, cwd, text = convert(f)
        slug = "codex" + (config.slugify(cwd) if cwd else "-nocwd")
        out = OUT_DIR / slug / f"{sid or f.stem}.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        if text and (not out.exists() or out.read_text() != text):
            tmp = out.with_suffix(".tmp")
            tmp.write_text(text)
            tmp.replace(out)
            written += 1
            log(f"codex {f.name} -> {cwd or slug}")
        state[str(f)] = mark
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state))
    return {"rollouts": len(files), "written": written}
