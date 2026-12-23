"""Reusable benchmark plans for the interactive, CLI and desktop front ends."""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from . import engine, transport
from .metrics import ORDERS, clean_report, sample
from .transport import BenchError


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
        len(choices) not in (1, 2)
        or any(type(n) is not int or n < 1 for n in choices)
        or len(set(choices)) != len(choices)
    ):
        raise BenchError(
            "Pick one model or two different model numbers.", "请选择一个模型，或两个不同的模型编号。"
        )


def discover(**options):
    ids = engine.list_models(**options)
    if not ids:
        raise BenchError(
            "No local models found. Load a local chat model and check the server.",
            "未找到本机模型。请加载本机聊天模型并检查服务。",
        )
    return ids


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

    def __post_init__(self):
        transport.validate(self.backend, self.port, self.timeout)
        engine.validate_generation(self.max_tokens, self.workload)
        if type(self.runs) is not int or not 1 <= self.runs <= 50:
            raise BenchError("Choose 1-50 measured runs.", "正式测试次数须为 1 到 50。")
        if type(self.warmups) is not int or not 0 <= self.warmups <= 5:
            raise BenchError("Choose 0-5 warm-ups.", "预热次数须为 0 到 5。")
        if self.order not in ORDERS:
            raise BenchError("Choose grouped or alternate order.", "请选择分组或交替顺序。")

    def schedule(self, count: int) -> Iterator[tuple[int, bool, int]]:
        """Yield series index, warm-up flag and one-based round number."""
        phases = ((True, self.warmups), (False, self.runs))
        if self.order == "grouped":
            for index in range(count):
                for warmup, n in phases:
                    for step in range(1, n + 1):
                        yield index, warmup, step
        else:
            for warmup, n in phases:
                for step in range(1, n + 1):
                    for index in range(count) if step % 2 else reversed(range(count)):
                        yield index, warmup, step

    def measure(
        self,
        ids: Sequence[str],
        choices: Sequence[int],
        *,
        progress: Callable[[str, bool, int, int], None] | None = None,
        api_key: str | None = None,
        cancel: transport.Cancellation | None = None,
    ) -> dict:
        validate_choices(choices)
        if any(n > len(ids) for n in choices):
            raise BenchError(
                "Model number out of range. Check the current model list.",
                "模型编号超出范围，请核对当前模型列表。",
            )
        groups: list[dict[str, list[dict]]] = [{"runs": []} for _ in choices]
        for index, warmup, step in self.schedule(len(choices)):
            if cancel:
                cancel.check()
            if progress:
                progress("AB"[index], warmup, step, self.warmups if warmup else self.runs)
            result = engine.run_once(
                ids[choices[index] - 1],
                port=self.port,
                max_tokens=self.max_tokens,
                timeout=self.timeout,
                backend=self.backend,
                workload=self.workload,
                api_key=api_key,
                cancel=cancel,
            )
            if not warmup:
                groups[index]["runs"].append(sample(result))
        return clean_report(
            {
                "demo": False,
                "backend": self.backend,
                "workload": self.workload,
                "order": self.order,
                "warmups": self.warmups,
                "max_tokens": self.max_tokens,
                "series": groups,
            }
        )
