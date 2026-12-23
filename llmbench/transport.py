"""HTTP transport restricted to fixed routes on IPv4 loopback."""

import http.client
import json
import socket
import sys
import threading
from contextlib import contextmanager

PORTS = {"openai": 1234, "ollama": 11434}
_POLL_IO = sys.platform == "win32"
_ROUTES = {
    "openai": ("/v1/models", "/v1/chat/completions", "text/event-stream"),
    "ollama": ("/api/tags", "/api/chat", "application/x-ndjson"),
}


class BenchError(Exception):
    """Only fixed messages, with no server text, paths or user input."""

    def __init__(self, message, zh=None):
        super().__init__(message)
        self.zh = zh

    def localized(self, lang):
        return self.zh if lang == "zh" and self.zh else str(self)


def _shutdown(sock):
    # Socket shutdown also interrupts reads after HTTPResponse took ownership.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class Cancellation:
    """Cooperative stop between requests, immediate interruption during a read."""

    def __init__(self):
        self._lock = threading.Lock()
        self._stopped = False
        self._sockets = set()

    def stop(self):
        with self._lock:
            self._stopped = True
            for sock in self._sockets:
                _shutdown(sock)

    def check(self):
        if self._stopped:
            raise BenchError("Stopped.", "已停止。")

    @contextmanager
    def track(self, sock):
        with self._lock:
            self.check()
            self._sockets.add(sock)
        try:
            yield
        finally:
            with self._lock:
                self._sockets.discard(sock)
                self.check()


def validate(backend, port, timeout, api_key=None):
    if type(backend) is not str or backend not in PORTS:
        raise BenchError("Select OpenAI compatible or Ollama.", "请选择兼容 OpenAI 的服务或 Ollama。")
    if port is not None and (type(port) is not int or not 1 <= port <= 65535):
        raise BenchError("Port must be an integer from 1 to 65535.", "端口必须是 1 到 65535 的整数。")
    if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
        raise BenchError(
            "Timeout must be positive and at most 3600 seconds.", "超时须大于 0 且不超过 3600 秒。"
        )
    if api_key is not None:
        if backend != "openai":
            raise BenchError(
                "Keys are only supported on the OpenAI-compatible API.", "仅兼容 OpenAI 的接口支持密钥。"
            )
        if (
            type(api_key) is not str
            or not 1 <= len(api_key) <= 4096
            or not all(33 <= ord(c) <= 126 for c in api_key)
        ):
            raise BenchError("Invalid local API key.", "本机服务密钥格式无效。")


def _timeout():
    return BenchError(
        "Local request timed out. Check load time or increase the timeout.",
        "本机请求超时。请检查加载时间或调大超时设置。",
    )


class _InterruptibleSocket(socket.socket):
    """Bound Winsock waits even if shutdown does not wake a pending read.

    Check for cancellation below SocketIO. A timeout escaping to the buffered
    reader would invalidate the stream, even when a model is simply loading.
    """

    def __init__(self, connected, cancel, expired):
        super().__init__(connected.family, connected.type, connected.proto, fileno=connected.detach())
        self.settimeout(0.1)
        self.cancel = cancel
        self.expired = expired

    def _check(self):
        self.cancel.check()
        if self.expired.is_set():
            raise _timeout()

    def recv_into(self, buffer, nbytes=0, flags=0):
        while True:
            self._check()
            try:
                return super().recv_into(buffer, nbytes, flags)
            except TimeoutError:
                continue

    def sendall(self, data, flags=0):
        pending = memoryview(data)
        while pending:
            self._check()
            try:
                sent = super().send(pending, flags)
            except TimeoutError:
                continue
            if sent == 0:
                raise ConnectionError
            pending = pending[sent:]


@contextmanager
def request(backend, port, timeout, *, payload=None, api_key=None, cancel=None):
    validate(backend, port, timeout, api_key)
    listing, completion, stream_type = _ROUTES[backend]
    headers = {"Accept": "application/json" if payload is None else stream_type}
    if api_key is not None:
        headers["Authorization"] = "Bearer " + api_key

    cancel = cancel or Cancellation()
    cancel.check()
    # Do not use environment proxies, DNS names, redirects or user-provided URLs.
    conn = http.client.HTTPConnection("127.0.0.1", port or PORTS[backend], timeout=timeout)
    # Embedding applications may have enabled global HTTP wire logging.
    conn.set_debuglevel(0)
    expired = threading.Event()

    def expire(sock):
        expired.set()
        _shutdown(sock)

    try:
        conn.connect()
        if _POLL_IO:
            conn.sock = _InterruptibleSocket(conn.sock, cancel, expired)
        with cancel.track(conn.sock):
            # A socket timeout alone allows endless heartbeats or a trickling line.
            timer = threading.Timer(timeout, expire, args=(conn.sock,))
            timer.daemon = True
            timer.start()
            try:
                if payload is None:
                    conn.request("GET", listing, headers=headers)
                else:
                    headers["Content-Type"] = "application/json"
                    conn.request("POST", completion, json.dumps(payload), headers)
                with conn.getresponse() as response:
                    yield response
            finally:
                timer.cancel()
                if expired.is_set():
                    raise _timeout() from None
    except TimeoutError:
        raise _timeout() from None
    except (OSError, http.client.HTTPException):
        raise BenchError(
            "Cannot reach local server or connection interrupted. Check the port.",
            "本机服务不可用或连接已中断。请检查服务和端口。",
        ) from None
    except (ValueError, RecursionError, OverflowError):
        raise BenchError("Invalid response from local server.", "本机服务返回的数据无效。") from None
    finally:
        conn.close()


def check_status(response):
    if response.status in (401, 403):
        raise BenchError(
            "Local authentication failed. For a trusted OpenAI-compatible server use --ask-key.",
            "本机服务认证失败。可信的兼容 OpenAI 服务可在命令行使用 --ask-key。",
        )
    if response.status != 200:
        raise BenchError(
            "Local server rejected the request. Check the model, port and API.",
            "本机服务拒绝了请求。请检查模型、端口和接口类型。",
        )
