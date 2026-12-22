"""App-wide "ignore SSL certificates" switch for corporate proxies.

Corporate proxies often intercept HTTPS with a self-signed certificate that
Python's trust store does not know, which makes every outbound TLS connection
fail — the Whisper model download from Hugging Face, the update check on
GitHub and the optional assistant API alike. ``cfg["insecure_ssl"]`` turns
certificate verification off app-wide as an explicit, off-by-default opt-in
for exactly that environment. While it is on, connections are still encrypted
but no longer authenticated (a man-in-the-middle would not be detected) —
that trade-off is the user's informed choice.

**The switch covers every outbound connection, the updater included**
(ADR-0006, superseding ADR-0002): model downloads, the assistant, the GitHub
releases API and the exe download. A switch that half of the app's network
paths ignore only looks like it works — behind an intercepting proxy the
updater would keep failing with no way out. The update path stays the most
dangerous one (its download replaces the running program), so it keeps the
checks that do not depend on the certificate — the HTTPS/GitHub host allowlist
and the size/sha256 verification — logs every unverified request, and the
Settings confirmation says so before the download starts.

The same client factory is where a model download gets its timeouts, switch on
or off: see :func:`bound_hub_requests`.

Qt-free, and ``urllib3``/``huggingface_hub``/``httpx(2)`` are only imported once
the switch is actually enabled or a model has to be downloaded, so ``--version``
and the headless smoke test stay fast.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)

# Seconds a Hugging Face server (or the proxy in front of it) may stay silent
# before a request is given up: the hub's own limit for its file requests
# (HF_HUB_DOWNLOAD_TIMEOUT), which its metadata requests lack.
_HUB_TIMEOUT_S = 10.0

_insecure = False
# Whether the huggingface_hub client factory currently matches _insecure. A
# failed reconfiguration leaves it False so the next apply_insecure_ssl call
# (every settings save) retries instead of no-opping until restart.
_hub_synced = True
# Whether a client factory of this module — the one with the timeouts — is
# installed in huggingface_hub, and the lock around installing one: downloads
# start on worker threads, the switch is applied on the main thread.
_hub_bounded = False
_hub_lock = threading.Lock()


def verify() -> bool:
    """Value for the ``verify=`` parameter of the app's ``requests`` calls
    (the assistant and the updater): False while the insecure-SSL switch is
    on."""
    return not _insecure


def describe_error(exc: BaseException) -> str:
    """One sentence a user can act on, for a failed outbound request.

    ``requests`` renders an unreachable host as its whole transport chain —
    ``HTTPSConnectionPool(host='api.github.com', port=443): Max retries
    exceeded with url: … (Caused by NewConnectionError(…))`` — and the settings
    window put that verbatim into a one-line status label: a stack-trace
    fragment where a next step belongs.

    Only the transport failures are translated. The app's own errors
    (``AssistantError``, ``UpdateTrustError``) and an HTTP status raised by
    ``raise_for_status`` already carry wording written for the user, so they
    pass through untouched — as does anything else, which keeps this safe to
    wrap around a broad ``except``.

    Qt-free, and ``requests`` is imported only once there is an exception to
    describe, so nothing here is on the ``--version`` / smoke-test path.
    """
    try:
        import requests
    except Exception:  # requests not installed — nothing to recognise
        return str(exc) or exc.__class__.__name__
    errors = requests.exceptions
    # SSLError and ConnectTimeout are both ConnectionError subclasses, so the
    # specific cases have to be asked first.
    if isinstance(exc, errors.SSLError):
        return (
            "the TLS certificate could not be verified. Behind a corporate proxy "
            "that intercepts HTTPS, switch “Ignore SSL certificate errors” on in "
            "Settings → General → Network."
        )
    if isinstance(exc, errors.Timeout):
        return "the server did not answer in time. Check that it is running, then try again."
    if isinstance(exc, errors.ConnectionError):
        return (
            "the server could not be reached. Check the address and your network "
            "connection (a proxy or firewall may be blocking it)."
        )
    if isinstance(exc, (errors.MissingSchema, errors.InvalidURL)):
        return "the address is not a usable URL — it has to start with http:// or https://."
    return str(exc) or exc.__class__.__name__


def apply_insecure_ssl(enabled: bool) -> None:
    """Apply ``cfg["insecure_ssl"]``: turn TLS certificate verification off
    (or back on) for every outbound HTTPS connection the app makes.

    Called at startup and after every settings save, so toggling works without
    a restart. Covers the assistant's and the updater's ``requests`` calls via
    :func:`verify` and the Hugging Face model downloads of both transcription
    backends via ``set_client_factory`` (hub >= 1.0) /
    ``configure_http_backend`` (< 1.0). urllib3's
    per-request InsecureRequestWarning is silenced while enabled — the switch
    itself is logged once instead (the update path logs every unverified
    request of its own).
    """
    global _insecure, _hub_synced
    enabled = bool(enabled)
    if enabled == _insecure and _hub_synced:
        return
    changed = enabled != _insecure
    _insecure = enabled
    if enabled and changed:
        log.warning(
            "insecure_ssl enabled — TLS certificates are NOT verified "
            "(model downloads, assistant, updates)"
        )
        try:
            import urllib3

            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        except Exception:
            log.debug("could not silence urllib3 InsecureRequestWarning", exc_info=True)
    try:
        with _hub_lock:
            _configure_huggingface(enabled)
    except ImportError:
        # huggingface_hub not installed (stripped dev/CI environment): the
        # requests call sites still honour the switch; nothing to reconfigure.
        # In the app it is always present (a faster-whisper dependency).
        log.debug("huggingface_hub not available — skipping its SSL reconfiguration")
        _hub_synced = True
    except Exception:
        # Marked out of sync so every later call retries — an unlucky first
        # attempt must not pin the wrong client factory until restart.
        _hub_synced = False
        if enabled:
            # Model downloads keep verifying certificates; the requests call
            # sites still honour the switch.
            log.exception("could not reconfigure huggingface_hub SSL verification")
        else:
            # The insecure client factory installed earlier stays active: hub
            # model downloads may keep SKIPPING verification although the user
            # just turned it back on. Retried on the next settings save.
            # (The assistant's requests calls verify again either way.)
            log.exception(
                "insecure_ssl disabled, but huggingface_hub could not be "
                "reconfigured — model downloads may keep skipping TLS "
                "verification; retrying on the next settings save"
            )
        return
    else:
        _hub_synced = True
    if not enabled:
        # Logged only after the hub reconfiguration succeeded — before that
        # the line would assert a restoration that hasn't happened yet.
        log.info("insecure_ssl disabled — TLS certificate verification restored")


def bound_hub_requests() -> None:
    """Give up on a Hugging Face server that accepts the connection and never
    answers. Called by every backend right before it downloads a model.

    huggingface_hub sends its metadata requests with no timeout at all, and a
    proxy, captive portal or stalled hub then holds the model load — with it
    the running take, and every later one — forever. The limit is on silence
    (connect, each read, each write), never on how long a download takes.

    Out of reach: the file transfers hf-xet does in its own Rust HTTP stack.

    Not done at startup, because it imports huggingface_hub. Never raises: a
    client that cannot be built costs the timeout, not the download.
    """
    try:
        with _hub_lock:
            if not _hub_bounded:
                _configure_huggingface(_insecure)
    except ImportError:
        log.debug("huggingface_hub not available — no download timeouts to set")
    except Exception:
        log.exception("could not set the timeouts of model downloads")


def _configure_huggingface(enabled: bool) -> None:
    """Route huggingface_hub (the model downloads of all backends) through
    this module's clients, with certificate verification off (`enabled`) or on.
    Both have the timeouts of :func:`bound_hub_requests`. Caller holds
    _hub_lock.

    huggingface_hub >= 1.0 is httpx-based (``httpx2`` since 2.0) and
    configured via ``set_client_factory``; older versions are requests-based
    and use ``configure_http_backend``. Both reset the shared session
    internally, so a toggle takes effect immediately. Raises ImportError only
    when huggingface_hub is not installed at all.
    """
    global _hub_bounded
    try:
        from huggingface_hub import set_client_factory  # >= 1.0 (httpx/httpx2)
    except ImportError:
        _configure_huggingface_legacy(enabled)
        _hub_bounded = True
        return
    factory = _insecure_hub_client if enabled else _default_hub_client
    # Built once now, not first when the hub calls the factory: a client
    # that cannot be built then fails this call (logged, the hub keeps the
    # factory it has) instead of every later model download (#312).
    # RuntimeError, because the callers read an ImportError as
    # "huggingface_hub not installed".
    try:
        factory().close()
    except ImportError as exc:
        raise RuntimeError(f"no HTTP client package for huggingface_hub: {exc}") from exc
    set_client_factory(factory)
    _hub_bounded = True


def _insecure_hub_client():
    """Client factory for huggingface_hub >= 1.0: verification off."""
    return _build_hub_client(verify=False)


def _default_hub_client():
    """Client factory for huggingface_hub >= 1.0: verification on."""
    return _build_hub_client(verify=True)


def _hub_http_module():
    """The HTTP client package huggingface_hub is built on: ``httpx2`` since
    hub 2.0, ``httpx`` on 1.x. Hard-coding either one breaks on the other —
    hub 2.x no longer installs ``httpx`` at all (#312), and a client from the
    wrong package is not the type the hub's retry and error handling expect.
    So the hub's own binding wins; importing is only the fallback for when
    that private module moved."""
    import types

    try:
        from huggingface_hub.utils import _http
    except ImportError:
        _http = None
    for name in ("httpx2", "httpx"):
        module = getattr(_http, name, None)
        if isinstance(module, types.ModuleType):
            return module
    try:
        import httpx2
    except ImportError:
        import httpx

        return httpx
    return httpx2


def _build_hub_client(verify: bool):
    """A client mirroring huggingface_hub's default factory (redirects on, the
    hub's request event hook when importable) with an explicit ``verify`` —
    httpx pins the TLS settings at client creation, so toggling always needs a
    fresh client — and _bound_hub_request for the timeouts."""
    http = _hub_http_module()
    hooks = [_bound_hub_request]
    try:
        from huggingface_hub.utils._http import hf_request_event_hook

        hooks.append(hf_request_event_hook)
    except ImportError:
        pass
    return http.Client(
        verify=verify, follow_redirects=True, timeout=None, event_hooks={"request": hooks}
    )


def _bound_hub_request(request) -> None:
    """httpx request hook: _HUB_TIMEOUT_S wherever `request` has no timeout.

    A hook, because the client's own ``timeout=`` cannot do it: the hub's
    metadata calls pass an explicit ``timeout=None``, which overrides it. A
    limit the hub did set (its file requests) stays as it is."""
    timeout = dict(request.extensions.get("timeout") or {})
    for phase in ("connect", "read", "write"):
        if timeout.get(phase) is None:
            timeout[phase] = _HUB_TIMEOUT_S
    request.extensions = {**request.extensions, "timeout": timeout}


def _configure_huggingface_legacy(enabled: bool) -> None:
    """huggingface_hub < 1.0 (requests-based): configure_http_backend."""
    from huggingface_hub import configure_http_backend

    configure_http_backend(backend_factory=_insecure_session if enabled else _default_session)


def _insecure_session():
    """Session factory for huggingface_hub < 1.0: verification off."""
    import requests

    session = requests.Session()
    session.verify = False
    return _bounded_session(session)


def _default_session():
    """Session factory for huggingface_hub < 1.0: verification on — the hub's
    own session where its factory can be found."""
    try:
        from huggingface_hub.utils._http import _default_backend_factory as factory
    except ImportError:  # private location moved
        from requests import Session as factory
    return _bounded_session(factory())


def _bounded_session(session):
    """`session` with _HUB_TIMEOUT_S on every request sent without a timeout —
    what _bound_hub_request does for the httpx-based hub."""
    send = session.send

    def bounded(request, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = _HUB_TIMEOUT_S  # connect and each read
        return send(request, **kwargs)

    session.send = bounded
    return session
