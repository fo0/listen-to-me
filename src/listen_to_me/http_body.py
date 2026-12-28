"""Read an HTTP response body within limits — for `assistant` and
`cloud_client`, whose workers would otherwise wait for an endpoint for good.

`requests`' own `timeout` bounds a single socket read, not the transfer, and
`Response.json()` buffers a body of any size: an endpoint that dribbles one
byte every few seconds, or answers with a gigabyte, never trips the timeout and
parks the worker thread. `App.state` then stays "processing" until the app is
restarted, and every hotkey press until then is refused.
"""

from __future__ import annotations

import time
from collections.abc import Callable

_READ_CHUNK_BYTES = 8192


def read_body(
    response, deadline: float, limit: int, who: str, error: Callable[[str], Exception]
) -> bytes:
    """The body of `response`, capped at `limit` bytes and given up on once
    `deadline` (a `time.monotonic()` value) has passed. Both raise `error`,
    worded for the user with `who` as the subject ("the assistant").

    Read with ``raw.read1``, not ``iter_content``: that one hands a chunk over
    only once it is *full* (or the stream ended), so a reply that arrives one
    byte per second kept this loop inside a single call for as long as it took
    to finish — the deadline below was never looked at, and a 5 s timeout
    became minutes of "processing" (#489). ``read1`` returns what one socket
    read delivered. A read that delivers nothing is still bounded by the
    socket timeout `requests` was given, so a plain transfer ends after the
    configured timeout plus at most one such read. (Callers ask for an
    uncompressed body for that reason: while decompressing, urllib3 keeps
    reading inside one ``read1`` call for as long as the decoder yields
    nothing.)

    urllib3 has ``read1`` from 2.2 on, and `requests` still accepts older
    ones: there the body is read the old way — unbounded against a trickle,
    but working — rather than failing every take with an AttributeError.

    Reading ``raw`` directly also means urllib3's own errors arrive here
    unwrapped (``iter_content`` turned them into `requests` exceptions): a
    stalled read is reported as the timeout it is, anything else as a broken
    response, instead of a connection-pool repr in the notification.
    """
    try:
        from urllib3.exceptions import HTTPError as _TransportError
        from urllib3.exceptions import ReadTimeoutError as _ReadTimeout
    except ImportError:  # no urllib3 without requests; nothing to translate
        _TransportError = _ReadTimeout = ()  # type: ignore[assignment]

    read1 = getattr(response.raw, "read1", None)
    if read1 is None:
        pieces = response.iter_content(_READ_CHUNK_BYTES)
    else:
        pieces = iter(lambda: read1(_READ_CHUNK_BYTES, decode_content=True), b"")
    chunks: list[bytes] = []
    size = 0
    try:
        for chunk in pieces:
            if chunk:
                chunks.append(chunk)
                size += len(chunk)
                if size > limit:
                    raise error(f"{who} response exceeded {limit // 1024} KiB")
            # Checked after every read: a stalled transfer is exactly a
            # stream that keeps arriving without finishing.
            if time.monotonic() > deadline:
                raise error(f"{who} did not finish its response in time")
    except _ReadTimeout as exc:
        raise error(f"{who} did not finish its response in time") from exc
    except _TransportError as exc:
        raise error(f"{who}'s response broke off before it was complete") from exc
    return b"".join(chunks)
