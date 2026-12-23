"""LocalLLM-Bench interactive launcher and command-line interface."""

import argparse
import getpass
import json
import sys
import warnings
from itertools import pairwise

from . import __version__, hardware, insights, transport
from .labels import translator
from .metrics import ORDERS, SERVER_METRICS, centers, clean_report, has_server_metrics
from .monitor import DEFAULT_INTERVAL
from .runner import Plan, discover, list_token, select_exact, synthetic, validate_choices
from .storage import compare, history, recent_runs, save_report
from .transport import PORTS, BenchError
from .workloads import PROMPTS, read_private_text


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)

    def error(self, message):
        # argparse normally echoes invalid input, which can include a pasted key or path.
        raise UsageError


def parser(lang):
    t = translator(lang)
    root = Parser(
        prog="bench.py",
        description=t("Benchmark local chat models on 127.0.0.1.", "在 127.0.0.1 上测试本机聊天模型。"),
    )
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="action")
    demo = commands.add_parser("demo", help=t("offline example", "离线演示"))
    listing = commands.add_parser("models", help=t("list model positions", "列出本机模型编号"))
    listing.add_argument(
        "--show-ids",
        action="store_true",
        help=t(
            "reveal model IDs on stdout (avoid when recording)", "在终端显示模型 ID（录屏或重定向时请勿使用）"
        ),
    )
    run = commands.add_parser("run", help=t("test 1–8 local models", "测试 1 到 8 个本机模型"))
    selection = run.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "--models",
        type=int,
        nargs="+",
        metavar="N",
        help=t("1–8 positions in the current list, starting at 1", "1 到 8 个当前模型编号，从 1 开始"),
    )
    selection.add_argument(
        "--model-file",
        metavar="FILE",
        help=t(
            "read exact IDs in order, one per line (private UTF-8 file)",
            "私有 UTF-8 文件，按顺序每行一个完整 ID",
        ),
    )
    selection.add_argument(
        "--pick",
        action="store_true",
        help=t(
            "show IDs and pick from the same list in a private terminal",
            "在私密终端显示 ID 并从同一列表中选择",
        ),
    )
    run.add_argument(
        "--expect-list",
        metavar="TOKEN",
        help=t(
            "pin --models to the list token from models --show-ids",
            "将编号锁定到 models --show-ids 给出的列表校验值",
        ),
    )
    run.add_argument(
        "--strict-model",
        action="store_true",
        help=t("require an exact returned model ID on every request", "每次请求都需返回完全一致的模型 ID"),
    )
    run.add_argument(
        "--runs", type=int, default=3, help=t("1-50 per model (default 3)", "每个模型 1 到 50 轮，默认 3")
    )
    run.add_argument(
        "--warmups", type=int, default=1, help=t("0-5 discarded runs (default 1)", "预热 0 到 5 次，默认 1")
    )
    run.add_argument(
        "--max-tokens", type=int, default=128, help=t("output limit (default 128)", "输出上限，默认 128")
    )
    tasks = run.add_mutually_exclusive_group()
    tasks.add_argument(
        "--workload",
        choices=(*PROMPTS, "long"),
        default="paper",
        help=t("built-in prompt (default paper)", "内置任务，默认英文科普"),
    )
    tasks.add_argument(
        "--prompt-file",
        metavar="FILE",
        help=t(
            "send a private UTF-8 task to the local service (≤256 KiB)",
            "向本机服务发送私有 UTF-8 任务（≤256 KiB）",
        ),
    )
    run.add_argument(
        "--input-tokens",
        type=int,
        help=t(
            "approximate long prompt size (256–131072, default 4096)",
            "长输入目标（256 到 131072，默认 4096）",
        ),
    )
    run.add_argument(
        "--num-ctx", type=int, help=t("set the Ollama context window", "设置原生 Ollama 上下文窗口")
    )
    run.add_argument(
        "--no-cache-prompt",
        action="store_true",
        help=t(
            "ask llama.cpp to disable prompt reuse (OpenAI API)",
            "请求 llama.cpp 关闭提示词复用（OpenAI 接口）",
        ),
    )
    run.add_argument(
        "--concurrency",
        type=int,
        default=1,
        help=t(
            "simultaneous requests per model (1–16, at most --runs)",
            "单模型并发数（1 到 16，不超过正式请求数）",
        ),
    )
    run.add_argument(
        "--monitor",
        action="store_true",
        help=t(
            "sample local system load, VRAM and available power readings",
            "采集本机负载、显存和可用的功率读数",
        ),
    )
    run.add_argument(
        "--sample-interval",
        type=float,
        default=DEFAULT_INTERVAL,
        help=t("seconds between readings (0.1–10, default 0.5)", "采样间隔秒数（0.1 到 10，默认 0.5）"),
    )
    run.add_argument(
        "--order",
        choices=ORDERS,
        default="grouped",
        help=t("group by model or reverse the order every wave", "按模型分组，或每批反转模型顺序"),
    )
    saved = commands.add_parser("compare", help=t("compare two saved runs offline", "离线对比两组实测结果"))
    for ref in ("left", "right"):
        saved.add_argument(ref, help=t("run-001 or run-002:B", "例如 run-001 或 run-002:B"))
    past = commands.add_parser(
        "history", help=t("list or chart saved series offline", "离线浏览或绘制历史趋势")
    )
    past.add_argument(
        "references",
        nargs="*",
        metavar="RUN",
        help=t(
            "2–8 series in time order, e.g. run-001:A run-002:B",
            "按时间顺序提供 2 到 8 组，如 run-001:A run-002:B",
        ),
    )
    for cmd in (saved, past):
        cmd.add_argument(
            "--same-prompt",
            action="store_true",
            help=t("confirm that private prompt contents match", "确认不同测试所用的私有提示词相同"),
        )
    for cmd in (listing, run):
        cmd.add_argument(
            "--backend",
            choices=PORTS,
            default="openai",
            help=t("OpenAI compatible (default) or native Ollama", "默认兼容 OpenAI，也可使用原生 Ollama"),
        )
        cmd.add_argument(
            "--port", type=int, help=t("loopback port (1234 or 11434)", "回环端口（1234 或 11434）")
        )
        cmd.add_argument(
            "--timeout",
            type=float,
            default=10 if cmd is listing else 120,
            help=t("seconds per request", "每次请求的超时秒数"),
        )
        cmd.add_argument(
            "--ask-key",
            action="store_true",
            help=t("prompt privately for a trusted local server key", "通过隐藏输入读取可信本机服务的密钥"),
        )
    for cmd in (demo, run, saved, past):
        cmd.add_argument(
            "--save", action="store_true", help=t("save HTML and JSON locally", "在本地保存 HTML 和 JSON")
        )
        cmd.add_argument(
            "--csv", action="store_true", help=t("add CSV to --save", "配合 --save 额外保存 CSV")
        )
        cmd.add_argument(
            "--json",
            action="store_true",
            help=t("print only anonymous JSON on stdout", "标准输出仅打印匿名 JSON"),
        )
    memory = commands.add_parser(
        "memory", help=t("check capacities and estimate memory", "检查硬件容量或估算内存")
    )
    memory.add_argument("--params-b", type=float, help=t("billions of parameters", "参数量，单位为十亿"))
    memory.add_argument(
        "--bits", type=float, nargs="+", help=t("bits per weight (default 4 8 16)", "权重位宽，默认 4 8 16")
    )
    memory.add_argument("--context", type=int, help=t("tokens per sequence", "单条序列的上下文长度"))
    memory.add_argument(
        "--kv",
        type=int,
        nargs=3,
        metavar=("LAYERS", "KV_HEADS", "HEAD_DIM"),
        help=t("KV shape, use with --context", "KV 缓存结构，与 --context 搭配"),
    )
    memory.add_argument(
        "--kv-bits", type=float, default=16, help=t("cache precision (default 16)", "缓存位宽，默认 16")
    )
    memory.add_argument("--parallel", type=int, default=1, help=t("independent sequences", "独立并行序列数"))
    memory.add_argument(
        "--reserve-gib", type=float, default=0, help=t("additional space to reserve", "额外预留 GiB")
    )
    memory.add_argument(
        "--budget-gib", type=float, help=t("manual budget, skips hardware check", "手动预算，跳过硬件检测")
    )
    memory.add_argument("--no-probe", action="store_true", help=t("skip hardware check", "不检测硬件"))
    gui = commands.add_parser("gui", help=t("open the optional desktop app", "打开可选的桌面界面"))
    for cmd in (root, demo, listing, run, saved, past, memory, gui):
        cmd.add_argument(
            "--lang",
            choices=("en", "zh"),
            default=argparse.SUPPRESS,
            help=t("interface and report language", "界面与报告语言"),
        )
    return root


