# Testing

Offloaded from `CLAUDE.md` (context budget). CLAUDE.md keeps framework + run command + layout; this file carries the detail.

## What exists

There is **no test framework** — no pytest, no unittest suite. Verification is the CI `check` job in `.github/workflows/ci.yml`, which runs two things:

```bash
python -m compileall -q src scripts        # syntax-checks every source file (fast, no deps)

QT_QPA_PLATFORM=offscreen PYTHONPATH=src \
  python -c "import sys; from listen_to_me.selftest import gui_smoke; sys.exit(gui_smoke())"
```

`gui_smoke()` is the dependency-light subset of `selftest.py` that CI can run from source. The full packaging self-test — `python -m listen_to_me --selftest` — needs every runtime dependency installed and is what verifies the built exe in `desktop-release.yml`.

**A passing run logs about 200 tracebacks.** They belong to errors the checks provoke on purpose; the result is the `RESULT:` line and the exit code, not the absence of tracebacks. CI removes `setup-python`'s problem matcher before the smoke test; otherwise one of them shows up as an error annotation on a green run (#579).

**On a bare Linux container the smoke test fails before it checks anything.** `overlay.py`'s `from PySide6.QtGui import ...` dies with `ImportError: libEGL.so.1: cannot open shared object file` — the Qt libraries link those `.so` files at load time, so it happens on import and `QT_QPA_PLATFORM=offscreen` does not avoid it. Installing PySide6 from pip does not bring them; they are OS packages. That is a **missing system library, not a failing check**: read it as an unrun gate, never as a red one, and never "fix" it by editing code. CI installs them in its own step before the smoke test, `docs/guide/development.md` (_Run from source_) carries the same `apt-get` line for humans, and the reasoning is ADR-0007. A cloud or routine session always starts from a fresh container, so this is the expected first result there.

## Structure

`src/listen_to_me/selftest.py` holds all checks. Each check is a small function that constructs the real widgets/objects offscreen and asserts an invariant. Adding a check means adding it there and wiring it into `gui_smoke()` (light checks) or the full self-test (checks needing heavy deps). A check for a module that no check covers yet goes into a file of its own beside it, which `selftest.py` imports and wires in the same way (`agent_docs/review_process.md → Test execution constraints`).

Existing regression guards worth knowing about, because they lock in real bugs:

- `updater follows the insecure-SSL switch` — the update path verifies by default and stops verifying while `insecure_ssl` is on, in both cases keeping the post-redirect host check and the explaining `UpdateTrustError` (ADR-0006, superseding ADR-0002). A hardcoded `verify=` on either side fails the check.
- `disabled buttons look disabled` — renders each button variant and asserts the _surface_ colour changes when disabled. A plain image `!=` passed on nothing but a vanishing focus ring, so the check compares the fill.
- `theme assets stay out of shared temp` — the directory holding the generated chevron SVGs must be owned by the current user and not group- or world-reachable. It used to fall back to `<system temp>/listen-to-me`, one predictable path shared by every account on the machine (#130).
- `activation port is exclusive` — a second socket must not be able to bind the activation port while the listener is alive. It asserts the outcome rather than the socket option, because the option that produces it differs per platform (see the `SO_REUSEADDR` entry in `MEMORY.md`).
- History rows with a `1e300` timestamp — stored values are untrusted at render time.
- Replaced History rows end up parentless — detach before `deleteLater`, or ghost widgets keep painting.
- No settings page is wider than its scroll viewport — one long combo/label item otherwise clips every card at the right edge.
- `home stat cards are buttons to a screen reader` — the Home cards must report role `Button` with a working "Press" through Qt's own interface (never a Python `QAccessibleWidget` from `QAccessible.installFactory`: PySide keeps those alive until quit and never hands over ownership, #423), render identical to the `QFrame[card="stat"]` they replace, and leave nothing behind when destroyed with the interface cached.

## Adding a check

Prefer extending `selftest.py` over introducing a test framework. Adding pytest is a dependency + config change and needs explicit user approval (see _User Preferences_ in `MEMORY.md`).

Keep new pure logic Qt-free where practical — that is what makes it exercisable by `gui_smoke` on a headless machine.

A window a check leaves open is destroyed as soon as the check is over (`_delete_leftovers`): left alive, about twenty settings windows made the whole run take ten times as long, and one freed in the middle of a later `apply_theme()` crashed it. Within a check, `_delete_now` does the same for the widgets it is given.

A check that asks what a screen reader hears keeps the values, never the `QAccessibleInterface` (`_voiced` in `selftest_icon_style_row.py`). Qt deletes the interface with its widget, and PySide takes a wrapper still held then for whatever comes to lie at that address: about one run in fifty failed in some event filter or crashed (#576).

**The release build runs every check on a 1024×768 screen.** `desktop-release.yml` starts the packaged exe with `--selftest` on Windows, where a window with a frame gets at most about 1028×749 px and the settings window gives up part of its 720 px for the taskbar; the offscreen platform grants any size, so CI stays green while the release stops. A check that needs the default size sets `window._screen_clamped = True` before `show()`. One that needs more room hides what is in the way instead of asking for a taller window.

## Looking at the UI from a container

A page can be judged from a picture without a display: `QT_QPA_PLATFORM=offscreen`, `SettingsWindow(selftest._StubApp(tmp))`, `_show_page(title)`, `grab().save(...)`. Three traps:

- The offscreen platform ignores `setColorScheme`; for dark mode replace `theme.is_dark` **before** `apply_theme()`.
- The container's font is not Segoe UI: a line is 16 px high instead of 17, so a page that just fits there scrolls on Windows. The npm package `@fontsource/selawik` (OFL) has Segoe UI's widths: convert its `.woff` files with fontTools, name the family “Segoe UI”, give `hhea` the ascent 2210 and the descent −514, and point `FONTCONFIG_FILE` at a config that includes the folder. The checks run with it as well, which is the closest a container gets to the packaged self-test on Windows.
- Windows gives every letter a width of whole pixels, so a text laid out for one scaling does not stand exactly where the ratio puts it at another. An application font with `QFont.HintingPreference.PreferFullHinting` does the same here: run a check that measures painted words with two or three of the installed families that way, or it fails first in the release (#576).

## Constraints (autonomy + zero-cost)

Agent-runnable, zero-cost, deterministic — the binding wording lives in one place: `agent_docs/review_process.md → Test execution constraints`. It applies unchanged to every check added here.

<!-- Generated by claude-code-optimizer v1.111.0 -->
