"""Shared UI choice lists (languages, models, backends) and label mapping —
plus the identity of the two recording sources a take can have.

Single source of truth for the dropdowns that appear both in the settings
window and in the first-run onboarding wizard, and for the recording sources
themselves: the constants, the registry that routes by them and the wording
every message about a running take is built from (see `source_label`). Qt-free
(sounddevice is imported lazily, inside the functions that enumerate devices)
so the lists stay testable headless — and importable from every consumer,
which the module that used to own the source wording (app.py, the heaviest in
the package) was not.
"""

from __future__ import annotations

import logging

from .cloud_providers import CLOUD_BACKENDS

log = logging.getLogger(__name__)

# German fine-tune of large-v3-turbo (CTranslate2 conversion of
# primeline/whisper-large-v3-turbo-german, Apache-2.0): same architecture and
# speed as the large-v3-turbo preset, ~28% lower German WER — but German only.
# Referenced by name in transcriber_openvino (no OpenVINO conversion exists).
GERMAN_TURBO_CT2 = "jimmymeister/whisper-large-v3-turbo-german-ct2"

# (model id, short benefit shown in parentheses in the dropdown)
MODEL_CHOICES = [
    ("tiny", "fastest, lowest accuracy, ~75 MB"),
    ("base", "very fast, basic accuracy, ~140 MB"),
    ("small", "recommended — good balance of speed and accuracy, ~490 MB"),
    ("medium", "high accuracy, noticeably slower, ~1.5 GB"),
    ("large-v3", "best accuracy, slow without a GPU, ~3 GB"),
    ("large-v3-turbo", "near large-v3 accuracy at much higher speed, ~1.6 GB"),
    (GERMAN_TURBO_CT2, "German fine-tuned turbo — best German accuracy at turbo speed, ~1.6 GB"),
    ("distil-large-v3", "distilled large — fast, English only, ~1.5 GB"),
    ("distil-large-v3.5", "distilled large v3.5 — English only, faster than turbo, ~1.5 GB"),
    ("tiny.en", "English only — more accurate than tiny for English"),
    ("base.en", "English only — more accurate than base for English"),
    ("small.en", "English only — more accurate than small for English"),
    ("medium.en", "English only — more accurate than medium for English"),
    ("distil-small.en", "distilled English only — very fast"),
    ("distil-medium.en", "distilled English only — fast with good accuracy"),
]

# Model presets that exist only as a CTranslate2 conversion — the OpenVINO
# organisation publishes no pre-converted IR model for them, so pairing one
# with the OpenVINO backend can only fail. Each maps to the closest preset that
# *does* have an OpenVINO conversion, so the UI can offer a working replacement
# instead of pushing the user off the backend they deliberately chose (#112).
# Lives here rather than in transcriber_openvino so the settings window and the
# onboarding wizard can filter their dropdown without importing the backend.
OPENVINO_UNSUPPORTED_MODELS = {
    GERMAN_TURBO_CT2: "large-v3-turbo",
    "distil-large-v3.5": "distil-large-v3",
    "distil-small.en": "small.en",
    "distil-medium.en": "medium.en",
}


def openvino_supports_model(model: str) -> bool:
    """Whether `model` can run on the OpenVINO backend.

    Only the known CT2-only presets are refused. Any other id — a custom
    Hugging Face id in particular — stays allowed: it may well be an OpenVINO
    IR repo, and the backend checks the actual file format before downloading.
    """
    return model not in OPENVINO_UNSUPPORTED_MODELS


def openvino_alternative(model: str) -> str:
    """The preset to offer instead of `model` on the OpenVINO backend — the
    closest conversion that exists. `model` itself when it needs no swap."""
    return OPENVINO_UNSUPPORTED_MODELS.get(model, model)


def models_for_backend(backend: str) -> list[tuple[str, str]]:
    """MODEL_CHOICES narrowed to the presets `backend` can actually run."""
    if backend != "openvino":
        return list(MODEL_CHOICES)
    return [(model, benefit) for model, benefit in MODEL_CHOICES if openvino_supports_model(model)]


