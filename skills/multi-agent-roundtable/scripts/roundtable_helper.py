#!/usr/bin/env python3
"""Zero-dependency helper for live multi-agent roundtables (macOS iTerm2 `it2` + Windows WezTerm) + local transcripts."""

from __future__ import annotations

import argparse
import ctypes
import glob
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

AGENTS = ("claude", "codex", "gemini", "grok")
_DISPLAY = {"claude": "Claude", "codex": "Codex", "gemini": "Gemini", "grok": "Grok"}
_GEMINI_GLYPHS = ("◇", "✦", "◆", "✧", "✋")
_GEMINI_PREFIX_RE = re.compile(r"^\s*[◇✦◆✧✋]")
_MANAGED_TAB_RE = re.compile(r"^\s*(claude|codex|gemini|grok)\s*\((hot|ro|bakeoff|rw)\)(?:\s*\[([^\[\]]+)\])?\s*$", re.I)
_AGENT_TOKEN_RE = re.compile(r"\b(claude|codex|gemini|grok)\b", re.I)
_UUID_SUFFIX_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$", re.I)
_SAFE_SID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SHELL_SUFFIX_RE = re.compile(r"\((?:zsh|bash|fish|sh|csh|tcsh|ksh|dash|pwsh|powershell|cmd|login)\)\s*$", re.I)
_BARE_SHELL_TITLE_RE = re.compile(
    r"^(?:administrator:\s*)?(?:windows powershell|command prompt|powershell\s+\d)\b"
    r"|^(?:powershell|pwsh|cmd|bash|zsh|fish|sh|wsl|nu|elvish)(?:\.exe)?(?:\s|$|-)|^exited:",
    re.I,
)
_PATH_LIKE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")
_SHELL_EXES = {"powershell", "powershell.exe", "pwsh", "pwsh.exe", "cmd", "cmd.exe", "bash", "bash.exe", "zsh", "fish", "sh", "sh.exe", "wsl", "wsl.exe", "nu", "nu.exe"}
_AGENT_EXES = {
    "claude": "claude", "claude.exe": "claude", "codex": "codex", "codex.exe": "codex",
    "gemini": "gemini", "gemini.exe": "gemini", "gemini.cmd": "gemini", "gemini.ps1": "gemini",
    "grok": "grok", "grok.exe": "grok", "agent-host": "grok", "agent-host.exe": "grok",
}
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SHELL_PROMPT_RES = (
    re.compile(r"^PS(?:\s+[^\r\n>]*)?>\s*$"),
    re.compile(r"^[A-Za-z]:\\[^>\r\n]*>\s*$"),
    re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+:[^$#\r\n]*[$#]\s*$"),
    re.compile(r"^(?:bash|zsh|sh)-[0-9.]+\$\s*$"),
)
_CLI_CHROME_RES = {
    "claude": re.compile(r"\bClaude Code\b|bypass permissions on|shift\+tab to cycle|auto-accept edits|plan mode on", re.I),
    "codex": re.compile(
        r"\bOpenAI Codex\b|\bAsk Codex\b|\b\d+%\s+(?:context\s+)?left\b"
        r"|(?:›|\bgpt-[0-9a-z.-]+\b).*?\?\s+for\s+shortcuts"
        r"|\?\s+for\s+shortcuts.*?(?:\bgpt-[0-9a-z.-]+\b|tab to queue)",
        re.I | re.S,
    ),
    "gemini": re.compile(r"\bGemini CLI\b|>\s+Type your message|\bYOLO mode\b|Auto\s*\(Gemini|^\s*[◇✦◆✧✋]\s", re.I | re.M),
    "grok": re.compile(r"\bGrok(?:\s+Build)?\s+CLI\b|\bAsk Grok\b|\bagent-host\b|\bbypassPermissions\b|\bgrok-[0-9a-z.-]+\b", re.I),
}


def _home_dir() -> Path:
    return Path.home()


def _rpc_timeout() -> float:
    raw = os.environ.get("ROUNDTABLE_WEZTERM_TIMEOUT", "").strip()
    if raw:
        try:
            v = float(raw)
            if v > 0:
                return v
        except ValueError:
            pass
    return 60.0


def _is_exec(path: str) -> bool:
    return bool(path) and os.path.isfile(path) and (os.name == "nt" or os.access(path, os.X_OK))


def _strip_ext_prefix(p: str) -> str:
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    return p[4:] if p.startswith("\\\\?\\") else p


def normalize_path(raw: str | None) -> str:
    """Normalize a local path or WezTerm file:// URI to a canonical comparable real path."""
    if not raw or not raw.strip():
        return ""
    s = raw.strip()
    if s.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(s)
        p = urllib.parse.unquote(parsed.path or "")
        if re.match(r"^/[A-Za-z]:([/\\]|$)", p):
            p = p[1:]
        elif parsed.netloc and parsed.netloc.lower() not in ("", "localhost") and os.name == "nt" and not re.match(r"^[A-Za-z]:", p):
            p = f"//{parsed.netloc}{p}"
        s = p
    s = _strip_ext_prefix(s)
    if not s:
        return ""
    try:
        s = os.path.realpath(s)
    except OSError:
        s = os.path.abspath(s)
    norm = os.path.normcase(os.path.normpath(_strip_ext_prefix(s)))
    return norm.rstrip("\\/") if len(norm) > 1 and not re.match(r"^[a-zA-Z]:[\\/]$", norm) else norm


def resolve_it2() -> str:
    for p in (os.environ.get("IT2_EXECUTABLE", "").strip(), str(_home_dir() / ".local" / "bin" / "it2"), shutil.which("it2") or ""):
        if _is_exec(p):
            return p
    raise SystemExit("ERROR: `it2` CLI not found at ~/.local/bin/it2 or on PATH.")


def resolve_wezterm() -> str:
    cands = [os.environ.get("WEZTERM_EXECUTABLE", "").strip(), shutil.which("wezterm") or "", shutil.which("wezterm.exe") or ""]
    if os.name == "nt":
        for base, parts in (
            (os.environ.get("LOCALAPPDATA", ""), ("Programs", "WezTerm", "wezterm.exe")),
            (os.environ.get("ProgramFiles", r"C:\Program Files"), ("WezTerm", "wezterm.exe")),
            (os.environ.get("ProgramFiles(x86)", ""), ("WezTerm", "wezterm.exe")),
        ):
            if base:
                cands.append(os.path.join(base, *parts))
        cands.append(str(_home_dir() / "scoop" / "apps" / "wezterm" / "current" / "wezterm.exe"))
    else:
        cands.extend(["/Applications/WezTerm.app/Contents/MacOS/wezterm", "/opt/homebrew/bin/wezterm", "/usr/local/bin/wezterm"])
    for p in cands:
        if _is_exec(p):
            return p
    raise SystemExit("ERROR: `wezterm` CLI not found on PATH or standard install locations (install via `winget install wez.wezterm`).")


def resolve_backend(requested: str | None = None) -> tuple[str, str]:
    choice = (requested or os.environ.get("ROUNDTABLE_BACKEND") or "auto").strip().lower()
    if choice == "it2":
        return "it2", resolve_it2()
    if choice == "wezterm":
        return "wezterm", resolve_wezterm()
    if choice != "auto":
        raise SystemExit(f"ERROR: Unsupported backend: {choice}")
    order = ("wezterm", "it2") if (sys.platform == "win32" or os.name == "nt") else (("it2", "wezterm") if sys.platform == "darwin" else ("wezterm", "it2"))
    for name in order:
        try:
            return name, (resolve_it2() if name == "it2" else resolve_wezterm())
        except SystemExit:
            continue
    raise SystemExit("ERROR: No supported terminal multiplexer found (install `it2` on macOS or WezTerm on Windows).")


# --- WezTerm socket discovery & RPC (never auto-launches GUI or blindly retries) ---

def _windows_wezterm_pid_status(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return "alive_unknown"
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = k32.OpenProcess(0x1000, False, pid)
    if not handle:
        return "alive_unknown" if ctypes.get_last_error() == 5 else "dead"
    try:
        code = ctypes.c_ulong()
        if k32.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:
            return "dead"
        n = ctypes.c_ulong(1024)
        buf = ctypes.create_unicode_buffer(n.value)
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(n)):
            return "wezterm" if "wezterm" in os.path.basename(buf.value).lower() else "other_process"
        return "alive_unknown"
    finally:
        k32.CloseHandle(handle)


def _run_wezterm(exe: str, args: list[str], *, env: dict[str, str], stdin_bytes: bytes | None = None, timeout: float | None = None) -> bytes:
    limit = _rpc_timeout() if timeout is None else timeout
    try:
        proc = subprocess.run([exe, "cli", "--no-auto-start", *args], input=stdin_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=limit, check=False)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"ERROR: WezTerm RPC `wezterm cli {' '.join(args)}` timed out after {limit:.1f}s (aborting without retrying or launching a new GUI).")
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip() or proc.stdout.decode("utf-8", "replace").strip() or f"exit {proc.returncode}"
        raise SystemExit(f"ERROR: WezTerm RPC `wezterm cli {' '.join(args)}` failed: {detail}")
    return proc.stdout


