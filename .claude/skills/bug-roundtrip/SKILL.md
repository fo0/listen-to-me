---
name: bug-roundtrip
description: "Runs the app's essential and most used flows end to end like a user, lists the functional bugs it finds and fixes them up to an open PR. Use on /bug-roundtrip, 'bug roundtrip', 'find and fix the bugs in the app', 'do the core flows work'. Default: the bug list, then a stop for the user's pick. `/bug-roundtrip auto`: fixes only critical and high bugs without asking; medium bugs go to the report. Merges only when the user says merge."
argument-hint: "[findings|auto] [focus] [merge]"
metadata:
  origin: claude-code-optimizer
---

# Bug Roundtrip — core flows run end to end, bugs found and fixed

The goal: the app's essential functions, and the ones used most, work from start to end without an error. Not completeness, not cosmetics.

## When to Use

- `/bug-roundtrip`, "bug roundtrip", "find and fix the bugs in the app", "does the app actually work".
- `/bug-roundtrip auto` — the user wants it done without a stop in between.
- A focus narrows the flows: `/bug-roundtrip login and checkout`, `/bug-roundtrip auto checkout`.
- `merge`, said as an order in the call or the pick, adds the merge: `/bug-roundtrip auto merge`.

## Scope Boundaries

**Owns:** finding functional bugs by running the core flows, the bug list, and fixing the bugs in scope.
**Does not own:** reviewing a diff's code (`basic-review`), the vulnerability audit (`basic-sec-review`), the push (`done`), the PR (`pr`), a fix that keeps failing (`stuck`).

## Modes

A first word `findings` or `auto` picks the mode; the rest, or the whole argument without a mode word, is the focus, an ordered `merge` aside. No focus: all core flows.

| Mode                                   | Runs                               | Fixes                                                                              |
| -------------------------------------- | ---------------------------------- | ---------------------------------------------------------------------------------- |
| `findings` — the default, no mode word | part 1, then stops on the bug list | the bugs the user picks                                                            |
| `auto`                                 | part 1 and part 2 without asking   | **critical and high only**; medium bugs go to the report and `BACKLOG.md`, unfixed |

- **`auto` assumes instead of asking** — the most likely reading, named in the report. A step that cannot be undone (deleting data, a migration on real data, anything outside the repo) is skipped and reported, never run (CLAUDE.md → _Autonomy_).
- **Unattended** (`$CLAUDE_CODE_REMOTE=true` or a routine — CLAUDE.md → _Autonomy_): `findings` ends after part 1 with the list in the report and every bug in `BACKLOG.md`, no question. `auto` runs as above.

## Severity

A closed vocabulary — the list, the `auto` cut and the report index into it. Graded by what the bug does to a core flow:

| Severity     | Means                                                                                  |
| ------------ | -------------------------------------------------------------------------------------- |
| **critical** | a core flow cannot be finished, or it crashes, loses data or corrupts state            |
| **high**     | a core flow finishes with a wrong result, or breaks on an obvious edge case of its own |
| **medium**   | a functional bug a user can work around, or one in a flow that is not a core flow      |

## Part 1 — find

1. **Core flows: the essential functions and the most used ones.** Derive them from README, docs, routes and entry points, the UI and the existing tests; what every session passes through counts as most used, and so does what usage data the session can read shows. Usually 5 to 10, ordered by what matters most to a user. The report names the list, where each flow came from, and which of the two it is.
2. **Run the app for real** with the project's own commands (CLAUDE.md → _Commands_), against a local, dev or test environment — never production data. Drive each flow end to end as a user would: UI, API or CLI, whichever the project is. Reading code is not a check.
3. **Per flow:** the normal path and its obvious edge cases — empty input, invalid data, cancel, running it twice, a missing permission. Watch logs, console and network responses while it runs.
4. **Only functional bugs:** a crash, a wrong result, data loss, a blocked flow, a broken state. Cosmetics, style and refactoring wishes stay off the list.

A flow that cannot run here — a missing secret, an external service — is `not checked` with its reason, never `ok`.

**Bug list**, IDs `B1`, `B2`, …:

| ID | Core flow | Severity | Steps to reproduce | Expected | Actual | Suspected cause (file:line) | Recommendation |

**Recommendation:** `fix` or `defer`, with a reason of a few words (CLAUDE.md → _Chat Layout_); in `auto` the column follows the cut.

**Coverage**, one row per core flow: `ok` · `bugs` · `not checked (reason)` — `ok` only for a flow that ran in this session.

In `findings` mode the turn ends here, on the question table (CLAUDE.md → _Chat Layout_): which bugs part 2 fixes.

## Part 2 — fix

1. **Branch** per `issue-roundtrip` → _From the pick to the PR_ 1, never the default branch. Bugs by severity, critical first.
2. **Fix the cause, not the symptom**, the way the repo solves comparable spots. No new feature, no rework beyond the fix and the smallest seam its test needs, no weakened or deleted test, no special case for the test.
3. **A regression test per fix**, in the style of the existing tests, where the project has tests. The test that already covers the unit gets it as a new case.
4. **One commit per bug**, in the repo's commit format, with the bug ID in the message. Each bug is one package; when checks and the review run is `.claude/skills/orca/SKILL.md`, contract 13.
5. **Re-run the affected flow after each fix, and all core flows once at the end**, so no fix broke another. Repeat until no bug in scope is open; the same bug failing three times goes to `stuck`, step 4b, without a question.

## Rules

- **Ends at the open PR, never deploys.** The pick — in `auto` the call — orders branch, push and PR, and the merge only when the user says so: `issue-roundtrip` → _From the pick to the PR_.
- **Repo rules win** where they and this skill disagree; the report names the conflict. An existing convention violation is named, never cleaned up on the side.
- **A bug an attacker can use is a security hole:** in a public repo `security-roundtrip` → _Public repos_ applies to it, from the issue to the test name, but the merge still needs the user's word; the report recommends it.
- **Every unfixed bug goes to `BACKLOG.md`** per `agent_docs/backlog_process.md` — medium bugs in `auto`, unpicked ones in `findings` — graded there critical P0, high P1, medium P2.

## Report

Tables, in this order: **Coverage** with each flow's final status · **Bugs** — the bug list plus `Status` (`fixed` · `open` · `not reproducible`) and `Commit`, above it the PR as a link with its check state · **Assumptions** · **Not checked**, with reason · **Open risks** · **Convention conflicts** — where repo rules were unclear or overruled this skill. Every status rests on a run from this session (CLAUDE.md → _Autonomy_).