def _ask_key(args, t):
    if not args.ask_key:
        return None
    if args.backend != "openai":
        raise BenchError(
            "Only OpenAI-compatible servers accept --ask-key.", "仅兼容 OpenAI 的服务支持 --ask-key。"
        )
    error = BenchError(
        "A private terminal with hidden input is required.", "请输入到支持隐藏输入的独立终端中。"
    )
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise error
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            prompt = t("Key for trusted local service", "可信本机服务的密钥")
            return getpass.getpass(f"{prompt} (127.0.0.1:{args.port or PORTS[args.backend]}): ")
    except (getpass.GetPassWarning, OSError):
        raise error from None


def _list(ids, reveal, t):
    if reveal:
        print(
            t(
                "Model IDs below can include private paths. Do not share this output.",
                "以下模型 ID 可能含有私人路径，请勿分享。",
            )
        )
        for index, value in enumerate(ids, 1):
            print(f"  {index:>2}  {value!a}")
    else:
        print(
            t(f"Model numbers 1 to {len(ids)}. IDs hidden.", f"可选编号为 1 到 {len(ids)}，模型 ID 已隐藏。")
        )


def _progress(t, width=1):
    def show(letter, warmup, index, total):
        action = t("warm-up", "预热") if warmup else t("run", "正式")
        end = index if warmup else min(total, index + width - 1)
        position = str(index) if end == index else f"{index}–{end}"
        print(f"  {letter}  {action} {position}/{total}", flush=True)

    return show


