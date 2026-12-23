"""Optional Tk interface. Only the main thread touches widgets."""

import queue
import threading
import tkinter as tk
from tkinter import font, ttk
from typing import Any

from . import __version__, engine, hardware
from .labels import name, translator
from .metrics import ORDERS, SERVER_METRICS, centers, relative_change
from .runner import Plan, discover, synthetic
from .storage import compare, save_report
from .transport import PORTS, BenchError, Cancellation

INK = "#172b44"
MUTED = "#50657a"
TEAL = "#096b68"
BLUE = "#4355b5"
PAPER = "#ffffff"
BG = "#f0f4f8"
LINE = "#dce5ed"
WARN = "#9c421c"


def _frame(parent, color=PAPER, **kw):
    return tk.Frame(parent, bg=color, **kw)


def _label(parent, text, color=INK, size=10, bold=False, **kw):
    family = font.nametofont("TkDefaultFont").actual("family")
    return tk.Label(
        parent,
        text=text,
        fg=color,
        bg=parent["bg"],
        anchor="w",
        justify="left",
        font=(family, size, "bold" if bold else "normal"),
        **kw,
    )


def _styles(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=PAPER, foreground=INK)
    style.configure("TButton", background=BG, borderwidth=0, focuscolor=TEAL, padding=(12, 8))
    style.map("TButton", background=[("active", LINE)], foreground=[("disabled", MUTED)])
    for key, base, hover in (("Main", TEAL, "#07534f"), ("Nav", INK, "#284763")):
        style.configure(key + ".TButton", background=base, foreground=PAPER, focuscolor="#a9e8dd")
        style.map(
            key + ".TButton",
            background=[("disabled", LINE), ("active", hover)],
            foreground=[("disabled", MUTED)],
        )
    for field in ("TCombobox", "TEntry"):
        style.configure(field, padding=6, fieldbackground=PAPER, bordercolor="#bccbd7", arrowsize=14)
        style.map(
            field, fieldbackground=[("disabled", BG), ("readonly", PAPER)], bordercolor=[("focus", TEAL)]
        )
    style.configure("TCheckbutton", padding=3, background=PAPER)
    style.map("TCheckbutton", background=[("active", PAPER)])
    style.configure("Horizontal.TProgressbar", background=TEAL, troughcolor=LINE, borderwidth=0)


