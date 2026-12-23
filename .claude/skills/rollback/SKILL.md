---
name: rollback
description: "Use when the user wants to undo a broken commit, push, or PR — triggered by /rollback, 'rollback', 'revert that', 'undo last commit', 'undo the push', 'restore branch'. Auto-detects the rollback target from current state (last commit / pushed range / open PR / merged PR) and chooses the safest reversal path. Never destroys history without explicit confirmation."
metadata:
  origin: claude-code-optimizer
---

# Rollback — Recovery Workflow

## When to Use

- User says "/rollback", "rollback", "revert", "undo", "restore"
- A broken commit / merged bad PR / pushed defect / corrupted branch needs reverting

## Scope Boundaries

**Owns:** reversing git state that already exists — uncommitted changes, local commits, pushed commits, an open or merged PR, a deleted branch.
**Does not own:** diagnosing _why_ it broke (`stuck`), fixing a red build forward instead of backward (`ci`), reversing a release (CLAUDE.md → _Deployment_). Reaching for it to escape a confusing state rather than a broken one is the wrong skill: that is `stuck`.

## Auto-Detect Target

No `gh`? Use the equivalent `mcp__github__*` tool for every `gh` call below — see `agent_docs/mcp_catalog.md` → the `github` row.

```bash
git rev-parse --abbrev-ref HEAD
git status --porcelain
git log -1 --pretty='%H %s'
git log @{u}..HEAD --oneline 2>/dev/null  # local-only commits
git log HEAD..@{u} --oneline 2>/dev/null  # behind upstream
gh pr list --head $(git rev-parse --abbrev-ref HEAD) --state all --json number,state,headRefOid
```

A failed lookup is unknown, never "no merged PR": read it another way first (`.claude/skills/pr/SKILL.md` → _Prerequisites_), and if none answers, say so in the detection line; unattended, stop there and report instead of running Phase C. With several PRs, an open one comes first. A merged PR is the target only when the user names it or HEAD is still its `headRefOid`: commits pushed after the merge belong to Phase C.

Decision matrix:

| State                                           | Action                                                  |
| ----------------------------------------------- | ------------------------------------------------------- |
| Uncommitted local changes only                  | Phase A (discard working tree, opt-in)                  |
| Local commits, not pushed                       | Phase B (reset back N commits)                          |
| Pushed commits on feature branch, PR not merged | Phase C (revert + push, or force-with-lease — explicit) |
| Pushed to main + bad commit on top              | Phase D (revert + push)                                 |
| Merged PR causing breakage                      | Phase E (revert PR via gh)                              |
| Branch deleted by mistake                       | Phase F (restore from reflog / origin)                  |

Always **print the detected state and proposed action before executing**, then wait for confirmation:

```
Detected: pushed 2 commits to claude/x; latest broke the check job.
Proposed: git revert HEAD~1..HEAD, then the checks, then git push (no force).
Proceed? (yes/no)
```

