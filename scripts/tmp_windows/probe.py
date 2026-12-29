"""Temporary (#569): the live connections on real Windows, from source and in a
bundled exe. Real servers get one handshake each with a key that is none."""

import base64
import os
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtNetwork import QSslSocket

from listen_to_me import (
    cloud_stream,
    netutil,
    selftest_cloud_live,
    selftest_cloud_live_ends,
    selftest_cloud_live_guard,
    selftest_cloud_live_phrases,
)
from listen_to_me.cloud_errors import CloudError

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
app = QCoreApplication(sys.argv[:1])
failed = 0


def report(name, good, text=""):
    global failed
    failed += not good
    print(f"{'OK  ' if good else 'FAIL'} {name}  {text}", flush=True)


def on_thread(work):
    box = {}

    def run():
        try:
            box["value"] = work()
        except BaseException as exc:
            box["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(60)
    return box


def opened(provider, conn, model):
    def work():
        stream = cloud_stream.Stream(provider, conn, model, within=8)
        try:
            stream.open()
            return "opened"
        finally:
            stream.close()

    return on_thread(work)


print(sys.platform, sys.version, "frozen" if getattr(sys, "frozen", False) else "source")
print("TLS:", QSslSocket.activeBackend(), QSslSocket.availableBackends(), QSslSocket.supportsSsl())

for provider, model in (("openai", "gpt-live-transcribe"), ("google", "gemini-transcribe-live-1")):
    found = opened(provider, {"api_key": "invalid-key-for-a-connection-test"}, model)
    error = found.get("error")
    good = isinstance(error, CloudError) and error.kind == "key"
    report(f"{provider} answers over TLS", good, repr(error or found.get("value")))

CHALLENGE = (
    b"NTLMSSP\0" + struct.pack("<I", 2) + struct.pack("<HHI", 0, 0, 56)
    + struct.pack("<I", 0x00008201) + b"12345678" + b"\0" * 8
    + struct.pack("<HHI", 0, 0, 56) + b"\0" * 8
)  # fmt: skip


folder = tempfile.mkdtemp()
CERT, KEY = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
subprocess.run(
    ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-keyout", KEY,
     "-out", CERT, "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
    check=True, capture_output=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"},
)  # fmt: skip


def challenge(schemes, secure=None):
    """What a server gets that asks for the login of the Windows user."""
    context = None
    if secure:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(CERT, KEY)
        context.minimum_version = context.maximum_version = secure
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(12)
    seen = []

    def serve():
        first = True
        try:
            while True:
                line, _ = listener.accept()
                line.settimeout(6)
                if context is not None:
                    try:
                        line = context.wrap_socket(line, server_side=True)
                    except ssl.SSLError as exc:
                        seen.append(f"no TLS: {exc}")
                        continue
                with line:
                    while True:
                        head = b""
                        while b"\r\n\r\n" not in head:
                            part = line.recv(4096)
                            if not part:
                                break
                            head += part
                        if not head:
                            break
                        seen.append([
                            row for row in head.decode("latin-1").split("\r\n")
                            if row.lower().startswith("authorization")
                        ])  # fmt: skip
                        asked = schemes if first else [
                            f"{schemes[0]} {base64.b64encode(CHALLENGE).decode()}"
                        ]
                        first = False
                        rows = "".join(f"WWW-Authenticate: {name}\r\n" for name in asked)
                        line.sendall(
                            f"HTTP/1.1 401 No\r\n{rows}Content-Length: 0\r\n\r\n".encode()
                        )
        except OSError:
            pass

    port = listener.getsockname()[1]
    threading.Thread(target=serve, daemon=True).start()
    where = f"https://localhost:{port}" if secure else f"http://127.0.0.1:{port}"
    conn = {"base_url": where, "api_key": "sk-probe"}
    with mock.patch.object(netutil, "verify", lambda: False):
        found = opened("litellm", conn, "gpt-live-transcribe")
    listener.close()
    return seen, found.get("error")


TLS12, TLS13 = ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3
for secure in (None, TLS12, TLS13):
    for schemes in (["NTLM"], ["Negotiate"], ["Negotiate", "NTLM"], ['Basic realm="x"']):
        seen, error = challenge(schemes, secure)
        good = isinstance(error, CloudError) and error.kind == "key" and len(seen) == 1
        report(f"a 401 with {schemes} over {secure}", good, f"{seen} {error!r}")



def hasty(secure):
    """The same from a server that says so with its last word of the agreement
    on TLS, before it has read anything."""
    answer = b"HTTP/1.1 401 No\r\nWWW-Authenticate: NTLM\r\nContent-Length: 0\r\n\r\n"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT, KEY)
    context.minimum_version = context.maximum_version = secure
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(12)
    seen = []

    def serve():
        line, _ = listener.accept()
        line.settimeout(3)
        into, out = ssl.MemoryBIO(), ssl.MemoryBIO()
        tls = context.wrap_bio(into, out, server_side=True)
        try:
            while True:
                try:
                    tls.do_handshake()
                    break
                except ssl.SSLWantReadError:
                    line.sendall(out.read())
                    into.write(line.recv(65536))
            tls.write(answer)
            line.sendall(out.read())
            heard = b""
            while True:
                try:
                    heard += tls.read(4096)
                except ssl.SSLWantReadError:
                    more = line.recv(65536)
                    if not more:
                        break
                    into.write(more)
                while b"\r\n\r\n" in heard:
                    head, _, heard = heard.partition(b"\r\n\r\n")
                    rows = head.decode("latin-1").split("\r\n")
                    seen.append([r[:26] for r in rows if r.lower().startswith("authorization")])
                    if len(seen) > 1:
                        tls.write(answer)
                        line.sendall(out.read())
        except OSError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    conn = {"base_url": f"https://localhost:{listener.getsockname()[1]}", "api_key": "sk-probe"}
    with mock.patch.object(netutil, "verify", lambda: False):
        found = opened("litellm", conn, "gpt-live-transcribe")
    listener.close()
    return seen, found.get("error")


for secure in (TLS12, TLS13):
    for _ in range(5):
        seen, error = hasty(secure)
        good = isinstance(error, CloudError) and error.kind == "key" and len(seen) <= 1
        report(f"a 401 before the request over {secure}", good, f"{seen} {error!r}")

# A certificate nobody vouches for gets nothing.
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(CERT, KEY)
listener = socket.create_server(("127.0.0.1", 0))
got = []


def stranger():
    line, _ = listener.accept()
    try:
        with context.wrap_socket(line, server_side=True) as secured:
            got.append(secured.recv(4096))
    except OSError as exc:
        got.append(type(exc).__name__)


threading.Thread(target=stranger, daemon=True).start()
where = f"https://localhost:{listener.getsockname()[1]}"
found = opened("litellm", {"base_url": where, "api_key": "sk-probe"}, "gpt-live-transcribe")
error = found.get("error")
quiet = not any(isinstance(part, bytes) and part for part in got)
report("a stranger's certificate", isinstance(error, CloudError) and quiet, f"{got} {error!r}")

for module in (
    selftest_cloud_live,
    selftest_cloud_live_ends,
    selftest_cloud_live_guard,
    selftest_cloud_live_phrases,
):
    for name, check in module.LIGHT_CHECKS:
        try:
            check()
            report(name, True)
        except Exception:
            report(name, False, traceback.format_exc())

print("failed:", failed)
sys.exit(1 if failed else 0)