class App:
    def __init__(self, root, lang="en"):
        self.root = root
        self.lang = lang
        self.view = "run"
        self.ids = []
        self.data = synthetic()
        self.previous = None
        self.pending: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.cancel: Cancellation | None = None
        self.backend = "openai"
        self.fields = {}
        self.reveal = tk.BooleanVar(root)
        self.csv = tk.BooleanVar(root)
        self.port = tk.StringVar(root, str(PORTS[self.backend]))
        self.port.trace_add("write", self._forget)
        root.title("LocalLLM-Bench")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self._callback_error
        _styles(root)
        self._layout()
        root.update_idletasks()
        root.minsize(max(860, root.winfo_reqwidth()), max(580, root.winfo_reqheight()))

    def _callback_error(self, *_):
        # Do not let Tk's default handler dump the traceback and directory names.
        self._status(self.t("Unable to complete that action.", "操作未能完成。"), error=True)

    def _layout(self):
        for widget in self.root.winfo_children():
            widget.destroy()
        self.t = t = translator(self.lang)
        self.controls = []
        header = _frame(self.root, INK, padx=22, pady=12)
        header.pack(fill="x")
        _label(header, "LocalLLM-Bench", PAPER, 15, True).pack(side="left")
        _label(header, f"v{__version__}", "#bbccdf", 9).pack(side="left", padx=10)
        self._button(header, t("中文", "English"), self._switch, "Nav").pack(side="right")
        _label(header, t("Loopback only", "仅本机回环") + "   127.0.0.1", "#a9e8dd", 10).pack(
            side="right", padx=15
        )
        tabs = _frame(self.root, BG)
        tabs.pack(fill="x", padx=20, pady=12)
        for key, caption in (
            ("run", t("Benchmark", "模型测试")),
            ("compare", t("Saved runs", "历史对比")),
            ("memory", t("Memory", "内存估算")),
        ):
            self._button(
                tabs, caption, lambda k=key: self._navigate(k), "Nav" if self.view == key else ""
            ).pack(side="left", padx=(0, 4))
        demo = t("Last result", "返回上次结果") if self.previous else t("Offline demo", "离线演示")
        self.demo = self._button(tabs, demo, self._demo)
        self.demo.pack(side="right")
        body = _frame(self.root, BG)
        body.pack(fill="both", expand=True, padx=20)
        self.left = _frame(body, padx=20, pady=16)
        self.left.pack(side="left", fill="both", padx=(0, 14))
        self.right = _frame(body, padx=22, pady=16)
        self.right.pack(side="right", fill="both", expand=True)
        self.status = _label(self.root, "", MUTED, 10, wraplength=840)
        self.status.pack(fill="x", padx=20, pady=10)
        self._status(
            t(
                "Nothing is saved automatically. Use a trusted local server.",
                "不会自动保存。请只连接可信的本机服务。",
            )
        )
        if self.view == "run":
            self._benchmark()
        elif self.view == "compare":
            self._history()
        else:
            self._memory()
            return
        self._results()

    def _button(self, parent, text, command, kind=""):
        button = ttk.Button(
            parent, text=text, command=command, style=f"{kind}.TButton" if kind else "TButton"
        )
        self.controls.append(button)
        return button

    def _row(self, *widths):
        frame = _frame(self.left)
        frame.pack(fill="x", pady=(0, 10))
        for i, width in enumerate(widths):
            frame.columnconfigure(i, weight=width, uniform="col")
        return frame

    def _field(self, frame, column, label, key, initial="", choices=None):
        opts = {"column": column, "sticky": "ew", "padx": (8 if column else 0, 0)}
        _label(frame, label, MUTED, 9).grid(row=0, pady=(0, 3), **opts)
        widget: ttk.Entry
        if choices is not None:
            widget = ttk.Combobox(frame, values=choices, state="readonly", width=8, exportselection=False)
            widget.current(0)
        else:
            if key not in self.fields:
                self.fields[key] = self.port if key == "port" else tk.StringVar(self.root, str(initial))
            widget = ttk.Entry(frame, textvariable=self.fields[key], width=6, exportselection=False)
            widget.bind("<Control-a>", lambda _: self._select_all(widget))
        widget.grid(row=1, **opts)
        self.controls.append(widget)
        return widget

    @staticmethod
    def _select_all(widget):
        widget.selection_range(0, "end")
        return "break"

    def _value(self, key):
        return self.fields[key].get().strip()

    def _switch(self):
        self.lang = "zh" if self.lang == "en" else "en"
        self._navigate(self.view)

    def _navigate(self, view):
        self.view = view
        self.ids.clear()
        self.reveal.set(False)
        self._layout()

    def _demo(self):
        if self.previous:
            self.data, self.previous = self.previous, None
        else:
            if not self.data["demo"]:
                self.previous = self.data
            self.data = synthetic()
        self._navigate("run")

    def _benchmark(self):
        t = self.t
        _label(self.left, t("Local server", "本机服务"), size=13, bold=True).pack(fill="x", pady=(0, 10))
        line = self._row(3, 1)
        api = self._field(line, 0, t("API", "接口"), "api", choices=[name(k, self.lang) for k in PORTS])
        api.current(list(PORTS).index(self.backend))
        api.bind("<<ComboboxSelected>>", lambda _: self._set_backend(list(PORTS)[api.current()]))
        self._field(line, 1, t("Port", "端口"), "port")
        row = self._row(1, 1)
        self._button(row, t("List models", "读取模型列表"), self._list).grid(row=0, column=0, sticky="ew")
        check = ttk.Checkbutton(
            row, text=t("Reveal IDs", "显示模型 ID"), variable=self.reveal, command=self._choices
        )
        check.grid(row=0, column=1, sticky="e")
        self.controls.append(check)
        row = self._row(1, 1)
        self.a = self._field(row, 0, t("Model A", "模型 A"), "a", choices=["—"])
        self.b = self._field(row, 1, t("B (optional)", "模型 B（可选）"), "b", choices=["—"])
        _label(self.left, t("Test settings", "测试设置"), size=13, bold=True).pack(fill="x", pady=(4, 10))
        row = self._row(3, 2)
        self.workload = self._field(
            row, 0, t("Workload", "任务"), "workload", choices=[name(k, self.lang) for k in engine.PROMPTS]
        )
        self.order = self._field(
            row, 1, t("Order", "顺序"), "order", choices=[name(k, self.lang) for k in ORDERS]
        )
        row = self._row(1, 1, 1, 1)
        self._field(row, 0, t("Runs", "轮数"), "runs", 3)
        self._field(row, 1, t("Warm-ups", "预热"), "warmups", 1)
        self._field(row, 2, t("Tokens", "上限"), "max_tokens", 128)
        self._field(row, 3, t("Timeout (s)", "超时 (秒)"), "timeout", 120)
        row = self._row(2, 1)
        self.start = self._button(row, t("Run benchmark", "开始测试"), self._run, "Main")
        self.start.grid(row=0, column=0, sticky="ew")
        self.stop = ttk.Button(row, text=t("Stop", "停止"), command=self._stop, state="disabled")
        self.stop.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.progress = ttk.Progressbar(self.left, length=290, maximum=1)
        self.progress.pack(fill="x")
        note = t(
            "Select a local chat model by number. Reveal IDs only in private. "
            "Reports use A and B even when names are visible.",
            "请按编号选择本机聊天模型。仅在私密环境中显示 ID。报告始终使用 A 和 B。",
        )
        _label(self.left, note, MUTED, 9, wraplength=315).pack(fill="x", pady=(10, 0))
        self._choices()

    def _set_backend(self, backend):
        self.backend = backend
        self.port.set(str(PORTS[backend]))

    def _forget(self, *_):
        self.ids.clear()
        self.reveal.set(False)
        if self.view == "run" and hasattr(self, "a") and self.a.winfo_exists():
            self._choices()

    def _choices(self):
        labels = [
            str(n) + (" · " + value if self.reveal.get() else "") for n, value in enumerate(self.ids, 1)
        ]
        for box, choices in ((self.a, labels or ["—"]), (self.b, ["—", *labels])):
            selected = max(0, box.current())
            box.configure(values=choices)
            box.current(min(selected, len(choices) - 1))
            box.state(["!disabled" if self.ids else "disabled"])
        self.start.state(["!disabled" if self.ids else "disabled"])

    def _list(self):
        self._forget()
        try:
            port = int(self.port.get())
        except ValueError:
            self._status(self.t("Enter a numeric port.", "请输入数字端口。"), True)
            return
        backend = self.backend
        self._start(lambda token: discover(backend=backend, port=port, cancel=token), 1)

    def _run(self):
        if not self.ids:
            return
        try:
            plan = Plan(
                backend=self.backend,
                port=int(self.port.get()),
                runs=int(self._value("runs")),
                warmups=int(self._value("warmups")),
                max_tokens=int(self._value("max_tokens")),
                timeout=float(self._value("timeout")),
                workload=list(engine.PROMPTS)[self.workload.current()],
                order=ORDERS[self.order.current()],
            )
        except (ValueError, BenchError) as error:
            self._error(error)
            return
        choices = [self.a.current() + 1]
        if self.b.current() > 0:
            choices.append(self.b.current())
        ids = list(self.ids)
        self.reveal.set(False)
        self._choices()

        def run(token):
            def progress(*args):
                self.pending.put(("progress", args))

            return plan.measure(ids, choices, progress=progress, cancel=token)

        self._start(run, len(choices) * plan.runs)

    def _start(self, job, steps):
        """Keep socket reads and hardware probes off the event loop."""
        if self.cancel:
            return
        token = self.cancel = Cancellation()
        for widget in self.controls:
            widget.state(["disabled"])
        self.steps = steps
        self.completed = 0
        if self.view == "run":
            self.stop.state(["!disabled"])
            self.progress["value"] = 0
        self._status(self.t("Working…", "正在处理…"))

        def worker():
            try:
                result = job(token)
                token.check()
            except BenchError as error:
                self.pending.put(("error", error))
            except Exception:  # Prevent tracebacks on the desktop worker.
                self.pending.put(("error", BenchError("Local operation failed.", "本机操作失败。")))
            else:
                self.pending.put(("result", result))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(40, self._poll)

    def _poll(self):
        if self.cancel is None:
            return
        while not self.pending.empty():
            kind, value = self.pending.get_nowait()
            if kind == "progress":
                letter, warmup, n, total = value
                caption = self.t("Warm-up", "预热") if warmup else self.t("Run", "正式")
                self.progress["value"] = self.completed / self.steps
                if not warmup:
                    self.completed += 1
                self._status(f"{letter}   {caption}   {n}/{total}")
                continue
            try:
                self.cancel.check()
            except BenchError as error:
                kind, value = "error", error
            self.cancel = None
            for widget in self.controls:
                widget.state(["!disabled"])
            if self.view == "run":
                self.stop.state(["disabled"])
                self.progress["value"] = int(kind == "result" and not isinstance(value, list))
                self._choices()
            if kind == "error":
                self._error(value)
            elif self.view == "memory":
                self._capacity_result(value)
            elif isinstance(value, list):
                self.ids = value
                self._choices()
                self._status(
                    self.t(
                        f"{len(value)} models. Choose one or two local chat models.",
                        f"共 {len(value)} 个模型。请选择一到两个本机聊天模型。",
                    )
                )
            else:
                self.data = value
                self._results()
                self._status(
                    self.t(
                        "Complete. Results are in memory until you save.",
                        "测试完成。保存前结果仅保留在内存中。",
                    )
                )
            return
        self.root.after(40, self._poll)

    def _stop(self):
        if self.cancel:
            self.cancel.stop()
            self.stop.state(["disabled"])
            self._status(self.t("Stopping…", "正在停止…"))

    def close(self):
        if self.cancel:
            self.cancel.stop()
        self.root.destroy()

    def _status(self, message, error=False):
        self.status.configure(text=message, fg=WARN if error else MUTED)

    def _error(self, error):
        if isinstance(error, BenchError):
            text = error.localized(self.lang)
        elif isinstance(error, OSError):
            text = self.t("Cannot access the local reports folder.", "无法访问本机报告文件夹。")
        else:
            text = self.t("Check the numeric settings.", "请检查数值设置。")
        self._status(text, True)

    def _clear_results(self):
        for widget in self.right.winfo_children():
            widget.destroy()
        self.controls = [w for w in self.controls if w.winfo_exists()]

    def _results(self):
        self._clear_results()
        t = self.t
        if not self.data["demo"]:
            self.previous = None
            self.demo.configure(text=t("Offline demo", "离线演示"))
        row = _frame(self.right)
        row.pack(fill="x")
        _label(row, t("Median results", "中位数对比"), size=14, bold=True).pack(side="left")
        caption = t("Synthetic demo", "模拟示例") if self.data["demo"] else t("Local run", "本机实测")
        if self.data["order"] == "separate":
            caption = t("Saved results", "历史对比")
        _label(row, caption, WARN if self.data["demo"] else TEAL, 10, True).pack(side="right")
        series = self.data["series"]
        count = "   ·   ".join(
            f"{letter} × {len(g['runs'])}" for letter, g in zip("AB", series, strict=False)
        )
        info = "   ·   ".join(
            [
                name(self.data["workload"], self.lang),
                count,
                f"{self.data['max_tokens']} {t('token cap', 'token 上限')}",
            ]
        )
        _label(self.right, info, MUTED, 10, wraplength=380).pack(fill="x", pady=(3, 10))
        rows = [centers(group["runs"]) for group in series]
        for index, title, unit in [
            (0, t("First text", "首段正文延迟"), "ms"),
            (1, t("Total time", "总耗时"), "ms"),
            (3, t("End-to-end", "端到端速度"), "tok/s"),
        ]:
            group = _frame(self.right)
            group.pack(fill="x", expand=True)
            header = _frame(group)
            header.pack(fill="x")
            _label(header, title, INK, 10, True).pack(side="left")
            if len(rows) == 2:
                delta = relative_change(rows[0][index], rows[1][index])
                if delta is not None:
                    diff = t("B vs A", "B 相对 A") + f"  {delta:+.1%}"
                    _label(header, diff, MUTED, 9).pack(side="right")
            high = max(r[index] or 0 for r in rows) or 1
            for letter, color, row in zip("AB", [TEAL, BLUE], rows, strict=False):
                value = row[index]
                line = _frame(group)
                line.pack(fill="x", pady=1)
                _label(line, letter, color, 10, True).pack(side="left")
                text = f"{value:,.2f} {unit}" if value is not None else "N/A"
                value_label = _label(line, text, color, 10, True, width=17)
                value_label.configure(anchor="e")
                value_label.pack(side="right")
                track = _frame(line, BG, height=8, width=175)
                track.pack(fill="x", expand=True, side="left", padx=(10, 0))
                _frame(track, color).place(relwidth=(value or 0) / high, relheight=1)
        tokens = [
            f"{letter}  {row[2]:g}" if row[2] is not None else f"{letter}  N/A"
            for letter, row in zip("AB", rows, strict=False)
        ]
        output = t("Output tokens", "输出 token 数") + "      " + "   ·   ".join(tokens)
        rates = [centers(g["runs"], SERVER_METRICS)[1] for g in series]
        if any(rate is not None for rate in rates):
            decode = [
                f"{letter}  {rate:.2f}" if rate is not None else f"{letter}  N/A"
                for letter, rate in zip("AB", rates, strict=False)
            ]
            output += "\n" + t("Decode tok/s", "解码 tok/s") + "      " + "   ·   ".join(decode)
        _label(self.right, output, MUTED, 10).pack(fill="x", pady=10)
        _frame(self.right, LINE, height=1).pack(fill="x", pady=(0, 12))
        actions = _frame(self.right)
        actions.pack(fill="x")
        self._button(actions, t("Save HTML + JSON", "保存 HTML 和 JSON"), self._save, "Main").pack(
            side="right"
        )
        csv = ttk.Checkbutton(actions, text=t("Include CSV", "另存 CSV"), variable=self.csv)
        csv.pack(side="left")
        self.controls.append(csv)

    def _save(self):
        try:
            path = save_report(self.data, self.lang, include_csv=self.csv.get())
        except (OSError, BenchError) as error:
            self._error(error)
            return
        self._status(self.t("Saved locally", "已保存至本地") + f"   {path / 'report.html'}")

    def _history(self):
        t = self.t
        _label(self.left, t("Compare saved runs", "对比历史实测"), size=13, bold=True).pack(
            fill="x", pady=(0, 16)
        )
        self._field(self._row(1), 0, t("A · Report number", "A · 报告编号"), "left", "run-001")
        self._field(self._row(1), 0, t("B · Report number", "B · 报告编号"), "right", "run-002")
        message = t(
            "Use run-001 for one model, or run-001:A and run-001:B for two. Use matching settings.",
            "单模型报告可输入 run-001。双模型报告请指定 run-001:A 或 run-001:B。两组实测的设置须一致。",
        )
        _label(self.left, message, MUTED, wraplength=295).pack(fill="x", pady=10)
        self._button(self.left, t("Compare", "开始对比"), self._compare, "Main").pack(fill="x", pady=10)

    def _compare(self):
        try:
            self.data = compare(self._value("left"), self._value("right"))
        except (OSError, BenchError) as error:
            self._error(error)
            return
        self._results()
        self._status(
            self.t("Compared offline. Original reports are unchanged.", "离线对比完成，原报告未改动。")
        )

    def _memory(self):
        t = self.t
        _label(self.left, t("Memory budget", "内存预算"), size=13, bold=True).pack(fill="x", pady=(0, 14))
        line = self._row(1, 1)
        self._field(line, 0, t("Parameters (B)", "十亿参数量"), "params", "7")
        self._field(line, 1, t("Bits per weight", "权重位宽"), "bits", "4 5.5 8 16")
        line = self._row(1, 1)
        self._field(line, 0, t("Budget (GiB)", "预算 (GiB)"), "budget", "8")
        self._field(line, 1, t("Reserve (GiB)", "预留 (GiB)"), "reserve", "1")
        _label(self.left, t("KV cache", "KV 缓存"), size=12, bold=True).pack(fill="x", pady=(5, 6))
        line = self._row(1, 1)
        self._field(line, 0, t("Context tokens", "上下文长度"), "context", "8192")
        self._field(line, 1, t("Cache bits", "缓存位宽"), "precision", "16")
        line = self._row(1, 1, 1)
        self._field(line, 0, t("Layers", "层数"), "layers", "32")
        self._field(line, 1, t("KV heads", "KV 头数"), "heads", "8")
        self._field(line, 2, t("Head dim", "每头维度"), "dim", "128")
        self._button(self.left, t("Estimate", "估算"), self._estimate, "Main").pack(fill="x", pady=6)
        self._button(
            self.left,
            t("Check hardware totals", "检查硬件总容量"),
            lambda: self._start(lambda _: hardware.detect(), 1),
        ).pack(fill="x")
        self._estimate()

    def _estimate(self):
        t = self.t
        try:
            bits = [float(b) for b in self._value("bits").split()]
            if not 1 <= len(bits) <= 8:
                raise BenchError("Choose 1 to 8 bit widths.", "请输入 1 到 8 个位宽。")
            cache = 0.0
            if self._value("context"):
                shape = [int(self._value(k)) for k in ("context", "layers", "heads", "dim")]
                cache = hardware.kv_cache_gib(*shape, kv_bits=float(self._value("precision")))
            budget, reserve = float(self._value("budget")), float(self._value("reserve"))
            rows = hardware.estimates(
                float(self._value("params")), bits, budget=budget, cache=cache, reserve=reserve
            )
        except (ValueError, BenchError) as error:
            self._error(error)
            return
        self._clear_results()
        _label(self.right, t("Estimated use (GiB)", "预计占用 (GiB)"), size=14, bold=True).pack(fill="x")
        title = f"KV  {cache:.2f}     ·     {t('Reserve', '预留')}  {reserve:.2f}     ·     {t('Budget', '预算')}  {budget:.2f}"
        _label(self.right, title, MUTED).pack(fill="x", pady=10)
        table = _frame(self.right)
        table.pack(fill="x")
        for c, text in enumerate(
            t(("Bits", "Weights", "Total", "Headroom"), ("位宽", "权重", "合计", "预算余量"))
        ):
            table.columnconfigure(c, weight=1)
            _label(table, text, MUTED, 10, True).grid(row=0, column=c, sticky="e", pady=6)
        for i, row in enumerate(rows, 1):
            for c, value in enumerate(row):
                color = INK if c < 3 else TEAL if value >= 0 else WARN
                text = f"{value:g}" if c == 0 else f"{value:+.2f}" if c == 3 else f"{value:.2f}"
                _label(table, text, color, 10, c == 3).grid(row=i, column=c, sticky="e", pady=4)
        note = t(
            "Ideal weights and one full KV cache. Leave context empty to skip cache. "
            "Allow extra space for metadata, runtime buffers and the OS.",
            "按理想权重和单条完整上下文估算。清空上下文长度可跳过缓存。请为量化元数据、运行缓冲区和系统预留空间。",
        )
        _label(self.right, note, MUTED, wraplength=355).pack(fill="x", pady=18)
        self._status(
            t(
                "Manual estimate. Hardware is checked only on request.",
                "手动估算。点击检查后才会读取硬件容量。",
            )
        )

    def _capacity_result(self, info):
        t = self.t
        label = t("Unified memory", "统一内存") if info["unified"] else t("RAM", "物理内存")
        amount = info["ram_gib"]
        text = f"{amount:.2f} GiB" if amount else t("unknown", "未知")
        totals = [f"{label}  {text}"]
        if not info["unified"]:
            totals.extend(f"GPU {i}  {n:.2f} GiB" for i, n in enumerate(info["vram_gib"], 1))
            if not info["vram_gib"]:
                totals.append(t("NVIDIA VRAM unavailable", "无法读取 NVIDIA 显存"))
        self._status(t("Total capacities", "总容量") + "    " + "   ·   ".join(totals))


def launch(lang="en"):
    try:
        root = tk.Tk()
    except tk.TclError:
        raise BenchError(
            "Desktop unavailable. Use the terminal menu.", "无法打开桌面，请使用终端菜单。"
        ) from None
    App(root, lang)
    root.mainloop()
