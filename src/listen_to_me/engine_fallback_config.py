"""The settings of the main and the fallback engine as the parts that use them
read them: which of the two `cfg` describes, the limits of the switch, and how
an engine is named in a message (#524). Qt-free."""

from __future__ import annotations

from . import cloud_providers
from .config import clamp_setting

# The keys that make an engine. The fallback engine reads these from the
# `vram_fallback` section and everything else — language, prompt, beam size,
# model folder, CPU threads — from the config proper.
ENGINE_KEYS = (
    "backend",
    "model",
    "device",
    "compute_type",
    "openvino_device",
    "openvino_precision",
    "parakeet_model",
    "parakeet_quantization",
    "cloud_model",
)


class FallbackConfig:
    """`cfg` as the fallback engine reads it: `ENGINE_KEYS` come from the
    `vram_fallback` section, every other key from `cfg` itself. Read live, so
    a saved change reaches the transcriber on its next use like any other."""

    # For a transcriber whose message names a setting: the fallback engine's
    # are fields of their own on the Engine page.
    is_fallback = True

    def __init__(self, cfg):
        self._cfg = cfg

    def __getitem__(self, key: str):
        if key in ENGINE_KEYS:
            return self._cfg["vram_fallback"][key]
        return self._cfg[key]


def running_config(app):
    """The config as the engine transcribing right now reads it: `app.cfg`, or
    its `FallbackConfig` while the fallback engine runs. Whatever names or
    describes the *running* engine asks here — `app.cfg["backend"]` and
    `app.cfg["model"]` are the main engine, running or not (#534). getattr:
    the tray and the settings window run on stubs without a transcriber."""
    cfg = getattr(getattr(app, "transcriber", None), "cfg", None)
    return app.cfg if cfg is None else cfg


def live_preview(app) -> bool:
    """Whether a take shows its words while it runs. Every engine can: one on
    this PC looks at the recording again and again (`App._live_preview_loop`),
    a hosted one gets it once, as it is spoken (`cloud_live`). The one condition
    for the bubble and for what fills it."""
    return bool(app.cfg["overlay"]["live_preview"])


def say_live_text_is_sent(app) -> None:
    """Tell the user, once per config, that the live text of the take that has
    just begun goes to a hosted engine, and what that costs. Main thread.
    Without notifications nobody would see it, so it then stays to be said."""
    cfg, transcriber = app.cfg, getattr(app, "transcriber", None)
    if cfg["overlay"]["live_preview_cloud_told"] or not cfg["notifications"]:
        return
    if not cloud_providers.is_cloud(getattr(transcriber, "backend", None)):
        return
    fallback = getattr(app, "engine_fallback", None)
    if not transcriber.loaded or (
        fallback is not None and fallback.engine_for_take(transcriber) is not transcriber
    ):
        return  # `cloud_live.start` sends nothing then
    provider, _conn, model = transcriber.settings()
    who = cloud_providers.provider_name(provider)
    if cloud_providers.streams(provider, model):
        sent = f"{who} gets the recording while you speak."
    else:
        sent = f"{who} gets each phrase while you speak, which doubles the cost."
    # The Engine page has the switch for a hosted main engine only.
    page = "Engine" if cloud_providers.is_cloud(cfg["backend"]) else "Overlay"
    app.notify(f"Live text is on: {sent} Switch it off under Settings → {page}.")
    cfg["overlay"]["live_preview_cloud_told"] = True
    cfg.save()  # logs its own failure


def note_live_text_seen(cfg) -> None:
    """The Settings window was saved: with a hosted engine and live text on, its
    Engine page has just said what `say_live_text_is_sent` would."""
    if cfg["overlay"]["live_preview"] and cloud_providers.is_cloud(cfg["backend"]):
        cfg["overlay"]["live_preview_cloud_told"] = True


def enabled(cfg) -> bool:
    return bool(cfg["vram_fallback"]["enabled"])


def threshold(cfg) -> float:
    """The usage in percent at which the fallback engine takes over."""
    value = cfg["vram_fallback"]["threshold_percent"]
    return float(clamp_setting("vram_fallback.threshold_percent", value, 10, 99))


def interval(cfg) -> float:
    """Seconds between two readings of the graphics memory."""
    value = cfg["vram_fallback"]["interval_seconds"]
    return float(clamp_setting("vram_fallback.interval_seconds", value, 1, 600))


def retry_interval(cfg) -> float:
    """Seconds between two questions to a hosted engine that did not answer."""
    value = cfg["vram_fallback"]["cloud_retry_seconds"]
    return float(clamp_setting("vram_fallback.cloud_retry_seconds", value, 10, 3600))


def describe_engine(cfg) -> str:
    """One short line naming the engine `cfg` selects, e.g.
    "openvino · small · npu" — for the notification and the status line."""
    backend = cfg["backend"]
    if cloud_providers.is_cloud(backend):
        return cloud_providers.describe(cfg)
    if backend == "openvino":
        return f"openvino · {cfg['model']} · {cfg['openvino_device']}"
    if backend == "parakeet":
        return f"parakeet · {cfg['parakeet_model']} · {cfg['device']}"
    return f"{backend} · {cfg['model']} · {cfg['device']}"


def describe_transcriber(transcriber) -> str:
    """`describe_engine` for an engine in use. One whose device failed runs on
    the CPU for the rest of the session, but its notice comes only once, so
    every later line has to say it too (#534)."""
    text = describe_engine(transcriber.cfg)
    if getattr(transcriber, "_forced_cpu", False):
        text += " failed, running on the CPU"
    return text