def summary(data, lang="en"):
    t = translator(lang)
    title = (
        t("SYNTHETIC DEMO - no measurements", "离线演示（模拟数据）")
        if data["demo"]
        else t("LOCAL BENCHMARK", "本机实测")
    )
    if data["order"] == "separate":
        title = t("SAVED MEASUREMENTS", "已保存的实测对比")
    elif data["order"] == "history":
        title = t("HISTORY · in selection order", "历史趋势 · 按选择顺序")
    print("\n" + title)
    print(
        t(
            "Medians      First text (ms)    Total (ms)     Tokens    E2E tok/s",
            "中位数          首段正文(ms)      总耗时(ms)     Tokens   端到端 tok/s",
        )
    )
    for group in data["series"]:
        fields = ["N/A" if v is None else f"{v:.2f}" for v in centers(group["runs"])]
        print(f"   {group['label']}    {fields[0]:>20}{fields[1]:>14}{fields[2]:>11}{fields[3]:>13}")
    if has_server_metrics(data["series"]):
        print(
            t(
                "Server medians      Prompt tokens    Decode tok/s",
                "服务端中位数          输入 token 数    解码 tok/s",
            )
        )
        for group in data["series"]:
            prompt, decode = centers(group["runs"], SERVER_METRICS)
            tokens = "N/A" if prompt is None else f"{prompt:g}"
            rate = "N/A" if decode is None else f"{decode:.2f}"
            print(f"   {group['label']}  {tokens:>27}{rate:>16}")
    for line in insights.details(data, lang):
        print(line)
    print(
        t(
            "E2E includes first-text delay. Missing token counts appear as N/A.",
            "端到端速度包含首段等待时间。缺少 token 计数时显示 N/A。",
        )
    )


