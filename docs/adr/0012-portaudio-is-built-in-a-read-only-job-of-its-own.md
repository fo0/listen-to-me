# ADR-0012: PortAudio is built in a read-only job of its own

- **Status:** Accepted
- **Date:** 2026-12-07
- **Decider(s):** user (asked in chat to implement issue #210)
- **Tags:** build, deploy, ci, security
- **Supersedes:** ADR-0010 in part — only where the DLL is built, "inside the `build-windows` job". Every other part of that decision stays in force unchanged.

## Context

ADR-0010 put the PortAudio build inside `build-windows`, the one job of `desktop-release.yml` that holds `contents: write` because it tags the commit and publishes the exe the in-app updater hands to users. That job therefore fetched third-party source, compiled it and loaded the fresh native DLL through `ctypes` — its `DllMain` runs — under a token that can push tags, commits and releases. The workflow argues the opposite rule for every other job in its own header comment, and the review of #194/#195 filed the mismatch as a follow-up (BACKLOG row 53, extracted to issue #210): not a live hole, since the commit pin plus the `rev-parse` equality assertion make the built object the reviewed one, but a boundary the file states and did not keep.

## Decision

We will build and verify `portaudio.dll` in a job of its own, `build-portaudio`, that runs with `contents: read`, and hand the file to `build-windows` as a workflow artifact. `build-windows` bundles the downloaded file only after its SHA-256 matches the one `build-portaudio` recorded as a job output for the file it verified.

## Consequences

### Positive

- Fetching, compiling and `ctypes`-loading third-party native code no longer happens under the token that can publish a release.
- The gate ADR-0010 demands is unchanged — same pinned commit, same CMake options, same load, export and import-table assertions — and still stops the release, because `build-windows` needs `build-portaudio`.
- The hash comparison turns the hand-over into an assertion: what is bundled is the file that passed the gate.

### Negative / Trade-offs

- A second Windows runner per release: one more runner start and Python setup, and an artifact (`portaudio-dll`) kept for 7 days.
- One more action to keep pinned, `actions/download-artifact`.
- The boundary is not complete. `build-windows` still runs pip, PyInstaller and the exe's `--selftest` — which loads the bundled DLL — with `contents: write`. Finishing it means a publish-only job (BACKLOG row 76), which this ADR does not decide.

### Neutral

- Like everything in `desktop-release.yml`, the new job graph first runs on the first dispatch after the merge (BACKLOG row 49).
- ADR-0010 keeps its text; the superseded part is marked _(superseded by ADR-0012)_ in place.

## Alternatives Considered

- **Leaving the build in `build-windows`** — rejected by the owner's request; the pin makes it defensible, not consistent with the file's own rule.
- **Running `build-portaudio` in parallel with `check`** — rejected for now: it would save wall clock, but today nothing third-party is built from a tree whose checks are red, and this change keeps the release's behaviour otherwise identical.
- **`permissions: {}` for the new job** — not taken: the job needs no checkout, so it would likely work, but `contents: read` is what issue #210 asks for and what the `check` job declares, and nothing here is verifiable before a dispatch.

## References

- Issue #210; BACKLOG rows 49, 53 and 76; `.github/workflows/desktop-release.yml`; `agent_docs/deployment.md`.
- [ADR-0010](0010-the-windows-release-ships-its-own-portaudio.md).
