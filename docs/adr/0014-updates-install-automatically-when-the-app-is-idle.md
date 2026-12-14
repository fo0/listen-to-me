# ADR-0014: Updates install automatically when the app is idle

- **Status:** Accepted
- **Date:** 2026-12-14
- **Decider(s):** user (owner request, #508) / agent (the design)
- **Tags:** updater, security, ux
- **Details:** [details/0014-updates-install-automatically-when-the-app-is-idle.md](details/0014-updates-install-automatically-when-the-app-is-idle.md)

## Decision

We will install a found update without a click while the new setting `auto_update` is on (default on): on the frozen Windows build only, `autoupdate.py` checks GitHub Releases on startup and every 4 hours, downloads the newest stable release whose `.exe` asset publishes a size and sha256 digest, verifies it with the manual install's own `verify_download` — once after the download and again right before the swap, since it may wait hours for idle — and swaps it in through the same `apply_update_windows` once `autoupdate_rules.idle_blocker` reports the app idle — then the relaunch comes back in the tray without a window. The trust model of ADR-0006 does not change: automatic installs never run while `insecure_ssl` is on, nor from a release list fetched while it was on, so an unauthenticated program file is still only ever installed on a click past the install dialog's warning. An attempt record (`auto-update.json`) is written before the swap, and a tag whose automatic install did not bring the running build up to it is never tried automatically again.