def _capacities(t):
    info = hardware.detect()
    amount = info["ram_gib"]
    kind = t("Unified memory", "统一内存") if info["unified"] else t("Physical RAM", "物理内存")
    capacity = f"{amount:.2f} GiB" if amount else t("unknown", "未知")
    print(f"{kind}: {capacity}")
    if not info["unified"]:
        if not info["vram_gib"]:
            print(t("NVIDIA VRAM unavailable", "无法读取 NVIDIA 显存容量"))
        for index, capacity in enumerate(info["vram_gib"], 1):
            print(f"GPU {index} {t('total VRAM', '显存总量')}: {capacity:.2f} GiB")
    print(t("Capacities are totals. Available memory can be lower.", "以上为总容量，实际可用空间可能更低。"))


def show_memory(
    params_b=None,
    bits=None,
    *,
    context=None,
    kv=None,
    kv_bits=16,
    parallel=1,
    reserve_gib=0,
    budget_gib=None,
    no_probe=False,
    lang="en",
):
    t = translator(lang)
    if params_b is None and (
        bits
        or context is not None
        or kv
        or kv_bits != 16
        or parallel != 1
        or reserve_gib
        or budget_gib is not None
        or no_probe
    ):
        raise BenchError("Supply --params-b for an estimate.", "估算时请提供 --params-b。")
    if (context is None) != (kv is None) or (not kv and (kv_bits != 16 or parallel != 1)):
        raise BenchError(
            "For KV cache use --context and --kv LAYERS KV_HEADS HEAD_DIM together.",
            "请同时提供 --context 和 --kv 层数 KV头数 每头维度。",
        )
    if params_b is not None:
        try:
            cache = hardware.kv_cache_gib(context, *kv, kv_bits=kv_bits, parallel=parallel) if kv else 0
            rows = hardware.estimates(
                params_b, bits or [4, 8, 16], budget=budget_gib, cache=cache, reserve=reserve_gib
            )
        except ValueError:
            raise BenchError(
                "Check parameter count, bit widths, cache shape and budget.",
                "请检查参数量、位宽、缓存结构和内存预算。",
            ) from None
        print(f"{params_b:g}B   KV {cache:.2f} GiB   {t('Reserve', '预留')} {reserve_gib:.2f} GiB")
        for width, weights, total, remaining in rows:
            text = f"{width:6g} bit   {t('Weights', '权重')} {weights:.2f} GiB   {t('Total', '合计')} {total:.2f} GiB"
            if remaining is not None:
                text += f"   {t('Headroom', '预算余量')} {remaining:+.2f} GiB"
            print(text)
        print(
            t(
                "Estimate only. Allow for runtime buffers, quantization metadata and other memory use.",
                "仅为估算。运行缓冲区、量化元数据及其他程序也需要额外空间。",
            )
        )
    if not no_probe and budget_gib is None:
        _capacities(t)


