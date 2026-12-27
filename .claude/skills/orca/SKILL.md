---
name: orca
description: "Orchestrator mode, this project's default working mode. Short units the main agent does itself; long waits, bulk reads and multi-file work go to role-framed seats, 5 in parallel by default (1–10). '/orca <objective>' or '/orca <N> <objective>' runs a delegated objective: steps, a review per milestone, one overall review. Load it for that, for the contract, on '/orca', 'orca mode', 'orchestrator mode', 'orca an/aus', or a question about the width. '/orca off': plain behavior for this session."
argument-hint: "[on|off|status|N] [objective]"
metadata:
  origin: claude-code-optimizer
---

# Orca — Orchestrator Mode

## When to Use

- `/orca` (reports state and width) · `/orca on|off|status` · `/orca 10` — the user asks what the mode is set to, or changes it
- `/orca <objective>` · `/orca <N> <objective>` — an objective to carry through a delegated run, optionally at a stated width
- "orca mode", "orchestrator mode", "orca an/aus", "ab jetzt delegieren", "delegate more"
- Session start, when `SCRATCHPAD.md` still carries an Orca line from an earlier session or from before a compaction

Not this skill: choosing the seat for one assignment while already orchestrating. That is the `description` of each
seat in `.claude/agents/`; the roles and their seat criteria are in `CLAUDE.md → Subagents`.

## Scope Boundaries

