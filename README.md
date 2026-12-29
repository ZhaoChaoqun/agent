# Multi-Agent Roundtable Skill

An open-source Agent Skill (`multi-agent-roundtable`) and zero-dependency helper scripts (`roundtable_helper.py` + Windows `start-roundtable-tabs.ps1`) for orchestrating **GitHub Copilot**, **Claude Code**, **OpenAI Codex**, **Gemini CLI**, and **Grok CLI** as a live multi-agent engineering team in **macOS iTerm2 (`it2`)** or **Windows native WezTerm (`wezterm cli`)** tabs.

## What's Included

```text
skills/
└── multi-agent-roundtable/
    ├── SKILL.md                        # Full orchestration skill & 4 playbooks (Design, PR Review, Audits, Parallel Bake-Off)
    └── scripts/
        ├── roundtable_helper.py        # Zero-dependency cross-platform Python helper (macOS `it2` + Windows WezTerm RPC + local transcript reader)
        └── start-roundtable-tabs.ps1   # Windows PowerShell 5.1+ idempotent WezTerm tab launcher/reuser (safe defaults, exact repo/role isolation)
tests/
└── test_roundtable_windows_compat.py   # Offline stdlib test suite (fake muxes + synthetic transcripts + PowerShell 5.1 checks)
```

## Why `it2` / WezTerm + Local Transcripts?

- **Zero focus stealing** — communicates with persistent background iTerm2 (`it2`) or WezTerm (`wezterm cli --no-auto-start`) tabs over their local GUI socket.
- **Hot sessions & prompt cache reuse** — reuses live interactive CLI tabs instead of cold-spawning headless processes, with exact parent-session `--resume` lookup that excludes subagent transcripts.
- **100% untruncated replies across all 4 CLIs** — reads complete assistant outputs directly from each CLI's local session store:
  - Claude Code: `~/.claude/projects/*/*.jsonl` (parent sessions only; excludes `agent-*.jsonl`, `subagents/`, and sidechain entries)
  - OpenAI Codex: `~/.codex/sessions/*/*/*/*.jsonl` (`task_complete`, `response_item`, `agent_message`; excludes subagent sessions)
  - Gemini CLI: `~/.gemini/tmp/*/chats/session-*.{json,jsonl}` (exact `.project_root` / `projects.json` / SHA-256 repo resolution)
  - Grok CLI: `~/.grok/sessions/*/*/chat_history.jsonl` and `~/.grok/agent-host/sessions/*/session.sqlite` (read-only RFC 8089 file URI)
- **Safe TUI transport & fail-fast guardrails** — sends UTF-8 multiline prompts via Bracketed Paste (`it2` Gemini wrapping or WezTerm native paste) followed by a standalone `\r`, and refuses to send to bare shells, wrong projects, wrong roles, disconnected sockets, or ambiguous panes.
- **Safe CLI permissions by default** — `start-roundtable-tabs.ps1` and `latest-session` emit standard CLI permissions by default; full-autonomy bypass flags (`-AllowDangerousPermissions` / `--allow-dangerous-permissions`) and destructive tab restarts (`-Restart -ConfirmRestart`) require explicit opt-in.

## Prerequisites

### Common
- Python 3.10+ (standard library only, zero external packages). On Windows, ensure a real Python 3 installation is used rather than the Microsoft Store `WindowsApps\python.exe` stub.
- Any subset of peer CLIs you want to coordinate: `claude`, `codex`, `gemini`, `grok`