def _interactive(lang):
    t = translator(lang)
    print(f"LocalLLM-Bench {__version__}  |  {t('No telemetry', '无遥测')}")
    print(t("  1  Try a synthetic A/B report (offline)", "  1  离线演示 A/B 报告"))
    print(t("  2  Benchmark LM Studio / OpenAI-compatible", "  2  测试 LM Studio 等兼容 OpenAI 的服务"))
    print(t("  3  Check total memory and estimate weight size", "  3  检查内存与估算权重大小"))
    print(t("  4  Benchmark native Ollama", "  4  测试原生 Ollama"))
    print(t("  5  Compare saved runs offline", "  5  离线对比已保存的实测结果"))
    print(t("  6  Open desktop app", "  6  打开桌面界面"))
    print(t("  0  Exit", "  0  退出"))
    mode = input(t("Choose [1]: ", "选择 [1]：")).strip() or "1"
    if mode == "0":
        return None
    if mode == "1":
        return synthetic()
    if mode in ("2", "4"):
        backend = "ollama" if mode == "4" else "openai"
        value = input(f"{t('Local server port', '本机端口')} [{PORTS[backend]}]: ").strip()
        plan = Plan(backend=backend, port=int(value) if value else None)
        ids = discover(port=plan.port, backend=backend)
        _list(ids, False, t)
        prompt = t(
            "Model numbers (1 or 1 2), or 'show' to reveal IDs: ",
            "输入模型编号（如 1 或 1 2），输入 show 显示 ID：",
        )
        numbers = input(prompt).strip()
        if numbers.lower() == "show":
            _list(ids, True, t)
            numbers = input(t("1–8 model numbers: ", "输入 1 到 8 个模型编号："))
        return plan.measure(ids, [int(n) for n in numbers.split()], progress=_progress(t))
    if mode == "3":
        value = input(
            t("Billions of parameters (Enter for hardware only): ", "十亿参数量（直接回车仅检查硬件）：")
        ).strip()
        show_memory(float(value) if value else None, lang=lang)
        return None
    if mode == "5":
        left = input(t("A, e.g. run-001: ", "A，例如 run-001：")).strip()
        right = input(t("B, e.g. run-002:B: ", "B，例如 run-002:B：")).strip()
        return compare(left, right)
    if mode == "6":
        _desktop(lang)
        return None
    raise BenchError("Choose 0 through 6.", "请选择 0 到 6。")


def _desktop(lang):
    try:
        from .desktop import launch
    except ImportError:
        raise BenchError(
            "Tk is unavailable. Use the terminal menu or install Python with Tcl/Tk.",
            "缺少 Tk。可使用终端菜单或带 Tcl/Tk 的 Python。",
        ) from None
    launch(lang)


