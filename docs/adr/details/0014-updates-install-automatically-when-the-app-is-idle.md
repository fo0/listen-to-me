# ADR-0014 — details

Back to [ADR-0014](../0014-updates-install-automatically-when-the-app-is-idle.md).

## Context

The app checked GitHub Releases once at startup (`update_check_on_start`) and could download, verify and swap in a new exe on a click from Settings → Updates (ADR-0006 governs the trust of that path). A tray app runs for days, so a single startup check finds a release late, and an update that needs a click is installed late or never. The owner asked for automatic updates, on by default, to one spec shared with the sibling Tauri apps repo-watch and traygent (#508).

Forces: an update restarts the app, and a restart in the middle of a take loses it; the unauthenticated GitHub API allows 60 requests an hour; a swap that brings the old build back (a locked exe, an antivirus) must not turn into a download-and-restart loop; ADR-0006 lets the update path run without certificate verification only as a decision the user takes at the install dialog.

## Consequences

### Positive

- Updates arrive within hours of a release without anyone opening Settings, through the code path the manual install has used all along (same host allowlist, size cap, size + sha256 check, same swap batch and relaunch).
- Nothing interrupts: the swap waits for `idle` (no recording, no transcription or typing, no download on the icon, no playback, no window, wizard, message box or menu of ours open) held for two minutes, and the relaunch is as quiet as an autostart launch.
- No loop: the attempt record is on disk before the swap is launched, and a relaunch on the old build blocks that tag (and older ones) for good; a newer tag is tried again.

### Negative / Trade-offs

- A program file is replaced without a confirmation dialog. Mitigated by the default-on switch being visible on the Updates page, by installing only verifiable stable releases, and by never doing it with certificate verification off.
- The download is not shown on the floating icon: that display belongs to the model downloads and the manual install, and a background chore must not take it over or hide one of theirs. The log carries it; a failure is a forced notification.
- A download that fails on the network is retried in the next app session (once per session per tag), not in this one — a flaky network costs one ~200 MB attempt per start at most.

### Neutral

- `update_check_on_start` keeps its meaning while `auto_update` is off. While it is on, the automatic cycle's first check is the startup check, and the Updates page shows the startup box ticked and disabled; the user's own value is kept and saved untouched.
- On every build that cannot self-update (source checkout, Linux, macOS) the switch is disabled with a note, and nothing changes.
- The "What's new" dialog only ever opens on a click (Home's version pill), so the relaunch needs no change there; a notification "Updated to v…" (respecting the notifications setting) is the whole announcement.

## Alternatives Considered

- **Run checks whenever either switch is on and leave both boxes independent** — rejected: a user who unticked the startup check and left auto-install on would get checks they believe they switched off, with nothing in the UI saying why.
- **Disable auto-install while the startup check is off** — rejected: it makes the default-on feature depend on a second box, and a user who wanted fewer startup notices would silently lose updates.
- **Auto-install with `insecure_ssl` on, with a warning notification** — rejected: ADR-0006 accepted the unauthenticated path because the user decides at the install dialog; installing without that decision would change the trust model.
- **Show the automatic download on the icon's progress ring** — rejected: it would claim the display a model download needs, for a transfer the user did not start.
- **A command-line flag for the quiet relaunch** — rejected: the swap batch, `main()`'s flag handling and the autostart repair would all need to learn it; a short-lived marker in the attempt record carries the same information without touching the relaunch path.

## References

- `src/listen_to_me/autoupdate.py`, `src/listen_to_me/autoupdate_rules.py`, `src/listen_to_me/update_switches.py`
- Self-test checks `automatic update rules`, `automatic update cycle`, `automatic update switches`
- ADR-0006 (trust model, unchanged), ADR-0002 (superseded by ADR-0006)
- Issue #508
