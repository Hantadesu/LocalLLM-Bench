"""Validated, bounded benchmark plans shared by all front ends."""

import hashlib
import json
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from dataclasses import dataclass, field

from . import engine, transport
from . import monitor as sampling_tools
from .metrics import LETTERS, ORDERS, clean_report, sample, validate_width
from .transport import BenchError, Cancellation
from .workloads import input_size, validate_options


def synthetic():
    groups = []
    for delays, times in [
        ([305, 290, 300], [4400, 4350, 4500]),
        ([210, 220, 215], [3500, 3550, 3450]),
    ]:
        rows = [
            {"ttft_ms": d, "elapsed_ms": t, "completion_tokens": 128}
            for d, t in zip(delays, times, strict=True)
        ]
        groups.append({"runs": rows})
    return clean_report({"demo": True, "warmups": 0, "max_tokens": 128, "series": groups})


def validate_choices(choices):
    if (
        not 1 <= len(choices) <= len(LETTERS)
        or any(type(n) is not int or n < 1 for n in choices)
        or len(set(choices)) != len(choices)
    ):
        raise BenchError("Pick 1–8 distinct model numbers.", "请选择 1 到 8 个不同的模型编号。")


def discover(**options):
    ids = engine.list_models(**options)
    if not ids:
        raise BenchError(
            "No local models found. Load a local chat model and check the server.",
            "未找到本机模型。请加载本机聊天模型并检查服务。",
        )
    return ids


def list_token(ids, backend, port):
    """Private, opt-in pin for positional CLI selection. Never exported."""
    raw = json.dumps([backend, port or transport.PORTS[backend], ids], separators=(",", ":"))
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def select_exact(ids, text):
    wanted = text.splitlines()
    if not 1 <= len(wanted) <= len(LETTERS) or any(not engine._model_id(name) for name in wanted):
        raise BenchError(
            "Use 1–8 exact model IDs, one per line.", "请每行填写一个完整模型 ID，共 1 至 8 行。"
        )
    try:
        indices = [ids.index(name) + 1 for name in wanted]
    except ValueError:
        raise BenchError(
            "A requested model is unavailable. Check the current local list.",
            "指定模型不可用，请核对本机模型列表。",
        ) from None
    validate_choices(indices)
    return indices


def _wave(executor, call, count, cancel):
    """Keep request order in the report and interrupt sibling sockets on first failure."""
    if count == 1:
        return [call()]
    futures = []
    try:
        for _ in range(count):
            futures.append(executor.submit(call))
        for future in as_completed(futures):
            future.result()
        return [future.result() for future in futures]
    except BaseException:
        cancel.stop()
        for future in futures:
            future.cancel()
        raise