def _probe_wezterm_socket(exe: str, env: dict[str, str]) -> bool:
    try:
        return isinstance(json.loads(_run_wezterm(exe, ["list", "--format", "json"], env=env).decode("utf-8", "replace")), list)
    except (SystemExit, json.JSONDecodeError):
        return False


def _wezterm_env(exe: str) -> dict[str, str]:
    env = os.environ.copy()
    if env.get("WEZTERM_UNIX_SOCKET") or os.name != "nt":
        return env
    seen, socks = set(), []
    for base in (
        _home_dir() / ".local" / "share" / "wezterm",
        Path(env["XDG_RUNTIME_DIR"]) / "wezterm" if env.get("XDG_RUNTIME_DIR") else None,
        Path(env["LOCALAPPDATA"]) / "wezterm" if env.get("LOCALAPPDATA") else None,
    ):
        if base and base.is_dir():
            k = normalize_path(str(base))
            if k not in seen:
                seen.add(k)
                socks.extend(base.glob("gui-sock-*"))
    socks.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
    live = [s for s in socks if (m := re.search(r"gui-sock-(\d+)$", s.name)) and _windows_wezterm_pid_status(int(m.group(1))) in ("wezterm", "alive_unknown")]
    if not live:
        raise SystemExit("ERROR: No running WezTerm GUI socket found. Open WezTerm GUI first, then re-run (or set WEZTERM_UNIX_SOCKET).")
    if len(live) == 1:
        env["WEZTERM_UNIX_SOCKET"] = str(live[0])
        return env
    responsive = [s for s in live if _probe_wezterm_socket(exe, {**env, "WEZTERM_UNIX_SOCKET": str(s)})]
    if not responsive:
        raise SystemExit("ERROR: Found WezTerm GUI socket(s), but none responded. Check WezTerm GUI or set WEZTERM_UNIX_SOCKET.")
    if len(responsive) > 1:
        raise SystemExit(f"ERROR: Ambiguous WezTerm environment — multiple live GUI sockets responded ({', '.join(map(str, responsive))}). Set WEZTERM_UNIX_SOCKET explicitly.")
    env["WEZTERM_UNIX_SOCKET"] = str(responsive[0])
    return env


def _list_wezterm_panes(exe: str, env: dict[str, str]) -> list[dict]:
    try:
        parsed = json.loads(_run_wezterm(exe, ["list", "--format", "json"], env=env).decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"ERROR: Invalid JSON from `wezterm cli list --format json`: {exc}")
    if not isinstance(parsed, list):
        raise SystemExit("ERROR: Expected JSON array from `wezterm cli list --format json`.")
    return parsed


# --- Strict pane identity, managed tab parsing & shell detection ---

def _classify_agent_it2(name: str) -> str:
    if _SHELL_SUFFIX_RE.search(name):
        return "other"
    low = name.lower()
    if "(claude)" in low:
        return "claude"
    if "(codex)" in low:
        return "codex"
    if "(gemini)" in low or "gemini" in low or ("(node)" in low and any(s in name for s in _GEMINI_GLYPHS)):
        return "gemini"
    if "(grok)" in low or "grok" in low or "(agent-host)" in low:
        return "grok"
    return "other"


def _parse_managed_tab_title(tab_title: str) -> tuple[str | None, str, str]:
    m = _MANAGED_TAB_RE.match(tab_title or "")
    if not m:
        return None, "untagged", ""
    role = "bakeoff" if m.group(2).lower() in ("bakeoff", "rw") else "hot"
    return m.group(1).lower(), role, (m.group(3) or "").strip()


def _classify_pane_title(pane_title: str) -> str:
    s = (pane_title or "").strip()
    if not s:
        return "unknown"
    if _BARE_SHELL_TITLE_RE.search(s) or _SHELL_SUFFIX_RE.search(s):
        return "shell"
    if _PATH_LIKE_RE.match(s):
        leaf = os.path.basename(s.rstrip("\\/")).lower()
        return "shell" if leaf in _SHELL_EXES else _AGENT_EXES.get(leaf, "unknown")
    if _GEMINI_PREFIX_RE.match(s):
        return "gemini"
    hits = {m.lower() for m in _AGENT_TOKEN_RE.findall(s)}
    if "agent-host" in s.lower():
        hits.add("grok")
    if any(sym in s for sym in _GEMINI_GLYPHS):
        hits.add("gemini")
    return next(iter(hits)) if len(hits) == 1 else ("ambiguous" if len(hits) > 1 else "unknown")


