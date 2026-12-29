# Multi-Agent Roundtable Skill

An open-source Agent Skill (`multi-agent-roundtable`) and zero-dependency helper script (`roundtable_helper.py`) for orchestrating **GitHub Copilot**, **Claude Code**, **OpenAI Codex**, **Gemini CLI**, and **Grok CLI** as a live multi-agent engineering team in macOS iTerm2 tabs.

## What's Included

```text
skills/
└── multi-agent-roundtable/
    ├── SKILL.md                        # Full orchestration skill & 4 playbooks (Design, PR Review, Audits, Parallel Bake-Off)
    └── scripts/
        └── roundtable_helper.py        # Zero-dependency Python helper (iTerm2 `it2` RPC + local JSONL/SQLite transcript reader)
```

## Why `it2` + Local Transcripts?

- **Zero focus stealing** — communicates with persistent background iTerm2 tabs over iTerm2's local socket.
- **Hot sessions & prompt cache reuse** — reuses live interactive CLI tabs instead of cold-spawning headless processes.
- **100% untruncated replies** — reads complete assistant outputs directly from each CLI's local session store (`~/.claude/projects/`, `~/.codex/sessions/`, `~/.gemini/tmp/`, `~/.grok/agent-host/sessions/`).
- **Safe TUI transport** — automatically wraps Gemini CLI multiline payloads in Bracketed Paste so newlines and `!` never trigger shell mode.

## Prerequisites

- macOS with [iTerm2](https://iterm2.com/) (Python API enabled: *Settings → General → Magic → Enable Python API*)
- [`it2` CLI](https://github.com/mkusaka/it2) installed at `~/.local/bin/it2` or on `PATH`
- Python 3.10+ (standard library only, zero external packages)
- Any subset of peer CLIs you want to coordinate: `claude`, `codex`, `gemini`, `grok`

## Installation

### Option 1: Skills CLI

```bash
npx skills add ZhaoChaoqun/agent
```

### Option 2: Manual Install (GitHub Copilot / Claude Code)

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

## Quick Start

1. Open your repository in persistent iTerm2 tabs running your peer CLIs (see `SKILL.md` Section 3 for recommended full-autonomy launch flags).
2. Verify tab discovery:

```bash
python3 ~/.copilot/skills/multi-agent-roundtable/scripts/roundtable_helper.py list
```

3. Invoke the skill in your host session (e.g. `/multi-agent-roundtable`) for architecture roundtables, adversarial PR reviews, or isolated-worktree parallel Bake-Offs.
