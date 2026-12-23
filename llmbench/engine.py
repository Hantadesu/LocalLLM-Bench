"""Measure visible output on local OpenAI-compatible and native Ollama APIs."""

import http.client
import json
import time
from typing import TypeGuard

from .transport import BenchError, Cancellation, check_status, request
from .workloads import PROMPTS as PROMPTS
from .workloads import prompt_text, validate_options

_LIMIT = 1024 * 1024
_STREAM_LIMIT = 64 * _LIMIT


def _model_id(value: object) -> TypeGuard[str]:
    return type(value) is str and 0 < len(value) <= 512 and value.isprintable() and bool(value.strip())


def _cloud_model(name):
    # Also used by the OpenAI-compatible endpoint exposed by Ollama.
    tag = name.strip().lower().rsplit(":", 1)[-1]
    return tag == "cloud" or tag.endswith("-cloud")


def list_models(
    port: int | None = None,
    timeout: float = 10,
    *,
    backend: str = "openai",
    api_key: str | None = None,
    cancel: Cancellation | None = None,
) -> list[str]:
    """Preserve server order. Ignore malformed, duplicate and marked remote entries."""
    with request(backend, port, timeout, api_key=api_key, cancel=cancel) as response:
        check_status(response)
        raw = response.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise BenchError("Model list too large.", "模型列表过大。")
        body = json.loads(raw.decode("utf-8-sig"))
        group, key = ("models", "name") if backend == "ollama" else ("data", "id")
        if not isinstance(body, dict) or not isinstance(body.get(group), list):
            raise BenchError(
                "Unexpected model list. Check the API type.", "模型列表格式不符，请检查接口类型。"
            )
        ids: dict[str, None] = {}
        for row in body[group]:
            if not isinstance(row, dict) or row.get("remote_host") or row.get("remote_model"):
                continue
            name = row.get(key)
            if _model_id(name) and not _cloud_model(name) and not (api_key and api_key in name):
                ids[name] = None
        return list(ids)


def _lines(response: http.client.HTTPResponse):
    total = 0
    while True:
        line = response.readline(_LIMIT + 1)
        now = time.perf_counter()
        if not line:
            return
        total += len(line)
        if len(line) > _LIMIT or total > _STREAM_LIMIT:
            raise BenchError("Stream or event too large.", "流式响应或单条消息过大。")
        yield line.removeprefix(b"\xef\xbb\xbf").rstrip(b"\r\n"), now


def _invalid():
    return BenchError("Malformed stream from local server.", "本机服务返回的流式数据格式无效。")


def _events(response, ollama):
    """Allow SSE metadata, multi-line JSON and servers omitting blank separators."""
    pending = b""
    pieces = 0
    for line, now in _lines(response):
        if not line:
            if pending:
                raise _invalid()
            continue
        if ollama:
            if line.strip():
                yield json.loads(line.decode("utf-8")), now
            continue
        if line.startswith(b"event:") and line[6:].strip().lower() == b"error":
            raise BenchError("Local server reported a streaming error.", "本机服务返回了流式错误。")
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if not data:
            continue
        if data == b"[DONE]":
            if pending:
                raise _invalid()
            yield None, now
            return
        pending += data
        pieces += 1
        if len(pending) > _LIMIT or pieces > 64:
            raise _invalid()
        try:
            chunk = json.loads(pending.decode("utf-8"))
        except json.JSONDecodeError:
            pending += b"\n"
            continue
        if not isinstance(chunk, dict):
            raise _invalid()
        yield chunk, now
        pending = b""
        pieces = 0
    marker = "done" if ollama else "[DONE]"
    raise BenchError(
        f"Stream interrupted before the final {marker} marker.", f"流式响应在收到结束标记 {marker} 前已中断。"
    )


def _count(value):
    return value if type(value) is int and 0 < value <= 2**31 - 1 else None


def _decode_rate(count, duration, units_per_second):
    """Only use explicit generation timings. A chunk may represent many tokens."""
    if not _count(count) or type(duration) not in (int, float) or not 0 < duration <= 10**15:
        return None
    rate = count * units_per_second / duration
    return rate if 0 < rate <= 10**12 else None


def _content(chunk, ollama):
    if ollama:
        item = chunk.get("message", {})
    else:
        choices = chunk.get("choices", [])
        if not isinstance(choices, list):
            raise _invalid()
        if not choices:
            return None
        choice = choices[0]
        if not isinstance(choice, dict) or choice.get("finish_reason") not in (None, "stop", "length"):
            raise BenchError(
                "The server did not finish a normal text response.", "服务没有正常完成文字回答。"
            )
        item = choice.get("delta")
        if item is None:
            return None
    if not isinstance(item, dict):
        raise _invalid()
    content = item.get("content")
    if content is not None and not isinstance(content, str):
        raise _invalid()
    return content


def _cache_count(value):
    return value if type(value) is int and 0 <= value < 2**31 else None