def _inspect_wezterm_pane(pane: dict) -> dict:
    tab_title, pane_title, raw_cwd = str(pane.get("tab_title") or ""), str(pane.get("title") or ""), str(pane.get("cwd") or "")
    tab_agent, role, repo_tag = _parse_managed_tab_title(tab_title)
    pane_agent = _classify_pane_title(pane_title)
    if not pane_title.strip():
        identity, agent = "unconfirmed", "other"
    elif pane_agent in ("shell", "ambiguous"):
        identity, agent = pane_agent, "other"
    elif pane_agent == "unknown":
        # Real CLIs (e.g. Codex) may replace pane.title with a dynamic topic; keep explicit managed tab_agent and verify via viewport.
        identity, agent = ("tab_only", tab_agent) if tab_agent else ("unconfirmed", "other")
    elif tab_agent and pane_agent != tab_agent:
        identity, agent = "conflict", "other"
    else:
        identity, agent = "confirmed", pane_agent
    return {
        "pane_id": str(pane.get("pane_id")), "tab_id": str(pane.get("tab_id", "")),
        "window_id": str(pane.get("window_id", "")), "tab_title": tab_title, "title": pane_title,
        "cwd": raw_cwd, "cwd_normalized": normalize_path(raw_cwd), "tab_agent": tab_agent,
        "pane_agent": pane_agent, "role": role, "repo_tag": repo_tag, "identity": identity, "agent": agent,
    }


def _looks_like_bare_shell(screen_text: str) -> bool:
    lines = [ln.rstrip() for ln in _ANSI_RE.sub("", screen_text or "").splitlines() if ln.strip()]
    return bool(lines) and any(rx.match(lines[-1].strip()) for rx in _SHELL_PROMPT_RES)


def _verify_live_viewport(info: dict, screen_text: str) -> str | None:
    """Return an error reason if viewport is empty, bare shell, conflicting CLI, or unconfirmed TUI."""
    lines = [ln.rstrip() for ln in _ANSI_RE.sub("", screen_text or "").splitlines() if ln.strip()]
    if not lines or any(rx.match(lines[-1].strip()) for rx in _SHELL_PROMPT_RES):
        return "viewport is empty or at a bare shell prompt"
    tail = "\n".join(lines[-12:])
    for other, rx in _CLI_CHROME_RES.items():
        if other != info["agent"] and rx.search(tail):
            return f"viewport shows conflicting {other} CLI chrome (expected {info['agent']})"
    target_rx = _CLI_CHROME_RES.get(info["agent"])
    if not target_rx or not target_rx.search(tail):
        return f"viewport did not positively confirm active {info['agent']} CLI TUI"
    return None


def _assert_verified_pane(
    exe: str,
    wenv: dict[str, str],
    info: dict,
    *,
    expected_cwd: str,
    expected_role: str,
    expected_agent: str | None,
    action: str,
) -> str:
    """Unified strict identity + cwd + role + live viewport check for send, reuse, restart pre-check, and kill."""
    pid = info["pane_id"]
    if not info["cwd_normalized"] or info["cwd_normalized"] != expected_cwd:
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: cwd {info['cwd_normalized']!r} != expected {expected_cwd!r}.")
    if info["role"] != expected_role:
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: managed role {info['role']!r} != expected {expected_role!r} (tab_title={info['tab_title']!r}).")
    if expected_agent and info["tab_agent"] and info["tab_agent"] != expected_agent:
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: managed tab agent {info['tab_agent']!r} != expected {expected_agent!r}.")
    if info["identity"] not in ("confirmed", "tab_only"):
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: identity={info['identity']!r} (tab_title={info['tab_title']!r}, pane.title={info['title']!r}).")
    agent = info["agent"]
    if expected_agent and expected_agent != agent:
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: expected agent {expected_agent!r} != live agent {agent!r}.")
    screen = _run_wezterm(exe, ["get-text", "--pane-id", pid], env=wenv).decode("utf-8", "replace")
    if reason := _verify_live_viewport(info, screen):
        raise SystemExit(f"ERROR: Refusing to {action} pane {pid}: {reason}.")
    return agent


# --- CLI commands: list, send, screen ---

def _list_it2_sessions(it2: str) -> list[dict]:
    return json.loads(subprocess.check_output([it2, "session", "list", "--json"], text=True, encoding="utf-8", errors="replace"))


def _detect_it2_session(it2: str, session_id: str) -> tuple[str, str | None]:
    for s in _list_it2_sessions(it2):
        if s.get("id") == session_id:
            name = s.get("name", "")
            return _classify_agent_it2(name), name
    return "other", None


def cmd_list(args: argparse.Namespace) -> None:
    backend, exe = resolve_backend(getattr(args, "backend", None))
    target_cwd = normalize_path(args.cwd) if getattr(args, "cwd", None) else ""
    if backend == "wezterm":
        panes = [_inspect_wezterm_pane(p) for p in _list_wezterm_panes(exe, _wezterm_env(exe))]
        out = [
            {
                "backend": "wezterm", "agent": i["agent"], "role": i["role"], "identity": i["identity"],
                "id": i["pane_id"], "tab_id": i["tab_id"], "window_id": i["window_id"],
                "cwd": i["cwd"], "cwd_normalized": i["cwd_normalized"],
                "name": i["tab_title"] or i["title"], "title": i["title"], "tab_title": i["tab_title"],
            }
            for i in panes if not target_cwd or i["cwd_normalized"] == target_cwd
        ]
    else:
        if target_cwd:
            raise SystemExit("ERROR: `--cwd` filtering is not supported on the `it2` backend.")
        out = [
            {"agent": _classify_agent_it2(s.get("name", "")), "id": s.get("id"), "tab_id": s.get("tab_id"), "tty": s.get("tty"), "name": s.get("name", "")}
            for s in _list_it2_sessions(exe)
        ]
    print(json.dumps(out, ensure_ascii=False, indent=2))


def _sanitize_paste(text: str) -> str:
    return text.replace("\x1b[200~", "").replace("\x1b[201~", "")


def _format_send_payload(text: str, *, agent: str, use_bracketed_paste: bool) -> str:
    return f"\x1b[200~{_sanitize_paste(text)}\x1b[201~" if (agent == "gemini" and use_bracketed_paste) else text


