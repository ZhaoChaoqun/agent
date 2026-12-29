#!/usr/bin/env python3
"""Focused offline stdlib tests for multi-agent-roundtable (macOS it2 + Windows WezTerm).

Uses strictly synthetic transcripts and fake muxes; never reads user transcripts or touches live tabs.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "skills" / "multi-agent-roundtable" / "scripts"
HELPER_PATH = SCRIPTS_DIR / "roundtable_helper.py"
PS1_PATH = SCRIPTS_DIR / "start-roundtable-tabs.ps1"


def _load_helper():
    spec = importlib.util.spec_from_file_location("roundtable_helper", HELPER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HELPER = _load_helper()

DANGEROUS_FLAGS = (
    "--dangerously-skip-permissions",
    "--dangerously-bypass-approvals-and-sandbox",
    "--approval-mode yolo",
    "--skip-trust",
    "bypassPermissions",
    "--always-approve",
    "--sandbox disabled",
)

FAKE_WEZTERM = r'''
import json, os, sys, time
from pathlib import Path

state_path = Path(os.environ["FAKE_WEZTERM_STATE"])
st = json.loads(state_path.read_text(encoding="utf-8"))
if st.get("sleep_seconds"):
    time.sleep(float(st["sleep_seconds"]))
if st.get("disconnected"):
    sys.stderr.write("disconnected\n")
    sys.exit(1)
args = sys.argv[1:]
assert args[:2] == ["cli", "--no-auto-start"], f"unexpected {args!r}"
sub, rest = args[2], args[3:]
st.setdefault("ops", []).append(sub)

def save():
    state_path.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")

if sub == "list":
    save()
    sys.stdout.buffer.write(json.dumps(st.get("panes", []), ensure_ascii=False).encode("utf-8"))
elif sub == "get-text":
    pid = rest[rest.index("--pane-id") + 1]
    save()
    if pid not in st.get("screens", {}):
        sys.exit(1)
    sys.stdout.buffer.write(st["screens"][pid].encode("utf-8"))
elif sub == "send-text":
    pid = rest[rest.index("--pane-id") + 1]
    raw = sys.stdin.buffer.read()
    st.setdefault("sent", []).append({
        "pane_id": pid, "no_paste": "--no-paste" in rest, "text": raw.decode("utf-8", "replace")
    })
    save()
elif sub == "kill-pane":
    pid = rest[rest.index("--pane-id") + 1]
    st.setdefault("killed", []).append(pid)
    st["panes"] = [p for p in st.get("panes", []) if str(p.get("pane_id")) != str(pid)]
    save()
elif sub == "spawn":
    cwd = rest[rest.index("--cwd") + 1]
    win = int(rest[rest.index("--window-id") + 1]) if "--window-id" in rest else 1
    prog = rest[rest.index("--") + 1:]
    nid = int(st.get("next_id", 100))
    st["next_id"] = nid + 1
    cmd_bin = Path(prog[0]).name.lower() if prog else ""
    if cmd_bin in ("powershell.exe", "cmd.exe") and len(prog) >= 2:
        cmd_bin = prog[-1].split()[0].strip("'\"").lower()
    live_agent = next((a for a in ("claude", "codex", "gemini", "grok") if a in cmd_bin), "")
    live_title = live_agent.capitalize() if live_agent else "unknown"
    chrome = {
        "claude": "Claude Code\n❯ Ready\n",
        "codex": "OpenAI Codex\n› Ask Codex\n",
        "gemini": "Gemini CLI\n> Type your message\n",
        "grok": "Grok CLI\n› Ask Grok\n",
    }.get(live_agent, "unknown\n")
    st.setdefault("panes", []).append({
        "pane_id": nid, "tab_id": nid, "window_id": win,
        "tab_title": "", "title": live_title, "cwd": Path(cwd).resolve().as_uri(),
    })
    st.setdefault("screens", {})[str(nid)] = chrome
    st.setdefault("spawned", []).append({"pane_id": str(nid), "cwd": cwd, "window_id": str(win), "prog": prog})
    save()
    sys.stdout.buffer.write(f"{nid}\n".encode("utf-8"))
elif sub == "set-tab-title":
    pid, title = rest[rest.index("--pane-id") + 1], rest[-1]
    for p in st.get("panes", []):
        if str(p.get("pane_id")) == str(pid):
            p["tab_title"] = title
    save()
else:
    sys.exit(2)
'''


def _make_fake_wezterm(root: Path) -> Path:
    py = root / "fake_wezterm.py"
    py.write_text(FAKE_WEZTERM, encoding="utf-8")
    if os.name == "nt":
        cmd = root / "fake_wezterm.cmd"
        cmd.write_text(f'@echo off\r\n"{sys.executable}" "{py}" %*\r\n', encoding="ascii")
        return cmd
    sh = root / "fake_wezterm"
    sh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n', encoding="utf-8")
    sh.chmod(0o755)
    return sh


class It2CompatibilityTests(unittest.TestCase):
    def test_it2_backend_preference_and_cli_semantics(self):
        with mock.patch.object(HELPER, "resolve_it2", return_value="/mock/it2"), \
             mock.patch.object(HELPER, "resolve_wezterm", return_value="/mock/wezterm"), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ROUNDTABLE_BACKEND", None)
            with mock.patch.object(HELPER.sys, "platform", "darwin"), mock.patch.object(HELPER.os, "name", "posix"):
                self.assertEqual(HELPER.resolve_backend("auto"), ("it2", "/mock/it2"))
            with mock.patch.object(HELPER.sys, "platform", "win32"), mock.patch.object(HELPER.os, "name", "nt"):
                self.assertEqual(HELPER.resolve_backend("auto"), ("wezterm", "/mock/wezterm"))

        sessions = [
            {"id": "S1", "tab_id": "T1", "tty": "/dev/ttys001", "name": "repo (claude)"},
            {"id": "S2", "tab_id": "T2", "tty": "/dev/ttys002", "name": "◇ Ready (node)"},
            {"id": "S3", "tab_id": "T3", "tty": "/dev/ttys003", "name": "claude-repo (zsh)"},
        ]
        parser = HELPER.build_parser()
        with tempfile.TemporaryDirectory() as td:
            pfile = Path(td) / "prompt.txt"
            pfile.write_bytes("第一行\r\n!12345 \x1b[201~x\r\n".encode("utf-8"))
            sent: list[list[str]] = []
            with mock.patch.object(HELPER, "resolve_backend", return_value=("it2", "/mock/it2")), \
                 mock.patch.object(HELPER, "_list_it2_sessions", return_value=sessions), \
                 mock.patch.object(HELPER.subprocess, "check_call", side_effect=lambda a: sent.append(list(a)) or 0), \
                 mock.patch.object(HELPER.time, "sleep", return_value=None):
                args = parser.parse_args(["send", "--session", "S2", "--file", str(pfile), "--delay", "0.4", "--extra-enter"])
                HELPER.cmd_send(args)
                self.assertEqual(sent, [
                    ["/mock/it2", "session", "send", "-s", "S2", "\x1b[200~第一行\n!12345 x\x1b[201~"],
                    ["/mock/it2", "session", "send", "-s", "S2", "\r"],
                    ["/mock/it2", "session", "send", "-s", "S2", "\r"],
                ])
                sent.clear()
                HELPER.cmd_send(parser.parse_args(["send", "--session", "S2", "--message", "raw", "--no-bracketed-paste"]))
                self.assertEqual(sent[0][-1], "raw")
                with self.assertRaises(SystemExit):
                    HELPER.cmd_send(parser.parse_args(["send", "--session", "S3", "--message", "hi"]))
                with self.assertRaises(SystemExit):
                    HELPER.cmd_send(parser.parse_args(["send", "--session", "S1", "--agent", "codex", "--message", "hi"]))
            # `discover` alias + `screen` default 45 lines
            self.assertEqual(parser.parse_args(["discover"]).func, HELPER.cmd_list)
            self.assertEqual(parser.parse_args(["screen", "--session", "S1"]).lines, 45)


class WezTermGuardAndRpcTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.fake_wez = _make_fake_wezterm(self.root)
        self.state_file = self.root / "wez.json"
        self.repo_a = self.root / "中文 项目" / "my-claude-codex-app"
        self.repo_b = self.root / "other-repo"
        self.repo_a.mkdir(parents=True)
        self.repo_b.mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def _run(self, cli_args: list[str], *, cwd: Path | None = None, extra_env: dict[str, str] | None = None):
        env = os.environ.copy()
        env.update({
            "USERPROFILE": str(self.root), "HOME": str(self.root),
            "WEZTERM_EXECUTABLE": str(self.fake_wez), "WEZTERM_UNIX_SOCKET": "fake-sock",
            "FAKE_WEZTERM_STATE": str(self.state_file), "PYTHONUTF8": "1",
        })
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(HELPER_PATH), *cli_args],
            cwd=str(cwd or self.repo_a), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False,
        )

    def test_send_rejects_pane_conflicts_shells_unconfirmed_unmanaged_wrong_cwd_and_timeout(self):
        uri_a = self.repo_a.resolve().as_uri()
        uri_b = self.repo_b.resolve().as_uri()
        self.state_file.write_text(json.dumps({
            "panes": [
                {"pane_id": 1, "tab_id": 1, "window_id": 1, "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": "OpenAI Codex", "cwd": uri_a},
                {"pane_id": 2, "tab_id": 2, "window_id": 1, "tab_title": "Codex (Hot)", "title": "Claude Code", "cwd": uri_a},
                {"pane_id": 3, "tab_id": 3, "window_id": 1, "tab_title": "Codex (Hot)", "title": "Windows PowerShell", "cwd": uri_a},
                {"pane_id": 4, "tab_id": 4, "window_id": 1, "tab_title": "Codex (Hot)", "title": "", "cwd": uri_a},
                {"pane_id": 5, "tab_id": 5, "window_id": 1, "tab_title": "", "title": "Codex (Hot) task", "cwd": uri_a},
                {"pane_id": 6, "tab_id": 6, "window_id": 1, "tab_title": "Codex (Hot)", "title": "OpenAI Codex", "cwd": uri_b},
                {"pane_id": 7, "tab_id": 7, "window_id": 1, "tab_title": "Codex (Bakeoff)", "title": "OpenAI Codex", "cwd": uri_a},
                {"pane_id": 8, "tab_id": 8, "window_id": 1, "tab_title": "Codex (Hot)", "title": "OpenAI Codex", "cwd": uri_a},
                {"pane_id": 9, "tab_id": 9, "window_id": 1, "tab_title": "Codex (Hot)", "title": "OpenAI Codex", "cwd": uri_a},
                {"pane_id": 10, "tab_id": 10, "window_id": 1, "tab_title": "Gemini (Hot) [my-claude-codex-app]", "title": "◇ Ready (my-claude-codex-app)", "cwd": uri_a},
            ],
            "screens": {
                "1": "OpenAI Codex\n› Ready\n", "2": "Claude Code\n> ", "3": "Windows PowerShell\n",
                "4": "unknown\n", "5": "Codex\n› ", "6": "Codex\n› ", "7": "Codex\n› ",
                "8": "   \n", "9": "Done\nPS C:\\中文 项目\\my-claude-codex-app> \n", "10": "Gemini\n> Type your message\n",
            },
        }, ensure_ascii=False), encoding="utf-8")

        # All invalid targets MUST fail with ZERO send-text calls, even when explicit --agent codex is passed!
        for bad_args in (
            ["send", "--backend", "wezterm", "--session", "2", "--agent", "codex", "--message", "x"],  # tab=Codex, pane=Claude Code
            ["send", "--backend", "wezterm", "--session", "3", "--agent", "codex", "--message", "x"],  # tab=Codex, pane=Windows PowerShell
            ["send", "--backend", "wezterm", "--session", "4", "--agent", "codex", "--message", "x"],  # empty pane.title
            ["send", "--backend", "wezterm", "--session", "5", "--agent", "codex", "--message", "x"],  # pane.title text != managed tab_title
            ["send", "--backend", "wezterm", "--session", "6", "--message", "x"],                      # wrong cwd vs default os.getcwd()
            ["send", "--backend", "wezterm", "--session", "7", "--message", "x"],                      # role bakeoff vs default hot
            ["send", "--backend", "wezterm", "--session", "8", "--message", "x"],                      # empty viewport
            ["send", "--backend", "wezterm", "--session", "9", "--message", "x"],                      # bare shell prompt on viewport
        ):
            r = self._run(bad_args)
            self.assertNotEqual(r.returncode, 0, f"Expected failure for {bad_args}")
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("sent", []), [])

        # Healthy confirmed pane sends UTF-8 multiline native paste (pure LF) + separate --no-paste CR
        pfile = self.root / "msg.txt"
        pfile.write_bytes("中文第一行\r\n!12345 第二行\r\n".encode("utf-8"))
        ok = self._run(["send", "--backend", "wezterm", "--session", "1", "--message-file", str(pfile), "--delay", "0.01"])
        self.assertEqual(ok.returncode, 0, ok.stderr.decode("utf-8", "replace"))
        # Gemini pane in repo named my-claude-codex-app is cleanly confirmed
        ok_gem = self._run(["send", "--backend", "wezterm", "--session", "10", "--message", "hi", "--delay", "0.01"])
        self.assertEqual(ok_gem.returncode, 0, ok_gem.stderr.decode("utf-8", "replace"))
        sent = json.loads(self.state_file.read_text(encoding="utf-8"))["sent"]
        self.assertEqual(len(sent), 4)
        self.assertFalse(sent[0]["no_paste"])
        self.assertEqual(sent[0]["text"], "中文第一行\n!12345 第二行")
        self.assertTrue(sent[1]["no_paste"] and sent[1]["text"] == "\r")

        # RPC timeout aborts without retrying
        self.state_file.write_text(json.dumps({"sleep_seconds": 1.5, "panes": []}), encoding="utf-8")
        r_to = self._run(["list", "--backend", "wezterm"], extra_env={"ROUNDTABLE_WEZTERM_TIMEOUT": "0.2"})
        self.assertNotEqual(r_to.returncode, 0)
        self.assertIn("timed out", r_to.stderr.decode("utf-8", "replace"))

    def test_dynamic_osc_pane_title_tab_only_verified_by_viewport(self):
        uri_a = self.repo_a.resolve().as_uri()
        self.state_file.write_text(json.dumps({
            "panes": [
                {"pane_id": 21, "tab_id": 21, "window_id": 1, "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": "审查 v1.15 三波变更 | feature-branch", "cwd": uri_a},
                {"pane_id": 22, "tab_id": 22, "window_id": 1, "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": "审查 v1.15 | branch", "cwd": uri_a},
                {"pane_id": 23, "tab_id": 23, "window_id": 1, "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": "审查 v1.15 | branch", "cwd": uri_a},
            ],
            "screens": {
                "21": "Review summary done.\n› Ask Codex to do anything\n  ? for shortcuts   92% context left\n",
                "22": "Process exited.\nPS C:\\中文 项目\\my-claude-codex-app> \n",
                "23": "Claude Code v2.1\n❯ Review diff\n  bypass permissions on (shift+tab to cycle)\n",
            },
        }, ensure_ascii=False), encoding="utf-8")

        # `list` preserves managed agent ('codex') with identity='tab_only' (not dropped to 'other')
        r_list = self._run(["list", "--backend", "wezterm", "--cwd", str(self.repo_a)])
        self.assertEqual(r_list.returncode, 0, r_list.stderr.decode("utf-8", "replace"))
        listed = {p["id"]: p for p in json.loads(r_list.stdout.decode("utf-8"))}
        self.assertEqual(listed["21"]["agent"], "codex")
        self.assertEqual(listed["21"]["identity"], "tab_only")

        # Pane 21 (real Codex viewport) allows `send` and `tabs` reuse
        r_send = self._run(["send", "--backend", "wezterm", "--session", "21", "--message", "ping", "--delay", "0.01"])
        self.assertEqual(r_send.returncode, 0, r_send.stderr.decode("utf-8", "replace"))

        # Isolate pane 21 alone to verify `tabs` idempotently reuses it without spawning
        st_single = json.loads(self.state_file.read_text(encoding="utf-8"))
        st_single["panes"] = [p for p in st_single["panes"] if p["pane_id"] == 21]
        self.state_file.write_text(json.dumps(st_single, ensure_ascii=False), encoding="utf-8")
        r_reuse = self._run(["tabs", "--cwd", str(self.repo_a), "--agents", "codex"])
        self.assertEqual(r_reuse.returncode, 0, r_reuse.stderr.decode("utf-8", "replace"))
        self.assertIn("REUSED", r_reuse.stdout.decode("utf-8"))
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("spawned", []), [])

        # Restore panes 22 (bare shell), 23 (conflicting Claude), 24 (vim README.md), and 26 (spoofed title `vim codex.md`) — ALL rejected!
        for bad_pid, bad_title, screen in (
            ("22", "审查 v1.15 | branch", "Process exited.\nPS C:\\中文 项目\\my-claude-codex-app> \n"),
            ("23", "审查 v1.15 | branch", "Claude Code v2.1\n❯ Review diff\n  bypass permissions on (shift+tab to cycle)\n"),
            ("24", "vim README.md", "~\n~\n\"README.md\" 10L, 200B\n-- INSERT --\n"),
            ("26", "vim codex.md", "~\n~\n\"codex.md\" 12L, 300B\n-- INSERT --\n"),
        ):
            self.state_file.write_text(json.dumps({
                "panes": [{"pane_id": int(bad_pid), "tab_id": int(bad_pid), "window_id": 1,
                           "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": bad_title, "cwd": uri_a}],
                "screens": {bad_pid: screen},
            }, ensure_ascii=False), encoding="utf-8")
            self.assertNotEqual(self._run(["send", "--backend", "wezterm", "--session", bad_pid, "--message", "x"]).returncode, 0)
            self.assertNotEqual(self._run(["tabs", "--cwd", str(self.repo_a), "--agents", "codex"]).returncode, 0)
            self.assertNotEqual(self._run(["tabs", "--cwd", str(self.repo_a), "--agents", "codex", "--restart", "--confirm-restart"]).returncode, 0)
            st_chk = json.loads(self.state_file.read_text(encoding="utf-8"))
            self.assertEqual(st_chk.get("sent", []), [])
            self.assertEqual(st_chk.get("killed", []), [])

        # Positive Codex footer (`gpt-*` + `? for shortcuts`) on dynamic OSC title IS confirmed and allowed
        self.state_file.write_text(json.dumps({
            "panes": [{"pane_id": 25, "tab_id": 25, "window_id": 1,
                       "tab_title": "Codex (Hot) [my-claude-codex-app]", "title": "审查 v1.15 | branch", "cwd": uri_a}],
            "screens": {"25": "Done.\n› \n  gpt-5.4 high · ? for shortcuts\n"},
        }, ensure_ascii=False), encoding="utf-8")
        r_gpt = self._run(["send", "--backend", "wezterm", "--session", "25", "--message", "ok", "--delay", "0.01"])
        self.assertEqual(r_gpt.returncode, 0, r_gpt.stderr.decode("utf-8", "replace"))

    def test_wezterm_socket_discovery_and_ambiguity(self):
        sock_dir = self.root / ".local" / "share" / "wezterm"
        sock_dir.mkdir(parents=True)
        for name in ("gui-sock-101", "gui-sock-102"):
            (sock_dir / name).write_text("", encoding="ascii")
        status = {101: "dead", 102: "other_process", 201: "wezterm", 202: "wezterm"}
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "lad")}, clear=True), \
             mock.patch.object(HELPER.os, "name", "nt"), \
             mock.patch.object(HELPER, "_home_dir", return_value=self.root), \
             mock.patch.object(HELPER, "_windows_wezterm_pid_status", side_effect=lambda pid: status[pid]):
            with self.assertRaises(SystemExit) as cm:
                HELPER._wezterm_env("wez")
            self.assertIn("Open WezTerm GUI first", str(cm.exception))
            s1, s2 = sock_dir / "gui-sock-201", sock_dir / "gui-sock-202"
            s1.write_text("", encoding="ascii")
            self.assertEqual(HELPER._wezterm_env("wez")["WEZTERM_UNIX_SOCKET"], str(s1))
            s2.write_text("", encoding="ascii")
            with mock.patch.object(HELPER, "_probe_wezterm_socket", return_value=True):
                with self.assertRaises(SystemExit) as amb:
                    HELPER._wezterm_env("wez")
                self.assertIn("Ambiguous", str(amb.exception))


class StrictParentSessionAndReadbackTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name)
        self.repo_a = self.home / "工作 区" / "my-app"
        self.repo_b = self.home / "other" / "my-app"
        self.repo_a.mkdir(parents=True)
        self.repo_b.mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def _touch(self, p: Path, offset: float):
        ts = time.time() + offset
        os.utime(p, (ts, ts))

    def test_strict_attribution_no_fuzzy_fallbacks_no_gemini_latest_and_strict_hint(self):
        # 1. Claude: slug-only file with NO in-file cwd MUST NOT match --cwd; parent with cwd DOES match; subagent excluded
        slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(str(self.repo_a)))
        cdir = self.home / ".claude" / "projects" / slug
        cdir.mkdir(parents=True)
        no_cwd_file = cdir / "99999999-9999-4999-8999-999999999999.jsonl"
        no_cwd_file.write_text(json.dumps({"message": {"role": "assistant", "content": [{"type": "text", "text": "No cwd trap"}]}}) + "\n", encoding="utf-8")
        self._touch(no_cwd_file, -1)
        self.assertEqual(HELPER._find_latest_session("claude", str(self.repo_a), home=self.home)["session_id"], "")

        c_sid = "11111111-1111-4111-8111-111111111111"
        c_parent = cdir / f"{c_sid}.jsonl"
        c_parent.write_text(json.dumps({"cwd": str(self.repo_a), "sessionId": c_sid, "isSidechain": False,
                                        "message": {"role": "assistant", "content": [{"type": "text", "text": "Claude 中文"}]}}) + "\n", encoding="utf-8")
        self._touch(c_parent, -10)
        c_sub = cdir / "agent-sub1.jsonl"
        c_sub.write_text(json.dumps({"cwd": str(self.repo_a), "isSidechain": True,
                                     "message": {"role": "assistant", "content": [{"type": "text", "text": "Subagent"}]}}) + "\n", encoding="utf-8")
        self._touch(c_sub, -1)
        self.assertEqual(HELPER._latest_reply("claude", None, cwd=str(self.repo_a), home=self.home)[1], "Claude 中文")
        # --hint matching parent folder slug ('my-app') MUST NOT match session c_sid!
        with self.assertRaises(SystemExit):
            HELPER._latest_reply("claude", "my-app", home=self.home)

        # 2. Codex: interactive parent selected over newer subagent & exec; \\?\ prefix normalized
        xdir = self.home / ".codex" / "sessions" / "2026" / "12" / "29"
        xdir.mkdir(parents=True)
        x_sid = "33333333-3333-4333-8333-333333333333"
        x_cwd = ("\\\\?\\" + str(self.repo_a.resolve())) if os.name == "nt" else str(self.repo_a)
        xp = xdir / f"rollout-{x_sid}.jsonl"
        xp.write_text("\n".join([
            json.dumps({"type": "session_meta", "payload": {"id": x_sid, "cwd": x_cwd, "source": "cli"}}),
            json.dumps({"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "Codex 完成"}}),
        ]) + "\n", encoding="utf-8")
        self._touch(xp, -10)
        xs = xdir / "rollout-44444444-4444-4444-8444-444444444444.jsonl"
        xs.write_text(json.dumps({"type": "session_meta", "payload": {"id": "44444444-4444-4444-8444-444444444444",
                                                                      "cwd": str(self.repo_a), "source": {"subagent": "review"}}}) + "\n", encoding="utf-8")
        self._touch(xs, -1)
        self.assertEqual(HELPER._find_latest_session("codex", str(self.repo_a), home=self.home)["session_id"], x_sid)
        self.assertEqual(HELPER._latest_reply("codex", None, cwd=str(self.repo_a), home=self.home)[1], "Codex 完成")

        # 3. Gemini: basename-only dir (no attribution) rejected; projects.json vs .project_root conflict rejected; no `latest`!
        g_unowned = self.home / ".gemini" / "tmp" / "my-app" / "chats"
        g_unowned.mkdir(parents=True)
        (g_unowned / "session-1.json").write_text(json.dumps({"sessionId": "unowned-id", "messages": [{"type": "gemini", "content": "wrong"}]}), encoding="utf-8")
        self.assertEqual(HELPER._find_latest_session("gemini", str(self.repo_a), home=self.home)["session_id"], "")

        # Conflict: projects.json says conflict-slug -> repo_a, while .project_root says repo_b!
        g_conf = self.home / ".gemini" / "tmp" / "conflict-slug"
        (g_conf / "chats").mkdir(parents=True)
        (g_conf / ".project_root").write_text(str(self.repo_b), encoding="utf-8")
        (g_conf / "chats" / "session-c.json").write_text(json.dumps({"sessionId": "conf-id", "messages": [{"type": "gemini", "content": "wrong"}]}), encoding="utf-8")
        (self.home / ".gemini" / "projects.json").write_text(json.dumps({"projects": {str(self.repo_a): "conflict-slug"}}), encoding="utf-8")
        self.assertEqual(HELPER._find_latest_session("gemini", str(self.repo_a), home=self.home)["session_id"], "")

        # Valid SHA-256 dir WITHOUT sessionId -> readable by read-jsonl, but MUST NOT return "latest" for latest-session!
        digest = hashlib.sha256(os.path.realpath(str(self.repo_a)).encode("utf-8")).hexdigest()
        g_hash = self.home / ".gemini" / "tmp" / digest / "chats"
        g_hash.mkdir(parents=True)
        f_noid = g_hash / "session-noid.jsonl"
        f_noid.write_text(json.dumps({"type": "gemini", "content": "No-ID reply"}) + "\n", encoding="utf-8")
        self._touch(f_noid, -5)
        self.assertEqual(HELPER._find_latest_session("gemini", str(self.repo_a), home=self.home)["session_id"], "")
        # Add explicit sessionId parent file -> now resumable!
        f_id = g_hash / "session-parent.json"
        f_id.write_text(json.dumps({"sessionId": "gem-parent-1", "messages": [{"type": "gemini", "content": "Gemini JSON"}]}), encoding="utf-8")
        self._touch(f_id, -2)
        self.assertEqual(HELPER._find_latest_session("gemini", str(self.repo_a), home=self.home)["session_id"], "gem-parent-1")
        self.assertEqual(HELPER._latest_reply("gemini", None, cwd=str(self.repo_a), home=self.home)[1], "Gemini JSON")

        # 4. Grok: JSONL parent + SQLite read-only cursorDiskKV metadata (no summary.json, subagent merge, cwd conflict)
        ga = self.home / ".grok" / "sessions" / "my-app" / "grok-p1"
        ga.mkdir(parents=True)
        (ga / "summary.json").write_text(json.dumps({"info": {"cwd": str(self.repo_a), "session_id": "grok-p1"}}), encoding="utf-8")
        (ga / "chat_history.jsonl").write_text(json.dumps({"type": "assistant", "content": "Grok JSONL"}) + "\n", encoding="utf-8")
        self._touch(ga / "chat_history.jsonl", -20)

        def _make_grok_sql(name: str, kv_rows: list[tuple[str, dict]], summary: dict | None, offset: float) -> Path:
            d = self.home / ".grok" / "agent-host" / "sessions" / name
            d.mkdir(parents=True)
            if summary is not None:
                (d / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            db = d / "session.sqlite"
            con = sqlite3.connect(str(db))
            con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
            for k, v in kv_rows:
                con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (k, json.dumps(v).encode("utf-8")))
            con.commit()
            con.close()
            self._touch(db, offset)
            return db

        # SQLite-only metadata via cursorDiskKV agentKv:meta (no summary.json) matches repo_b
        _make_grok_sql(
            "grok-sql-meta-only",
            [("agentKv:meta:1", {"cwd": str(self.repo_b)}),
             ("agentKv:blob:1", {"role": "assistant", "content": [{"type": "text", "text": "Grok SQL"}]})],
            summary=None,
            offset=-10,
        )
        # Newer SQLite with summary.json(cwd=repo_a) BUT cursorDiskKV marks is_subagent=True -> MUST be excluded!
        _make_grok_sql(
            "grok-sql-subagent",
            [("sessionMeta", {"cwd": str(self.repo_a), "is_subagent": True}),
             ("agentKv:blob:1", {"role": "assistant", "content": [{"type": "text", "text": "Subagent SQL trap"}]})],
            summary={"cwd": str(self.repo_a)},
            offset=-2,
        )
        # Newer SQLite with summary.json(cwd=repo_a) BUT cursorDiskKV metadata says cwd=repo_b (conflict!) -> MUST be excluded!
        _make_grok_sql(
            "grok-sql-conflict",
            [("metadata", {"workspaceRoot": str(self.repo_b)}),
             ("agentKv:blob:1", {"role": "assistant", "content": [{"type": "text", "text": "Conflict SQL trap"}]})],
            summary={"cwd": str(self.repo_a)},
            offset=-1,
        )

        # Newer corrupt/unreadable SQLite WITH valid summary.json(cwd=repo_a) -> MUST fail-closed and be excluded!
        corrupt_dir = self.home / ".grok" / "agent-host" / "sessions" / "grok-sql-corrupt"
        corrupt_dir.mkdir(parents=True)
        (corrupt_dir / "summary.json").write_text(json.dumps({"cwd": str(self.repo_a)}), encoding="utf-8")
        corrupt_db = corrupt_dir / "session.sqlite"
        corrupt_db.write_bytes(b"not a valid sqlite database")
        self._touch(corrupt_db, 0)

        self.assertEqual(HELPER._latest_reply("grok", None, cwd=str(self.repo_a), home=self.home)[1], "Grok JSONL")
        self.assertEqual(HELPER._find_latest_session("grok", str(self.repo_a), home=self.home)["session_id"], "grok-p1")
        self.assertEqual(HELPER._latest_reply("grok", None, cwd=str(self.repo_b), home=self.home)[1], "Grok SQL")
        self.assertEqual(HELPER._find_latest_session("grok", str(self.repo_b), home=self.home)["session_id"], "grok-sql-meta-only")
        # --hint matching workspace folder 'my-app' MUST NOT match 'grok-p1'
        with self.assertRaises(SystemExit):
            HELPER._latest_reply("grok", "my-app", home=self.home)

        for ag in HELPER.AGENTS:
            safe = HELPER._find_latest_session(ag, str(self.repo_a), allow_dangerous_permissions=False, home=self.home)
            for flag in DANGEROUS_FLAGS:
                self.assertNotIn(flag, safe["resume_cmd"])


class TabsLifecycleAndPowerShell51Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.fake_wez = _make_fake_wezterm(self.root)
        self.state_file = self.root / "tabs.json"
        self.repo_a = self.root / "中文 目录" / "my-claude-repo"
        self.repo_b = self.root / "other-repo"
        self.repo_a.mkdir(parents=True)
        self.repo_b.mkdir(parents=True)

    def tearDown(self):
        self.td.cleanup()

    def _run_tabs(self, extra_args: list[str]):
        env = os.environ.copy()
        env.update({
            "USERPROFILE": str(self.root), "HOME": str(self.root),
            "WEZTERM_EXECUTABLE": str(self.fake_wez), "WEZTERM_UNIX_SOCKET": "fake-sock",
            "FAKE_WEZTERM_STATE": str(self.state_file), "PYTHONUTF8": "1",
        })
        return subprocess.run(
            [sys.executable, str(HELPER_PATH), "tabs", *extra_args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False,
        )

    def test_tabs_safe_spawn_reuse_strict_resume_and_reverified_restart(self):
        uri_a = self.repo_a.resolve().as_uri()
        uri_b = self.repo_b.resolve().as_uri()
        self.state_file.write_text(json.dumps({
            "panes": [
                {"pane_id": 1, "tab_id": 1, "window_id": 5, "tab_title": "Claude (Hot) [other-repo]", "title": "Claude Code", "cwd": uri_b},
                {"pane_id": 2, "tab_id": 2, "window_id": 5, "tab_title": "Claude (Bakeoff) [my-claude-repo]", "title": "Claude Code", "cwd": uri_a},
                {"pane_id": 3, "tab_id": 3, "window_id": 5, "tab_title": "", "title": "Claude (Hot) my task", "cwd": uri_a},
            ],
            "screens": {"1": "Claude\n> ", "2": "Claude\n> ", "3": "Claude\n> "},
        }, ensure_ascii=False), encoding="utf-8")

        # --dry-run touches nothing
        r_dry = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "codex", "--dry-run"])
        self.assertEqual(r_dry.returncode, 0, r_dry.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("spawned", []), [])

        # --resume with NO parent sessions fails fast WITHOUT spawning or killing anything!
        r_no_sid = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "--resume"])
        self.assertNotEqual(r_no_sid.returncode, 0)
        self.assertIn("no verifiable parent session ID", r_no_sid.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("spawned", []), [])

        # Safe default spawn + idempotent reuse
        r_sp = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "codex"])
        self.assertEqual(r_sp.returncode, 0, r_sp.stderr.decode("utf-8", "replace"))
        st = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(len(st["spawned"]), 2)
        for sp in st["spawned"]:
            self.assertNotIn("-NoExit", sp["prog"])
            joined = " ".join(sp["prog"])
            for flag in DANGEROUS_FLAGS:
                self.assertNotIn(flag, joined)

        r_reuse = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "codex"])
        self.assertEqual(r_reuse.returncode, 0, r_reuse.stderr.decode("utf-8", "replace"))
        self.assertEqual(len(json.loads(self.state_file.read_text(encoding="utf-8"))["spawned"]), 2)

        # --restart --confirm-restart --resume with missing parent ID MUST fail BEFORE killing panes 100/101!
        r_kill_fail = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "--restart", "--confirm-restart", "--resume"])
        self.assertNotEqual(r_kill_fail.returncode, 0)
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("killed", []), [])

        # --restart without --confirm-restart fails and kills nothing
        r_noconf = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "--restart"])
        self.assertNotEqual(r_noconf.returncode, 0)
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("killed", []), [])

        # Authorized --restart --confirm-restart kills ONLY pane 100, preserving panes 1 (other repo), 2 (bakeoff), 3 (unmanaged)
        r_ok_rst = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "--restart", "--confirm-restart"])
        self.assertEqual(r_ok_rst.returncode, 0, r_ok_rst.stderr.decode("utf-8", "replace"))
        st2 = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(st2["killed"], ["100"])
        self.assertTrue({"1", "2", "3", "101"}.issubset({str(p["pane_id"]) for p in st2["panes"]}))

        # Restart guard: refuse closing conflict, bare shell, unconfirmed empty title, or unknown TUI (e.g. vim)
        for bad_title, bad_screen in (
            ("Claude Code", "Claude Code\n> "),
            ("Windows PowerShell", "PS C:\\repo> "),
            ("", "some text\n"),
            ("vim main.py", "~\n\"main.py\" 5L\n-- INSERT --\n"),
        ):
            self.state_file.write_text(json.dumps({
                "panes": [{"pane_id": 60, "tab_id": 60, "window_id": 5,
                           "tab_title": "Codex (Hot) [my-claude-repo]", "title": bad_title, "cwd": uri_a}],
                "screens": {"60": bad_screen},
            }, ensure_ascii=False), encoding="utf-8")
            self.assertNotEqual(self._run_tabs(["--cwd", str(self.repo_a), "--agents", "codex"]).returncode, 0)
            self.assertNotEqual(self._run_tabs(["--cwd", str(self.repo_a), "--agents", "codex", "--restart", "--confirm-restart"]).returncode, 0)
            self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")).get("killed", []), [])

        # Restarting ALL panes in a window holds an anchor pane so GUI never drops to 0 panes mid-restart
        self.state_file.write_text(json.dumps({
            "panes": [
                {"pane_id": 50, "tab_id": 50, "window_id": 9, "tab_title": "Claude (Hot) [my-claude-repo]", "title": "Claude Code", "cwd": uri_a},
                {"pane_id": 51, "tab_id": 51, "window_id": 9, "tab_title": "Codex (Hot) [my-claude-repo]", "title": "OpenAI Codex", "cwd": uri_a},
            ],
            "screens": {"50": "Claude Code\n❯ ", "51": "OpenAI Codex\n› Ask Codex\n"},
        }, ensure_ascii=False), encoding="utf-8")
        r_all = self._run_tabs(["--cwd", str(self.repo_a), "--agents", "claude", "codex", "--restart", "--confirm-restart"])
        self.assertEqual(r_all.returncode, 0, r_all.stderr.decode("utf-8", "replace"))
        st_all = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(sorted(st_all["killed"]), ["50", "51"])
        self.assertEqual(len(st_all["panes"]), 2)
        # First spawn occurred before second kill (keeping window alive)
        ops = st_all["ops"]
        first_kill = ops.index("kill-pane")
        second_kill = ops.index("kill-pane", first_kill + 1)
        first_spawn = ops.index("spawn")
        self.assertLess(first_kill, first_spawn)
        self.assertLess(first_spawn, second_kill)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell 5.1 only")
    def test_ps51_thin_wrapper_ascii_relative_location_and_junction(self):
        # Pure ASCII + PS 5.1 AST syntax check
        PS1_PATH.read_bytes().decode("ascii")
        parse = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-Command",
             f"$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('{PS1_PATH}',[ref]$t,[ref]$e);if($e.Count){{exit 1}}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        self.assertEqual(parse.returncode, 0, parse.stderr.decode("utf-8", "replace"))

        junction = self.root / "j-repo"
        subprocess.check_call(["cmd", "/c", "mklink", "/J", str(junction), str(self.repo_a)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.state_file.write_text(json.dumps({"panes": [], "screens": {}}), encoding="utf-8")
        env = os.environ.copy()
        env.update({
            "USERPROFILE": str(self.root), "HOME": str(self.root),
            "WEZTERM_UNIX_SOCKET": "fake-sock", "FAKE_WEZTERM_STATE": str(self.state_file),
        })

        # Verify relative -RepoPath resolves via PowerShell Set-Location (NOT .NET host CWD!)
        rel_cmd = (
            f"Set-Location -LiteralPath '{self.repo_a.parent}'; "
            f"& '{PS1_PATH}' -RepoPath '.\\{self.repo_a.name}' -Agents claude -WezTermPath '{self.fake_wez}' -PythonPath '{sys.executable}'"
        )
        r1 = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", rel_cmd],
                            cwd=str(self.repo_b), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False)
        self.assertEqual(r1.returncode, 0, r1.stderr.decode("utf-8", "replace"))
        self.assertEqual(len(json.loads(self.state_file.read_text(encoding="utf-8"))["spawned"]), 1)

        # Idempotent reuse via junction through thin PS 5.1 wrapper
        r2 = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PS1_PATH),
             "-RepoPath", str(junction), "-Agents", "claude", "-WezTermPath", str(self.fake_wez), "-PythonPath", sys.executable],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False,
        )
        self.assertEqual(r2.returncode, 0, r2.stderr.decode("utf-8", "replace"))
        self.assertEqual(len(json.loads(self.state_file.read_text(encoding="utf-8"))["spawned"]), 1)


if __name__ == "__main__":
    unittest.main()