def _measure(response, start, ollama=False, expected_model=None, strict_model=False):
    first = tokens = prompt_tokens = decode_rate = None
    finish = cached = evaluated = None
    model_seen = mismatch = False
    for chunk, now in _events(response, ollama):
        if chunk is None and not ollama:
            break
        if not isinstance(chunk, dict) or chunk.get("error") is not None:
            raise BenchError("Local server reported a streaming error.", "本机服务返回了流式错误。")
        content = _content(chunk, ollama)
        if expected_model is not None and _model_id(chunk.get("model")):
            model_seen = True
            mismatch |= chunk["model"] != expected_model
        if first is None and content and content.strip():
            first = now
        if ollama:
            if chunk.get("done") is True:
                if chunk.get("done_reason") not in (None, "stop", "length"):
                    raise _invalid()
                finish = chunk.get("done_reason")
                tokens = _count(chunk.get("eval_count"))
                prompt_tokens = _count(chunk.get("prompt_eval_count"))
                decode_rate = _decode_rate(tokens, chunk.get("eval_duration"), 10**9)
                break
        else:
            if chunk.get("choices"):
                # The usage-only final event often arrives after the stop reason.
                reason = chunk["choices"][0].get("finish_reason")
                if reason is not None:
                    if finish and finish != reason:
                        raise _invalid()
                    finish = reason
            usage = chunk.get("usage")
            if isinstance(usage, dict):
                if "completion_tokens" in usage:
                    tokens = _count(usage["completion_tokens"])
                if "prompt_tokens" in usage:
                    prompt_tokens = _count(usage["prompt_tokens"])
                details = usage.get("prompt_tokens_details")
                if isinstance(details, dict) and "cached_tokens" in details:
                    cached = _cache_count(details["cached_tokens"])
            timings = chunk.get("timings")
            if isinstance(timings, dict):
                if "predicted_n" in timings:
                    decode_rate = _decode_rate(timings["predicted_n"], timings.get("predicted_ms"), 1000)
                if cached is None:
                    cached = _cache_count(timings.get("cache_n"))
                if "prompt_n" in timings:
                    evaluated = _cache_count(timings["prompt_n"])

    if strict_model and (not model_seen or mismatch):
        raise BenchError(
            "The server did not confirm the exact requested model ID. Check aliases.",
            "后端没有确认完全一致的模型 ID，请核对别名。",
        )
    if first is None:
        raise BenchError(
            "No visible text received. Try a larger token limit or a chat model.",
            "未收到可见正文。请提高输出上限，或选择聊天模型。",
        )
    elapsed = now - start
    result = {
        "ttft_ms": (first - start) * 1000,
        "elapsed_ms": elapsed * 1000,
        "completion_tokens": tokens,
        "tokens_per_second": tokens / elapsed if tokens and elapsed > 0 else None,
        "finish_reason": finish or "unknown",
        "model_check": "different" if mismatch else "match" if model_seen else "unknown",
    }
    if cached is not None and (prompt_tokens is None or cached <= prompt_tokens):
        result["cached_tokens"] = cached
    if evaluated is not None:
        result["evaluated_prompt_tokens"] = evaluated
    if prompt_tokens is not None:
        result["prompt_tokens"] = prompt_tokens
    if decode_rate is not None:
        result["decode_tokens_per_second"] = decode_rate
    return result


def validate_generation(max_tokens, workload, input_tokens=None, custom_prompt=None):
    if type(max_tokens) is not int or not 1 <= max_tokens <= 65536:
        raise BenchError(
            "Token limit must be an integer from 1 to 65536.", "输出上限须为 1 到 65536 的整数。"
        )
    return prompt_text(workload, input_tokens, custom_prompt)


def run_once(
    model: str,
    port: int | None = None,
    max_tokens: int = 128,
    timeout: float = 120,
    *,
    backend: str = "openai",
    workload: str = "paper",
    input_tokens: int | None = None,
    custom_prompt: str | None = None,
    no_cache_prompt: bool = False,
    num_ctx: int | None = None,
    strict_model: bool = False,
    api_key: str | None = None,
    cancel: Cancellation | None = None,
) -> dict:
    """Time one successful request, including connection setup and first-text delay."""
    if not _model_id(model) or _cloud_model(model):
        raise BenchError("Choose a valid local model.", "请选择有效的本机模型。")
    prompt = validate_generation(max_tokens, workload, input_tokens, custom_prompt)
    validate_options(backend, no_cache_prompt, num_ctx)
    ollama = backend == "ollama"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
    }
    if ollama:
        payload["options"] = {"temperature": 0, "num_predict": max_tokens}
        if num_ctx is not None:
            payload["options"]["num_ctx"] = num_ctx
    else:
        payload.update(temperature=0, max_tokens=max_tokens, stream_options={"include_usage": True})
        if no_cache_prompt:
            payload["cache_prompt"] = False

    while True:
        start = time.perf_counter()
        with request(backend, port, timeout, payload=payload, api_key=api_key, cancel=cancel) as response:
            if response.status in (400, 422) and "stream_options" in payload:
                error = response.read(4096).lower()
                if b"stream_options" in error or b"include_usage" in error:
                    del payload["stream_options"]
                    continue
            check_status(response)
            return _measure(response, start, ollama, model, strict_model)
