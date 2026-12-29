#!/usr/bin/env python3
"""Zero-dependency helper for orchestrating live iTerm2 Claude Code, Codex, Gemini CLI, and Grok CLI peers via `it2` + local transcripts."""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

IT2_CANDIDATES = [
    os.path.expanduser("~/.local/bin/it2"),
    shutil.which("it2") or "",
]


def resolve_it2() -> str:
    for path in IT2_CANDIDATES:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    raise SystemExit("ERROR: `it2` CLI not found at ~/.local/bin/it2 or on PATH.")


def _classify_agent(name: str) -> str:
    lower = name.lower()
    if "(claude)" in lower:
        return "claude"
    if "(codex)" in lower:
        return "codex"
    if "(gemini)" in lower or "gemini" in lower or (("(node)" in lower) and any(sym in name for sym in ("◇", "✦", "◆", "✧", "✋"))):
        return "gemini"
    if "(grok)" in lower or "grok" in lower or "(agent-host)" in lower:
        return "grok"
    return "other"


def _detect_session_agent(it2: str, session_id: str) -> str:
    try:
        raw = subprocess.check_output([it2, "session", "list", "--json"], text=True)
        for s in json.loads(raw):
            if s.get("id") == session_id:
                return _classify_agent(s.get("name", ""))
    except Exception:
        pass
    return "other"


def cmd_list(_args: argparse.Namespace) -> None:
    it2 = resolve_it2()
    raw = subprocess.check_output([it2, "session", "list", "--json"], text=True)
    sessions = json.loads(raw)
    out = []
    for s in sessions:
        name = s.get("name", "")
        out.append({
            "agent": _classify_agent(name),
            "id": s.get("id"),
            "tab_id": s.get("tab_id"),
            "tty": s.get("tty"),
            "name": name,
        })
    print(json.dumps(out, ensure_ascii=False, indent=2))


def _format_send_payload(text: str, *, agent: str, use_bracketed_paste: bool) -> str:
    """Format payload safely for the target TUI.

    Gemini CLI splits raw newlines into individual Enter presses (emptying the input buffer so a
    subsequent '!' such as '!12345' toggles shell mode). Wrapping inline messages in standard
    bracketed-paste markers (`ESC[200~ ... ESC[201~`) keeps multiline prompts and bare '!' atomic
    inside Gemini's Ink composer AND delivers them as trusted user input (avoiding external-file
    `/tmp/*.txt` tainting that triggers `Untrusted Command Flags Detected` prompts even in YOLO mode).
    """
    if agent == "gemini" and use_bracketed_paste:
        sanitized = text.replace("\x1b[200~", "").replace("\x1b[201~", "")
        return f"\x1b[200~{sanitized}\x1b[201~"
    return text


def cmd_send(args: argparse.Namespace) -> None:
    it2 = resolve_it2()
    if args.message_file:
        text = Path(args.message_file).read_text(encoding="utf-8")
    elif args.message is not None:
        text = args.message
    else:
        text = sys.stdin.read()

    # Collapse trailing newlines so we control exact CR submission cleanly.
    text = text.rstrip("\r\n")
    if not text:
        raise SystemExit("ERROR: empty message.")

    agent = args.agent if args.agent != "auto" else _detect_session_agent(it2, args.session)
    use_bracketed_paste = not args.no_bracketed_paste
    payload = _format_send_payload(text, agent=agent, use_bracketed_paste=use_bracketed_paste)

    subprocess.check_call([it2, "session", "send", "-s", args.session, payload])
    # Scale paste settle delay with payload size so TUIs like Codex/Gemini finish ingesting long multiline pastes before CR.
    effective_delay = max(args.delay, min(1.8, 0.35 + len(text) / 3000.0))
    time.sleep(effective_delay)
    subprocess.check_call([it2, "session", "send", "-s", args.session, "\r"])
    if args.extra_enter:
        time.sleep(0.25)
        subprocess.check_call([it2, "session", "send", "-s", args.session, "\r"])
    mode = "bracketed-paste" if (agent == "gemini" and use_bracketed_paste) else "raw"
    print(f"Sent {len(text)} chars to iTerm2 session {args.session} (agent={agent}, mode={mode})")


def cmd_screen(args: argparse.Namespace) -> None:
    it2 = resolve_it2()
    raw = subprocess.check_output([it2, "session", "read", "-s", args.session], text=True, errors="replace")
    lines = raw.splitlines()
    print("\n".join(lines[-args.lines:]))


def _latest_claude_reply(hint: str | None) -> tuple[str, str]:
    pattern = os.path.expanduser(f"~/.claude/projects/*/*{hint}*.jsonl" if hint else "~/.claude/projects/*/*.jsonl")
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if not files:
        raise SystemExit(f"ERROR: No Claude JSONL matched pattern: {pattern}")
    path = files[-1]
    messages: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            msg = obj.get("message") or {}
            if msg.get("role") == "assistant":
                parts = [
                    c.get("text", "")
                    for c in msg.get("content", [])
                    if isinstance(c, dict) and c.get("type") == "text"
                ]
                joined = "\n".join(p for p in parts if p).strip()
                if joined:
                    messages.append(joined)
    if not messages:
        raise SystemExit(f"ERROR: No assistant text messages found in {path}")
    return path, messages[-1]