# Sentinel entry at the bottom of the read-only model dropdown: activating it
# opens an explicit input dialog for an arbitrary CTranslate2 model id (the
# combo itself takes no free text — accidental typing was once saved verbatim
# as the model id). Never a config value: settings_ui resolves it before
# collecting and falls back to the saved model if it is ever left selected.
CUSTOM_MODEL_LABEL = "Custom model id (Hugging Face)…"

LANGUAGES = [
    ("auto", "Auto-detect"),
    ("de", "German — Deutsch"),
    ("en", "English"),
    ("fr", "French — Français"),
    ("es", "Spanish — Español"),
    ("it", "Italian — Italiano"),
    ("pt", "Portuguese — Português"),
    ("nl", "Dutch — Nederlands"),
    ("pl", "Polish — Polski"),
    ("cs", "Czech — Čeština"),
    ("sk", "Slovak — Slovenčina"),
    ("hu", "Hungarian — Magyar"),
    ("ro", "Romanian — Română"),
    ("bg", "Bulgarian"),
    ("el", "Greek"),
    ("sv", "Swedish — Svenska"),
    ("da", "Danish — Dansk"),
    ("no", "Norwegian — Norsk"),
    ("fi", "Finnish — Suomi"),
    ("ru", "Russian"),
    ("uk", "Ukrainian"),
    ("tr", "Turkish — Türkçe"),
    ("ar", "Arabic"),
    ("he", "Hebrew"),
    ("hi", "Hindi"),
    ("id", "Indonesian"),
    ("vi", "Vietnamese"),
    ("th", "Thai"),
    ("zh", "Chinese"),
    ("ja", "Japanese"),
    ("ko", "Korean"),
    ("ca", "Catalan"),
    ("hr", "Croatian"),
    ("sl", "Slovenian"),
    ("sr", "Serbian"),
]

DEVICES = ["auto", "cpu", "cuda"]
COMPUTE_TYPES = ["auto", "int8", "int8_float16", "float16", "float32"]

# (backend id, label shown in the dropdown) — the engines that run on this PC.
# The hosted ones are `cloud_providers.CLOUD_BACKENDS`: listed on their own, so
# that whatever recommends or offers an engine by itself (Auto-configure, the
# setup wizard) never offers one that sends recordings away (ADR-0015).
BACKENDS = [
    ("faster-whisper", "faster-whisper — NVIDIA GPU (CUDA) / CPU"),
    ("openvino", "OpenVINO — Intel GPU / NPU / CPU"),
    ("parakeet", "Parakeet — fastest engine, NVIDIA GPU (CUDA) / CPU"),
]
OPENVINO_DEVICES = ["auto", "cpu", "gpu", "npu"]

# (config value, label) for "Optimize for:" beside Auto-configure — the device
# class the recommendation is for (autoconfig.recommend's `target`).
AUTOCONFIG_TARGETS = [
    ("auto", "Auto (recommended)"),
    ("cpu", "CPU"),
    ("gpu", "GPU"),
    ("npu", "NPU"),
]

# (config value, label) for "Focus:" below "Optimize for:" — how the
# recommendation weighs accuracy against speed (autoconfig.recommend's
# `focus`). Balanced leans towards accuracy as long as dictation and the live
# features keep up; Quality takes a slower, more accurate model where one
# exists; Speed takes a lighter one where that buys responsiveness.
AUTOCONFIG_FOCUSES = [
    ("quality", "Quality"),
    ("balanced", "Balanced (recommended)"),
    ("speed", "Speed"),
]

