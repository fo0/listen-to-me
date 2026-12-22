"""TEMPORARY (#534): an HTTPS proxy that lets a model download take its time."""
import socket, threading, time


class Slow:
    """CONNECT tunnels that share `rate` bytes per second towards the app."""

    def __init__(self, rate=12e6):
        self.rate, self.bytes, self.lock, self.free = rate, 0, threading.Lock(), time.time()
        self.s = socket.socket(); self.s.bind(("127.0.0.1", 0)); self.s.listen(64)
        self.url = f"http://127.0.0.1:{self.s.getsockname()[1]}"; threading.Thread(target=self._accept, daemon=True).start()

    def env(self, hf):
        return {"HTTPS_PROXY": self.url, "HTTP_PROXY": self.url, "https_proxy": self.url, "http_proxy": self.url, "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost", "HF_HOME": str(hf)}

    def _accept(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        try:
            head = b""
            while b"\r\n\r\n" not in head:
                more = c.recv(4096)
                if not more:
                    return c.close()
                head += more
            host, port = head.split(b" ")[1].decode().rsplit(":", 1); u = socket.create_connection((host, int(port)), 20); u.settimeout(None)
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        except Exception as exc:
            print("   proxy:", head[:80], repr(exc)[:120]); return c.close()
        threading.Thread(target=self._pump, args=(c, u, False), daemon=True).start(); self._pump(u, c, True)

    def _pump(self, a, b, slow):
        try:
            while d := a.recv(65536):
                if slow:
                    with self.lock:
                        self.free = max(self.free, time.time()) + len(d) / self.rate; wait = self.free - time.time(); self.bytes += len(d)
                    if wait > 0:
                        time.sleep(wait)
                b.sendall(d)
        except OSError:
            pass
        for x in (a, b):
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.s.close()
