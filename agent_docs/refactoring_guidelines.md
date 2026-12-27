# Refactoring Guidelines

Refactoring does NOT happen automatically. Only when:

- Explicit user request
- Repeated code smells across multiple files in review
- Feature implementation is significantly hindered by code structure
- A change needs room in a file that is past its length (_Growth_)

## Growth

Owner's rule: a file past `Max file length` (CLAUDE.md → _Coding Conventions_, or the file it points at), or one the change would push past it, takes no new code. Where the repo names two numbers, the lower one counts.

- **New behavior goes into a file of its own**; the old one gets only the lines that wire it in. Where a repo rule names one file as the only home of such code, a module beside it that it re-exports belongs to that home.
- **It has to sit inside?** Then a cohesive part of at least the same size moves out first, unchanged and as its own commit.
- **Not growth:** a fix in the code that is there, the wiring, a rename. **Exempt:** generated files, lockfiles, data, schema and translation tables, append-only migration lists, and a file the repo exempts by name and reason; a list of oversized files or split candidates exempts nothing.
- **Test files, and test modules inside a source file,** follow `agent_docs/review_process.md → Test execution constraints` instead: a case for a unit the file already covers goes in at any length, a new unit gets its own file.

## Principles

1. **No over-engineering** — Only refactor what provides measurable benefit.
2. **AI-optimized structure** — Code is primarily maintained by AI agents:
   - Explicit > implicit (easier for AI to parse)
   - Focused files — split around ~300 lines, strongly recommended by ~500 (Python convention here); override per file when justified, never in the change that needs the room
   - Descriptive names > clever abstractions
   - An existing pattern is a precedent only where it keeps this repo's documented rules and the owner's latest request — copy none that breaks them
   - Inline comments/docstrings for non-obvious decisions (AI has no project history context) — this codebase already documents _why_ heavily; keep that up
3. **Follow framework idioms** — PySide6/Qt already has an answer; a custom abstraction has to beat it on this repo's terms.
4. **Incremental** — Small chunks; in orchestrator mode each passes its scoped checks and each milestone the full review cycle (orca contract 13).
5. **Extract, don't abstract** — Prefer extracting into focused modules over abstract base classes.
6. **Verify** — Every refactoring step must pass its checks before the next one begins: the blast radius per chunk, the full chain (`compileall` + Qt smoke) per milestone (orca contract 13).

## Project-specific invariants to preserve during any refactor

- **Threading model:** all Qt/tray/overlay work stays on the main thread; workers only `App.post`/`App.notify`. A refactor must not move GUI calls into a worker.
- **Lazy heavy imports:** don't hoist Qt/`sounddevice`/`pynput`/`faster_whisper`/`numpy` to module scope — `--version`/`--selftest` and `gui_smoke` depend on them being lazy.
- **Qt-free modules stay Qt-free:** `icons.py`, `keymap.py`, `help_content.py` (and the pure parts of `qtutil.py`/`selftest.py`).
- **Config access via `cfg["key"]`** and the `DEFAULTS` deep-merge; new keys must land in `DEFAULTS`.
- **Fail-soft boundaries:** broad `except Exception` + `log.exception` + `notify` at user-facing boundaries — don't remove fallbacks (CPU fallback, clipboard restore, mute reset on quit).

## Current candidates (assessment, not a mandate)

The list exempts none of these files from _Growth_ above.

No line counts here: they were behind at nearly every re-measurement, once a day later. Measure when you need one:

```bash
wc -l src/listen_to_me/*.py | sort -rn | head
```

- **`settings_ui.py`** — the clearest split target: one module per settings page (General / Engine / Audio / Overlay / Integrations / Assistant / History / Updates / Help) plus shared card/row helpers. The Home page already lives in `home_page.py`. Do it only when a change to the settings window is being blocked by the size. Tracked in `BACKLOG.md` (#1).
- **`selftest.py`** — grows with every regression guard, which is the point; a check for a module no check covers yet goes into a file of its own (`agent_docs/review_process.md → Test execution constraints`). Split by check group only if navigating it starts to cost more than it saves.
- **`app.py`** — well over the ~500 bar, and the `_handle` dispatch did keep growing (#191 routes every recording branch by its source). Keep new behavior in the component modules, not in `App`; an extraction must keep `_handle`, `_register_hotkey` and `_toggle_hotkey_pause` callable **unbound on a stub**, which is how the headless self-test drives them. Tracked in `BACKLOG.md` (#40).
- **`overlay.py`** and **`home_page.py`** — both kept climbing past the re-look mark set here on 2026-08-31 and are now tracked in `BACKLOG.md` (#39) rather than assessed as cohesive. **`theme.py`** is far past the bar too, but cohesive; no split planned. `voice_mic_widget.py` has crossed it: the painting is one animation and splitting it would only move the state flags away from the paths that read them — revisit if a third overlay mode is added. `choices.py` crossed it with #286's Parakeet model list and stays cohesive (one module of dropdown data); `onboarding_engine.py` was split out of `onboarding.py` by #286 and is the next file to watch.

## Verification after a refactor

1. `python -m compileall -q src scripts`
2. `QT_QPA_PLATFORM=offscreen PYTHONPATH=src python -c "import sys; from listen_to_me.selftest import gui_smoke; sys.exit(gui_smoke())"`
3. If deps are installed: `python -m listen_to_me --selftest`
4. Manually confirm the affected flow still works (record → transcribe → insert, or the touched settings page).

<!-- Generated by claude-code-optimizer v1.111.0 -->