@dataclass(frozen=True)
class Plan:
    backend: str = "openai"
    port: int | None = None
    runs: int = 3
    warmups: int = 1
    max_tokens: int = 128
    timeout: float = 120
    workload: str = "paper"
    order: str = "grouped"
    concurrency: int = 1
    input_tokens: int | None = None
    custom_prompt: str | None = field(default=None, repr=False)
    no_cache_prompt: bool = False
    num_ctx: int | None = None
    strict_model: bool = False
    monitor: bool = False
    sample_interval: float = sampling_tools.DEFAULT_INTERVAL

    def __post_init__(self):
        transport.validate(self.backend, self.port, self.timeout)
        engine.validate_generation(self.max_tokens, self.workload, self.input_tokens, self.custom_prompt)
        validate_options(self.backend, self.no_cache_prompt, self.num_ctx)
        if type(self.runs) is not int or not 1 <= self.runs <= 50:
            raise BenchError("Choose 1-50 measured runs.", "正式测试次数须为 1 到 50。")
        if type(self.warmups) is not int or not 0 <= self.warmups <= 5:
            raise BenchError("Choose 0-5 warm-ups.", "预热次数须为 0 到 5。")
        if self.order not in ORDERS:
            raise BenchError("Choose grouped or alternate order.", "请选择分组或交替顺序。")
        if type(self.strict_model) is not bool or type(self.monitor) is not bool:
            raise BenchError("Check monitoring and verification settings.", "请检查监控与核验设置。")
        validate_width(self.concurrency, self.runs)
        sampling_tools.validate_interval(self.sample_interval)
        if not self.monitor and self.sample_interval != sampling_tools.DEFAULT_INTERVAL:
            raise BenchError("Use --sample-interval with --monitor.", "设置采样间隔时需开启监控。")

    def schedule(self, count: int) -> Iterator[tuple[int, bool, int]]:
        """Yield series, warm-up flag and first one-based request number in this wave."""
        phases = ((True, range(1, self.warmups + 1)), (False, range(1, self.runs + 1, self.concurrency)))
        if self.order == "grouped":
            for index in range(count):
                for warmup, steps in phases:
                    for step in steps:
                        yield index, warmup, step
        else:
            for warmup, steps in phases:
                for turn, step in enumerate(steps):
                    for index in reversed(range(count)) if turn % 2 else range(count):
                        yield index, warmup, step

    def measure(
        self,
        ids: Sequence[str],
        choices: Sequence[int],
        *,
        progress: Callable[[str, bool, int, int], None] | None = None,
        api_key: str | None = None,
        cancel: Cancellation | None = None,
        on_sample: Callable[[str, dict], None] | None = None,
    ) -> dict:
        validate_choices(choices)
        if any(n > len(ids) for n in choices):
            raise BenchError(
                "Model number out of range. Check the current model list.",
                "模型编号超出范围，请核对当前模型列表。",
            )
        selected = tuple(ids[n - 1] for n in choices)
        if len(set(selected)) != len(selected):
            raise BenchError("Choose distinct model IDs.", "请选择不同的模型 ID。")
        cancel = cancel or Cancellation()
        groups = [
            {
                "runs": [],
                "windows": [],
                "strict_model": self.strict_model,
                "sample_interval": self.sample_interval if self.monitor else None,
            }
            for _ in selected
        ]
        pool = ThreadPoolExecutor(max_workers=self.concurrency) if self.concurrency > 1 else nullcontext()
        with pool as executor:
            for index, warmup, step in self.schedule(len(selected)):
                cancel.check()
                label = LETTERS[index]
                count = 1 if warmup else min(self.concurrency, self.runs - step + 1)
                if progress:
                    progress(label, warmup, step, self.warmups if warmup else self.runs)

                def run(model=selected[index]):
                    return engine.run_once(
                        model,
                        port=self.port,
                        max_tokens=self.max_tokens,
                        timeout=self.timeout,
                        backend=self.backend,
                        workload=self.workload,
                        input_tokens=self.input_tokens,
                        custom_prompt=self.custom_prompt,
                        no_cache_prompt=self.no_cache_prompt,
                        num_ctx=self.num_ctx,
                        strict_model=self.strict_model,
                        api_key=api_key,
                        cancel=cancel,
                    )

                if warmup:
                    run()
                    continue
                callback = (lambda values, key=label: on_sample(key, values)) if on_sample else None
                sampling = (
                    sampling_tools.Sampler(self.sample_interval, callback) if self.monitor else nullcontext()
                )
                with sampling as sampler:
                    cancel.check()
                    start = time.perf_counter()
                    observations = _wave(executor, run, count, cancel)
                    end = time.perf_counter()
                cancel.check()
                rows = [sample(result) for result in observations]
                window = {"requests": count, "elapsed_ms": (end - start) * 1000}
                if sampler:
                    window.update(sampling_tools.summarize(sampler.points, start, end))
                    if callback:
                        callback(window)
                groups[index]["runs"].extend(rows)
                groups[index]["windows"].append(window)
        cancel.check()
        return clean_report(
            {
                "demo": False,
                "backend": self.backend,
                "workload": self.workload,
                "order": self.order,
                "warmups": self.warmups,
                "max_tokens": self.max_tokens,
                "series": groups,
                "input_tokens": input_size(self.workload, self.input_tokens),
                "num_ctx": self.num_ctx,
                "concurrency": self.concurrency,
                "no_cache_prompt": self.no_cache_prompt,
            }
        )
