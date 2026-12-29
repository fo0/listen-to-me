# Listen To Me 🎙️

Push-to-talk voice typing for your desktop — local by default, open source.

[**Download for Windows**](https://github.com/fo0/listen-to-me/releases/latest) · [Quickstart](#quickstart) · [Features](#features)

> 🇩🇪 **Deutsch:** [Kurzanleitung auf Deutsch →](README.de.md)

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/dictation-still.webp">
    <img src="docs/images/dictation.webp" width="720" alt="A dictation on Windows: the hotkey is pressed, the floating icon listens and shows the words as they are spoken, the hotkey is pressed again, and the finished text appears at the cursor in Notepad.">
  </picture>
  <br>
  <sub>Set like this in Settings → Overlay: Fancy, Two lines, Large, live transcript preview on, text after the recording off.</sub>
</p>

Press a hotkey, speak, press it again: your words are transcribed by a **local
Whisper model** and inserted **at the cursor of whatever field is focused** —
in _every_ application, from a small system-tray app. No cloud and no account,
unless you choose a cloud engine yourself.

<p align="center">
  <img src="docs/images/icon-styles.webp" width="720" alt="The floating icon while it records, in its four styles Standard, Classic, Modern and Fancy, each of them round, with one line and with two lines of text.">
</p>

The floating icon comes in four styles, round or with your words on it.
[More →](docs/guide/features.md#the-floating-icon-styles-and-shapes)

## Download (Windows)

Grab the latest `ListenToMe-<date>-<hhmm>-win64.exe` from
[**Releases**](https://github.com/fo0/listen-to-me/releases/latest) and run it —
portable single file, no installation. The app appears in the system tray.

> Windows SmartScreen may warn because the binary is not code-signed:
> choose _More info → Run anyway_.

Linux and macOS run [from source](docs/guide/development.md#run-from-source).

## Quickstart

1. Start the app — a short **setup wizard** picks the hotkey, your language,
   the speech engine recommended for this PC and the microphone.
2. Put the cursor where the text should go (editor, browser, chat, form, …).
3. Press `Ctrl+Alt+Space`, speak, press it again — the text lands at the cursor.

Everything else lives in the settings window: click the tray icon, or
right-click it → **Settings…**

## Features

- **Local speech recognition** with
  [faster-whisper](https://github.com/SYSTRAN/faster-whisper); models download
  automatically on first use, and what you say stays on your PC.
- **Global hotkey** as toggle or true push-to-talk (hold).
- **Records what the computer plays** — a call, a meeting, a video — on a
  second hotkey. [More →](docs/guide/system-audio.md)
- **Inserts at the cursor** via paste or simulated typing, with the clipboard
  as a safety net when inserting fails.
- **Fast engines:** NVIDIA CUDA, Intel GPU/NPU via OpenVINO, and Parakeet for
  maximum speed — with automatic CPU fallback.
- **Cloud engines if you want them:** OpenAI, Google Gemini or your own LiteLLM
  proxy, with your API key and a fallback engine for the time the provider
  cannot be reached. [More →](docs/guide/settings.md#cloud-engines)
- **Optional LLM cleanup** through any OpenAI-compatible API, e.g. a local
  Ollama. [More →](docs/guide/assistant.md)
- **Mutes Discord, Zoom, Teams & co.** while you dictate.
  [More →](docs/guide/mute-other-apps.md)
- **Floating status icon**, live preview, transcript history with search and
  export, text replacements, and a filter for phrases Whisper invents on silent
  takes.

[All features in detail →](docs/guide/features.md)

## Documentation

| Guide                                                | What's in it                                                                 |
| ---------------------------------------------------- | ---------------------------------------------------------------------------- |
| [Features](docs/guide/features.md)                   | Every feature in detail, platform notes                                      |
| [Settings](docs/guide/settings.md)                   | Settings pages, `config.json` reference, choosing a model, text replacements |
| [Recording system audio](docs/guide/system-audio.md) | Second hotkey for calls and meetings, loopback devices per platform          |
| [Assistant](docs/guide/assistant.md)                 | Optional LLM post-processing (Ollama, LM Studio, …)                          |
| [Mute other apps](docs/guide/mute-other-apps.md)     | Muting Discord, Zoom, Teams, … while you dictate                             |
| [Troubleshooting](docs/guide/troubleshooting.md)     | CUDA DLLs, OpenVINO, Parakeet, corporate proxies, autostart                  |
| [Development](docs/guide/development.md)             | Run from source, command line, local build, release pipeline                 |

The app also has a built-in help page: right-click the tray icon →
**Help / Troubleshooting**.

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for how to set
up a dev environment, the project's conventions, and the checks to run before
opening a pull request. Notable changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