# (config value, note in parentheses), MODEL_CHOICES' shape — these dropdowns
# pick a download too. OpenVINO converts whichever preset is selected, so only
# the ratio holds; the Parakeet models share one 0.6B architecture (see
# PARAKEET_MODELS below), hence absolute sizes.
OPENVINO_PRECISIONS = [
    ("int8", "recommended — smallest full-accuracy download, about half of fp16"),
    ("fp16", "most accurate — the largest download, about twice int8"),
    ("int4", "smallest download, at some accuracy cost"),
]
PARAKEET_QUANTIZATIONS = [
    ("int8", "recommended — fast on the CPU, ~0.7 GB"),
    ("fp32", "most accurate, best with a GPU, ~2.5 GB"),
]
# Keys of parakeet_models.MODELS, which holds where each one downloads
# from. All three are the same 0.6B architecture, so the size follows the
# quantization above, not the model — but Fluid Speech Pro's int8 is
# weight-only and decodes about half as fast as the other two on a CPU.
PARAKEET_MODELS = [
    ("parakeet-tdt-0.6b-v3", "NVIDIA's original — 25 languages, auto-detected, ~0.7 GB int8"),
    (
        "parakeet-primeline-de",
        "German fine-tune by primeline — best German accuracy, German only, ~0.7 GB int8",
    ),
    (
        "fluid-speech-pro",
        "Fluid Speech Pro by FluidVoice — more accurate in all 25 languages, "
        "about half as fast on a CPU, ~0.8 GB int8",
    ),
]

# What happens to a finished transcript *besides* being inserted at the cursor.
# (config value, label shown in the dropdown)
CLIPBOARD_COPY_MODES = [
    ("on_failure", "Only when inserting at the cursor fails (recommended)"),
    ("always", "Always — every transcript also stays on the clipboard"),
    ("off", "Never — only insert at the cursor"),
]

# When the stop cue plays. (config value, label shown in the dropdown)
STOP_CUE_STOP = "stop"
STOP_CUE_TEXT = "text"
STOP_CUE_TIMES = [
    (STOP_CUE_STOP, "When the recording stops"),
    (STOP_CUE_TEXT, "When the text is ready"),
]

SYSTEM_DEFAULT_DEVICE = "System default"

# The input devices the last enumeration returned, index → name. Read by
# the tray, whose "Microphone" entry names the configured device every time the
# menu opens and must never ask PortAudio for it: the enumeration runs on the
# Qt main thread and can stall, and a menu that hangs on opening is worse than
# one that names nothing. Written only here, by the functions below that
# enumerate anyway (every Audio page, Home page, wizard and tray-submenu list
# goes through them, and so does every microphone take with a stored index),
# and replaced as a whole — a rebind, never an in-place edit, so a reader on
# any thread sees one complete enumeration or the previous one.
_known_input_devices: dict[int, str] = {}


def _remember_input_devices(devices: list[tuple[int, str]]) -> None:
    global _known_input_devices
    _known_input_devices = {idx: str(name) for idx, name in devices}


def known_input_device_name(device) -> str | None:
    """The name of the configured input device, from what is already known —
    never from PortAudio, so it is safe on the Qt main thread at any moment.

    `None` (the default device) is the System default. A stored index gives
    the name the last enumeration listed it under, or None when nothing has
    enumerated yet or that index was not in the list — the caller then names
    no device rather than guessing one. PortAudio's list changes only with a
    re-scan (`device_scan.rescan`). A hand-edited device *name* (sounddevice
    accepts one) is shown as it is.
    """
    if device is None:
        return SYSTEM_DEFAULT_DEVICE
    if isinstance(device, bool):
        return None  # `true` equals 1 in Python and is not a device
    if isinstance(device, int):
        return _known_input_devices.get(device)
    if isinstance(device, str) and device.strip():
        return device.strip()
    return None


def microphone_in_use(cfg) -> str | None:
    """What the tray and the Home hub call the microphone the next take records
    from: the configured one, or the system default while that is not listed.
    None as for `known_input_device_name`, which answers for an index without
    a name."""
    from .device_picks import stored

    pick = stored(cfg, SOURCE_MIC)
    if not pick.name and pick.missing is None:
        return known_input_device_name(cfg["input_device"])
    if not _known_input_devices:
        return None
    listed = pick.missing is None and pick.name in _known_input_devices.values()
    return pick.name if listed else SYSTEM_DEFAULT_DEVICE


# The recording source of a take: the microphone, or what the computer is
# playing (#191). app.py, the tray, the floating icon, the Home hub and the
# assistant profiles all pass these around.
SOURCE_MIC = "mic"
SOURCE_SYSTEM = "system"
# Where a take can come from without being recorded: a file the user picked
# (audio_file). It has no device and no hotkey, so nothing routes by it.
SOURCE_FILE = "file"