def cmd_send(args: argparse.Namespace) -> None:
    backend, exe = resolve_backend(getattr(args, "backend", None))
    text = Path(args.message_file).read_text(encoding="utf-8") if args.message_file else (args.message if args.message is not None else sys.stdin.read())
    text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not text:
        raise SystemExit("ERROR: empty message.")
    use_paste = not args.no_bracketed_paste
    delay = max(args.delay, min(1.8, 0.35 + len(text) / 3000.0))

    if backend == "wezterm":
        wenv = _wezterm_env(exe)
        matches = [p for p in _list_wezterm_panes(exe, wenv) if str(p.get("pane_id")) == str(args.session)]
        if len(matches) != 1:
            raise SystemExit(f"ERROR: WezTerm pane `{args.session}` {'not found' if not matches else 'is ambiguous'}.")
        info = _inspect_wezterm_pane(matches[0])
        agent = _assert_verified_pane(
            exe,
            wenv,
            info,
            expected_cwd=normalize_path(args.cwd or os.getcwd()),
            expected_role=args.role or "hot",
            expected_agent=None if args.agent == "auto" else args.agent,
            action="send to",
        )

        send_args = ["send-text", "--pane-id", str(args.session)] + ([] if use_paste else ["--no-paste"])
        body = _sanitize_paste(text) if use_paste else text
        _run_wezterm(exe, send_args, env=wenv, stdin_bytes=body.encode("utf-8"))
        time.sleep(delay)
        _run_wezterm(exe, ["send-text", "--pane-id", str(args.session), "--no-paste"], env=wenv, stdin_bytes=b"\r")
        if args.extra_enter:
            time.sleep(0.25)
            _run_wezterm(exe, ["send-text", "--pane-id", str(args.session), "--no-paste"], env=wenv, stdin_bytes=b"\r")
        print(f"Sent {len(text)} chars to WezTerm pane {args.session} (agent={agent}, mode={'wezterm-paste' if use_paste else 'raw'})")
        return

    # macOS iTerm2 (`it2`) path — preserves upstream semantics.
    if args.cwd or args.role:
        raise SystemExit("ERROR: `--cwd` and `--role` guards are supported on the WezTerm backend only.")
    detected, session_name = _detect_it2_session(exe, args.session)
    if session_name is not None and _SHELL_SUFFIX_RE.search(session_name):
        raise SystemExit(f"ERROR: Refusing to send to bare shell iTerm2 session {args.session} ({session_name!r}).")
    if args.agent != "auto" and detected != "other" and detected != args.agent:
        raise SystemExit(f"ERROR: Agent mismatch on iTerm2 session {args.session}: expected {args.agent}, detected {detected}.")
    agent = detected if args.agent == "auto" else args.agent
    payload = _format_send_payload(text, agent=agent, use_bracketed_paste=use_paste)
    subprocess.check_call([exe, "session", "send", "-s", args.session, payload])
    time.sleep(delay)
    subprocess.check_call([exe, "session", "send", "-s", args.session, "\r"])
    if args.extra_enter:
        time.sleep(0.25)
        subprocess.check_call([exe, "session", "send", "-s", args.session, "\r"])
    mode = "bracketed-paste" if (agent == "gemini" and use_paste) else "raw"
    print(f"Sent {len(text)} chars to iTerm2 session {args.session} (agent={agent}, mode={mode})")


