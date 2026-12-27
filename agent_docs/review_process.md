# Review Process

This file defines the review process the `basic-review` skill executes. It runs on request — `/basic-review` or an explicit user request — and, without one, where the orca contract makes it due: once per milestone and once over an objective run's combined diff (`.claude/skills/orca/SKILL.md`, contract 13), never per package. In plain mode (`/orca off`) only on request. The done-skill never triggers it (CLAUDE.md → Workflow Triggers).

## Core Rules

1. **Run it in full once invoked** — all categories below, no cherry-picking. Scope (diff / full-read / large-scale) is chosen per _Review Scope_, coverage is not.
2. **A review that has started blocks the commit until it is finished** — every P0 finding fixed, every P1 fixed or explicitly deferred to `BACKLOG.md` with reasoning (_Commit Gate_). A package commit in orchestrator mode is the exception: it waits for its milestone's review.
3. **Deterministic checks run first** — the syntax check + Qt smoke test catch what they catch. The review covers what tools cannot (this project has no linter/typechecker).
4. **Fix, don't list** — when a finding is actionable, fix it immediately. Don't just document it.
5. **Re-review after fixes** — if fixes touched code, re-run automated checks and re-review affected categories only.

## Severity Definitions

Severity is based on impact, not category:

| Severity              | Definition                                                                           | Examples                                                                                                                             |
| --------------------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| **P0 — Critical**     | Can cause data loss, security breach, or a hard crash of a must-never-crash tray app | Unhandled exception on the Qt main thread, cross-thread Qt access from a worker, clipboard/history data loss, secret leaked to logs  |
| **P1 — Important**    | Functionally incorrect, poor UX, or fast-growing tech debt                           | Wrong CUDA/CPU fallback logic, missing edge case (empty audio, no mic), race on shared recorder/transcriber state, deprecated Qt API |
| **P2 — Nice-to-have** | Code smells, minor perf, style                                                       | Duplicated code, magic numbers, an over-long method, a heavy import that could be lazier                                             |

## Workflow

```
Implement → Run automated checks → Fix failures →
Code Review (all categories) → Fix P0/P1 → Re-check if needed →
Regression & Complexity QA →
Unresolved findings → BACKLOG.md →
Learnings/context → MEMORY.md / SCRATCHPAD.md →
UI Review (if UI changed) →
Commit
```

In orchestrator mode a package runs its scoped checks and commits; this workflow runs at its milestone (`.claude/skills/orca/SKILL.md`, contract 13).

### Error Recovery

- **Automated checks fail and fix is unclear:** Document the failure, inform the user, do NOT commit. Suggest possible causes.
- **Review finds issue outside current scope:** Log to BACKLOG.md with context, do not fix unless trivial.
- **Circular fix loop (fix breaks something else):** After 2nd iteration → inform user. After 3rd → invoke `.claude/skills/stuck/SKILL.md` — the 4th attempt without user input is forbidden.

## Automated Checks

Python has **no linter, formatter or type checker** here; Prettier formats Markdown only. Run the same checks CI runs, in the order of `CLAUDE.md` → _Commands_:

```bash
pip install -e .                                    # dependencies current
npx --yes prettier@3.9.6 --check "**/*.md"          # only when Markdown changed — matches docs-format.yml
python -m compileall -q src scripts                 # syntax check every source file
QT_QPA_PLATFORM=offscreen PYTHONPATH=src \
  python -c "import sys; from listen_to_me.selftest import gui_smoke; sys.exit(gui_smoke())"   # headless Qt UI smoke
# Full packaging self-test (only when all runtime deps are installed):
python -m listen_to_me --selftest
```

Do NOT add ruff/black/mypy/pytest to make a check pass — that is a tooling change requiring user approval.

### Test execution constraints (autonomy + zero-cost)

Apps in this workspace are built and verified by AI agents end-to-end. Any tests must be:

