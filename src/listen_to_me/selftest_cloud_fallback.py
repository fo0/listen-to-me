"""The self-test's checks for a hosted engine and the fallback engine together
(ADR-0015), wired up in `selftest.py`. The provider is a function, the check
thread is asked by hand, and nothing waits for a clock."""

from __future__ import annotations

import contextlib
import types

from .selftest_cloud import cloud_config


class _Local:
    """An engine on this PC, as far as the fallback looks at one."""

    def __init__(self, cfg):
        self.cfg, self.backend = cfg, cfg["backend"]
        self.loaded, self.broken = False, False

    def ensure_loaded(self, **_kw) -> None:
        if self.broken:
            raise RuntimeError("no such model")
        self.loaded = True

    def transcribe(self, _audio, **_kw) -> str:
        return "from this PC"

    def unload(self) -> str:
        was, self.loaded = self.loaded, False
        return "unloaded" if was else "not_loaded"


@contextlib.contextmanager
def _app(cfg, vram_percent: int = 10):
    """An app with its fallback engine and `app.provider`: the kind of failure
    the hosted engine meets for a take and for the question whether it is back,
    None for an answer. `app.down` limits it to one provider."""
    from . import engine_fallback, transcriber_cloud, vram
    from .cloud_client import CloudError
    from .cloud_providers import is_cloud

    app = types.SimpleNamespace(
        cfg=cfg, state="idle", notes=[], posts=[], progress=None, takes=[], asked=[],
        provider={"take": None, "list": None}, down="", vram_percent=vram_percent,
    )
    app.notify = lambda message, force=False: app.notes.append(message)
    app.post = lambda *event: app.posts.append(event)
    app.unload_test_copy = lambda: False

    def answer(what, log):
        def call(provider, *_args, **_limits):
            log.append(provider)
            kind = app.provider[what] if app.down in ("", provider) else None
            if isinstance(kind, Exception):
                raise kind
            if kind is not None:
                raise CloudError(f"{provider} said {kind}", kind)
            return "from the provider"

        return call

    names = ("transcribe", "list_models")
    saved = {name: getattr(transcriber_cloud, name) for name in names}
    create = engine_fallback.create_transcriber
    transcriber_cloud.transcribe = answer("take", app.takes)
    transcriber_cloud.list_models = answer("list", app.asked)
    engine_fallback.create_transcriber = lambda view: (
        create(view) if is_cloud(view["backend"]) else _Local(view)
    )
    app.transcriber = engine_fallback.create_transcriber(cfg)
    fallback = engine_fallback.EngineFallback(
        app, read=lambda: vram.Reading(used=app.vram_percent, total=100)
    )
    # The check thread is `_check` below: one round of it, when a test says so.
    fallback._start_thread = lambda: None
    app.engine_fallback = fallback
    fallback.sync()
    try:
        yield app, fallback
    finally:
        fallback.stop()
        engine_fallback.create_transcriber = create
        for name, function in saved.items():
            setattr(transcriber_cloud, name, function)


def _take(app) -> str:
    """One recording, the way `App._process` runs it."""
    from .failed_takes_flow import TakeEngine, transcribe

    app.state = "processing"
    engine = TakeEngine(app)
    try:
        return transcribe(app, engine, [0.0] * 1600, auto_retry=True)
    except Exception as exc:
        app.engine_fallback.take_failed(exc, engine.transcriber)
        return f"failed: {exc}"
    finally:
        app.state = "idle"


def _check(app) -> None:
    """One round of the check thread, and what it posts applied."""
    app.engine_fallback.tick()
    while app.posts:
        app.engine_fallback.apply(app.posts.pop(0)[1])


def cloud_outage_brings_the_fallback_engine() -> None:
    """A provider that does not answer: the take that found out is transcribed
    on the fallback engine, the next ones do not ask it at all, and the app
    returns once it answers again — said once each."""
    from .engine_fallback_config import live_preview

    cfg = cloud_config("openai", enabled=True, backend="faster-whisper")
    with _app(cfg) as (app, fallback):
        assert _take(app) == "from the provider" and not app.notes
        _check(app)
        assert app.asked == [], "a provider that works is not asked whether it does"

        cfg["overlay"]["live_preview"] = True
        assert live_preview(app), "a hosted engine shows the words of a take, too"
        app.provider.update(take="unreachable", list="unreachable")
        assert _take(app) == "from this PC", app.notes
        # The next recording can be done before the switch is.
        assert _take(app) == "from this PC" and len(app.takes) == 2, app.takes
        _check(app)
        assert fallback.active and app.transcriber is fallback.fallback
        assert live_preview(app), "as does the engine on this PC"
        (note,) = app.notes
        assert "OpenAI does not answer" in note and "until it answers again" in note, note
        assert "OpenAI has not answered since" in fallback.status_text(), fallback.status_text()

        fallback.ask_now()
        _check(app)
        assert fallback.active and app.asked == ["openai"], "still no answer"
        app.provider.update(take=None, list=None)
        fallback.ask_now()
        _check(app)
        assert not fallback.active and app.notes[1:] == [
            "OpenAI answers again — back on the main engine."
        ], app.notes
        assert _take(app) == "from the provider" and not fallback.waiting


