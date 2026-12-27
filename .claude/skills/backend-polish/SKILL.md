---
name: backend-polish
description: "Rounds off the app's existing backend for maximum reliability and comfort: runs it, picks the improvements that make the most difference to the UI, the API's clients and whoever operates it, and builds them without a question, up to an open PR. Use on /backend-polish, 'backend polish', 'round off the backend', 'schau mal, ob du das Backend noch besser abrunden kannst'. Merges only when the user says merge."
argument-hint: "[focus] [merge]"
disallowed-tools: AskUserQuestion
metadata:
  origin: claude-code-optimizer
---

# Backend Polish — the existing backend rounded off

**The order: see how the backend can be rounded off even better — maximum reliability and comfort for everyone who depends on it — and build it.** That is the UI and the API's clients, whoever operates it and whoever changes it next. The search is open on purpose, no checklist and no quota: judge as someone who relies on this backend every day and is called when it fails, and decide yourself.

## When to Use

- `/backend-polish`, "backend polish", "round off the backend", "schau mal, ob du das Backend noch besser abrunden kannst".
- A focus narrows it: `/backend-polish import job`, `/backend-polish error messages`.
- `merge`, said as an order in the call, adds the merge: `/backend-polish merge`.

## Scope Boundaries

**Owns:** the reliability, speed and clarity of the server, service or CLI code that exists, from the first look to the open PR.
**Does not own:** the hunt for functional bugs (`bug-roundtrip`), vulnerabilities (`security-roundtrip`), small wins to pick from (`lhf`), the way to the PR (`issue-roundtrip`), an improvement that keeps failing (`stuck`), and the screens themselves.

## Look

1. **Where:** the focus. Without one, the whole backend, the most used paths first — on a branch whose diff touches backend code, the parts it touches before all others.
2. **Use the running backend** the way `bug-roundtrip` → _Part 1_ 2 runs it: call what the app calls, read answers, logs and timings, and see what happens when something it relies on is slow, gone or wrong. A part that cannot run here is judged from its code and named in the report.
3. **What counts:** it copes where it can, says clearly what went wrong where it cannot, keeps nobody waiting without need, and holds no trap for the next change.

## Build

`issue-roundtrip` → _From the pick to the PR_, with its part _Without a list_. On top of it:

1. **Every improvement has its proof:** a gain in speed its number before and after, measured the same way; a failure path provoked once; a changed behavior a test, where the project has tests. The test that already covers the unit gets it as a new case. A gain or a failure path that cannot be proven here is not built: it goes to **Left out** with that reason.
2. **A migration that rewrites or removes stored data is `invasive`.** An additive one, such as an index, is not, and the PR names it.

## Report

Tables, in this order: **Improvements** — `| # | Where | What is better now | Proof | Status | Commit |`, `Status` as in `issue-roundtrip` → _Report_, above it the PR as a link with its check state · **Left out**, with reason and recommendation · **Not run**, with reason.
