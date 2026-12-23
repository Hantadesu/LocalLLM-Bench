"""Loopback-only inference measurements. No prompts or model output in results."""

import http.client
import json
import time
from contextlib import contextmanager

_PROMPT = (
    "Explain how a paper airplane flies in about 200 words. Use plain English "
    "and include one experiment a reader can try at home."
)
_LIMIT = 1024 * 1024


class BenchError(Exception):
    """A message suitable for display without disclosing server data."""


def _model_id(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 512
        and value.isprintable()
        and bool(value.strip())
    )


@contextmanager
def _request(port, timeout, payload=None):
    if type(port) is not int or not 1 <= port <= 65535:
        raise BenchError("Port must be an integer from 1 to 65535.")
    if type(timeout) not in (int, float) or not 0 < timeout <= 3600:
        raise BenchError("Socket timeout must be positive and at most 3600 seconds.")

    # A numeric loopback address and http.client avoid proxy and redirect handling.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        if payload is None:
            conn.request("GET", "/v1/models")
        else:
            conn.request(
                "POST", "/v1/chat/completions", json.dumps(payload),
                {"Content-Type": "application/json", "Accept": "text/event-stream"},
            )
        with conn.getresponse() as response:
            yield response
    except TimeoutError:
        raise BenchError("Local server timed out. Check model load time.") from None
    except (OSError, http.client.HTTPException):
        raise BenchError("Cannot reach local server or connection interrupted. Check the port.") from None
    except (ValueError, RecursionError, OverflowError):
        raise BenchError("Invalid response from local server.") from None
    finally:
        conn.close()


def _check(response):
    if response.status in (401, 403):
        raise BenchError("This benchmark requires a local server without authentication.")
    if response.status != 200:
        raise BenchError("Local server rejected the request. Check the model and API settings.")


def list_models(port: int = 1234, timeout: float = 10) -> list[str]:
    """Get usable identifiers for local selection only."""
    with _request(port, timeout) as response:
        _check(response)
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise BenchError("Model list too large.")
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise BenchError("Expected an OpenAI-compatible model list.")
        ids = [row.get("id") for row in body["data"] if isinstance(row, dict)]
        return list(dict.fromkeys(value for value in ids if _model_id(value)))


def _measure(response, start):
    first = tokens = None
    while True:
        line = response.readline(_LIMIT + 1)
        now = time.perf_counter()
        if not line:
            raise BenchError("Stream interrupted before the final [DONE] marker.")
        if len(line) > _LIMIT:
            raise BenchError("Stream event too large.")
        if not line.startswith(b"data:"):
            continue  # Heartbeats, blank lines and SSE metadata.
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        chunk = json.loads(data.decode("utf-8"))
        if not isinstance(chunk, dict) or chunk.get("error") is not None:
            raise BenchError("Local server reported a streaming error.")
        usage = chunk.get("usage")
        if isinstance(usage, dict):
            count = usage.get("completion_tokens")
            tokens = count if type(count) is int and 0 < count <= 2**31 - 1 else None
        choices = chunk.get("choices", [])
        if not isinstance(choices, list):
            raise BenchError("Malformed stream choices.")
        if choices:
            item = choices[0]
            if not isinstance(item, dict) or item.get("finish_reason") not in (None, "stop", "length"):
                raise BenchError("The server did not finish a normal text response.")
            delta = item.get("delta") or {}
            content = delta.get("content") if isinstance(delta, dict) else None
            if first is None and isinstance(content, str) and content:
                first = now

    if first is None:
        raise BenchError("No visible text received. Try a larger token limit or a chat model.")
    elapsed = now - start
    return {
        "ttft_ms": (first - start) * 1000,
        "elapsed_ms": elapsed * 1000,
        "completion_tokens": tokens,
        "tokens_per_second": tokens / elapsed if tokens and elapsed > 0 else None,
    }


def run_once(
    model: str, port: int = 1234, max_tokens: int = 128, timeout: float = 120
) -> dict:
    """Time one streaming request. Rate includes prompt processing and first-token delay."""
    if not _model_id(model):
        raise BenchError("Choose a valid local model identifier.")
    if type(max_tokens) is not int or not 1 <= max_tokens <= 65536:
        raise BenchError("Token limit must be an integer from 1 to 65536.")
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": _PROMPT}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    while True:
        start = time.perf_counter()
        with _request(port, timeout, payload) as response:
            # Retry once only for a server explicitly rejecting the usage option.
            if response.status in (400, 422) and "stream_options" in payload:
                error = response.read(4096).lower()
                if b"stream_options" in error or b"include_usage" in error:
                    del payload["stream_options"]
                    continue
            _check(response)
            return _measure(response, start)