- **Agent-runnable without setup** — no real microphone, no GPU, no credentials, no interactive login.
- **Zero-cost** — no real API calls (paid LLMs, GitHub), no Whisper model downloads in the default check path.
- **Deterministic** — fake clocks/random; mock `sounddevice`, `pynput`, `requests`, `faster_whisper` at the boundary.
- **Self-contained** — runnable on every change as part of the standard checks (extend `selftest.py`'s Qt-free logic where possible).
- **Fast** — budget: a CI job ≤ ~5 min, a pull-request run ≤ ~10 min, judged on the median of its recent green runs as the run history reports them — never by starting a run to measure. The runner uses every core it gets (an explicit worker count where its default leaves cores idle — a runner that keeps one core back runs one worker on a 2-vCPU machine), and a test pays no cost it does not assert: no real wait, no production-strength hash or backoff — a seam instead. Over budget: name the dominant step and its cause and fix it there; a faster test keeps every case and assertion, and a new job cut (sharding) renames the checks a merge rule reads, so the owner decides it. **Never by checking less:** no test skipped, deselected or deleted, no stage dropped, no timeout lowered.

Real-service smoke/E2E tests only on explicit user request, never as a default automated check.

**Tests grow by cases, not by files** (owner's rule):

- **Look first.** The test that already covers the unit gets the new case: a row in its table, an assertion where the setup is the same. A new test file is for a unit that has none; a unit is a source file, not a single function.
- **One level per behavior** — the cheapest one that fails when the behavior breaks, never the same assertion again one level up.
- **No mock of this repo's own modules.** The fake sits at the external boundary behind them; where no seam lets it in, the change adds the smallest one. A test file that already mocks one keeps that mock: the new case goes in there and adds no further one.

They bind the tests a change adds or edits. Existing tests are not rewritten on the side.

## Review Scope

### Default: Diff-based review

- Review is based on changed files (diff): the uncommitted changes and what the branch has committed since its base — at a milestone, since the last reviewed one.
- Only changed and directly affected files are read.

### Full-read review (when needed)

- New files are always read completely.
- Threading-sensitive changes (`app.py`, workers, `transcriber.py`, `hotkeys.py`, `integrations.py`): also check the callers/callees for main-thread vs worker-thread correctness.
- Security-relevant changes (`injector.py`, `assistant.py`, `updater.py`, `config.py`): also check adjacent files.
- On explicit user request.

### Large-scale changes (>30 changed files)

- Group by change type (refactoring, feature, config etc.).
- P0 categories for all files.
- P1/P2 only for feature-relevant files, rest by sampling.

## Review Categories

Ordered by priority.

### P0 — Critical (always fix immediately)

| #   | Category                | What to check                                                                                                                                                                                                                                                                                          |
| --- | ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | **Security**            | Command/shell injection, unsafe `subprocess`, secrets in logs/commits, unsafe deserialization, untrusted input to the injector, updater download/verify integrity                                                                                                                                      |
| 2   | **Bugs & Logic Errors** | **Cross-thread Qt access from a worker thread** (must go through `App.post`), unhandled exception reaching the Qt main loop, null/None deref, race conditions on `Recorder`/`Transcriber`/`Hotkeys` shared state, wrong CUDA↔CPU fallback, unclosed audio stream, deadlock between `_lock`/`_use_lock` |

### P1 — Important (fix by default, defer only if disproportionate effort)

| #   | Category                    | What to check                                                                                                                                                                              |
| --- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 3   | **Edge Cases**              | Empty/too-short audio, no microphone, no GPU, no network (assistant/updater), clipboard access denied, missed hotkey release (hold mode), multi-monitor overlay placement, non-ASCII paths |
| 4   | **Typing & Type Safety**    | Correct type hints, `X \| None` handled, no silent `Any`, config value types match `DEFAULTS`                                                                                              |
| 5   | **Modern Coding Standards** | Idiomatic PySide6/Qt, no deprecated Qt APIs, `from __future__ import annotations` present, lazy heavy imports preserved, Qt-free modules stay Qt-free, DRY/KISS/SRP                        |

### P2 — Contextual (review when relevant, defer freely)

| #   | Category                          | What to check                                                                                                                                                                              |
| --- | --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 6   | **Code Smells**                   | Duplicated code, dead code, god methods (watch `settings_ui.py`/`app.py`), long parameter lists, magic numbers. New code in an oversized file is _Growth_ below: fixed now, never deferred |
| 7   | **Performance**                   | Redundant FFT/level work while overlay hidden, O(n²) buffer snapshots on long recordings, unnecessary model reloads, blocking work on the main thread                                      |
| 8   | **Readability & Maintainability** | Clear naming, docstrings explaining _why_, consistent style, logical organization                                                                                                          |

## Pre-Report Gate

The category tables decide _what_ is worth looking for. This gate decides what is worth **reporting** — and it applies to every finding, in every category, P0 included.

A review whose findings are half taste and half guesswork is worse than no review: the reader stops trusting the table, and the two real defects in it are read as fast as the eleven opinions. So each candidate finding answers all four questions before it gets a row. **Any "no" or "not sure" drops it, or downgrades it one severity.**

| #   | Question                                                                           | Why it disqualifies                                                                                                                                               |
| --- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | **Can I name file and line?**                                                      | A finding that cannot be located cannot be acted on. "Somewhere in the overlay code" is a hunch with a category attached                                          |
| 2   | **Can I state the concrete failure — this input, this state, this wrong outcome?** | If the trigger cannot be named, the pattern was matched, not the code. This is the question that separates a bug from a resemblance to one                        |
| 3   | **Did I read the surrounding context — callers, imports, the selftest checks?**    | Most apparent defects are already handled one frame up or made impossible by a guard. Reporting without looking spends the author's time to save the reviewer's   |
| 4   | **Is it in the diff?**                                                             | Findings in untouched code are out of scope — **except at P0**, which is reported wherever it is found. Everything else goes to `BACKLOG.md` instead of the table |

Two more rules that keep the table readable:

- **Confidence floor: report at ~80% or better.** Below that, either look until you are above it or leave it out. A maybe-finding costs a real investigation and returns nothing.
- **Consolidate by cause, not by occurrence.** Twelve call sites missing the same guard are **one** finding with a count and one representative location — never twelve rows. Twelve rows hide the single fix behind twelve decisions.

Taste is not a finding. A different-but-equivalent way to write something is only reportable when it violates a convention this project has actually written down (`CLAUDE.md` → _Coding Conventions_, `agent_docs/coding_conventions.md`); otherwise it is the reviewer's preference wearing a severity.

**The gate is reported, not silent.** The summary line names how many candidates it dropped — that number is the evidence the filter ran, and a review that drops nothing across a large diff is a filter that was skipped, not a clean diff.

## Review Execution

1. **Re-read every changed file** with the Read tool — completely, not from memory. New files in full.
2. Evaluate each file against all categories (P0 first, then P1, then P2 where relevant).
3. **Run every candidate finding through the Pre-Report Gate** — before fixing anything. A finding that does not survive it is not worth a fix either, and fixing first is how the gate gets skipped in practice.
4. Fix findings inline where possible.
5. Write the results — the return of a delegated review; the user gets them only for a review they asked for or a finding left to them (`CLAUDE.md → Reporting to the user`):

```
### Code Review Results

| # | Category | Sev | Status | Finding | Action |
|---|----------|-----|--------|---------|--------|
| 1 | Bugs & Logic | P0 | ⚠️ Fixed | Worker touched tray directly | Routed through App.post |
| 2 | Security | P0 | ✅ Pass | — | — |
| 3 | Edge Cases | P1 | ✅ Pass | — | — |

Summary: X categories checked | Y fixed | Z deferred → Backlog | N dropped at the Pre-Report Gate
```

**Status:** ✅ Pass | ⚠️ Fixed | ❌ Blocked (needs user input) | 💡 Deferred → Backlog

## Fixing Rules

| Severity    | Action                                                                                           |
| ----------- | ------------------------------------------------------------------------------------------------ |
| P0 findings | Fix immediately, always                                                                          |
| P1 findings | Fix by default. Defer only if effort is clearly disproportionate — document reasoning in Backlog |
| P2 findings | Fix if trivial (<5 min). Otherwise defer to Backlog                                              |

Every backlog entry follows `agent_docs/backlog_process.md`. In a public repo an open security hole gets none (its _Rules_ 8): it goes into the review's return and to the user in the chat, and the _Commit Gate_ counts that as logged.

A fix that grows into restructuring is a refactoring — `agent_docs/refactoring_guidelines.md` says when one happens and how.

## Regression & Complexity QA

After all review fixes are applied, re-read the full implementation one more time:

| Check                      | What to look for                                                                                                                                                                                                                                                                   |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Regressions**            | Did a fix break existing behavior? Changed return values, removed fallbacks, altered state transitions?                                                                                                                                                                            |
| **Unnecessary complexity** | Did the implementation add indirection or branching that isn't needed?                                                                                                                                                                                                             |
| **Consistency**            | Do the changes fit the surrounding code only where it keeps the documented rules and the owner's latest request (threading, lazy imports, config access)? A pattern that breaks them is a finding, never one to match.                                                             |
| **Growth**                 | Did the diff put new code into a file that is now past `Max file length`, a new test beside one that covers the unit, or a new mock of an own module? Fixed in this change, never a backlog entry (`agent_docs/refactoring_guidelines.md → Growth`, _Test execution constraints_). |

Rules:

- Re-read every changed file again (not from memory).
- If this pass finds issues, fix them and re-run automated checks. Do NOT loop more than once.
- A _Growth_ find in code that is already committed: move the new code into a file of its own in one more commit, re-run the checks and re-read that move. Nothing else is reopened.

## UI Review (only when UI code changed)

**The owner's rules first.** Where `.claude/skills/ui-mockup/SKILL.md` exists, its _UI rules_ are the house decisions every changed screen is checked against, one rule at a time; a violation is at least P1, and so is a doc the change contradicts without correcting it, or an Accepted ADR it contradicts that no owner request in chat superseded — the fix keeps the ADR and proposes the superseding one (`agent_docs/adr_template.md → Lifecycle`). **Then two axes, in this order:** **accessibility**, which adds no visible prose — the detail goes into accessible names and tooltips, visible text never grows for it — then **responsiveness**. Apply current standards for both; findings take the severity the definitions above give them (an unreachable control is a bug, not a nit). An existing screen is precedent only where it keeps the house rules; one that breaks them is a finding, never a pattern to match.

This app's own checks on every changed view:

- **Threading:** any Qt object touched only on the main thread? Worker → `App.post`/`App.notify`?
- **Light/dark theme:** does it render in both palettes (`theme.py` follows the OS)?
- **Focus:** overlay/bubble windows must not steal keyboard focus (`WindowDoesNotAcceptFocus` / `WA_ShowWithoutActivating`).
- **Tooltips:** every new option has one.
- **Headless:** does `gui_smoke` still construct the UI without error?

## Subagent Delegation

**Delegation is the default for work that waits long, reads raw material in bulk or implements across files** — orchestrator mode is on from session start (`CLAUDE.md → Subagents`, contract in `.claude/skills/orca/SKILL.md`), so that work goes to subagents at width 5, while short units stay with the orchestrator (the skill's contract, item 1). Where the surface allows it, **run them asynchronously and keep working** — spawn-and-block gives up most of the benefit — and step in when one goes off track or is missing context it cannot discover.

**The review itself is delegated, and to a different agent than wrote the code.** A fresh-context reviewer reads the diff without holding the author's intent, which is why it finds what self-critique does not; the author re-reading its own work verifies what it meant, not what it wrote. Where a change can fail in more than one way, seat _distinct_ lenses from the roster (`architect`, `domain`, `security`, `docs`) rather than a second reviewer with the same one — agreement between identical lenses is not evidence of correctness. The orchestrator still owns the process: it reads the returned diffs, decides what the findings mean, and holds the commit gate.

**The role carries the lens.** The roster and the seat criterion per role are canonical in `CLAUDE.md → Subagents` (every brief names its role, so the vocabulary is closed there); this table says what each lens looks at. A role is _how the assignment is framed_, not a separate mechanism: it goes to the seat its weight calls for, whose brief names the lens, the standard it answers to, and what its return must contain:

| Role          | Lens it applies                                                                         |
| ------------- | --------------------------------------------------------------------------------------- |
| `architect`   | Structural fit, boundaries, what this makes hard later                                  |
| `implementer` | The change itself, in this repo's idiom                                                 |
| `reviewer`    | Correctness of the diff, against a fresh reading — a different agent than the author    |
| `domain`      | Whether this matches how the subject actually works                                     |
| `product`     | Is this what was asked, is the scope right, what is "done"                              |
| `docs`        | What a reader needs that the diff does not say                                          |
| `security`    | Trust boundaries, untrusted input, secrets → `.claude/skills/basic-sec-review/SKILL.md` |

Roles are lenses, not a standing panel: a typo fix needs `implementer` and `reviewer`, a new integration may need five. Repo-local roles go in `.claude/agents/*.md` only for a role _this_ repo seats often enough to be worth a file, and only fixed at the `model:` and `effort:` of one of the seats there; role-framed assignments cover the rest and cannot drift out of date.

**The seat carries model and effort.** The `subagent_type` is one of the seats in `.claude/agents/` — `opus-high`, `opus-xhigh`, `opus-max`, or `opus-medium` to watch a pipeline or collect raw data — and each seat's `description` says which work it takes; the policy behind them (floor, exception, the types that never run) is the skill's contract, item 4.

## Subagent Selection Rules

- **Classify before every spawn, in doubt `opus-high`** — each seat's description names the work it takes. A plan before non-trivial implementation is `opus-xhigh` work, and its packages then go to the seats their own weight calls for; a short unit among them stays with the orchestrator (the skill's contract, item 1). Carrying the whole plan out in the main thread is plain behavior, for `/orca off` only.
- **Parallelize independent work** — multiple Agent calls in one message when no dependencies exist.
- **In orchestrator mode, raw material in bulk is task work.** Long logs, transcripts or many files go to a subagent; a short search, a known file read for a short unit (the skill's contract, item 1) and the _verification_ reads — `git status`, `git diff`, reading a returned change — are the orchestrator's own. `/orca off` restores plain behavior.
- **Pass full context** — subagents have no conversation history. Include the goal, file paths, line numbers, the known facts, what was already tried, and the return format (the skill's contract, item 7).
- **Trust but verify** — a subagent's summary describes intent, not necessarily the actual change. Inspect diffs after write-capable subagents finish.

The main agent retains responsibility for the review process itself.

## Commit Gate

Only commit when:

- [ ] Automated checks pass (Prettier when Markdown changed, `compileall`, Qt smoke)
- [ ] All P0 findings are fixed, unless the user explicitly overrides one; P1 fixed or explicitly deferred with reasoning
- [ ] Deferred findings are logged in BACKLOG.md
- [ ] Learnings/context captured in MEMORY.md or SCRATCHPAD.md (if applicable)
- [ ] Documentation updated if needed (CLAUDE.md / README.md / docs/guide/ / config table)
- [ ] Commit message follows project's Git Conventions (imperative subject)
- [ ] UI review done (if UI changed)

Exception: a package commit in orchestrator mode needs only its scoped checks green; the rest of this list runs at its milestone, before anything of it goes into a push that runs CI other than a stop's (`.claude/skills/orca/SKILL.md`, contracts 11 and 13).

<!-- Generated by claude-code-optimizer v1.111.0 -->
