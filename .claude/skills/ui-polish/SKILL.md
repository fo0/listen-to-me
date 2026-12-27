---
name: ui-polish
description: "Rounds off the app's existing UI for maximum comfort: uses it like a user, picks the UX/UI improvements that make the most difference and builds them without a question, up to an open PR. Use on /ui-polish, 'UI polish', 'improve the UX', 'schau mal, ob du die UI noch besser abrunden kannst', 'UX/UI max Komfort'. Merges only when the user says merge. For a new view or a revamp: ui-mockup."
argument-hint: "[focus] [merge]"
disallowed-tools: AskUserQuestion
metadata:
  origin: claude-code-optimizer
---

# UI Polish — the existing UI rounded off

**The order: see how the UI can be rounded off even better — UX and UI improvements for maximum comfort — and build them.** The search is open on purpose, no checklist and no quota: judge as someone who uses this app every day, and decide yourself.

## When to Use

- `/ui-polish`, "UI polish", "improve the UX", "schau mal, ob du die UI noch besser abrunden kannst", "UX/UI max Komfort".
- A focus narrows it: `/ui-polish settings`, `/ui-polish phone layout`.
- `merge`, said as an order in the call, adds the merge: `/ui-polish merge`.

## Scope Boundaries

**Owns:** the comfort and finish of the screens that exist, from the first look to the open PR.
**Does not own:** a new view, dialog or theme and any revamp (`ui-mockup`), the hunt for functional bugs (`bug-roundtrip`), small wins to pick from (`lhf`), the way to the PR (`issue-roundtrip`), an improvement that keeps failing (`stuck`).

## Look

1. **Where:** the focus. Without one, the whole app, the most used screens first — on a branch whose diff touches the UI, the screens it touches before all others.
2. **Use the running app** the way `bug-roundtrip` → _Part 1_ 2 runs it, with the tasks its users have, wide and at phone width. A screen that cannot run here is judged from its code and named in the report.
3. **What counts is comfort:** fewer steps, nothing to guess, no waiting without a sign, nothing that looks half done. The _UI rules_ in `ui-mockup` bind every change; an existing screen that breaks one is a candidate like any other, weighed by the comfort it brings, never a list to work off.

## Build

`issue-roundtrip` → _From the pick to the PR_, with its part _Without a list_. On top of it:

1. **With the app's own components.** What an improvement needs behind the UI comes with it, as long as that is `contained` too.
2. **Before and after screenshots** of every changed screen, per `ui-mockup` → _UI rules_.

## Report

Tables, in this order: **Improvements** — `| # | Screen | What is better now | Status | Commit |`, `Status` as in `issue-roundtrip` → _Report_, above it the PR as a link with its check state · **Left out**, with reason and recommendation · **Not seen running**, with reason.
