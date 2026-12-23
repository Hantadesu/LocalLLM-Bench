"""Fixed display names for settings. No model or user text is interpolated."""

NAMES = {
    "openai": ("OpenAI compatible", "OpenAI 兼容"),
    "ollama": ("Ollama", "Ollama"),
    "demo": ("Offline demo", "离线演示"),
    "paper": ("English explanation", "英文科普"),
    "chinese": ("Chinese explanation", "中文科普"),
    "code": ("Python coding", "Python 编程"),
    "long": ("Long context", "长上下文"),
    "custom": ("Private text", "私有文本"),
    "grouped": ("Grouped", "分组"),
    "alternate": ("Alternating", "交替"),
    "separate": ("Saved results", "已保存的结果"),
    "history": ("History", "历史趋势"),
    "hit": ("Hits", "有命中"),
    "miss": ("No hits", "未命中"),
    "partial": ("Partial data", "计数不全"),
    "mixed": ("Mixed", "命中不一"),
    "unknown": ("Unknown", "未知"),
    "stop": ("Stop", "正常结束"),
    "length": ("Length limit", "长度受限"),
    "match": ("Match", "一致"),
    "different": ("Different", "不一致"),
}

WARNINGS = {
    "length": (
        "The server reached the output cap or context limit. Some answers were truncated.",
        "服务端报告长度受限，部分回答被截断，回答可能不完整。",
    ),
    "cap": (
        "Some runs reached the output cap. Answers may be incomplete.",
        "部分轮次已达到输出上限，回答可能不完整。",
    ),
    "model": (
        "A reported model ID differed from the request. Check the serving model or alias.",
        "后端返回的模型 ID 与请求不一致，请核对实际模型或别名。",
    ),
    "cache_differs": (
        "Prompt cache hits differ or some counts are missing. Check latency before comparing.",
        "缓存命中情况不一致或计数不全，请谨慎比较延迟。",
    ),
    "cache_ignored": (
        "The server still reported cached tokens after a cache-off request.",
        "已请求关闭缓存，但后端仍报告缓存命中。",
    ),
    "cache_unconfirmed": (
        "Cache-off requested. The server did not confirm zero hits on all requests.",
        "已请求关闭缓存，后端没有确认所有请求均为零命中。",
    ),
    "cached": (
        "Repeated prompts hit a cache. New prompts can take longer.",
        "重复提示词命中了缓存，新提示词可能更慢。",
    ),
    "private": (
        "Private prompt omitted. Verify matching content separately.",
        "私有提示词已省略，请自行核对内容是否一致。",
    ),
    "input_short": (
        "Some prompt counts were missing or below 90% of the approximate target. Check context limits.",
        "部分输入计数缺失或低于目标的 90%，请核对实际上下文窗口。",
    ),
    "legacy": (
        "Imported 0.2.0 data lacks stop and cache details.",
        "导入的 0.2.0 结果缺少结束原因和缓存明细。",
    ),
    "orders": ("Source runs used different scheduling orders.", "原始测试的执行顺序不同。"),
    "sampling_differs": (
        "Monitoring settings differ. Sampling can affect performance.",
        "监控设置不同，采样可能影响性能。",
    ),
    "few": (
        "Under 6 requests in a series. Repeat before drawing conclusions.",
        "有组别不足 6 次，建议增加轮数并复测。",
    ),
    "variable": (
        "Timing or rate CV ≥ 15%. Repeat in reverse order.",
        "延迟或速度变异系数 ≥ 15%，建议反向复测。",
    ),
    "sampling": (
        "Some waves were too short to sample active power. Try a longer run or a shorter interval.",
        "部分批次过短，未采到运行中功率。请延长测试或缩短采样间隔。",
    ),
}

SENSOR_LABELS = {
    "cpu_pct": ("CPU %", "CPU %"),
    "gpu_pct": ("GPU %", "GPU %"),
    "vram_peak_mib": ("Peak VRAM MiB", "峰值显存 MiB"),
    "gpu_watts": ("GPU W", "GPU W"),
    "cpu_watts": ("CPU package W", "CPU 封装 W"),
    "gpu_joules": ("GPU J", "GPU 焦耳"),
    "cpu_joules": ("CPU package J", "CPU 封装焦耳"),
    "gpu_tokens_per_joule": ("GPU tok/J", "GPU tok/J"),
    "cpu_tokens_per_joule": ("CPU package tok/J", "CPU 封装 tok/J"),
}
COLUMNS = {
    "en": ("First text (ms)", "Total (ms)", "Output tokens", "End-to-end (tok/s)"),
    "zh": ("首段正文 (ms)", "总耗时 (ms)", "输出 token 数", "端到端 (tok/s)"),
}


def translator(lang):
    return lambda en, zh: zh if lang == "zh" else en


def name(value, lang):
    return NAMES.get(value, ("N/A", "N/A"))[lang == "zh"] if type(value) is str else "N/A"