def cloud_outage_waits_longer_each_time() -> None:
    """A used-up quota still lists the models, so asking says "back" while the
    next take fails: the wait doubles until one works. A wrong key ends with
    a new one in Settings, a refused recording with itself."""
    cfg = cloud_config("openai", enabled=True, backend="faster-whisper")
    with _app(cfg) as (app, fallback):
        app.provider["take"] = "busy"
        waits = []
        for _round in range(3):
            assert _take(app) == "from this PC"
            waits.append(fallback._outages.current.wait)
            _check(app)
            fallback.ask_now()
            _check(app)
            assert not fallback.active
        assert waits == [60, 120, 240], waits
        app.provider["take"] = None
        assert _take(app) == "from the provider"

        app.provider.update(take="key", list="key")
        _take(app)
        _check(app)
        assert fallback.active and "did not accept the API key" in app.notes[-1], app.notes
        cfg["cloud"]["openai"]["api_key"] = "sk-new"
        fallback.sync()
        assert not fallback.active and not fallback.waiting

        app.provider.update(take="rejected", list=None)
        assert _take(app) == "from this PC" and "This recording" in app.notes[-1], app.notes
        _check(app)
        assert not fallback.active, "one refused recording is no outage"


def cloud_outage_is_about_one_engine() -> None:
    """With a hosted fallback engine as well, its takes do not shorten the wait
    for the main one. A key changed while a take fails is not blamed for it, and
    a question that breaks in another way than expected is not asked nonstop."""
    cfg = cloud_config("openai", enabled=True, backend="google")
    with _app(cfg) as (app, fallback):
        app.down, app.provider["take"] = "openai", "busy"
        waits = []
        for _round in range(3):
            assert _take(app) == "from the provider"
            waits.append(fallback._outages.current.wait)
            _check(app)
            assert _take(app) == "from the provider" and app.takes[-1] == "google"
            fallback.ask_now()
            _check(app)
            assert not fallback.active
        assert waits == [60, 120, 240], waits

        app.provider.update(take="unreachable", list=OSError("no certificate bundle"))
        _take(app)
        _check(app)
        fallback.ask_now()
        try:
            _check(app)
        except OSError:
            pass  # the thread logs it
        assert fallback._outages.current.seconds_left() > 10 and fallback._pause() > 10

        fallback._outages.forget()
        fallback.sync()
        engine = fallback.primary
        engine.transcribe = lambda audio, **_kw: _saved_meanwhile(cfg, engine, audio)
        assert _take(app) == "from the provider" and not fallback.waiting, app.notes
        assert "This recording" in app.notes[-1], app.notes


    # Three outages in a row are none of the next engine's.
    cfg = cloud_config("openai", enabled=True, backend="faster-whisper")
    with _app(cfg) as (app, fallback):
        app.provider["take"] = "busy"
        for _round in range(3):
            _take(app)
            _check(app)
            fallback.ask_now()
            _check(app)
        cfg["backend"] = "google"
        fallback.sync()
        _take(app)
        assert fallback._outages.current.wait == 60, fallback._outages.current.wait


def _saved_meanwhile(cfg, engine, audio) -> str:
    """The take of `engine`, with another key saved before it fails."""
    try:
        return type(engine).transcribe(engine, audio)
    finally:
        cfg["cloud"]["openai"]["api_key"] = "sk-new"


def cloud_without_a_way_out_says_so() -> None:
    """Without a fallback engine, or with one that cannot load, the take fails
    with the provider's own reason; only a silent provider is asked twice."""
    with _app(cloud_config("openai", enabled=False)) as (app, _fallback):
        app.cfg["transcription_auto_retry"] = True
        app.provider["take"] = "rejected"
        assert _take(app) == "failed: openai said rejected" and len(app.takes) == 1
        app.provider["take"] = "unreachable"
        assert _take(app) == "failed: openai said unreachable" and len(app.takes) == 3

    with _app(cloud_config("openai", enabled=True, backend="faster-whisper")) as (app, fallback):
        app.provider.update(take="unreachable", list="unreachable")
        fallback.fallback.broken = True
        assert _take(app) == "failed: no such model"
        assert "could not load" in app.notes[-1], app.notes
        _check(app)
        assert not fallback.active and _take(app) == "failed: openai said unreachable"

    # The same with the fallback engine active already: the way back waits for
    # the end of the take, and the thread must not sleep until the provider is
    # asked again.
    with _app(cloud_config("openai", enabled=True, backend="faster-whisper")) as (app, fallback):
        app.provider.update(take="unreachable", list="unreachable")
        _take(app)
        _check(app)
        assert fallback.active and fallback._pause() > 10
        fallback.fallback.unload()
        fallback.fallback.broken = True
        fallback._poke.clear()
        _take(app)
        assert fallback._poke.is_set() and fallback._pause() <= 1
        _check(app)
        assert not fallback.active


def cloud_stands_in_for_a_full_card() -> None:
    """A hosted engine as the fallback of one on this PC: it runs while the
    graphics card is full, and a provider that does not answer then leaves the
    main engine to do the take."""
    cfg = cloud_config("faster-whisper", enabled=True, backend="litellm", cloud_model="whisper")
    with _app(cfg, vram_percent=95) as (app, fallback):
        for _reading in range(4):
            _check(app)
        assert fallback.active and _take(app) == "from the provider", app.notes
        assert "LiteLLM · whisper" in app.notes[0], app.notes
        app.provider.update(take="unreachable", list="unreachable")
        assert _take(app) == "from this PC" and "the main engine" in app.notes[-1], app.notes
        _check(app)
        assert not fallback.active and "LiteLLM has not answered" in fallback.status_text()


LIGHT_CHECKS = [
    ("cloud outage brings the fallback engine", cloud_outage_brings_the_fallback_engine),
    ("cloud outage waits longer each time", cloud_outage_waits_longer_each_time),
    ("cloud outage is about one engine", cloud_outage_is_about_one_engine),
    ("cloud without a way out says so", cloud_without_a_way_out_says_so),
    ("cloud stands in for a full card", cloud_stands_in_for_a_full_card),
]
