# ADR-0013: The release is published by a job of its own

- **Status:** Accepted
- **Date:** 2026-12-10
- **Decider(s):** user (asked in chat to implement BACKLOG row 76, issue #481)
- **Tags:** build, deploy, ci, security

## Context

ADR-0012 moved the PortAudio build out of `build-windows` into `build-portaudio` at `contents: read`, and named what it left open: `build-windows` was still the one job of `desktop-release.yml` holding `contents: write`, because it tagged the commit and published the exe, and it still ran third-party code under that token — `pip install` builds whatever sdists it resolves, PyInstaller runs its hooks, and **Smoke test executable** starts the exe, which loads the bundled `portaudio.dll` and every other native dependency. `persist-credentials: false` kept the token out of `.git/config` and only the release step received it as an input, but the job-level permission is the boundary the workflow's header comment argues for (BACKLOG row 76).

## Decision

We will publish the release from a job of its own, `publish`, which alone holds `contents: write`. `build-windows` drops to `contents: read` and ends at **Upload build artifact**, handing on the exe as the `ListenToMe-windows` artifact and the tag, date-time, asset name and the exe's SHA-256 as job outputs. `publish` checks out the full history, downloads the exe, attaches it only after its SHA-256 matches that output and the tag, date-time and asset name match exactly the format the `meta` step writes (the tag carrying this run's number), and runs the changelog and release steps unchanged. It runs no pip, no PyInstaller and never starts the exe.

## Consequences

### Positive

- No job that runs third-party build or test code holds a token that can push tags, commits or releases.
- The release is the same: tag, name, notes, target commit and asset file name come from the same `meta` step, and the attached file is the smoke-tested one, asserted by hash.

### Negative / Trade-offs

- One more runner per release (`ubuntu-latest`, so only a short start-up).
- `publish` re-downloads the exe instead of reading it from the same disk; a failed or corrupted transfer now stops the release, as it should.

### Neutral

- Like everything in `desktop-release.yml`, the new job graph first runs on the first dispatch after the merge (BACKLOG row 49).
- `build-windows` now checks out shallow; the history `git describe` / `git log` need is fetched by `publish`.

## Alternatives Considered

- **Keeping the release step in `build-windows`** — rejected by the owner's request; `persist-credentials: false` makes it defensible, not consistent with the file's own rule.
- **Running `publish` on `windows-latest`** — not taken: nothing in it is Windows-specific, and the bash steps it carries ran under Git Bash before and run under bash on Linux now.

## References

- Issue #481; BACKLOG rows 49 and 76; `.github/workflows/desktop-release.yml`; `agent_docs/deployment.md`.
- [ADR-0012](0012-portaudio-is-built-in-a-read-only-job-of-its-own.md).