def _plan(args):
    if args.models is not None:
        validate_choices(args.models)
    elif args.expect_list is not None:
        raise BenchError("Use --expect-list with --models.", "请为 --models 提供列表校验值。")
    if args.pick and (args.json or not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise BenchError(
            "Use --pick only in a private terminal without --json.",
            "请仅在私密终端使用 --pick，不能同时使用 --json。",
        )
    custom = read_private_text(args.prompt_file) if args.prompt_file is not None else None
    return Plan(
        backend=args.backend,
        port=args.port,
        runs=args.runs,
        warmups=args.warmups,
        max_tokens=args.max_tokens,
        timeout=args.timeout,
        workload="custom" if custom else args.workload,
        order=args.order,
        concurrency=args.concurrency,
        input_tokens=args.input_tokens,
        custom_prompt=custom,
        num_ctx=args.num_ctx,
        no_cache_prompt=args.no_cache_prompt,
        strict_model=args.strict_model,
        monitor=args.monitor,
        sample_interval=args.sample_interval,
    )


def _online(args, lang):
    t = translator(lang)
    transport.validate(args.backend, args.port, args.timeout)
    plan = _plan(args) if args.action == "run" else None
    wanted = read_private_text(args.model_file) if plan and args.model_file is not None else None
    api_key = _ask_key(args, t)
    ids = discover(backend=args.backend, port=args.port, timeout=args.timeout, api_key=api_key)
    if plan is None:
        _list(ids, args.show_ids, t)
        if args.show_ids:
            print("--expect-list", list_token(ids, args.backend, args.port))
        else:
            print(t("Use --show-ids in private to see names.", "仅在私密环境中使用 --show-ids 显示名称。"))
        return None
    if wanted:
        choices = select_exact(ids, wanted)
    elif args.pick:
        _list(ids, True, t)
        choices = [int(n) for n in input(t("1–8 model numbers: ", "输入 1 到 8 个模型编号：")).split()]
    else:
        choices = args.models
        if args.expect_list is not None:
            if list_token(ids, args.backend, args.port) != args.expect_list:
                raise BenchError(
                    "Model list changed or token invalid. Check the selection again.",
                    "模型列表已变化或校验值无效，请重新核对选择。",
                )
        elif not args.json:
            print(
                t(
                    "Model positions may change. Pin with --expect-list or use --model-file.",
                    "模型编号可能变化，可用 --expect-list 锁定列表或使用 --model-file。",
                )
            )

    def show_live(label, values):
        line = insights.live_text(values, lang)
        if line:
            print(f"  {label}  {line}", flush=True)

    return plan.measure(
        ids,
        choices,
        api_key=api_key,
        progress=None if args.json else _progress(t, plan.concurrency),
        on_sample=None if args.json else show_live,
    )


def _catalogue(args, lang):
    t = translator(lang)
    if args.save or args.same_prompt:
        raise BenchError("Supply 2–8 series to chart a history.", "请提供 2 到 8 组结果以绘制趋势图。")
    entries = recent_runs()
    if args.json:
        print(json.dumps(entries, allow_nan=False))
    elif not entries:
        print(t("No compatible local runs found.", "未找到兼容的本机实测结果。"))
    else:
        print(t("Latest run numbers · choose 2–8 in time order", "最近的报告编号 · 请按时间选择 2 到 8 组"))
        for item in entries:
            rate = insights.fmt(item["medians"]["tokens_per_second"])
            print(
                f"{item['reference']}  {item['backend']}  {item['workload']}  "
                f"n={item['count']}  ×{item['concurrency']}  {rate} tok/s"
            )


def _execute(args, lang):
    t = translator(lang)
    if args.action == "gui":
        _desktop(lang)
        return
    if args.action == "memory":
        show_memory(**{k: v for k, v in vars(args).items() if k != "action"})
        return
    if getattr(args, "csv", False) and not args.save:
        raise BenchError("Use --csv together with --save.", "请配合 --save 使用 --csv。")
    if args.action in ("models", "run"):
        data = _online(args, lang)
    elif args.action == "demo":
        data = synthetic()
    elif args.action == "compare":
        data = compare(args.left, args.right, same_prompt=args.same_prompt)
    elif args.action == "history":
        if not args.references:
            return _catalogue(args, lang)
        data = history(args.references, same_prompt=args.same_prompt)
    else:
        data = _interactive(lang)
    if data:
        machine = getattr(args, "json", False)
        if not machine:
            summary(data, lang)
        prompt = t("Save local HTML and JSON? [y/N]: ", "保存本地 HTML 和 JSON？[y/N]：")
        save = args.save if args.action else input(prompt).strip().lower() == "y"
        if save:
            csv = getattr(args, "csv", False)
            dest = save_report(data, lang, include_csv=csv)
            files = "report.html, metrics.json" + (", metrics.csv" if csv else "")
            print(f"{t('Saved', '已保存')} {dest} ({files})", file=sys.stderr if machine else sys.stdout)
        if machine:
            print(json.dumps(clean_report(data), allow_nan=False))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    lang = "zh" if "--lang=zh" in argv or ("--lang", "zh") in pairwise(argv) else "en"
    t = translator(lang)
    try:
        args = parser(lang).parse_args(argv)
        lang = getattr(args, "lang", "en")
        _execute(args, lang)
        return 0
    except UsageError:
        print(
            t(
                "Invalid arguments. Use --help for options. Input hidden.",
                "参数无效。请用 --help 查看选项，输入内容已隐藏。",
            ),
            file=sys.stderr,
        )
        return 2
    except BenchError as error:
        print(t("Error: ", "错误：") + error.localized(lang), file=sys.stderr)
    except (ValueError, OverflowError):
        print(t("Invalid numeric input or measurement.", "数值输入或测量结果无效。"), file=sys.stderr)
    except OSError:
        print(
            t("Cannot access a local resource or write the report.", "无法访问本机资源或写入报告。"),
            file=sys.stderr,
        )
    except (EOFError, KeyboardInterrupt):
        print(t("\nStopped.", "\n已停止。"), file=sys.stderr)
        return 130
    return 1