# How a message names each source. Load-bearing wording: a system-audio take
# reporting "the microphone stream ended unexpectedly" sends the user to a
# setting — and a device — that is working fine, so every message about a
# running take is built from `source_label`.
#
# Here rather than in app.py because five modules name the same take: the
# notifications, the tray status, the tray menu, the floating icon and the Home
# hero. Four of them used to spell "system audio" as their own literal, and the
# fifth had to import app.py — the heaviest module in the package — from inside
# a method just to read a string.
_SOURCE_LABELS = {
    SOURCE_MIC: "microphone", SOURCE_SYSTEM: "system audio", SOURCE_FILE: "audio file",
}

# Every source a take can record from — the registry the routing goes through
# (see `known_source`). Derived from the labels rather than typed a second
# time: a registered source with no label of its own would be named after the
# microphone, which is the silent wrong answer the registry exists to stop.
SOURCES = tuple(source for source in _SOURCE_LABELS if source != SOURCE_FILE)
# …and every source a kept recording can name (`failed_takes`).
TAKE_SOURCES = tuple(_SOURCE_LABELS)

# The unregistered source values the log has already named, so one of them is
# reported once instead of on every notification about the take. Keyed by
# repr(), which is defined for the unhashable payloads a `post()` can carry.
_UNKNOWN_SOURCES_LOGGED: set[str] = set()


def known_source(source, among: tuple[str, ...] = SOURCES) -> str | None:
    """`source` when it is one of the registered recording sources, else None.
    `among` is `TAKE_SOURCES` where a take is only named, not routed.

    Membership is what routes a take: `app.event_source` picks the source an
    event belongs to, `app.hotkey_mode` reads that source's own config section,
    and `source_label` names it. All three used to *fall through* to the
    microphone for anything they did not recognize, which is the right answer
    for a payload-free ``post("toggle")`` — the tray, the floating icon and the
    Home button have always posted one, and it means the microphone — but was
    also the answer for a source that exists and is simply not listed: a third
    source would be recorded from the wrong device, read from the wrong config
    section and called "microphone" in every notification, without an
    exception or a log line anywhere.

    So `None` — no source named at all — stays the silent, documented case,
    while a value that names something unregistered is logged once per value.
    Callers still get a usable answer out of it (``known_source(x) or
    SOURCE_MIC``): a take that is really running has to be routed and described
    somehow, and the log line is what keeps that guess from being invisible.

    Compared by == over the registry rather than by dict lookup, so an
    unhashable payload cannot raise inside a notification path.
    """
    for known in among:
        if source == known:
            return known
    if source is not None:
        key = repr(source)
        if key not in _UNKNOWN_SOURCES_LOGGED:
            _UNKNOWN_SOURCES_LOGGED.add(key)
            log.warning("unknown recording source %s — treating it as the microphone", key)
    return None


def source_label(source) -> str:
    """The name a notification gives one of the recording sources.

    Anything unregistered reads as the microphone: the source travels through
    the event queue as an event payload, and a take that is really running has
    to be described somehow rather than named after a payload nobody sent. What
    is *not* registered is logged there — see `known_source`.
    """
    return _SOURCE_LABELS[known_source(source, TAKE_SOURCES) or SOURCE_MIC]


# ------------------------------------------------------- value -> label


def duration_label(seconds) -> str:
    """A length of time in the units a person reads it in: "45 s", "5 min",
    "1 min 30 s", "1 h 15 min". Fractions of a second are dropped.

    "" for anything that is no length — a word, null, NaN, infinity, a
    negative number: the value may come from a hand-edited config.json, and
    the caller knows its own default."""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError, OverflowError):
        return ""
    if total < 0:
        return ""
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{n} {unit}" for n, unit in ((hours, "h"), (minutes, "min"), (secs, "s")) if n]
    return " ".join(parts) or "0 s"


def language_label(code: str) -> str:
    for lang_code, name in LANGUAGES:
        if lang_code == code:
            return f"{name} [{lang_code}]" if lang_code != "auto" else name
    return code


