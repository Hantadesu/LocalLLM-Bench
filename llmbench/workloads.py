"""Built-in prompts and explicitly chosen local text. Nothing here is report metadata."""

import os
import stat
from functools import lru_cache
from pathlib import Path

from .transport import BenchError

PROMPTS = {
    "paper": (
        "Explain how a paper airplane flies in about 200 words. Use plain English "
        "and include one experiment a reader can try at home."
    ),
    "chinese": "请用约两百个汉字向中学生解释纸飞机为什么能飞，并给出一个在家就能做的小实验。",
    "code": (
        "Write a Python function that merges two sorted lists of integers in linear time. "
        "Include three short tests and explain its space complexity."
    ),
}
WORKLOADS = (*PROMPTS, "long", "custom")
MAX_TEXT_BYTES = 256 * 1024
DEFAULT_INPUT = 4096


def read_private_text(filename):
    """Read only a bounded, ordinary UTF-8 file. Do not echo names, paths or contents."""
    try:
        path = Path(filename)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError
            raw = stream.read(MAX_TEXT_BYTES + 1)
        if len(raw) > MAX_TEXT_BYTES:
            raise ValueError
        value = raw.decode("utf-8-sig")
        if not value.strip() or "\0" in value:
            raise ValueError
        return value
    except (ValueError, OSError, TypeError, OverflowError):
        raise BenchError(
            "Choose a regular, nonempty UTF-8 file up to 256 KiB. Links are not supported.",
            "请选择非空的 UTF-8 普通文件，最大 256 KiB，不支持链接。",
        ) from None


def input_size(workload, size):
    if workload == "long":
        size = DEFAULT_INPUT if size is None else size
        if type(size) is int and 256 <= size <= 131072:
            return size
        raise BenchError("Long input target must be 256–131072.", "长输入目标须为 256 到 131072。")
    if size is not None:
        raise BenchError("Use --input-tokens with the long workload.", "输入长度仅可用于长上下文任务。")
    return None


@lru_cache(maxsize=2)
def _long_prompt(target):
    # Approximate tokenizer-independent size using common English words. Always
    # export backend counts separately. Avoid asking the model to echo the input.
    words = (
        "river green forest cloud water light small stone open field north path east "
        "rain old bridge blue road warm sun house garden tree hill lake sky spring "
        "summer winter red road morning glass south train bird mountain wood west"
    ).split()
    padding = " ".join((words * (target // len(words) + 1))[: target - 32])
    return (
        "Read the entire passage. The signal word is maple.\n"
        + padding
        + "\nGive the signal word and explain how trees grow in about two hundred words."
    )


def prompt_text(workload, size=None, custom=None):
    if type(workload) is not str or workload not in WORKLOADS:
        raise BenchError("Choose a supported workload.", "请选择支持的任务。")
    size = input_size(workload, size)
    if workload == "custom":
        if type(custom) is str and custom.strip() and "\0" not in custom:
            if len(custom.encode("utf-8")) <= MAX_TEXT_BYTES:
                return custom
        raise BenchError("Supply a valid private prompt file.", "请选择有效的私有提示词文件。")
    if custom is not None:
        raise BenchError("Choose a file or a built-in workload.", "请只选择提示词文件或内置任务之一。")
    return _long_prompt(size) if workload == "long" else PROMPTS[workload]


def validate_options(backend, no_cache_prompt=False, num_ctx=None):
    if type(no_cache_prompt) is not bool or (no_cache_prompt and backend != "openai"):
        raise BenchError(
            "Disabling prompt cache requires a compatible OpenAI endpoint such as llama.cpp.",
            "关闭提示词缓存需使用支持此选项的 OpenAI 兼容接口，如 llama.cpp。",
        )
    if num_ctx is not None and (
        backend != "ollama" or type(num_ctx) is not int or not 256 <= num_ctx <= 1048576
    ):
        raise BenchError(
            "Use --num-ctx only with Ollama (256–1048576).",
            "上下文窗口仅可设置于原生 Ollama，范围为 256 到 1048576。",
        )
