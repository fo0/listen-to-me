---
name: security-roundtrip
description: "Audits the whole app for vulnerabilities, collects the open security issues, PRs and alerts, lists everything with severity and a recommendation, stops once for the user's pick, then fixes everything picked up to an open PR. Use on /security-roundtrip, 'security roundtrip', 'find and fix the security holes', 'ist die App sicher'. In a public repo the pick includes the merge, elsewhere it merges only when the user says merge. For the current changes alone: basic-sec-review."
argument-hint: "[focus] [merge]"
metadata:
  origin: claude-code-optimizer
---

# Security Roundtrip — the whole app audited, picked once, fixed up to the PR

The goal: every hole is closed, or the user knows it and left it open.

## When to Use

- `/security-roundtrip`, "security roundtrip", "find and fix the security holes", "ist die App sicher".
- A focus narrows the audit: `/security-roundtrip upload`, `/security-roundtrip only alerts`.
- `merge`, said as an order in the call or the pick, adds the merge: `/security-roundtrip merge`. In a public repo the pick already orders it (_Public repos_).

## Scope Boundaries

**Owns:** the security audit of the whole app, the security work already open, the finding list, and fixing what is picked.
**Does not own:** the audit of the current changes (`basic-sec-review`), other issues and PRs (`issue-roundtrip`), dependency updates without an advisory (`pr`), a fix that keeps failing (`stuck`) — and never the rotation of a leaked secret: that is the user's.

## Sources — all three, unless the focus names one

1. **An audit of the whole app** per `basic-sec-review` — its _Coverage_, _Tooling_ and _Rules_, at the full scope this call asks for. Question 4 of the Pre-Report Gate (in the diff) does not apply: the whole app is in scope. Its inline fixing and its backlog step wait for the pick.
2. **The security work already open** — issues and PRs about a vulnerability, a dependency bot's security PRs included, and the repo's Dependabot, code-scanning and secret-scanning alerts (`gh api repos/{owner}/{repo}/dependabot/alerts` and its siblings). A source that refuses the read is `not read`, never clean.
3. **`BACKLOG.md` → `## Open`**, the security rows.

Each finding is confirmed in the code this session: the place, how an attacker reaches it, what they gain. One hole known from several sources is one row. **A live leaked credential is told to the user at once**, before the list.

## Finding list

IDs `S1`, `S2`, …; by severity:

| ID | Source | Finding | Where (file:line) | Sev | Impact | Recommendation |

- **Sev:** `P0`, `P1` or `P2` per `basic-sec-review` → _Severity & Fixing Rules_. **Impact:** `contained` or `invasive` per `issue-roundtrip` → _Judgement_.
- **Recommendation:** `fix` or `skip`, with a reason of a few words. A `P0` is always `fix`; where its fix is `invasive`, the row says what it changes for users.

Under the table two lines. **Coverage:** the OWASP edition, the categories with a verdict, tools `not run`, sources `not read`. **Ends at:** as in `issue-roundtrip` → _Candidate list_, in a public repo the merge (_Public repos_).

The turn ends here, on the question table (CLAUDE.md → _Chat Layout_): which findings to fix — several at once is a valid pick.

**Unattended** (`$CLAUDE_CODE_REMOTE=true` or a routine — CLAUDE.md → _Autonomy_): no question and nothing fixed — the list goes into the report, every finding into `BACKLOG.md`, in a public repo into the report alone.

## After the pick

`issue-roundtrip` → _From the pick to the PR_, `P0` first, and on top of it:

1. **A regression test per fix** that fails without it, where the project has tests. The test that already covers the unit gets it as a new case.
2. **The review runs `basic-sec-review` on the branch**, by an agent that wrote none of the fixes.
3. **A `P0` or `P1` the user leaves open** goes to `BACKLOG.md` with the user named as the deferring party — not in a public repo.

## Public repos

In a public repo (`gh api repos/{owner}/{repo}` → `private`; unknown counts as public) **a hole that is still open is described in the chat alone** — no issue, no `BACKLOG.md` row, no commit or PR text. In every repo a commit and a PR name what was hardened, never how to exploit it. Without `gh`, the repository search of the GitHub MCP tools (`repo:{owner}/{repo}`) returns `private` too.

The rule binds every step this roundtrip calls: an issue opened for the work names only the area, a regression test asserts the safe behavior under a neutral name, and neither a review nor `stuck` writes a row — their brief says so.

The open PR's diff and tests show the hole until the merge. So **where that call reads `private: false`, the pick orders the merge too**, as if the user had said `merge` (`issue-roundtrip` → _From the pick to the PR_ 6). _Ends at_ says so before the pick, and `no merge` in the call or the pick keeps the PR open. Unknown visibility orders no merge. Where _Ends at_ did not name the merge, the pick orders none; with unknown visibility it says that the open PR shows the hole and recommends ordering `merge`.

## Report

Tables, in this order: **Findings** — the list plus `Status` (`PR ready` · `merged` · `open` — picked, not finished, the reason in the row · `not picked`) and `PR` · **Coverage** · **Not checked**, with reason. Every status rests on a tool result from this session (CLAUDE.md → _Autonomy_).
