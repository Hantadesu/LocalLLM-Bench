"""Fixed display names for settings. No model or user text is interpolated."""

NAMES = {
    "openai": ("OpenAI compatible", "OpenAI 兼容"),
    "ollama": ("Ollama", "Ollama"),
    "demo": ("Offline demo", "离线演示"),
    "paper": ("English explanation", "英文科普"),
    "chinese": ("Chinese explanation", "中文科普"),
    "code": ("Python coding", "Python 编程"),
    "grouped": ("Grouped", "分组"),
    "alternate": ("Alternating", "交替"),
    "separate": ("Saved results", "已保存的结果"),
}
COLUMNS = {
    "en": ("First text (ms)", "Total (ms)", "Output tokens", "End-to-end (tok/s)"),
    "zh": ("首段正文 (ms)", "总耗时 (ms)", "输出 token 数", "端到端 (tok/s)"),
}


def translator(lang):
    return lambda en, zh: zh if lang == "zh" else en


def name(value, lang):
    return NAMES.get(value, ("N/A", "N/A"))[lang == "zh"]