def model_label(name: str) -> str:
    for model, benefit in MODEL_CHOICES:
        if model == name:
            return f"{model}  ({benefit})"
    return name


def choice_label(choices: list[tuple[str, str]], value: str) -> str:
    """"<value>  (<note>)", or the bare value — a hand-edited one has no note."""
    for item, note in choices:
        if item == value:
            return f"{item}  ({note})"
    return value


def choice_labels(choices: list[tuple[str, str]]) -> list[str]:
    return [choice_label(choices, value) for value, _note in choices]


def backend_label(backend: str) -> str:
    for backend_id, label in (*BACKENDS, *CLOUD_BACKENDS):
        if backend_id == backend:
            return label
    return backend


def clipboard_copy_mode(value: str) -> str:
    """`value` narrowed to a clipboard mode this code knows.

    config.json is untrusted input, and the modes differ in what they promise:
    an unrecognised string must fall back to the default safety net, never to
    "off" — that would leave a failed insertion with nowhere to recover from
    while the settings dropdown still shows something else.
    """
    for mode, _ in CLIPBOARD_COPY_MODES:
        if value == mode:
            return mode
    log.warning("unknown clipboard_copy value %r — using %r", value, CLIPBOARD_COPY_MODES[0][0])
    return CLIPBOARD_COPY_MODES[0][0]


def stop_cue_time(value: str) -> str:
    """When the stop cue plays, as a value of `STOP_CUE_TIMES`; one this code
    does not know plays it when the recording stops."""
    return value if value == STOP_CUE_TEXT else STOP_CUE_STOP


def clipboard_copy_label(mode: str) -> str:
    for value, label in CLIPBOARD_COPY_MODES:
        if value == mode:
            return label
    return CLIPBOARD_COPY_MODES[0][1]


# ------------------------------------------------------- label -> value


def language_from_label(label: str) -> str:
    for code, _ in LANGUAGES:
        if label == language_label(code):
            return code
    return label.strip() or "auto"


def model_from_label(label: str) -> str:
    label = label.strip()
    for model, _ in MODEL_CHOICES:
        if label == model_label(model):
            return model
    # Custom Hugging Face model id typed by the user — keep it verbatim.
    return label or "small"


def choice_value(choices: list[tuple[str, str]], label: str) -> str:
    """Inverse of :func:`choice_label` — an unlisted label is its own value."""
    label = label.strip()
    for item, _note in choices:
        if label == choice_label(choices, item):
            return item
    return label or choices[0][0]


def backend_from_label(label: str) -> str:
    for backend, full_label in (*BACKENDS, *CLOUD_BACKENDS):
        if label == full_label:
            return backend
    return "faster-whisper"


def clipboard_copy_from_label(label: str) -> str:
    for mode, full_label in CLIPBOARD_COPY_MODES:
        if label == full_label:
            return mode
    return CLIPBOARD_COPY_MODES[0][0]


def resolve_input_device(
    index: int | None,
    devices: list[tuple[int, str]] | None = None,
    name: str = "",
    missing=None,
) -> tuple[int | None, str | None]:
    """The device to actually record from, plus the sentence to show when that
    is not the one the user configured (None = nothing to report).

    ``input_device`` is stored as a PortAudio index, and those are positional:
    unplug the USB headset the app was pointed at — or plug in a webcam — and
    the index either points at nothing (PortAudio raises, and the dictation is
    lost with a message naming no fix) or at a device that is simply no longer
    the same microphone. `name` is what tells the two apart, and `missing` that
    a re-scan did not find it (`device_picks`, which has the rule). Falling back
    to the system default keeps the take, and saying so is what stops it from
    being a silent swap.

    `devices` is injectable so the rule is testable headlessly; left out,
    PortAudio's list is read — the one from its last (re-)scan, so a microphone
    unplugged since is still in it, and one plugged in since is not. App
    re-scans when that shows, and asks here again. An enumeration that fails or
    comes back empty passes the configured index through untouched: it cannot
    tell "this microphone is gone" from "PortAudio could not be asked", and
    guessing here would move a recording off a device that works.

    Only a real index is checked. `input_device` has a `null` default, so the
    config merge passes anything stored under it through unvalidated, and
    sounddevice additionally accepts a device *name* — a value that is not an
    int is therefore not necessarily broken, and is left for PortAudio to
    resolve rather than being overruled here on a list it cannot be compared
    against. (`bool` is an int subclass, and `True` is not a device.)
    """
    from .device_picks import Pick, lookup
    from .device_scan import InputDevice

    if not isinstance(index, int) or isinstance(index, bool):
        return index, None
    if devices is None:
        try:
            from .audio import list_input_devices

            devices = list_input_devices()
        except Exception:
            log.exception("could not check whether the selected microphone still exists")
            return index, None
        _remember_input_devices(devices)
    if missing is None and not devices:
        return index, None
    listed = [InputDevice(idx, listed_name) for idx, listed_name in devices]
    device = lookup(Pick(index, name, missing), listed, SOURCE_MIC)
    if device is not None:
        return device.index, None
    if name:
        return None, (
            f"The microphone “{name}” is no longer available — recording with the "
            "system default instead until it is back. Settings → Audio lists the others."
        )
    return None, (
        "The microphone selected in the settings is no longer available — "
        "recording with the system default instead. Pick it again under "
        "Settings → Audio."
    )