def cmd_screen(args: argparse.Namespace) -> None:
    backend, exe = resolve_backend(getattr(args, "backend", None))
    if backend == "wezterm":
        raw = _run_wezterm(exe, ["get-text", "--pane-id", str(args.session)], env=_wezterm_env(exe)).decode("utf-8", "replace")
    else:
        raw = subprocess.check_output([exe, "session", "read", "-s", args.session], text=True, encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    print("\n".join(lines[-args.lines:] if args.lines > 0 else []))


# --- Strict 4-CLI transcript readback & exact parent-session selection ---

def _matches_hint(session_id: str, session_label: str, hint: str | None) -> bool:
    if not hint:
        return True
    n = hint.lower()
    return (bool(session_id) and n in session_id.lower()) or n in session_label.lower()


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _iter_jsonl(path: Path, max_lines: int | None = None):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if max_lines is not None and idx >= max_lines:
                    break
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _extract_text(content: object, types: tuple[str | None, ...]) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "\n".join(c["text"] for c in content if isinstance(c, dict) and c.get("type") in types and isinstance(c.get("text"), str) and c["text"]).strip()
    return ""


def _is_subagent(obj: dict) -> bool:
    return bool(
        obj.get("isSubagent") is True or obj.get("is_subagent") is True
        or str(obj.get("kind") or "").lower() == "subagent" or str(obj.get("role") or "").lower() == "subagent"
        or obj.get("parentSessionId") or obj.get("parent_session_id")
    )


def _find_claude_sessions(home: Path, cwd: str | None, hint: str | None) -> list[dict]:
    root = home / ".claude" / "projects"
    if not root.is_dir():
        return []
    norm_cwd = normalize_path(cwd) if cwd else ""
    files = sorted((f for d in root.iterdir() if d.is_dir() for f in d.glob("*.jsonl") if f.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        if f.name.lower().startswith("agent-") or "subagents" in (p.lower() for p in f.parts):
            continue
        fcwd, sid, main_n, side_n = "", "", 0, 0
        for obj in _iter_jsonl(f, 200):
            if obj.get("isSidechain") is True:
                side_n += 1
                continue
            main_n += 1
            if not fcwd and isinstance(obj.get("cwd"), str):
                fcwd = obj["cwd"].strip()
            if not sid and isinstance(obj.get("sessionId"), str):
                sid = obj["sessionId"].strip()
            if fcwd and sid:
                break
        if side_n > 0 and main_n == 0:
            continue
        if not sid and re.match(r"^[0-9a-f-]{8,}$", f.stem, re.I):
            sid = f.stem
        if not _matches_hint(sid, f.name, hint):
            continue
        if norm_cwd and (not fcwd or normalize_path(fcwd) != norm_cwd):
            continue
        out.append({"path": f, "cwd": fcwd, "session_id": sid})
    return out


def _find_codex_sessions(home: Path, cwd: str | None, hint: str | None, *, interactive_only: bool = False) -> list[dict]:
    files = sorted((Path(p) for p in glob.glob(str(home / ".codex" / "sessions" / "*" / "*" / "*" / "*.jsonl"))), key=lambda p: p.stat().st_mtime, reverse=True)
    norm_cwd = normalize_path(cwd) if cwd else ""
    out = []
    for f in files:
        sid, fcwd, is_sub, is_exec = "", "", False, False
        for obj in _iter_jsonl(f, 30):
            if obj.get("type") != "session_meta" or not isinstance(obj.get("payload"), dict):
                continue
            pl = obj["payload"]
            sid, fcwd, src = str(pl.get("id") or "").strip(), str(pl.get("cwd") or "").strip(), pl.get("source")
            if (isinstance(src, dict) and "subagent" in src) or (isinstance(src, str) and "subagent" in src.lower()):
                is_sub = True
            elif isinstance(src, str) and src.lower() == "exec":
                is_exec = True
            if pl.get("subagent") or pl.get("parent_thread_id") or pl.get("parent_session_id") or (isinstance(pl.get("depth"), int) and pl["depth"] > 0):
                is_sub = True
            break
        if not sid and (m := _UUID_SUFFIX_RE.search(f.name)):
            sid = m.group(1)
        if is_sub or (interactive_only and is_exec) or not _matches_hint(sid, f.name, hint):
            continue
        if norm_cwd and (not fcwd or normalize_path(fcwd) != norm_cwd):
            continue
        out.append({"path": f, "cwd": fcwd, "session_id": sid, "is_exec": is_exec})
    return out


def _resolve_gemini_dirs(home: Path, cwd: str | None) -> list[Path]:
    tmp_root = home / ".gemini" / "tmp"
    if not tmp_root.is_dir():
        return []
    all_dirs = [d for d in tmp_root.iterdir() if d.is_dir()]
    if not cwd:
        return all_dirs
    norm_cwd = normalize_path(cwd)
    proj_map: dict[str, set[str]] = {}
    pdata = _read_json(home / ".gemini" / "projects.json")
    mapping = pdata.get("projects") if isinstance(pdata, dict) and isinstance(pdata.get("projects"), dict) else pdata
    if isinstance(mapping, dict):
        for pp, slug in mapping.items():
            if isinstance(pp, str) and isinstance(slug, str):
                proj_map.setdefault(slug.lower(), set()).add(normalize_path(pp))
    real = _strip_ext_prefix(os.path.realpath(cwd))
    variants = {cwd, norm_cwd, real, real.replace("\\", "/"), real.replace("/", "\\")}
    if re.match(r"^[a-zA-Z]:", real):
        variants.update({real[0].upper() + real[1:], real[0].lower() + real[1:]})
    hashes = {hashlib.sha256(v.encode("utf-8")).hexdigest().lower() for v in variants if v}

    matched = []
    for d in all_dirs:
        slug_key = d.name.lower()
        marker = d / ".project_root"
        marker_norm = normalize_path(marker.read_text(encoding="utf-8", errors="replace").strip()) if marker.is_file() else ""
        mapped = proj_map.get(slug_key, set())
        if (marker_norm and mapped and mapped != {marker_norm}) or len(mapped) > 1:
            continue
        if marker_norm:
            if marker_norm == norm_cwd:
                matched.append(d)
        elif mapped:
            if norm_cwd in mapped:
                matched.append(d)
        elif slug_key in hashes:
            matched.append(d)
    return matched


def _find_gemini_sessions(home: Path, cwd: str | None, hint: str | None) -> list[dict]:
    norm_cwd = normalize_path(cwd) if cwd else ""
    prefix = "*" if hint else "session-*"
    files = sorted(
        {p for d in _resolve_gemini_dirs(home, cwd) if (d / "chats").is_dir() for ext in ("jsonl", "json") for p in (d / "chats").glob(f"{prefix}.{ext}") if p.is_file()},
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out = []
    for f in files:
        if "subagent" in f.name.lower() or any("subagent" in p.lower() for p in f.parts):
            continue
        sid, fcwd, is_sub = "", "", False
        if f.suffix.lower() == ".json":
            data = _read_json(f) or {}
            sid, fcwd, is_sub = str(data.get("sessionId") or data.get("session_id") or "").strip(), str(data.get("cwd") or data.get("projectRoot") or "").strip(), _is_subagent(data)
        else:
            for obj in _iter_jsonl(f, 30):
                sid = sid or str(obj.get("sessionId") or obj.get("session_id") or "").strip()
                fcwd = fcwd or str(obj.get("cwd") or obj.get("projectRoot") or "").strip()
                is_sub = is_sub or _is_subagent(obj)
        if is_sub or not _matches_hint(sid, f.name, hint) or (norm_cwd and fcwd and normalize_path(fcwd) != norm_cwd):
            continue
        out.append({"path": f, "cwd": fcwd, "session_id": sid})
    return out


def _read_grok_sqlite_meta(path: Path) -> list[dict] | None:
    """Read Grok SQLite cursorDiskKV metadata read-only; return None on SQLite lock/read error (fail-closed)."""
    try:
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT value FROM cursorDiskKV WHERE key LIKE 'agentKv:meta%' OR key IN ('sessionMeta', 'metadata')"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    metas: list[dict] = []
    for (raw_val,) in rows:
        s = raw_val.decode("utf-8", "ignore") if isinstance(raw_val, (bytes, bytearray)) else str(raw_val)
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            metas.append(obj)
    return metas


def _find_grok_sessions(home: Path, cwd: str | None, hint: str | None) -> list[dict]:
    pats = (str(home / ".grok" / "sessions" / "*" / "*" / "chat_history.jsonl"), str(home / ".grok" / "agent-host" / "sessions" / "*" / "session.sqlite"))
    files = sorted({Path(p) for pat in pats for p in glob.glob(pat)}, key=lambda p: p.stat().st_mtime, reverse=True)
    norm_cwd = normalize_path(cwd) if cwd else ""
    out = []
    for f in files:
        if any("subagent" in p.lower() for p in f.parts):
            continue
        fcwd, sid, is_sub = "", "", False
        seen_cwds: set[str] = set()

        def _merge_meta(d: dict) -> None:
            nonlocal fcwd, sid, is_sub
            info = d.get("info") if isinstance(d.get("info"), dict) else {}
            for src in (info, d):
                if _is_subagent(src):
                    is_sub = True
                raw_c = str(src.get("cwd") or src.get("workspaceRoot") or src.get("working_directory") or src.get("workspace") or "").strip()
                if raw_c:
                    nc = normalize_path(raw_c)
                    if nc:
                        seen_cwds.add(nc)
                    if not fcwd:
                        fcwd = raw_c
                if not sid and isinstance(src.get("session_id"), str) and src["session_id"].strip():
                    sid = src["session_id"].strip()

        for mname in ("summary.json", "meta.json"):
            if sd := _read_json(f.parent / mname):
                _merge_meta(sd)
        if f.suffix.lower() == ".jsonl":
            for obj in _iter_jsonl(f, 20):
                _merge_meta(obj)
        elif f.suffix.lower() == ".sqlite":
            sql_metas = _read_grok_sqlite_meta(f)
            if sql_metas is None:
                continue
            for meta_obj in sql_metas:
                _merge_meta(meta_obj)

        sid = sid or f.parent.name
        # Exclude subagents and any session whose metadata sources disagree on cwd.
        if is_sub or len(seen_cwds) > 1 or not _matches_hint(sid, f.parent.name, hint):
            continue
        if norm_cwd and norm_cwd not in seen_cwds:
            continue
        out.append({"path": f, "cwd": fcwd, "session_id": sid})
    return out


def _extract_reply(agent: str, path: Path) -> str:
    msgs: list[str] = []
    if agent == "claude":
        for o in _iter_jsonl(path):
            if o.get("isSidechain") is not True and isinstance(o.get("message"), dict) and o["message"].get("role") == "assistant":
                if txt := _extract_text(o["message"].get("content"), ("text",)):
                    msgs.append(txt)
    elif agent == "codex":
        for o in _iter_jsonl(path):
            t, pl = o.get("type"), o.get("payload")
            if not isinstance(pl, dict):
                continue
            if t == "event_msg" and pl.get("type") == "task_complete" and pl.get("last_agent_message"):
                txt = str(pl["last_agent_message"]).strip()
            elif t == "response_item" and pl.get("role") == "assistant" and pl.get("type") in (None, "message"):
                txt = _extract_text(pl.get("content"), (None, "output_text", "text"))
            elif t == "event_msg" and pl.get("type") == "agent_message" and pl.get("message"):
                txt = str(pl["message"]).strip()
            else:
                txt = ""
            if txt:
                msgs.append(txt)
    elif agent == "gemini":
        items = (_read_json(path) or {}).get("messages", []) if path.suffix.lower() == ".json" else _iter_jsonl(path)
        for o in items if isinstance(items, list) or path.suffix.lower() != ".json" else []:
            if isinstance(o, dict) and o.get("type") == "gemini":
                if txt := _extract_text(o.get("content"), (None, "text", "output_text")):
                    msgs.append(txt)
    elif agent == "grok":
        if path.suffix.lower() == ".jsonl":
            for o in _iter_jsonl(path):
                m = o.get("message") if isinstance(o.get("message"), dict) else None
                src = o.get("content") if (o.get("type") == "assistant" or o.get("role") == "assistant") else (m.get("content") if m and m.get("role") == "assistant" else None)
                if txt := _extract_text(src, (None, "text", "output_text")):
                    msgs.append(txt)
        else:
            try:
                con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
                try:
                    rows = con.execute("SELECT value FROM cursorDiskKV WHERE key LIKE 'agentKv:blob:%' ORDER BY rowid ASC").fetchall()
                finally:
                    con.close()
            except sqlite3.Error:
                rows = []
            for (val,) in rows:
                s = val.decode("utf-8", "ignore") if isinstance(val, (bytes, bytearray)) else str(val)
                if s.startswith("{"):
                    try:
                        o = json.loads(s)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(o, dict) and o.get("role") == "assistant":
                        if txt := _extract_text(o.get("content"), (None, "text", "output_text")):
                            msgs.append(txt)
    return msgs[-1] if msgs else ""


def _latest_reply(agent: str, hint: str | None, *, cwd: str | None = None, home: Path | None = None) -> tuple[str, str]:
    base = home or _home_dir()
    finders = {"claude": _find_claude_sessions, "codex": _find_codex_sessions, "gemini": _find_gemini_sessions, "grok": _find_grok_sessions}
    if agent not in finders:
        raise SystemExit(f"ERROR: Unsupported agent: {agent}")
    cands = finders[agent](base, cwd, hint)
    if agent == "codex" and not hint:
        cands = [c for c in cands if not c["is_exec"]] + [c for c in cands if c["is_exec"]]
    if not cands:
        raise SystemExit(f"ERROR: No {agent} parent session matched (hint={hint!r}, cwd={cwd!r}).")
    for c in cands[:12]:
        if reply := _extract_reply(agent, c["path"]):
            return str(c["path"]), reply
    raise SystemExit(f"ERROR: No assistant messages found in recent {agent} parent sessions.")


def _build_launch_argv(agent: str, cwd: str, session_id: str, dangerous: bool) -> list[str]:
    if session_id and not _SAFE_SID_RE.match(session_id):
        raise SystemExit(f"ERROR: Unsafe session ID for {agent}: {session_id!r}")
    if agent == "claude":
        return ["claude"] + (["--dangerously-skip-permissions"] if dangerous else []) + (["--resume", session_id] if session_id else [])
    if agent == "codex":
        return (["codex", "resume"] if session_id else ["codex"]) + (["--dangerously-bypass-approvals-and-sandbox"] if dangerous else []) + (["-C", cwd] if cwd else []) + ([session_id] if session_id else [])
    if agent == "gemini":
        return ["gemini"] + (["--approval-mode", "yolo", "--skip-trust"] if dangerous else []) + (["--resume", session_id] if session_id else [])
    if agent == "grok":
        return ["grok"] + (["--cwd", cwd] if cwd else []) + (["--permission-mode", "bypassPermissions", "--always-approve", "--no-plan", "--sandbox", "disabled"] if dangerous else []) + (["--resume", session_id] if session_id else [])
    raise SystemExit(f"ERROR: Unsupported agent: {agent}")


def _fmt_cmd(argv: list[str]) -> str:
    return " ".join(f'"{a}"' if (" " in a or not a) else a for a in argv)


def _find_latest_session(agent: str, cwd: str | None = None, *, allow_dangerous_permissions: bool = False, home: Path | None = None) -> dict[str, str]:
    base = home or _home_dir()
    cwd_real = _strip_ext_prefix(os.path.realpath(cwd)) if cwd else ""
    if agent == "claude":
        cands = _find_claude_sessions(base, cwd, None)
    elif agent == "codex":
        cands = _find_codex_sessions(base, cwd, None, interactive_only=True)
    elif agent == "gemini":
        cands = _find_gemini_sessions(base, cwd, None)
    elif agent == "grok":
        cands = _find_grok_sessions(base, cwd, None)
    else:
        raise SystemExit(f"ERROR: Unsupported agent: {agent}")
    for c in cands:
        if c["session_id"]:
            argv = _build_launch_argv(agent, cwd_real, c["session_id"], allow_dangerous_permissions)
            return {"agent": agent, "session_id": c["session_id"], "path": str(c["path"]), "cwd": c["cwd"], "resume_cmd": _fmt_cmd(argv)}
    return {"agent": agent, "session_id": "", "path": "", "cwd": "", "resume_cmd": _fmt_cmd(_build_launch_argv(agent, cwd_real, "", allow_dangerous_permissions))}


def cmd_read_jsonl(args: argparse.Namespace) -> None:
    path, msg = _latest_reply(args.agent, args.hint, cwd=args.cwd)
    print(f"# Source: {path}")
    print(msg[:args.max_chars] + f"\n... [truncated at {args.max_chars}/{len(msg)} chars]" if args.max_chars > 0 and len(msg) > args.max_chars else msg)


def cmd_latest_session(args: argparse.Namespace) -> None:
    data = {ag: _find_latest_session(ag, args.cwd, allow_dangerous_permissions=args.allow_dangerous_permissions) for ag in AGENTS} if args.agent == "all" else _find_latest_session(args.agent, args.cwd, allow_dangerous_permissions=args.allow_dangerous_permissions)
    print(json.dumps(data, ensure_ascii=False, indent=2))


# --- Unified WezTerm tab lifecycle (`tabs`) ---

def _wrap_win_spawn(argv: list[str]) -> list[str]:
    if os.name != "nt":
        return argv
    resolved = shutil.which(argv[0])
    if resolved and os.path.splitext(resolved)[1].lower() in (".ps1", ".cmd", ".bat"):
        q = lambda v: "'" + v.replace("'", "''") + "'"
        return ["powershell.exe", "-NoLogo", "-Command", "& " + " ".join(q(a) for a in (resolved, *argv[1:]))]
    return argv


def _verify_and_kill(exe: str, wenv: dict[str, str], pane_id: str, ag: str, role: str, norm_repo: str) -> None:
    cur = [_inspect_wezterm_pane(p) for p in _list_wezterm_panes(exe, wenv) if str(p.get("pane_id")) == pane_id]
    if len(cur) != 1:
        raise SystemExit(f"ERROR: Pre-kill verification failed: pane {pane_id} no longer uniquely exists.")
    _assert_verified_pane(exe, wenv, cur[0], expected_cwd=norm_repo, expected_role=role, expected_agent=ag, action="close")
    _run_wezterm(exe, ["kill-pane", "--pane-id", pane_id], env=wenv)


def _spawn_managed_tab(exe: str, wenv: dict[str, str], real_repo: str, window_id: str | None, launch_argv: list[str], title: str) -> str:
    spawn_args = ["spawn", "--cwd", real_repo] + (["--window-id", window_id] if window_id is not None else []) + ["--", *_wrap_win_spawn(launch_argv)]
    pane_id = _run_wezterm(exe, spawn_args, env=wenv).decode("utf-8", "replace").strip()
    if not re.match(r"^\d+$", pane_id):
        raise SystemExit(f"ERROR: Unexpected pane_id returned by `wezterm cli spawn`: {pane_id!r}")
    _run_wezterm(exe, ["set-tab-title", "--pane-id", pane_id, title], env=wenv)
    return pane_id


def cmd_tabs(args: argparse.Namespace) -> None:
    if args.restart and not args.confirm_restart:
        raise SystemExit("ERROR: Refusing to terminate running tabs without explicit authorization. Pass both --restart and --confirm-restart.")
    repo_path = Path(args.cwd or os.getcwd())
    if not repo_path.is_dir():
        raise SystemExit(f"ERROR: Repository path does not exist or is not a directory: {repo_path}")
    real_repo = _strip_ext_prefix(os.path.realpath(str(repo_path)))
    norm_repo, repo_leaf = normalize_path(real_repo), Path(real_repo).name or real_repo

    agents = list(dict.fromkeys(p.strip().lower() for raw in args.agents for p in raw.split(",") if p.strip()))
    bad = [a for a in agents if a not in AGENTS]
    if not agents or bad:
        raise SystemExit(f"ERROR: Invalid agent selection {bad or agents!r}. Valid: {', '.join(AGENTS)}.")

    exe = resolve_wezterm()
    wenv = _wezterm_env(exe)
    existing = _list_wezterm_panes(exe, wenv)

    matched: dict[str, list[dict]] = {ag: [] for ag in agents}
    unknown_cwd: dict[str, list[dict]] = {ag: [] for ag in agents}
    for raw in existing:
        i = _inspect_wezterm_pane(raw)
        if i["role"] != args.role or i["tab_agent"] not in matched:
            continue
        if i["cwd_normalized"] == norm_repo:
            matched[i["tab_agent"]].append(i)
        elif not i["cwd_normalized"] and (not i["repo_tag"] or i["repo_tag"].lower() == repo_leaf.lower()):
            unknown_cwd[i["tab_agent"]].append(i)

    amb = [f"'{a}' has duplicate '{args.role}' panes ({', '.join(p['pane_id'] for p in matched[a])})" for a in agents if len(matched[a]) > 1]
    amb += [f"'{a}' has '{args.role}' pane(s) with empty/unknown cwd ({', '.join(p['pane_id'] for p in unknown_cwd[a])})" for a in agents if unknown_cwd[a]]
    if amb:
        raise SystemExit("ERROR: Ambiguous WezTerm tab state — aborting:\n  - " + "\n  - ".join(amb))

    for ag in agents:
        if not matched[ag]:
            continue
        _assert_verified_pane(
            exe,
            wenv,
            matched[ag][0],
            expected_cwd=norm_repo,
            expected_role=args.role,
            expected_agent=ag,
            action="close" if args.restart else "reuse",
        )

    will_spawn = [ag for ag in agents if args.restart or not matched[ag]]
    resume_ids: dict[str, str] = {}
    if args.resume and will_spawn:
        missing = []
        for ag in will_spawn:
            sid = _find_latest_session(ag, real_repo, allow_dangerous_permissions=args.allow_dangerous_permissions)["session_id"]
            if sid:
                resume_ids[ag] = sid
            else:
                missing.append(ag)
        if missing:
            raise SystemExit(f"ERROR: --resume requested, but no verifiable parent session ID exists for {', '.join(missing)} in {real_repo!r}. Aborting before closing or spawning any tabs.")

    # Resolve target window without guessing across multiple windows.
    repo_wins = {str(p.get("window_id")) for p in existing if p.get("window_id") is not None and normalize_path(str(p.get("cwd") or "")) == norm_repo}
    all_wins = {str(p.get("window_id")) for p in existing if p.get("window_id") is not None}
    if len(repo_wins) > 1 or (not repo_wins and len(all_wins) > 1 and will_spawn and not args.dry_run):
        raise SystemExit(f"ERROR: Ambiguous WezTerm windows ({', '.join(sorted(repo_wins or all_wins))}). Keep repo tabs in one window.")
    target_win = next(iter(repo_wins)) if len(repo_wins) == 1 else (next(iter(all_wins)) if len(all_wins) == 1 else None)

    role_label = "Bakeoff" if args.role == "bakeoff" else "Hot"
    print(f"Ensuring WezTerm tabs (role={args.role}, permissions={'UNSAFE FULL-AUTO (explicit opt-in)' if args.allow_dangerous_permissions else 'safe default permissions'}) for: {real_repo}")

    # On --restart: if killing every pane would close WezTerm GUI itself, hold one anchor pane until a replacement is spawned.
    to_kill = [(ag, matched[ag][0]) for ag in agents if args.restart and matched[ag]]
    deferred_kill: tuple[str, dict] | None = None
    if to_kill:
        if args.dry_run:
            for _, p in to_kill:
                print(f"[DRY-RUN] Would kill verified managed pane {p['pane_id']} ({p['tab_title']})")
        else:
            if len(to_kill) == len(existing):
                if len(to_kill) == 1 and args.resume:
                    raise SystemExit("ERROR: Cannot safely --restart --resume the sole remaining pane in WezTerm GUI without closing the GUI socket; open another tab first.")
                deferred_kill = to_kill.pop()
            for ag, p in to_kill:
                _verify_and_kill(exe, wenv, p["pane_id"], ag, args.role, norm_repo)
            if to_kill:
                time.sleep(0.3)
        for ag in agents:
            matched[ag] = []

    spawned_any = False
    for ag in agents:
        title = f"{_DISPLAY[ag]} ({role_label}) [{repo_leaf}]"
        if matched[ag]:
            p = matched[ag][0]
            print(f"{'REUSED (warm cache)':20s}  pane={p['pane_id']:8s}  {p['tab_title'] or title}  | (already running)")
            continue
        if deferred_kill and deferred_kill[0] == ag and not args.dry_run:
            # Anchor agent is last; if another replacement already spawned, kill anchor now before spawning its replacement.
            if spawned_any:
                _verify_and_kill(exe, wenv, deferred_kill[1]["pane_id"], deferred_kill[0], args.role, norm_repo)
                deferred_kill = None
                time.sleep(0.3)
        launch_argv = _build_launch_argv(ag, real_repo, resume_ids.get(ag, ""), args.allow_dangerous_permissions)
        if args.dry_run:
            print(f"{'DRY-RUN':20s}  pane={'(dry-run)':8s}  {title}  | {_fmt_cmd(launch_argv)}")
            continue
        pid = _spawn_managed_tab(exe, wenv, real_repo, target_win, launch_argv, title)
        spawned_any = True
        if target_win is None:
            for fp in _list_wezterm_panes(exe, wenv):
                if str(fp.get("pane_id")) == pid and fp.get("window_id") is not None:
                    target_win = str(fp.get("window_id"))
                    break
        print(f"{'SPAWNED':20s}  pane={pid:8s}  {title}  | {_fmt_cmd(launch_argv)}")
        if deferred_kill and deferred_kill[0] != ag:
            _verify_and_kill(exe, wenv, deferred_kill[1]["pane_id"], deferred_kill[0], args.role, norm_repo)
            deferred_kill = None
            time.sleep(0.3)
    if deferred_kill and not args.dry_run:
        _verify_and_kill(exe, wenv, deferred_kill[1]["pane_id"], deferred_kill[0], args.role, norm_repo)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Multi-agent roundtable helper (macOS iTerm2 `it2` + Windows WezTerm + local transcripts)")
    p.add_argument("--backend", choices=["auto", "wezterm", "it2"], default=None)
    sub = p.add_subparsers(dest="command", required=True)
    add_b = lambda sp: sp.add_argument("--backend", choices=["auto", "wezterm", "it2"], default=argparse.SUPPRESS)

    pl = sub.add_parser("list", aliases=["discover"], help="List live peer tabs/sessions tagged by agent type")
    add_b(pl)
    pl.add_argument("--cwd", help="Optional exact repository path filter (WezTerm)")
    pl.set_defaults(func=cmd_list)

    ps = sub.add_parser("send", help="Send a prompt to a live peer session/pane and submit with CR")
    add_b(ps)
    ps.add_argument("--session", required=True)
    ps.add_argument("--message")
    ps.add_argument("--message-file", "--file", dest="message_file")
    ps.add_argument("--agent", choices=["auto", *AGENTS, "other"], default="auto")
    ps.add_argument("--no-bracketed-paste", action="store_true")
    ps.add_argument("--delay", type=float, default=0.4)
    ps.add_argument("--extra-enter", action="store_true")
    ps.add_argument("--cwd", help="Expected repo path on WezTerm (default: current directory)")
    ps.add_argument("--role", choices=["hot", "bakeoff"], default=None)
    ps.set_defaults(func=cmd_send)

    pc = sub.add_parser("screen", help="Read trailing lines from a session/pane viewport")
    add_b(pc)
    pc.add_argument("--session", required=True)
    pc.add_argument("--lines", type=int, default=45)
    pc.set_defaults(func=cmd_screen)

    pj = sub.add_parser("read-jsonl", help="Read the latest untruncated assistant reply from parent session storage")
    pj.add_argument("--agent", choices=list(AGENTS), required=True)
    pj.add_argument("--hint")
    pj.add_argument("--cwd")
    pj.add_argument("--max-chars", type=int, default=0)
    pj.set_defaults(func=cmd_read_jsonl)

    pr = sub.add_parser("latest-session", help="Resolve latest verifiable parent session ID and safe resume command")
    pr.add_argument("--agent", choices=[*AGENTS, "all"], default="all")
    pr.add_argument("--cwd")
    pr.add_argument("--allow-dangerous-permissions", action="store_true")
    pr.set_defaults(func=cmd_latest_session)

    pt = sub.add_parser("tabs", help="Idempotently reuse or spawn managed WezTerm peer tabs for a repository")
    pt.add_argument("--cwd")
    pt.add_argument("--agents", nargs="+", default=list(AGENTS))
    pt.add_argument("--role", choices=["hot", "bakeoff"], default="hot")
    pt.add_argument("--resume", action="store_true")
    pt.add_argument("--restart", action="store_true")
    pt.add_argument("--confirm-restart", action="store_true")
    pt.add_argument("--allow-dangerous-permissions", action="store_true")
    pt.add_argument("--dry-run", action="store_true")
    pt.set_defaults(func=cmd_tabs)
    return p


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