**Unattended** (`$CLAUDE_CODE_REMOTE=true`): nobody answers `Proceed?`, and a run that waits for it is a dead run (CLAUDE.md → _Autonomy_). The phases split by what they destroy. Phases C, E and F add commits or restore a ref — they run without the prompt, and the detection line above becomes a report line. **Phase D is the exception among the additive phases:** its direct push to the default branch is interactive-only. Unattended, a bad commit on the default branch takes the Phase E path — revert commit on its own branch, revert PR, merge through the `pr` skill's gate — because a run that pushes straight to the default branch breaks the repo's own branch rule, whatever it pushes. Phases A and B and every force operation destroy work: they run unattended only when the instruction that invoked this skill ordered exactly that (the `stuck` skill's unattended step ordering the loop work discarded is one); otherwise skip, report the proposed command, and continue with what does not depend on it.

## Phase A — Discard uncommitted changes

User must explicitly confirm. Loses local work.

```bash
git diff HEAD --stat       # show what will be lost, staged edits included
# Wait for user "yes"
git restore --staged .
git restore .
```

## Phase B — Reset local-only commits

```bash
git log @{u}..HEAD --oneline    # the unpushed commits; no upstream: origin/<base>..HEAD
git status --porcelain -uno     # uncommitted edits: reset --hard would drop them too
# Show both and N, the number of commits to undo (not every unpushed one). Wait for user "yes"
git stash push -m "rollback"    # only when the status lists any; name the stash in the report
git reset --hard HEAD~N
```

## Phase C — Revert pushed commits on feature branch

Default: revert (preserves history). Force-push only on explicit user request.

```bash
git revert --no-edit HEAD~N..HEAD
# checks per CLAUDE.md → Commands; red: stop, no push
git push                                  # no force
# OR (only if user explicitly says "force"): git push --force-with-lease
```

## Phase D — Revert on main

Always use `git revert` on the default branch. Never `git reset --hard` there (_Hard Rules_). "Main" is whatever this repo's default branch is called — resolve the name, never assume it:

```bash
BASE=$(gh repo view --json defaultBranchRef --jq .defaultBranchRef.name)   # MCP: the repo's default_branch
git revert --no-edit <bad-sha>
# checks per CLAUDE.md → Commands; red: stop, no push
git push origin "$BASE"
```

If revert produces a conflict → stop, ask user to resolve manually.

**Unattended (`$CLAUDE_CODE_REMOTE=true`): never push to `$BASE`.** Run the revert as Phase E with `$PR` replaced by the bad SHA — branch `claude/revert-<sha>` (unattended work starts on `claude/`), `git revert <bad-sha>` without `-m 1` for a non-merge commit, the file check against `git show --name-only --format= <bad-sha>` (a merge commit: `git diff --name-only <bad-sha>^1 <bad-sha>`) — push that branch, open the revert PR, merge it only through `.claude/skills/pr/SKILL.md → /pr merge`. The direct push above is the interactive shortcut for a repo whose owner is at the keyboard; unattended, a direct push to the default branch is outside the branch rule in `agent_docs/autonomy.md → Branch rule`.

## Phase E — Revert merged PR

Build the revert PR by hand, as below — the branch name stays the run's own choice, which the unattended branch rule needs. A revert **PR** is preferred over a direct push to the default branch: it survives branch protection and keeps the change reviewable. It needs no issue of its own — the reverted PR is its tracking item (`agent_docs/autonomy.md → Issue-based work`). Unattended, the branch is `claude/revert-pr-$PR` instead (`agent_docs/autonomy.md → Branch rule`).

```bash
PR=<number>
BASE=$(gh pr view "$PR" --json baseRefName --jq .baseRefName)     # the branch the PR merged into — never assume `main`
SHA=$(gh pr view "$PR" --json mergeCommit --jq .mergeCommit.oid)
git checkout "$BASE" && git pull
git checkout -b revert-pr-$PR
gh pr view "$PR" --json commits --jq '.commits[].messageHeadline'   # the PR's own commits
git log --oneline -n 30 "$SHA"          # do the newest ones carry those titles one by one? Then it was rebase-merged,
                                        # and N is how many do (the PR's own merge commits are not among them)
# exactly one of:
git revert --no-edit -m 1 "$SHA"        # merge commit or squash: one commit carries the PR
git revert --no-edit "$SHA~N..$SHA"     # rebase: the PR is the last N commits
git diff -R --name-only "$BASE"         # has to list the files of `gh pr diff "$PR" --name-only` and no other; else stop, no push
# checks per CLAUDE.md → Commands; red: stop, no push
git push -u origin revert-pr-$PR
gh pr create --base "$BASE" --title "Revert PR #$PR" --body "Reverts #$PR — <reason>"
gh pr comment "$PR" --body "Reverted via #<new-pr-number> — <reason>"
```

## Phase F — Restore deleted branch

```bash
git reflog | head -20                    # find the lost SHA
git branch <name> <sha>                  # local restore
git push -u origin <name>                # if remote was also gone
```

## Hard Rules

- **Never `git reset --hard` on main.** Always revert.
- **Never `git push --force` on main.** Default is revert + new commit.
- **Never delete a branch** as part of rollback — only restore / revert.
- **Always print a dry-run diff** of what the rollback will change before executing.
- **Always confirm with the user before destructive ops** (`reset --hard`, `force-push`, branch delete). Unattended, the confirmation cannot happen: the op runs only when the invoking instruction ordered exactly that, otherwise it is skipped and reported (_Unattended_ under Auto-Detect Target) — never assumed.
- **Checks green before the push** — in Phases C, D and E between the revert and `git push`. A revert that breaks the build is not pushed: stop and surface.

## After Rollback

1. Run the automated checks per CLAUDE.md → _Commands_, in the canonical order — in Phases C, D and E this already happened before the push.
2. Comment on the original PR / issue explaining the rollback (English, short).
3. Recommend a follow-up: open a new branch, fix the root cause, do not just re-apply.

## Report

```
↩️ Rollback complete
Phase: <A/B/C/D/E/F>
Reverted: <commits or PR number>
Branch: <branch>
Checks: <pass/fail>
Next: <link to follow-up branch or issue, if applicable>
```

If failed:

```
❌ Rollback halted
Reason: <conflict / check failure / missing reflog entry>
State: <what's currently true on disk + remote>
Next steps: <concrete commands the user can run>
```