def input_device_from_label(label: str) -> int | None:
    """Parse the "<index>: <name>" dropdown entry; None = system default
    (also for the inline error entry, which has no numeric prefix)."""
    if not label or label == SYSTEM_DEFAULT_DEVICE or ":" not in label:
        return None
    try:
        return int(label.split(":", 1)[0])
    except ValueError:
        return None


def input_device_name_from_label(label: str) -> str:
    """The device name in an "<index>: <name>" entry, to the last blank (MME
    cuts names at 31 characters, wherever that is); "" where there is none."""
    if input_device_from_label(label) is None:
        return ""
    return label.split(":", 1)[1].removeprefix(" ")


def absent_microphone_label(pick) -> str:
    """The entry for a `device_picks.Pick` that is not listed right now. It
    keeps the pick through a Save and is no device to record from: the index
    in it may be another one's by now."""
    name = f" {pick.name}" if pick.name else ""
    return f"{pick.index}:{name} (not available right now)"


def listed_microphone(pick, labels: list[str]) -> str | None:
    """The one of `labels` (:func:`input_device_choices`) that `pick` stands
    for, None when its microphone is not among them."""
    from .device_picks import lookup
    from .device_scan import InputDevice

    if pick.index is None:
        return SYSTEM_DEFAULT_DEVICE
    listed = [
        InputDevice(index, input_device_name_from_label(label))
        for label in labels
        if (index := input_device_from_label(label)) is not None
    ]
    device = lookup(pick, listed, SOURCE_MIC)
    return None if device is None else f"{device.index}: {device.name}"


def fill_microphone_combo(combo, pick, labels: list[str]) -> None:
    """Fill an Input device box (Settings, setup wizard) with `labels`, `pick`
    selected — in a row of its own while its microphone is not among them, so
    that a Save keeps it."""
    current = listed_microphone(pick, labels)
    combo.clear()
    combo.addItems(labels)
    if current is None:
        # The pick as the row's data: a label cannot say that it is missing.
        current = absent_microphone_label(pick)
        combo.addItem(current, pick)
        combo.setCurrentIndex(combo.count() - 1)
    else:
        combo.setCurrentText(current)


def microphone_in_combo(combo):
    """The `device_picks.Pick` selected in an Input device box."""
    from .device_picks import Pick

    label, absent = combo.currentText(), combo.currentData()
    if absent is not None:
        return absent
    return Pick(input_device_from_label(label), input_device_name_from_label(label))


def testable_microphone(pick) -> tuple[int | None, str | None]:
    """The device a test of the selected microphone records from, or why there
    is none: a verdict on the system default in its place would mislead."""
    device, note = resolve_input_device(pick.index, name=pick.name, missing=pick.missing)
    if note is None:
        return device, None
    return None, (
        "The selected microphone is not available right now — plug it in and press "
        "Refresh next to the list, or pick another one."
    )


