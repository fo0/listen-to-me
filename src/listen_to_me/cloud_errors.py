"""What can go wrong between the app and a hosted speech-to-text provider, and
the sentences that say so (ADR-0015). Every failure is a `CloudError` whose
`kind` says what it means for the fallback engine.

A server chooses the words of its own errors, so none of them reaches a
notification or the log as it is: `refusal` takes out what is secret, and
`one_line` what could turn one line into two. Qt-free.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import cloud_providers, netutil

# What a failure means. An outage ends by itself, so the app may ask again; the
# other two need the user, or are about this one recording.
UNREACHABLE = "unreachable"  # no connection, no answer in time, a server error
BUSY = "busy"  # the limit or the budget of the account is used up
KEY = "key"  # the API key is missing, wrong or not allowed to do this
REJECTED = "rejected"  # the server refused this request

_MAX_DETAIL_CHARS = 160


class CloudError(RuntimeError):
    """A request that brought no answer to work with. The message names the
    provider and is worded for the user; it carries no secret. `detail` is the
    reason in the words of the server, `brief` the message without it."""

    def __init__(self, message: str, kind: str, status: int | None = None, detail: str = ""):
        super().__init__(f"{message}: {detail}" if detail else message)
        self.kind = kind
        self.status = status
        self.brief = message

    @property
    def outage(self) -> bool:
        """Whether asking again later can help without the user."""
        return self.kind in (UNREACHABLE, BUSY)


class TimedOut(CloudError):
    """The provider used up the time it has. To ask it again at once would cost
    the user the same wait once more."""

    def __init__(self, message: str):
        super().__init__(message, UNREACHABLE)


class GivenUp(Exception):
    """Nobody wants the text any more: the take was cancelled, live text was
    switched off in the middle of it, or the app quits."""


def secrets_of(provider: str, conn: dict) -> tuple[str, ...]:
    """What no message about `conn` may show."""
    url = cloud_providers.base_url(provider, conn)
    typed = netutil.secret_forms(url, conn.get("api_key") or "", *netutil.url_tokens(url))
    return (*typed, *netutil.netrc_secrets(url))


def refused_status(
    who: str, status: int, detail: str, secrets: tuple[str, ...], location=None
) -> CloudError:
    """The `CloudError` for an answer with the HTTP `status`, to a request or
    to the handshake of a connection (`cloud_socket`)."""
    if 300 <= status < 400:
        return CloudError(
            f"{who} redirects to {_origin(location, secrets)}, which "
            "was sent nothing. If that is the right one, enter it as the server address",
            REJECTED,
            status,
        )
    if status == 401:  # it says no more, and often quotes a part of the key
        return refusal(who, KEY, "", secrets, status)
    kind = REJECTED
    if status in (402, 403):
        kind = KEY
    elif status == 429:
        kind = BUSY
    elif status == 408 or status >= 500:
        kind = UNREACHABLE
    return refusal(who, kind, detail, secrets, status)


def refusal(
    who: str, kind: str, detail: str, secrets: tuple[str, ...], status: int | None = None
) -> CloudError:
    """The `CloudError` for a server that said no, `detail` being its reason."""
    http = f" (HTTP {status})" if status else ""
    said = {
        KEY: "did not accept the API key",
        BUSY: "is at its limit for this key",
        UNREACHABLE: f"has a problem{http}",
        REJECTED: f"refused the request{http}",
    }[kind]
    detail = one_line(detail, secrets).strip().rstrip(".")[:_MAX_DETAIL_CHARS]
    return CloudError(f"{who} {said}", kind, status, detail)


def unexpected(who: str) -> CloudError:
    """The `CloudError` for an answer that is none of a speech-to-text server."""
    return CloudError(
        f"{who} did not answer in the expected format. Check the server address", REJECTED
    )


def _origin(location, secrets: tuple[str, ...]) -> str:
    """Scheme and host of a redirect, for the message that names it."""
    try:
        other = urlsplit(str(location or ""))
        host = other.netloc.rpartition("@")[2]
    except ValueError:
        host = ""
    if not host:
        return "another address"
    return one_line(f"{other.scheme}://{host}", secrets)[:_MAX_DETAIL_CHARS]


def one_line(text: str, secrets: tuple[str, ...]) -> str:
    """`text` without `secrets`, and as one line without control characters or
    those that turn the direction of writing: it goes to notifications and to
    the log, where a line of its own would pass for the app's."""
    text = netutil.redact(text, secrets)
    shown = "".join(char if char.isprintable() else " " for char in text)
    return re.sub(r"\s+", " ", shown)