### macOS
- [iTerm2](https://iterm2.com/) (Python API enabled: *Settings → General → Magic → Enable Python API*)
- [`it2` CLI](https://github.com/mkusaka/it2) installed at `~/.local/bin/it2` or on `PATH`

### Windows
- [WezTerm](https://wezfurlong.org/wezterm/) installed via `winget install wez.wezterm` (auto-discovered on `PATH` or standard Windows install paths such as `%LOCALAPPDATA%\Programs\WezTerm\wezterm.exe` and `C:\Program Files\WezTerm\wezterm.exe`)
- Windows PowerShell 5.1+ (built-in) or PowerShell 7+

## Installation

### Option 1: Skills CLI (macOS / Windows)

```bash
npx skills add ZhaoChaoqun/agent
```

### Option 2: Manual Install — macOS / Linux (Bash)

```bash
git clone https://github.com/ZhaoChaoqun/agent.git /tmp/agent-skill

# GitHub Copilot CLI / App (user-scoped)
mkdir -p ~/.copilot/skills
cp -R /tmp/agent-skill/skills/multi-agent-roundtable ~/.copilot/skills/

# Or Claude Code (user-scoped)
mkdir -p ~/.claude/skills
cp -R /tmp/agent-skill/skills/multi-agent-roundtable ~/.claude/skills/

rm -rf /tmp/agent-skill
```

### Option 3: Manual Install — Windows (PowerShell 5.1+)

Clone to a local directory of your choice, then copy into **either** your Copilot or Claude skills folder:

```powershell
# 1. Clone into a fresh local checkout (stop if clone fails)
$src = Join-Path (Get-Location).Path "agent-skill"
git clone https://github.com/ZhaoChaoqun/agent.git $src
if ($LASTEXITCODE -ne 0) { throw "git clone failed" }

# 2. Pick ONE target directory:
#    GitHub Copilot CLI / App: (Join-Path $env:USERPROFILE ".copilot\skills")
#    Or Claude Code:           (Join-Path $env:USERPROFILE ".claude\skills")
$targetSkills = Join-Path $env:USERPROFILE ".copilot\skills"
$dest = Join-Path $targetSkills "multi-agent-roundtable"
if (Test-Path -LiteralPath $dest) {
  throw "Destination already exists: $dest (remove or back it up first)"
}
New-Item -ItemType Directory -Force -Path $targetSkills | Out-Null
Copy-Item -Recurse -LiteralPath (Join-Path $src "skills\multi-agent-roundtable") -Destination $dest
```

## Quick Start

### macOS (iTerm2 + `it2`)

1. Open your repository in persistent iTerm2 tabs running your peer CLIs (see `SKILL.md` Section 3 for default safe launch and optional opt-in full-autonomy flags).
2. Verify tab discovery:

```bash
python3 ~/.copilot/skills/multi-agent-roundtable/scripts/roundtable_helper.py list
```

3. Send a prompt and read the full reply from local transcripts:

```bash
python3 ~/.copilot/skills/multi-agent-roundtable/scripts/roundtable_helper.py send --session "<ITERM2_SESSION_ID>" --message-file /tmp/prompt.txt
python3 ~/.copilot/skills/multi-agent-roundtable/scripts/roundtable_helper.py read-jsonl --agent claude
```

### Windows (WezTerm + PowerShell 5.1+)

1. Open **WezTerm GUI** once, then reuse or spawn persistent peer tabs for your repository (uses standard safe CLI permissions by default; never auto-launches a duplicate GUI):

```powershell
$skillDir = Join-Path $env:USERPROFILE ".copilot\skills\multi-agent-roundtable\scripts"

# Safe default launch / idempotent reuse (never duplicates or touches other repos)
powershell.exe -ExecutionPolicy Bypass -File (Join-Path $skillDir "start-roundtable-tabs.ps1") -RepoPath "<path-to-repo>"

# Preview actions without modifying any tabs
powershell.exe -ExecutionPolicy Bypass -File (Join-Path $skillDir "start-roundtable-tabs.ps1") -RepoPath "<path-to-repo>" -DryRun

# Resume each CLI's latest verifiable parent session ID (fails fast if any agent lacks one; never resumes subagents)
powershell.exe -ExecutionPolicy Bypass -File (Join-Path $skillDir "start-roundtable-tabs.ps1") -RepoPath "<path-to-repo>" -Resume

# Optional: restart verified managed tabs for this exact repo + role (requires explicit -ConfirmRestart)
powershell.exe -ExecutionPolicy Bypass -File (Join-Path $skillDir "start-roundtable-tabs.ps1") -RepoPath "<path-to-repo>" -Restart -ConfirmRestart

# Optional: explicitly opt in to full-autonomy permission-bypass flags (only when authorized with isolated worktrees)
powershell.exe -ExecutionPolicy Bypass -File (Join-Path $skillDir "start-roundtable-tabs.ps1") -RepoPath "<path-to-repo>" -AllowDangerousPermissions
```

2. Verify tab discovery, send a UTF-8 multiline prompt, check viewport status, and read the untruncated reply:

```powershell
$helper = Join-Path $env:USERPROFILE ".copilot\skills\multi-agent-roundtable\scripts\roundtable_helper.py"

python $helper list --cwd "<path-to-repo>"
python $helper send --session "<PANE_ID>" --cwd "<path-to-repo>" --message-file "<path-to-prompt.txt>"
python $helper screen --session "<PANE_ID>" --lines 45
python $helper read-jsonl --agent codex --cwd "<path-to-repo>"
python $helper latest-session --agent all --cwd "<path-to-repo>"
```

3. Invoke the skill in your host session (e.g. `/multi-agent-roundtable`) for architecture roundtables, adversarial PR reviews, or isolated-worktree parallel Bake-Offs.

## Running Offline Tests

```bash
python -m unittest discover -s tests -v
```