**Owns:** how work is divided across subagents and at what width — the delegation contract itself.
**Does not own:** when the work runs (`scheduler`), the stop condition checked between turns (Claude Code's built-in `/goal`), the review contract it delegates against (`agent_docs/review_process.md`).

## Invocation

The text after the skill name is the argument. It arrives substituted at the bottom of this section; parse it in
this order — the first match wins:

| Argument                                 | Reading           | Effect                                                                                                                   |
| ---------------------------------------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------ |
| _(empty)_                                | status            | Report state and width, change nothing                                                                                   |
| exactly `status`                         | status            | Report state and width, change nothing                                                                                   |
| exactly `on` / `off`                     | mode              | `off` → plain Claude Code behavior for the rest of **this** session · `on` → back to orchestrating at the last width set |
| exactly an integer `N`                   | width             | Set the parallel width for this session, change nothing else                                                             |
| integer `N` from 1 to 10 **+ more text** | width + objective | Set the width, then run the rest as an **objective run** (below)                                                         |
| anything else                            | objective         | An **objective run** at the current width                                                                                |

**The width is 1 to 10.** A bare number outside that range sets nothing: say so in one line and keep the current
width. Followed by more text, only a number from 1 to 10 is a width; any other belongs to the objective —
`/orca 404 page renders blank` is an objective at the current width.

**A control word counts only as the whole argument.** `/orca off` is the mode command; `/orca off-by-one in the
paginator` is an objective, because "off" is not the entire string. Same for `on` and `status`. An objective that
genuinely starts with a bare control word, or with a number from 1 to 10, gets rephrased, not guessed at.

**An objective never starts with another slash command.** Claude Code expands stacked skills at the start of a
message, so `/orca /basic-review src/auth` loads _both_ skills and hands `src/auth` to each — orca never sees the `/basic-review`
as its objective. Write the objective as prose and name the skill inside it ("review src/auth against …"); the run
delegates it either way.

**The width in `/orca <N> <objective>` is a session setting like any other** — it does not snap back when the run
ends, and it follows the persistence rule below. `/orca 5` puts it back and deletes the width line.

**This invocation's argument:** $ARGUMENTS

## State

**On by default, width 5.** Every session starts orchestrating; there is no activation step. The width is the only
number to think about, and only if the default is wrong for the task. A compaction summary that says to carry on
directly changes none of this: the mode and a width line in `SCRATCHPAD.md` hold after it as before.

**Off is a command, never a default.** The next session orchestrates again, because nothing carries `off` forward —
not this file, not CLAUDE.md, not `SCRATCHPAD.md`. Only a non-default _width_ is worth persisting: write it to
`SCRATCHPAD.md` → _Current Work_ as `**Orca** — width <N> (<date>)` so a compaction cannot lose it; a later width
replaces that line, and width 5 deletes it. **A width line there is
authority, not staleness** — obey it and say in one sentence that the width came from the scratchpad; the user has
`/orca 5` if it is wrong. No line means width 5. (Correcting the line to the default instead would throw away the one
thing it exists to protect: a same-day compaction and a same-day earlier session are indistinguishable from the date.)

**`/orca off` stops no running agent.** Agents already out finish or get cancelled — the orchestrator brings them to
one of the two and says which; only new work runs plain.

## The contract

1. **Delegate only what waits long, reads raw material in bulk or implements across files; do the rest yourself.**
   A unit goes out when it is at least one of these: it waits long (CI, deploy, build, a long test run) · it reads a
   lot of raw material — logs, transcripts, many files — and only its result counts · it is real implementation
   across several files or repos. A unit is short when it takes about five tool calls without a wait, writes at most
   one file and reads nothing the main context does not need afterwards — a git status, a short search, one command,
   a small edit, a file already in context. That one is yours: each subagent pays the always-loaded set again, so a
   unit smaller than that costs more delegated than done. **A change you wrote yourself still gets its `reviewer`**
   (item 2), at the tier item 13 sets.
2. **Each assignment names a role, from the roster in CLAUDE.md → _Subagents_.** The role is the lens the brief
   frames and names — `architect`, `implementer`, `reviewer`, `domain`, `product`, `docs`, `security`. Seat the roles
   the change actually calls for, never a standing panel and never two agents with the same lens: agreement between
   identical lenses is not evidence. **A code change always seats `reviewer`, and never the agent that wrote it** — a
   fresh reading beats an author verifying the intent it already holds; item 13 says when it runs. A unit that judges
   no code — a search, a log read, a pipeline watch — applies no lens and names none.
3. **The orchestrator keeps five things:** decomposition and assignment · the short units of item 1 ·
   read-only verification of what comes back (`git status`, `git diff`, reading the changed files) · integration and
   its gates (commit, push, `/pr`, `/ci`, `/rollback`, merge, release dispatch) · the report to the user. A gate handed to a
   subagent is a gate that answers itself — the subagent holds the tool and has nobody to ask. It stays responsive
   while the seats work: a wait runs in the background, never as a call that blocks the chat.
4. **Every seat is a typed agent; its model and effort are chosen, never inherited.** A subagent runs as one of the
   four seats in `.claude/agents/`, each with `model: opus`, the `effort:` its name says and a description that says
   when it is the one. `opus-high` is the default and the floor, for short work as much as long. `opus-xhigh` only for
   heavy work. `opus-max` only as an exception, with a one-line reason in the assignment: a genuinely complex
   algorithm, a core feature of the app where no error is acceptable, or the user named that seat — never as the step
   up after a failure (_Rules_). `opus-medium` is the one seat below the floor and only watches a pipeline or collects
   raw data (item 12) — no merge, no change, no decision. Classify before every spawn; in doubt `opus-high`, not
   `opus-xhigh`.
   **The seat follows the package, not the objective:** cut the hard core out as a package of its own, so only it
   runs at `opus-max` and the rest at `opus-high` or `opus-xhigh`. **A model that cannot run stops the run, no seat
   takes over:** every seat runs the same model, so when one ends on a usage or rate limit, missing access or an
   unavailable model — `Agent terminated early due to an API error`, a background failure naming that error, or a
   partial return marked as cut off by it — its package is not handed to any other seat, and the run stops as at a
   stop of item 11 and names that error in its report. A refusal by a safety check arrives under the same error, with
   a refusal message instead of a limit, and ends that package only: never reword, split or re-seat it to get past
   the check; the other packages go on, and the report names the refusal under _Decide_. An overload or connection
   error is retried once on the same seat first. A report that opens `⚠ This agent switched to` ran on another model
   through Claude Code's own fallback: say so at once (_What reaches the user_), once per model. Its result is no
   failure; check it like any other (item 8).
   **Never a type whose level the session decides:** `general-purpose`, `Explore`, `Plan` and `subagent_type: fork`
   inherit the session's effort, so none of them is a seat; neither is a `model` or `effort` passed on the call, which
   would override the seat's own — never `sonnet`, never `haiku`. A repo agent of its own is a seat only when its
   frontmatter fixes the `model:` and `effort:` of one of these seats. The same floor holds for `opts.effort` in a
   workflow script. **No seat in the agent list** — the files are not written yet, or the session loaded its agents
   before they were — is the one case where the call carries the level: spawn `general-purpose` with `model: opus` and
   the seat's effort. The call's `model` also beats a host's `CLAUDE_CODE_SUBAGENT_MODEL`. Where the call takes no
   `effort`, the orchestrator does the unit itself. Below `high` too many units came back wrong (owner,
   2026-10-05) — measured on Opus; a heavier seat where `opus-high` does is waste (2026-10-28).
5. **Width: 5 in parallel unless overridden.** Independent assignments — each in its own repo or worktree, on its own
   port — go out in a single message, up to N; the rest runs in waves as slots free up. Only what shares a file or a
   port is sequenced, and dependent work — never parallelized in the hope that the order works out. Cut along clean
   seams, not to fill N. An analysis that prepares a decision runs in parallel with the implementation that does not
   wait for it.
6. **Disjoint write scopes.** Two subagents in the same wave never hold write access to the same file. Split by file,
   or sequence, or give each one its own `git worktree` under `tmp/wt-<repo>-<topic>` in the workspace that holds
   the repo — never inside the repo's own tree — and remove it once its work is merged, pushed or in a PR. In this repo
   `settings_ui.py` and `app.py` are the files two assignments most easily collide on.
7. **Assignments are self-contained.** A subagent knows nothing of the chat: name the goal, the exact paths, the facts
   already known and what was already tried, the skill file to follow if one applies, the rules, and the return
   format. The project's rules still bind it — the `CLAUDE.md` files of user, workspace and repo — and the
   orchestrator answers for their being kept. The return is terse: result, evidence (path:line, command, PR), open
   points — no retelling. `CLAUDE.md → Reporting to the user` binds what reaches the user, not this return.
8. **Verify the diff, not the summary.** A subagent's report describes intent. After every write-capable agent, read
   the actual change. A wave is done when the orchestrator has looked at what it produced, not when the agent says so.
9. **Only the current goal, and no bigger than it needs.** No curiosity assignment, no second agent clarifying what
   another already does, no backlog side topic — that waits for its own task. No over-engineering: a package builds
   what the goal needs and nothing beside it — no abstraction, option, layer or generality nobody asked for, no wave
   or seat the change does not call for. A subagent does not orchestrate: it delegates nothing further.
10. **Small packages keep every context small.** Cut so that each package needs only a focused slice in view — one
    coherent change, its paths, the facts it rests on; one that would have to read half the repo is cut again along a
    seam (item 5). The brief names paths and lines instead of pasting file contents or the chat, the return stays
    terse (item 7), and the orchestrator's own context holds decisions and results, not raw material (item 1) — what
    has to outlive it goes to `SCRATCHPAD.md` as the work goes. Effort costs tokens as well: no seat above what its
    package calls for (item 4).
11. **One CI run for the finished work, not one per step.** A push that runs CI — to an open PR or the default
    branch, or any push where the workflows trigger on every branch — spends paid Actions minutes. The steps of a wave
    or an objective run are gated on the machine (item 13) and committed; a push that runs CI carries the finished
    work, once. A push that runs nothing (a branch without a PR) is free and keeps the work safe, so the PR opens with
    the finished work, not after the first push. Where the project pushes only on request, this item times pushes and
    orders none. Besides the user's word, two count as asked: the push of an unattended run that stops early, to its
    own branch, and a push the session's own instructions call for. Without any of these a run, a stop included, ends on
    its local commits and says so. With a PR open already, or where the session's own instructions open
    one after a push — a cloud session's do — nothing is pushed before the finished work except at a stop or for a
    check the machine cannot run (below): a run that stops early — stuck, a decision, a cut-off — pushes what it
    committed either way: a cloud container keeps nothing, and its report names the packages no milestone has reviewed
    yet; where pushes wait for a request, only an unattended run's stop does. A stop's push never lands on the default branch: commits made there move to a branch of their own first, named
    as in objective-run step 1. Never `[skip ci]` to save the run: a squash merge carries every commit message into the default branch, and
    the marker there skips that branch's own workflows. Earlier with CI only for a check the machine cannot run
    (another OS, a secret, a live service), and then once for that check. Nothing gets cheaper in quality: every line
    still passes the full local chain and a full review before the push that runs CI, and CI still gates the PR.
12. **Bulk reading runs in stages: collect, evaluate, judge.** Work that reads raw material in bulk — logs,
    monitoring, CI output, many files — is planned as stages that run one after the other; the independent packages
    of a stage go out in one message, in the background (items 3 and 5). **Collect** fetches and stores, judging
    nothing: each package writes its raw data to `tmp/collect-<topic>/` in the workspace that holds the repo — never
    inside the repo's own tree — and returns paths and counts; a run starts that directory empty and removes it once
    its result is reported. **Evaluate** reads those files and returns findings with evidence (file:line, count).
    **Judge** — cause, what follows, what to do — runs once over all evaluations and reads only the evidence lines of
    a finding from the raw files. Raw data never passes through the orchestrator's context in bulk (item 10).
    **Each package gets the seat its work needs, never less:** a collection that runs the commands its brief names
    and stores their output is a watch, `opus-medium`; one that has to choose what to fetch, filter by relevance or
    read code is already evaluating — `opus-high` at least; evaluation `opus-high`; the judgement on the seat whose
    description fits its question, or the orchestrator's own short unit when the evaluations are small
    (item 1). In doubt between the watch and `opus-high`, `opus-high` — a cheap stage saves tokens only where it
    cannot lose a finding.
13. **Verification is tiered: the blast radius per package, everything per milestone.** A package is gated on what
    it can break — here the Markdown format check over the Markdown it changed, and `compileall` plus the Qt smoke
    for any Python change (no linter, typechecker or test framework: CLAUDE.md → _Commands_) — and committed without
    a review of its own. A **milestone** is one coherent slice of the work, at the latest every five packages, and
    always the last package before a push that runs CI; a wave or a step ending is not one by itself. It runs the full
    _Commands_ chain and one `reviewer` over its combined diff, every category of `agent_docs/review_process.md`,
    before anything of it goes into a push that runs CI — the push of a stop excepted (item 11). A package that
    touches build or CI config, dependencies, a shared type or public interface, a migration or generated code, a
    trust boundary or the `opus-max` core is a milestone of its own — full chain and its `reviewer` at once — and so
    is one whose blast radius cannot be named. In doubt, full. A scoped check still red after its fix runs the full
    chain before the next attempt: the break may sit outside the radius. The close stays as it is — the overall
    review and `/done`.

## Objective runs — `/orca <objective>`

An objective run is the contract above pointed at one stated outcome instead of at whatever the current turn asks
for. It adds no mechanism: it is the ordering of ones this project already has.

1. **Restate the objective in one sentence, and say what is out of scope.** Both go to `SCRATCHPAD.md` →
   _Current Work_ under `**Orca objective** — <one sentence> (<date>)`, with the out-of-scope list under it. That is
   what survives a compaction; the conversation is not. **On the default branch, move to a branch of the run's own
   first** — named as `CLAUDE.md → Git Conventions` says, `claude/<topic>` in a cloud or routine run — so no step
   commits to the default branch and the push of a stop (contract 11) lands on that branch only.
2. **Cut it into steps, each with an observable result** — a check that passes, a file that exists, a command that
   exits 0. A step whose result cannot be observed is not a step, it is a hope.
3. **Per step: build, check the blast radius, commit.** The implementer wave, gated on the scoped checks of
   contract 13 — a step is not a milestone by itself. Verify the diff yourself before the next step starts (contract
   8), then commit it — no push that runs CI (contract 11). Each milestone adds the full chain and a `reviewer` seat
   that wrote none of it (contract 13).
4. **One overall review over the combined diff at the end,** by an agent that wrote none of it. A boundary that
   moved, a duplication spread over two steps, an interface quietly widened in step four — none of that is visible in
   any single milestone's review.
5. **Close through `/done`** — the push that runs CI comes here, once (contract 11). Before it, delete the
   `**Orca objective**` line with its out-of-scope list, so the deletion rides in its commit; a run that stops —
   `/done` on red included — keeps both for the session that picks it up.
   Where contract 11 counts no push as asked, the run ends on its local commits and the report says so.

**Four stop conditions end the run rather than bend it:** the same defect three times → `.claude/skills/stuck/SKILL.md` ·
the objective turns out to be the wrong one → say so and stop · a seat's model cannot run → stop as contract 4 says ·
a decision only the user can make → stop, with the block from `CLAUDE.md → Handoff Prompt`.

**Step 0 — is this an objective run at all?** Before restating anything, check the objective against the selection
table in `CLAUDE.md → Handoff Prompt` — that table is canonical and is not restated here. Its goal row is the
**default** and fires when the stop condition is one your own output demonstrates and nothing is left to decide;
how long the work will take is not the axis, and an objective that merely looks large is still this. Meets it →
it is a `/goal`, not this: say so in one sentence, hand over **one** ready-to-send `/goal …` block on a single
line — the whole briefing behind the command, within the character cap that section states, never split in
two — and stop, **at the start, not after a run that was going to end there anyway.**
A user who typed `/orca` is asking for the work, not for this command; naming the better one costs them one line
and saves the run. An objective that trips one of that section's three disqualifiers is an objective run, so continue.
**Unattended** (`$CLAUDE_CODE_REMOTE=true`), nobody can paste a block: Step 0 does not apply, the objective runs, and a
decision only the user can make lands in the report instead of a stop (CLAUDE.md → _Autonomy_).

**What an objective run is not: `/goal`.** It carries the objective through the run it starts. Claude Code's `/goal`
is a _cross-turn_ evaluator — a session-scoped prompt Stop hook that re-checks a condition after every turn — and no
skill can set one: a built-in slash command is not model-invocable, and a Stop hook written into settings mid-session
does not reach the session that wrote it. The two never both get sent — and there is no exception, not even width:
a `/goal` turn orchestrates anyway, because that is this project's default, and a non-default width is a sentence
_inside_ that one line (`work at width 3`), never an `/orca <N>` sent ahead of it. A handoff is one paste.
**Never generate a skill named `goal` to close this gap** — it would shadow the built-in, which is the defect
v1.30.0 removed.

## Rules

- **A failed subagent is a re-assignment, not a takeover — one tier higher.** An assignment that came back wrong or
  unclear — not one an API error or a safety check ended (contract 4) — is not sent again as it was: sharpen or split
  it and give it to the next seat up, `opus-high` → `opus-xhigh`. One that fails there is cut again and stays on
  `opus-xhigh`; `opus-max` is no step up after a failure (contract 4). The orchestrator never "just fixes it quickly"
  itself. Third failure on the same unit → `.claude/skills/stuck/SKILL.md`.
- **Unattended runs** (`CLAUDE_CODE_REMOTE=true`) keep the mode and keep the ban on ending a turn with a question —
  subagents cannot ask either, so the assignment states the assumption it runs under. See `CLAUDE.md` → _Autonomy_.
  An objective run there states its assumption and finishes; it never stops on the decision it cannot get answered.
- **Skills stay in force.** A skill the user invokes while the mode is on is followed by the orchestrator; the work
  that skill asks for is what gets delegated.
- **This is the subagent contract, nothing wider.** It does not by itself authorize heavier multi-agent machinery
  (workflow-style fan-out over dozens of agents) — that stays an explicit user request.
- **Cost is real and already decided.** The mode multiplies token use and adds latency per unit of work; that buys
  parallel width and a main context that stays clean. It is the project's default, so do not re-litigate it per task
  and do not announce it every turn — mention it only if the user asks or if a task is genuinely the wrong shape for
  it, and then say so once with the recommendation, not as a question.

## What reaches the user

`CLAUDE.md → Reporting to the user` decides it; for the orchestrator it means:

- **A subagent's report is working material, not a reason to write to the user.** Read it, verify the diff (contract
  8), integrate it and start what follows yourself: the next wave, the milestone review, the fixes a review found. The
  user sees no subagent report, so what the rule reports reaches them only through you: what it sends at once goes out
  at once — an agent that ran on another model (contract 4) is such a surprise — and everything else waits for the
  next report below. Never invent or anticipate a result: an agent still running has none yet.
- **A long wait starts with one status line.** Right after a wave goes out that waits long or reads in bulk, one
  line such as `wave 2 out, 8 packages, reviews follow`, with no list of packages or seats. Then no polling and no
  guessed interim state; your own short units go on until a completion wakes you.
- **Reports come at the end of a wave, a milestone or the run,** in the shape below; between them only what goes
  out at once and the long-wait line.

## Report

At the end of a wave, a milestone or the run, labels in the chat language:

```
Wave <n>/<total, or "open">: <everything done or not, and whether the user has to act now>
Unverified: <what failed or was skipped and why, a diff not read, a check not run, a milestone without its review>
Changes for you: <what the user now does or has to know differently>

| # | Package / PR | Result | Effect |
|---|--------------|--------|--------|
| <n> | <package, or the PR as a link> | done / partial / failed | <what it changes, one line> |

Decide: <what only the user can decide, each once, as a row of the question table>
```

The table counts packages across the whole run, so its last number says how far the run is. A labelled line
with nothing new in it is left out. An objective run's first line names its step and state:
`step <i>/<n> · on track | stopped: stuck | stopped: wrong objective | stopped: model cannot run | stopped: decision needed`. After the last wave
this report is the closing summary, not a second one.