def _latest_codex_reply(hint: str | None) -> tuple[str, str]:
    pattern = os.path.expanduser(
        f"~/.codex/sessions/*/*/*/*{hint}*.jsonl" if hint else "~/.codex/sessions/*/*/*/*.jsonl"
    )
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if not files:
        raise SystemExit(f"ERROR: No Codex JSONL matched pattern: {pattern}")
    # Check most recently modified matching sessions for the latest non-empty assistant message
    for path in reversed(files[-5:]):
        messages: list[str] = []
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                payload = obj.get("payload") or {}
                if obj.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "assistant":
                    txt = "".join(
                        c.get("text", "") for c in payload.get("content", []) if isinstance(c, dict)
                    ).strip()
                    if txt:
                        messages.append(txt)
                elif obj.get("type") == "event_msg" and payload.get("type") == "agent_message":
                    txt = (payload.get("message") or "").strip()
                    if txt:
                        messages.append(txt)
        if messages:
            return path, messages[-1]
    raise SystemExit("ERROR: No assistant messages found in recent Codex JSONL files.")


def _latest_gemini_reply(hint: str | None) -> tuple[str, str]:
    pattern = os.path.expanduser(
        f"~/.gemini/tmp/*/chats/*{hint}*.jsonl" if hint else "~/.gemini/tmp/*/chats/session-*.jsonl"
    )
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if not files:
        raise SystemExit(f"ERROR: No Gemini JSONL matched pattern: {pattern}")
    for path in reversed(files[-5:]):
        messages: list[str] = []
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if obj.get("type") == "gemini":
                    content = obj.get("content")
                    if isinstance(content, str) and content.strip():
                        messages.append(content.strip())
                    elif isinstance(content, list):
                        parts = [
                            c.get("text", "")
                            for c in content
                            if isinstance(c, dict) and isinstance(c.get("text"), str)
                        ]
                        joined = "\n".join(p for p in parts if p).strip()
                        if joined:
                            messages.append(joined)
        if messages:
            return path, messages[-1]
    raise SystemExit("ERROR: No assistant messages found in recent Gemini JSONL files.")


def _latest_grok_reply(hint: str | None) -> tuple[str, str]:
    pattern = os.path.expanduser(
        f"~/.grok/agent-host/sessions/*{hint}*/session.sqlite"
        if hint
        else "~/.grok/agent-host/sessions/*/session.sqlite"
    )
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if not files:
        raise SystemExit(f"ERROR: No Grok session.sqlite matched pattern: {pattern}")
    for path in reversed(files[-5:]):
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                "SELECT value FROM cursorDiskKV WHERE key LIKE 'agentKv:blob:%' ORDER BY rowid DESC"
            ).fetchall()
        finally:
            conn.close()
        for (raw_val,) in rows:
            try:
                text = raw_val.decode("utf-8") if isinstance(raw_val, (bytes, bytearray)) else str(raw_val)
                if not text.startswith("{"):
                    continue
                obj = json.loads(text)
            except Exception:
                continue
            if obj.get("role") != "assistant":
                continue
            content = obj.get("content")
            if isinstance(content, str) and content.strip():
                return path, content.strip()
            if isinstance(content, list):
                parts = [
                    c.get("text", "")
                    for c in content
                    if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)
                ]
                joined = "\n".join(p for p in parts if p).strip()
                if joined:
                    return path, joined
    raise SystemExit("ERROR: No assistant messages found in recent Grok session.sqlite files.")


def cmd_read_jsonl(args: argparse.Namespace) -> None:
    if args.agent == "claude":
        path, msg = _latest_claude_reply(args.hint)
    elif args.agent == "codex":
        path, msg = _latest_codex_reply(args.hint)
    elif args.agent == "gemini":
        path, msg = _latest_gemini_reply(args.hint)
    else:
        path, msg = _latest_grok_reply(args.hint)
    print(f"# Source: {path}")
    if args.max_chars > 0 and len(msg) > args.max_chars:
        print(msg[:args.max_chars] + f"\n... [truncated at {args.max_chars}/{len(msg)} chars]")
    else:
        print(msg)


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-agent roundtable iTerm2 + JSONL helper")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", aliases=["discover"], help="List live iTerm2 sessions tagged by agent type")
    p_list.set_defaults(func=cmd_list)

    p_send = sub.add_parser("send", help="Send a prompt to an iTerm2 session and submit with CR")
    p_send.add_argument("--session", required=True, help="iTerm2 session UUID")
    p_send.add_argument("--message", help="Prompt text (or omit to read stdin)")
    p_send.add_argument("--message-file", "--file", dest="message_file", help="Path to UTF-8 file containing prompt text")
    p_send.add_argument(
        "--agent",
        choices=["auto", "claude", "codex", "gemini", "grok", "other"],
        default="auto",
        help="Target agent type for TUI-safe transport (default: auto-detect via it2 session list)",
    )
    p_send.add_argument(
        "--no-bracketed-paste",
        action="store_true",
        help="Disable bracketed-paste wrapping even when targeting Gemini CLI",
    )
    p_send.add_argument("--delay", type=float, default=0.4, help="Seconds between paste and CR (default 0.4)")
    p_send.add_argument("--extra-enter", action="store_true", help="Send a second CR (helpful for long Codex pastes)")
    p_send.set_defaults(func=cmd_send)

    p_screen = sub.add_parser("screen", help="Read trailing lines from an iTerm2 session viewport")
    p_screen.add_argument("--session", required=True, help="iTerm2 session UUID")
    p_screen.add_argument("--lines", type=int, default=45, help="Trailing lines to show (default 45)")
    p_screen.set_defaults(func=cmd_screen)

    p_jsonl = sub.add_parser("read-jsonl", help="Read the latest untruncated assistant reply from session storage")
    p_jsonl.add_argument("--agent", choices=["claude", "codex", "gemini", "grok"], required=True)
    p_jsonl.add_argument("--hint", help="Optional session UUID substring to disambiguate multiple tabs")
    p_jsonl.add_argument("--max-chars", type=int, default=0, help="Optional truncation cap (0 = full)")
    p_jsonl.set_defaults(func=cmd_read_jsonl)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