# Ready-made mute targets for the apps people actually dictate next to, so the
# keybind doesn't have to be looked up. Ships as the default target list (all
# disabled) and backs the "Add app" menu on the Integrations page.
#
# `note` is the part that a bare key combination can't carry: this feature
# synthesizes an app's *global* mute keybind, and most of these apps only listen
# for theirs while their own window has focus. An app-local shortcut would make
# the target a silent no-op — so each preset says what it still needs. Discord
# is the only one that works untouched, which is why it comes first.
#
# Display-only, and deliberately not stored in config.json: `mute_preset_note`
# looks it up by name, so the config schema stays name/enabled/mode/hotkey.
MUTE_PRESETS = [
    {
        "name": "Discord",
        "hotkey": "<ctrl>+<shift>+m",
        "mode": "toggle",
        "note": "Discord's built-in Toggle Mute keybind — global already, nothing "
                "to set up. For push-to-mute instead, bind a “Push to Mute” key "
                "under User Settings → Keybinds and switch the mode above.",
    },
    {
        "name": "Zoom",
        "hotkey": "<alt>+a",
        "mode": "toggle",
        "note": "Zoom's mute shortcut. Tick Settings → Keyboard Shortcuts → "
                "“Enable Global Shortcut” next to it, or Zoom only reacts while "
                "its own window has focus.",
    },
    {
        "name": "Slack",
        "hotkey": "<ctrl>+<shift>+<space>",
        "mode": "toggle",
        "note": "Mutes a Slack huddle. Turn on Preferences → Audio & video → "
                "“When Slack is in the background: allow keyboard shortcut to "
                "mute”, or it only works while Slack has focus.",
    },
    {
        "name": "Microsoft Teams",
        "hotkey": "<ctrl>+<shift>+m",
        "mode": "toggle",
        "note": "Teams' mute shortcut — but Teams only reacts while its own "
                "window has focus, and offers no global keybind at all. On "
                "Windows 11, Win+Alt+K mutes the call system-wide instead: enter "
                "that here and test it before relying on it.",
    },
    {
        "name": "OBS Studio",
        "hotkey": "",
        "mode": "hold",
        "note": "OBS ships no mute hotkey — set one under Settings → Hotkeys at "
                "your Mic/Aux source (“Push-to-mute” for this mode, or the same "
                "key on both “Mute” and “Unmute” for Toggle) and copy it here. "
                "OBS hotkeys are global, so it works once a key is set.",
    },
]


def mute_preset_note(name: str) -> str:
    """The setup note for a preset target, matched by name — "" for a custom or
    renamed entry, which simply shows no note."""
    wanted = (name or "").strip().casefold()
    for preset in MUTE_PRESETS:
        if preset["name"].casefold() == wanted:
            return preset["note"]
    return ""


def default_mute_targets() -> list[dict]:
    """The presets as fresh config entries, all disabled: every one of them
    needs the matching keybind to exist in the target app, and half of them need
    a setting turned on there first. Enabling any by default would mute — or
    silently fail to mute — without the user ever choosing it."""
    return [
        {
            "name": preset["name"],
            "enabled": False,
            "mode": preset["mode"],
            "hotkey": preset["hotkey"],
        }
        for preset in MUTE_PRESETS
    ]


def input_device_choices(current_index: int | None = None) -> tuple[list[str], str]:
    """Labels for the input-device dropdown and the entry to preselect for
    `current_index`. An enumeration failure yields an inline error entry
    instead of raising, so the dropdown always renders."""
    values = [SYSTEM_DEFAULT_DEVICE]
    current = SYSTEM_DEFAULT_DEVICE
    try:
        from .audio import list_input_devices

        devices = list_input_devices()
        _remember_input_devices(devices)
        for idx, name in devices:
            entry = f"{idx}: {name}"
            values.append(entry)
            if current_index == idx:
                current = entry
    except Exception:
        # The exception text belongs in the log, not in a dropdown: a user
        # picking a microphone gets no use out of "PortAudioError: ..." or a
        # missing-module traceback line, and it is already logged in full.
        log.exception("could not list audio devices")
        values.append("(could not read the microphone list — see the log file)")
    return values, current
