---
name: multi-agent-roundtable
description: >
  Orchestrate live multi-agent roundtables, multi-agent parallel Bake-Offs (competing
  implementations in isolated git worktrees → cross-agent judging → single-winner synthesis),
  cross-agent adversarial PR reviews (Round-1 full + Round-2 delta verification), and periodic
  multi-agent recording/incident audits across GitHub Copilot, Claude Code, OpenAI Codex, Gemini
  CLI, and Grok CLI running in local macOS iTerm2 (`it2`) or Windows native WezTerm (`wezterm cli`)
  tabs and local session transcripts (never `computer-use` MCP or conflicting `cli resume`).
  Use whenever the user asks to start a roundtable ("开圆桌会议", "三方讨论", "多方圆桌"), run a
  multi-agent Bake-Off ("多 Agent 竞写", "平行实现择优", "让不同 AI 各写一版 PK"), invite Claude
  Code / Codex / Gemini / Grok to collaborate, run cross-agent PR review/re-review ("让 Claude 和
  Codex 审 PR", "跨 Agent 复核"), or troubleshoot why a session cannot talk to live iTerm2 or
  WezTerm agent tabs.
---

# Skill: multi-agent-roundtable

Coordinate **GitHub Copilot (host/moderator)** + **Claude Code** + **OpenAI Codex** + **Gemini CLI**
+ **Grok CLI** as a live, adversarial engineering team on **macOS (iTerm2 + `it2`)** and
**Windows (native WezTerm + PowerShell 5.1+)** with zero focus stealing, zero lock conflicts, and
full untruncated transcripts.

---

## 1. Operating Model: Default 5-Way Roundtable, Abundant-Token, Maximum-Quality Mode

**Default Policy:** Unless the user explicitly requests single-agent execution, **ALL non-trivial tasks — bug triage/root-cause investigation, architecture/design, coding, PR review, and documentation — default to the 5-Way Multi-Agent Roundtable** so GitHub Copilot, Claude Code, OpenAI Codex, Gemini CLI, and Grok CLI participate together.

**Do NOT optimize for token savings.** Different model families (Copilot, Claude Code, Codex,
Gemini CLI, Grok CLI) explore genuinely different architectural basins — especially when starting
from a problem statement without a rigid upfront design doc. Use parallel compute aggressively to
discover the **cleanest, simplest, highest-quality solution**, not just the first passing draft.

### Mode Selection

| Mode | When to Use | How It Runs |
|---|---|---|
| **Default for non-trivial / open-ended / no-design-doc tasks: Multi-Agent Parallel Bake-Off (竞写择优)** | New features, performance engineering (e.g. TTFT/streaming/concurrency), UX/interaction design, architecture spikes, tricky bugs with multiple root-cause/fix approaches | Spin up **2–4 competing agents in isolated `git worktree`s** from the exact same problem statement & acceptance criteria (no LOC cap, no forced design doc) → run build/tests/benchmarks on every candidate → cross-agent blind/adversarial judging on **elegance, simplicity, edge-case safety, and measured metrics** → pick the **single cleanest architecture as the winner** → cherry-pick the best edge-case guards & regression tests from runners-up into the winning branch → final adversarial delta review → merge & clean up losing worktrees. |
| **Fast-Path: Single-Author + Multi-Reviewer (1 写 + N 审)** | Only when there is essentially **one deterministic answer** and spinning multiple writers would only add wall-clock latency (docs, config/manifest edits, trivial typo/one-line fixes, or executing an already-locked exact spec) | **1 coding agent** in an isolated `git worktree` → **2–3 heterogeneous read-only reviewers** (`claude`, `codex`, `gemini`, `grok`) → consolidated fix commit → fast Round-2 delta re-review (`git show <FIX_SHA>`) → squash-merge. |

> **Golden rule of Parallel Bake-Off:** **NEVER line-by-line git-merge two overlapping PRs.** Pick
> **one** winning architecture as the base branch, harvest standout ideas/tests from the runners-up,
> and delete the losing worktrees cleanly.

---

## 2. Why `it2` / `wezterm cli` + Local Transcripts Beats `computer-use` and `cli resume`

Never use `computer-use` MCP or `codex exec resume` / `claude --resume` to talk to agents that the
user already has open in iTerm2 or WezTerm tabs.

| Transport | Reliability | Focus Stealing | Auth / Lock Risk | Output Integrity | Verdict |
|---|---|---|---|---|---|
| **`it2` CLI (macOS) / `wezterm cli` (Windows) + Local Transcripts** | Deterministic local socket RPC (`~/Library/Application Support/iTerm2/private/socket` on macOS; `%USERPROFILE%\.local\share\wezterm\gui-sock-<PID>` on Windows) | **Zero** (runs in background tabs) | No `computer-use` authorization needed; no active-writer lock conflict | **100% untruncated** from `~/.claude/projects/*/*.jsonl`, `~/.codex/sessions/*/*/*/*.jsonl`, `~/.gemini/tmp/*/chats/session-*.{json,jsonl}`, & `~/.grok/sessions/*/*/chat_history.jsonl` or `~/.grok/agent-host/sessions/*/session.sqlite` | **Always use this** |
| `computer-use` MCP | Fragile pixel clicking, window Z-order, IME/paste quirks | Steals focus / fights user's mouse | Frequently fails with `client is not authorized to use this service` | Screen OCR / cropped terminal viewport | **Never use for terminal agents** |
| `codex exec resume` / `claude --resume` | Spawns second process against same session file | None | Fails with `already has an active writer` / `thread-store conflict`, or forks away from the user's visible tab | Returns only when process exits (loses live visibility) | **Fallback only when no live terminal tab exists** |

> **Sandbox note:** If a host session runs inside a restricted command sandbox that blocks the local
> iTerm2 socket (macOS) or WezTerm GUI socket (Windows), request approval to run `it2` / `wezterm`
> outside the sandbox rather than falling back to `computer-use`.

---

## 3. Launching & Pairing Live Peer Tabs (macOS iTerm2 & Windows WezTerm)

Use the bundled zero-dependency helper script for every discovery, send, viewport check, and
transcript read. `roundtable_helper.py` auto-detects the native backend (`it2` first on macOS,
`wezterm` first on Windows; overridable with `--backend it2|wezterm` or `ROUNDTABLE_BACKEND`):

```bash
# macOS / Linux
HELPER=~/.copilot/skills/multi-agent-roundtable/scripts/roundtable_helper.py
```

```powershell
# Windows (PowerShell 5.1+) — use a real Python 3.10+ install, not the WindowsApps Store stub
$HELPER = Join-Path $env:USERPROFILE ".copilot\skills\multi-agent-roundtable\scripts\roundtable_helper.py"
$LAUNCHER = Join-Path $env:USERPROFILE ".copilot\skills\multi-agent-roundtable\scripts\start-roundtable-tabs.ps1"
```

### Step 1 — Discover or launch live peer tabs

```bash
# macOS (iTerm2 / it2)
python3 "$HELPER" list
```

```powershell
# Windows (WezTerm — filter strictly by exact normalized real repository path)
python $HELPER list --cwd "<ABSOLUTE_REPO_PATH>"
```

Identify which tabs belong to **this** project/task (by exact real `cwd` on WezTerm, or by tab name,
repo name, and explicit user assignment on iTerm2).

**CRITICAL TAB-ISOLATION, HOT-CACHE & PERMISSION-SAFETY RULES:**
1. Multiple host sessions may run separate roundtables simultaneously (e.g., Project A tabs vs. Project B tabs). **Never** send messages into tabs owned by another project/session, an ambiguous pane, or a bare shell (`PS ...>`, `C:\...>`, `user@host:...$`).
2. **Reuse live persistent hot tabs for BOTH reviews and Bake-Off coding** (NEVER cold-spawn headless `codex exec` / `claude -p` / `gemini -p` / `grok -p` when a hot tab exists — cold sessions lose project history and reset Prompt Cache to 0%).
3. **Safe CLI permissions by default; explicit user authorization required for dangerous bypass flags or destructive restarts:**
   - The bundled Windows launcher (`start-roundtable-tabs.ps1`) and `roundtable_helper.py latest-session` default to **standard interactive CLI permissions** (no permission-bypass / sandbox-disable flags).
   - Only enable full-autonomy zero-popup flags (`--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`, `--approval-mode yolo --skip-trust`, `--permission-mode bypassPermissions --always-approve --no-plan --sandbox disabled`, or `-AllowDangerousPermissions`) when the user **explicitly authorizes** unattended execution — and always pair full-autonomy tabs with **physical workspace isolation** (dedicated `git worktree` / clone paths per writer; strict read-only instructions on shared primary checkouts).
   - Restarting tabs with `start-roundtable-tabs.ps1 -Restart` is destructive and requires explicit `-ConfirmRestart`; even then it closes **only** verified tabs matching both the exact normalized real `-RepoPath` and `-Role`.

#### Windows Idempotent WezTerm Tab Launcher (PowerShell 5.1+)

```powershell
# Default safe launch / idempotent reuse (standard CLI permissions, exact real-path + role matching)
powershell.exe -ExecutionPolicy Bypass -File $LAUNCHER -RepoPath "<ABSOLUTE_REPO_PATH>"

# Resume each CLI's latest exact parent session for this repo (never resumes subagents)
powershell.exe -ExecutionPolicy Bypass -File $LAUNCHER -RepoPath "<ABSOLUTE_REPO_PATH>" -Resume

# Restart verified hot tabs for this exact repo (requires explicit -ConfirmRestart)
powershell.exe -ExecutionPolicy Bypass -File $LAUNCHER -RepoPath "<ABSOLUTE_REPO_PATH>" -Restart -ConfirmRestart -Resume

# Optional explicit opt-in for unattended full-autonomy mode (use only when authorized + isolated worktrees)
powershell.exe -ExecutionPolicy Bypass -File $LAUNCHER -RepoPath "<ABSOLUTE_REPO_PATH>" -AllowDangerousPermissions
```

> **Windows WezTerm notes:**
> - Open WezTerm GUI once before running `start-roundtable-tabs.ps1` (or `roundtable_helper.py tabs`). Standard install paths (`%LOCALAPPDATA%\Programs\WezTerm\wezterm.exe`, `C:\Program Files\WezTerm\wezterm.exe`, Scoop) and live GUI sockets (`%USERPROFILE%\.local\share\wezterm\gui-sock-<PID>`) are auto-discovered without mutating User/Machine environment variables or auto-launching duplicate GUI instances.
> - If multiple live WezTerm GUI instances are running, `roundtable_helper.py` fails fast rather than guessing — set `$env:WEZTERM_UNIX_SOCKET` explicitly to select one instance.
> - Managed tabs are identified strictly by `tab_title` (`<Agent> (Hot) [<repo>]` or `<Agent> (Bakeoff) [<repo>]`, never freeform `pane.title` text) and verified against live `pane.title`, viewport text, and exact real `cwd` before any send, reuse, or restart.
> - `-Resume` requires a verifiable explicit parent session ID for every agent being started (no `gemini latest` or fuzzy slug/basename fallback) and aborts before closing or spawning any tab if one is missing.

#### Manual Launch Commands (macOS iTerm2 & Cross-Platform)

**Safe default launch (standard CLI permissions):**
- **Claude Code:** `cd "<ABSOLUTE_REPO_PATH>" && claude` (add `--resume <SESSION_UUID>` on restart)
- **OpenAI Codex:** `codex -C "<ABSOLUTE_REPO_PATH>"` (restart: `codex resume -C "<ABSOLUTE_REPO_PATH>" <THREAD_UUID>`)
- **Gemini CLI:** `cd "<ABSOLUTE_REPO_PATH>" && gemini` (add `--resume <SESSION_UUID>` or `--resume latest` on restart)
- **Grok Build CLI:** `grok --cwd "<ABSOLUTE_REPO_PATH>"` (add `--resume <SESSION_UUID>` on restart)

**Optional full-autonomy zero-popup launch (explicit user opt-in only — pair with isolated git worktrees):**

- **Claude Code (zero popups, full autonomy):**
  ```bash
  cd "<ABSOLUTE_REPO_PATH>" && claude --dangerously-skip-permissions
  # Preserve hot session on restart: add `--resume <SESSION_UUID>`
  ```
- **OpenAI Codex (zero popups, full autonomy, can read/write sibling worktrees):**
  ```bash
  codex --dangerously-bypass-approvals-and-sandbox -C "<ABSOLUTE_REPO_PATH>"
  # Preserve hot session on restart: `codex resume --dangerously-bypass-approvals-and-sandbox -C "<PATH>" <THREAD_UUID>`
  ```
- **Gemini CLI (YOLO zero popups, auto-trust, full shell & sibling worktree access):**
  ```bash
  cd "<ABSOLUTE_REPO_PATH>" && set -a && [ -f ~/.gemini/.env ] && source ~/.gemini/.env && set +a && gemini --approval-mode yolo --skip-trust --include-directories "/private/tmp,/tmp,$HOME/worktrees,$HOME/repos,$HOME/.copilot"
  # Preserve hot session on restart: add `--resume <SESSION_UUID>` (or `--resume latest`)
  # Note: macOS `/tmp` is a symlink to `/private/tmp` — BOTH must be listed in `--include-directories`
  # (alongside your worktrees directory, `$HOME/repos`, `$HOME/.copilot`, and matching entries
  # in `~/.gemini/trustedFolders.json`) so `isPathWithinWorkspace` exempts them from
  # `Untrusted Command Flags Detected` prompts even in YOLO mode.
  ```
- **Grok Build CLI (zero popups, no plan lock, sandbox disabled for sibling worktrees):**
  ```bash
  grok --cwd "<ABSOLUTE_REPO_PATH>" --permission-mode bypassPermissions --always-approve --no-plan --sandbox disabled
  # Preserve hot session on restart: add `--resume <SESSION_UUID>` (or `-c`)
  ```
  (After editing `~/.claude/settings.json`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`, or `~/.grok/config.toml`, restart with `/exit` and the matching `--resume` command so new config loads while keeping full conversation context & Prompt Cache. Use `roundtable_helper.py latest-session --agent all --cwd "<ABSOLUTE_REPO_PATH>"` to inspect exact parent session IDs without accidentally picking a subagent.)

### Step 2 — Send prompts reliably

```bash
# macOS (iTerm2 / it2)
python3 "$HELPER" send --session "<ITERM2_SESSION_ID>" --message "<PROMPT>"
# Or for long/multiline prompts (avoids shell quoting bugs):
python3 "$HELPER" send --session "<ITERM2_SESSION_ID>" --message-file /tmp/roundtable_prompt.txt
```

```powershell
# Windows (WezTerm — verify exact repo cwd & role before sending; refuses bare shells)
python $HELPER send --session "<PANE_ID>" --cwd "<ABSOLUTE_REPO_PATH>" --role hot --message-file "$env:TEMP\roundtable_prompt.txt"
```

- On **macOS (`it2`)**, `roundtable_helper.py send` wraps `~/.local/bin/it2 session send` (or `it2` on `PATH`), auto-detects Gemini CLI sessions and wraps their payload in standard **Bracketed Paste** (`ESC[200~ ... ESC[201~`) so multiline prompts and bare `!` (e.g. PR IDs like `!12345`) arrive atomically as trusted user input without toggling Gemini's `!` shell mode, then pauses briefly after paste and submits cleanly with `\r` (with optional `--extra-enter` for long Codex v0.180+ multiline pastes).
- On **Windows (`wezterm`)**, `roundtable_helper.py send` verifies the pane exists, matches exact `--cwd` (defaulting to current directory) and explicit managed `--role` (default `hot`, from `tab_title` only), confirms live `pane.title` matches the agent without conflict/shell/empty status (explicit `--agent` cannot override a conflict or bare shell), and confirms non-empty non-shell viewport text; then sends normalized UTF-8 bytes via `wezterm cli --no-auto-start send-text` (native bracketed paste, avoiding Windows `\r\n` pipe mangling), waits for paste settle, and submits a separate standalone `\r` via `send-text --no-paste`. All WezTerm RPCs enforce a timeout (default 60s, `ROUNDTABLE_WEZTERM_TIMEOUT`) and abort without retrying or spawning a new GUI on timeout.

> **Gemini inline-only rule:** Always pass prompt text to Gemini via `roundtable_helper.py send --message-file <prompt_file>` (which sends the file's contents **inline** as user input via Bracketed Paste). **NEVER** send Gemini a short message telling it to read an external prompt file with its file tool: Gemini's `extractUntrustedContext` taints paths read from external tool outputs and forces `Untrusted Command Flags Detected` approval prompts on every subsequent `git -C <worktree>` shell command, even under `--approval-mode yolo`!

### Step 3 — Read replies (screen for live status, local transcript store for complete text)

- **Quick liveness check (is the peer still working or done?):**
  ```bash
  # macOS
  python3 "$HELPER" screen --session "<ITERM2_SESSION_ID>" --lines 45
  ```
  ```powershell
  # Windows
  python $HELPER screen --session "<PANE_ID>" --lines 45
  ```
- **Complete untruncated reply (never clipped by TUI wrapping or user scrollback!):**
  ```bash
  # Add `--cwd "<ABSOLUTE_REPO_PATH>"` to strictly select that repo's parent session (excludes subagents)
  python3 "$HELPER" read-jsonl --agent claude [--cwd "<REPO>"] [--hint "<claude-session-uuid-prefix>"]
  python3 "$HELPER" read-jsonl --agent codex  [--cwd "<REPO>"] [--hint "<codex-session-uuid-prefix>"]
  python3 "$HELPER" read-jsonl --agent gemini [--cwd "<REPO>"] [--hint "<gemini-session-uuid-prefix>"]
  python3 "$HELPER" read-jsonl --agent grok   [--cwd "<REPO>"] [--hint "<grok-session-uuid-prefix>"]
  ```
  - **Claude Code:** reads `~/.claude/projects/*/*.jsonl` (`message.role == "assistant"`, requiring verifiable in-file `cwd` under `--cwd`, excluding `agent-*.jsonl`, `subagents/`, and `isSidechain: true` records).
  - **OpenAI Codex:** reads `~/.codex/sessions/*/*/*/*.jsonl` (`task_complete.last_agent_message`, `response_item` assistant `output_text`/`text`, and `agent_message`; excludes subagent sessions via `session_meta`).
  - **Gemini CLI:** reads both `~/.gemini/tmp/*/chats/session-*.json` and `session-*.jsonl` (`type == "gemini"`), requiring verifiable non-conflicting project attribution (`projects.json` / `.project_root` / SHA-256) and explicit `sessionId` for `--resume` (no basename or `latest` fallback).
  - **Grok CLI:** reads both `~/.grok/sessions/*/*/chat_history.jsonl` (using `summary.json` `cwd`) and `~/.grok/agent-host/sessions/*/session.sqlite` (read-only RFC 8089 `file://` URI, `cursorDiskKV` `agentKv:blob:*` JSON with `role == "assistant"`), excluding subagents.
- **Inspect latest parent session IDs (safe resume commands by default):**
  ```bash
  python3 "$HELPER" latest-session --agent all --cwd "<ABSOLUTE_REPO_PATH>"
  ```

---

## 4. Four Battle-Tested Playbooks

### Anti-Echo-Chamber Protocol (Mandatory for Playbooks A & B)

Adding more LLMs with the same framing does **not** break correlated blind spots — it amplifies them ("echo chamber / martingale curse"). Apply these five structural rules on every roundtable design debate and PR review:

1. **De-anchored Input:**
   - **Playbook A (Design):** Give Red-Team challengers ONLY the raw symptoms, telemetry/metrics, and goal — **strip the moderator's preferred solution or framing** before Round 1.
   - **Playbook B (PR Review):** Give reviewers ONLY the worktree path and raw `git diff origin/main...HEAD` — **strip the author's rationale and "what I intended" narrative** so reviewers judge the actual code, not the sales pitch.
2. **Rotated Dual Red-Team (never lock one permanent contrarian):**
   - Permanently locking one model as the sole contrarian causes moral hazard (other peers stop checking), performative nitpicking, and single-point outage. Instead assign **two structured Red-Team roles** that rotate across topics/sessions (and auto-failover if a tab is offline):
     - **History / Chesterton's Fence Challenger** (default first pick: **Grok**; rotate/failover with Codex or Gemini): investigates *"Why was the current code/config deliberately written this way?"*
     - **Trade-off / 2nd–3rd Order Challenger** (default: **Gemini** or **Codex**, rotated): investigates *"What collateral metric, workflow, or long-term maintenance cost gets worse?"*
   - Explicitly permit **`No-Change` (keep the status quo)** as a valid winning verdict.
3. **Mandatory Chesterton's Fence Tool Gate:**
   - For ANY code deletion, route/endpoint switch, config/env-var/threshold/concurrency change, or behavioral override, the History Challenger **MUST execute** `git log -S <symbol> -n 5`, `git blame -L`, and `git show <SHA>` and cite the introducing commit SHA, original author, linked work item/PR, and original rationale (or explicitly report `git log -S: no hits`).
   - **Invalid-vote rule:** A review or design vote on such changes without a cited SHA or explicit `no hits` search result does not count toward approval. If the original rationale still holds, block (`Request Changes` / `No-Change`) and require original-owner alignment first.
4. **Trade-off & Single-Lever Gate:**
   - For ANY concurrency, timeout, routing, capacity, or performance change, compare `no-change` vs. `minimal fix` vs. `proposed fix`, report measured before/after collateral costs (wall-clock duration, VM/pool occupancy, test/prod coverage), and check sibling PRs merged in the last 7 days on the same path.
   - Never bundle a second speculative optimization lever before measuring the primary root-cause PR's actual impact.
5. **Evidence-or-Silence (Deep Questioning + Zero-Noise Veto):**
   - Challengers apply three core cognitive lenses:
     1. *Question the problem statement:* Do not assume the framed problem is accurate — separate symptom from root cause and means from goal; call out higher-leverage problems directly.
     2. *Trace 2nd & 3rd-order impacts:* Project downstream effects on adjacent modules, user/operator behavior, system complexity, and long-term maintenance cost.
     3. *Steelman falsification:* Assume the most reasonable proposal is wrong and hunt for the strongest opponent's counterexamples, edge cases, and superior alternatives.
   - **Blocking threshold:** An objection blocks as `P0`/`P1` **ONLY** when backed by concrete, falsifiable evidence (commit SHA, work item, telemetry/CI metric, exact `file:line` mechanism, or reproducible negative-control test). Purely speculative prose automatically downgrades to non-blocking `P2` — never enforce a quota of objections.

### Playbook A — Multi-Agent Architecture / Design Roundtable

Use for hard design decisions, latency/TTFT investigations, protocol changes, and root-cause debates.

1. **Raw evidence first (de-anchored):** Gather hard local facts first — telemetry stats, exact
   file paths and line numbers, server/client code references, or benchmark tables — and put only the
   **raw facts, symptoms, and objective** (not the moderator's proposed answer) in the kickoff prompt
   so all 5 agents (`Copilot`, `Claude Code`, `Codex`, `Gemini`, `Grok`) debate **from ground truth**,
   not anchored opinions.
2. **Parallel independent round (Round 1) with Dual Red-Team:** Dispatch in parallel to all live peer
   tabs. Assign the **History Challenger** (default Grok) to run the Chesterton's Fence tool gate and
   the **Trade-off Challenger** (default Gemini/Codex) to run the 2nd/3rd-order & single-lever gate,
   while the remaining peers independently propose ranked options with quantitative trade-offs.
3. **Truthful synthesis & voting matrix:** Build an explicit per-item voting matrix
   (`Copilot | Claude Code | Codex | Gemini | Grok | Verdict`).
   - **Never fake consensus.** One concrete, evidence-backed counterexample or still-valid Chesterton's
     Fence overrides a naive majority vote.
   - If any peer was unreachable, errored, or timed out, state that honestly — never label a 4-way
     answer as a 5-way consensus.
4. **Short Round-2 cross-examination (only if unresolved):** Share the winning counter-evidence with
   the dissenting peer(s) for a 2-sentence convergence check, then lock the decision (including
   `No-Change` when warranted) before writing code.

### Playbook B — Cross-Agent Adversarial PR Review & Round-2 Delta Verification

Use for every non-trivial PR authored by Copilot (or a child worktree session) before merging.

1. **Round 1 — De-anchored parallel read-only review of the exact PR diff:**
   - Pass the **local worktree absolute path** and raw diff command ONLY — **omit the author's
     explanation/narrative** to prevent anchoring.
   - **CRITICAL DIFF RANGE:** Instruct peers to inspect **`git diff origin/main...HEAD`** (three-dot
     merge-base diff) or **`git show <commit-sha>`**, NEVER two-dot `git diff origin/main`, so
     sibling PRs merged into `origin/main` after branching are never misread as deletions!
   - Split adversarial seats across available peers:
     - **History / Chesterton's Fence Challenger** (default Grok): mandatory `git log -S` / `git blame`
       check on modified behavior, config, routing, or deleted code.
     - **Trade-off / Collateral Impact Challenger** (default Gemini/Codex): 2nd/3rd-order regressions,
       telemetry/SLA/lifecycle side effects, and before/after cost checks.
     - **Correctness & Negative-Control Reviewer(s)** (Codex / Claude Code): concurrency/reentrancy,
       edge inputs, rollback atomicity, and whether new tests genuinely fail without the fix.
   - Require `P0 / P1 / P2` (Evidence-or-Silence) + `Approve` / `Request Changes`.
2. **Reassess before fixing (avoid blind over-engineering):**
   - Deduplicate and merge all peer findings.
   - Accept genuine evidence-backed `P0`/`P1` bugs and tiny high-value `P2` polish; push back concisely
     with evidence on intentional behaviors or low-impact churn.
   - Dispatch **one consolidated fix list** to the PR's child worktree session (reusing its hot
     context and incremental build cache), including focused negative-control regression tests and
     full warnings-as-errors validation.
3. **Round 2 — Fast delta-only re-review (20–40 seconds):**
   - Ask peers to review **ONLY the fix commit (`git show <FIX_SHA>`)** rather than re-reading the
     entire PR.
   - Once all blocking `P0`/`P1` items are verified closed (and any Chesterton's Fence / trade-off
     gates pass), publish or merge cleanly and archive the finished child session.

### Playbook C — Periodic Watermarked Multi-Agent Audit (Recordings / Logs / Incidents)

Use when the user tests live builds intermittently and wants automatic periodic multi-agent triage.

1. **Maintain a watermark JSON** (e.g. in the session's `files/recording-audit-watermark.json`)
   listing already-audited bundle/log IDs.
2. **Attach a recurring schedule** (e.g. every 30 minutes) whose prompt:
   - Scans only newly completed bundles (mtime > 15s, not in watermark);
   - **Zero-noise short-circuit:** If 0 new bundles exist, exits in 1 line without messaging Claude or
     Codex;
   - If new bundles exist, runs a read-only `explore` subagent + dynamically discovers live
     Claude Code & Codex tabs via `roundtable_helper.py list` (asking Codex to also inspect key
     video frames if multimodal recordings exist);
   - Cross-checks against `gh issue list --state open` and open PRs to deduplicate, excludes known
     manual user clicks/actions, files structured GitHub Issues for confirmed new bugs, and advances
     the watermark.

### Playbook D — Multi-Agent Parallel Bake-Off (Hot-Tab Reuse + Isolated Worktrees → Judge & Synthesize)

Use as the **default workflow** for any non-trivial feature, performance optimization, concurrency/state-machine work, UX/interaction problem, or open-ended task without a fixed design doc.

1. **Create one isolated clean clone or `git worktree` per contender (NEVER touch the shared primary checkout!):**
   ```bash
   # macOS / Linux
   gh repo clone "<OWNER/REPO>" "/tmp/bakeoff-<slug>-claude" -- --depth 1 --branch main
   gh repo clone "<OWNER/REPO>" "/tmp/bakeoff-<slug>-codex"  -- --depth 1 --branch main
   gh repo clone "<OWNER/REPO>" "/tmp/bakeoff-<slug>-gemini" -- --depth 1 --branch main
   gh repo clone "<OWNER/REPO>" "/tmp/bakeoff-<slug>-grok"   -- --depth 1 --branch main
   # Create a dedicated branch in each clone: bakeoff/<slug>-<agent>
   ```
   ```powershell
   # Windows (PowerShell 5.1+ — isolated git worktrees under $env:TEMP)
   git worktree add -b "bakeoff/<slug>-claude" (Join-Path $env:TEMP "bakeoff-<slug>-claude") origin/main
   git worktree add -b "bakeoff/<slug>-codex"  (Join-Path $env:TEMP "bakeoff-<slug>-codex")  origin/main
   git worktree add -b "bakeoff/<slug>-gemini" (Join-Path $env:TEMP "bakeoff-<slug>-gemini") origin/main
   git worktree add -b "bakeoff/<slug>-grok"   (Join-Path $env:TEMP "bakeoff-<slug>-grok")   origin/main
   ```
   (For the host contender, use an isolated worktree session so it gets its own clean checkout automatically.)
2. **Dispatch EVERY contender directly into its LIVE HOT TAB (iTerm2 on macOS / WezTerm on Windows) via `roundtable_helper.py send` (NEVER cold-spawn headless `codex exec` / `claude -p` / `grok -p` when a hot tab exists!):**
   - Each live hot tab already holds the warm project history (architecture mental model, prior PR pitfalls, original reference specs) and maximizes Prompt Cache reuse.
   - Give every hot tab the **EXACT same problem statement, hard constraints, and verification command**, PLUS its **own exclusive target directory** (`/tmp/bakeoff-<slug>-<agent>` on macOS or `$env:TEMP\bakeoff-<slug>-<agent>` on Windows), explicitly instructing:
     - **Edit, build, test, and commit ONLY inside its assigned Bake-Off directory** (NEVER modify the shared primary repo!).
     - Use your own background subagent if helpful, keep your main tab responsive, pass full tests/build with 0 warnings, and leave a clean commit on `bakeoff/<slug>-<agent>`.
   - If the user explicitly opted into full-autonomy mode (`-AllowDangerousPermissions` or the opt-in flags in Section 3), contenders run unattended inside their isolated worktrees; otherwise standard CLI approval prompts apply.
3. **Objective scorecard + Cross-Agent Judging (in the SAME hot tabs!):**
   - Collect hard metrics for every contender: build/test pass rate, warnings, diff size (`git diff --stat origin/main...HEAD`), complexity, and (where relevant) benchmark latency/throughput or offscreen visual checks.
   - Ask all 4 hot tabs to read **all competing diffs** (`git -C <bakeoff-dir> diff origin/main...HEAD`) and rank them on:
     1. **Architectural elegance & simplicity** (smallest state surface, fewest race conditions)
     2. **Correctness & edge-case safety** (zero P0/P1 flaws)
     3. **Measured performance / UX quality**
     4. **Standout ideas or tests worth harvesting from non-winning branches**
4. **Pick ONE winner + harvest best-of-breed gems + clean up:**
   - Open the PR from the **single winning architecture** (synthesizing runners-up's best edge-case guards & regression tests into the winning branch — NEVER line-by-line merge conflicting PRs).
   - Run one fast Round-2 adversarial delta review in the hot tabs on the final winning commit, squash-merge to `main`, and remove all temporary Bake-Off clones/worktrees and `bakeoff/<slug>-*` branches cleanly.

---

## 5. Operational Guardrails & Known Pitfalls

- **Strict read-only peers on primary checkouts:** Reviewers in shared local clones must NEVER edit
  files, switch branches, or run destructive git commands. All edits happen in isolated child
  worktree sessions.
- **No cross-session tab stomping or bare-shell injection:** Always verify exact repository real path
  (`--cwd` on WezTerm) and tab role (`--role hot` vs `bakeoff`) before sending or restarting. Never
  assume "first claude tab" belongs to your task when multiple projects are open, never send prompts
  into a pane that exited to a bare shell (`PS ...>`, `C:\...>`, `user@host:...$`), and never guess
  across multiple live WezTerm GUI sockets.
- **Safe CLI permissions & explicit authorization:** Keep default CLI permissions unless the user
  explicitly opts in to bypass flags (`-AllowDangerousPermissions` / `--allow-dangerous-permissions`),
  and require explicit `-ConfirmRestart` before terminating any managed tabs.
- **Exact parent-session selection (never resume subagents):** Always pass `--cwd` to
  `latest-session` / `read-jsonl` when multiple repos exist; `roundtable_helper.py` excludes Claude
  `agent-*.jsonl` / sidechain records, Codex subagent `session_meta`, and Gemini/Grok subagents so
  `--resume` never attaches to a child subagent or another repository.
- **Multiline paste into Codex & Windows WezTerm TUIs:** Codex v0.180+ sometimes keeps pasted
  multiline prompts in the composer buffer until an explicit CR arrives; `roundtable_helper.py send`
  delivers UTF-8 multiline text via Bracketed Paste (`it2` Gemini wrapping or WezTerm native
  `send-text`) followed by a settle delay and standalone `\r` (`--no-paste` on WezTerm), and checking
  `screen` confirms `Working (...)` started.
- **Gemini CLI `!` shell-mode & untrusted-flag taint traps:** Never send raw multiline prompts to
  Gemini CLI without Bracketed Paste (`roundtable_helper.py send` handles this automatically) — raw
  `\n` clears the composer buffer and lets a subsequent `!` (such as `!12345`) toggle shell mode and
  execute prompt text as a shell command. Also never ask Gemini to `read_file` an external prompt
  file; always inline via `roundtable_helper.py send --message-file` AND launch Gemini with
  `--include-directories` covering your worktree/temp roots when using YOLO mode.
- **Do not trust terminal viewport for long reports:** TUI status bars, line wrapping, and user
  scrolling (`New activity · ↓ Back to bottom`) truncate `it2 session read` / `wezterm cli get-text`.
  Always use `read-jsonl` for full structured synthesis.
- **No echo-chamber anchoring or ungrounded approvals:** Never leak moderator recommendations into
  Round-1 Red-Team prompts or author narratives into Playbook B diffs, and never count an approval on
  a deleted/rerouted/retuned config or policy change without Chesterton's Fence `git log -S` /
  `git blame` output (SHA or explicit `no hits`).
- **Truthful attribution & stop after 2 rounds:** Cap debates at 2 rounds per topic unless brand-new
  empirical evidence appears. Surface genuine user-level trade-offs cleanly instead of looping.
