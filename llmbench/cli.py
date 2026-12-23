"""LocalLLM-Bench interactive launcher and command-line interface."""

import argparse
import getpass
import json
import sys
import warnings
from itertools import pairwise

from . import __version__, engine, hardware, transport
from .labels import translator
from .metrics import ORDERS, SERVER_METRICS, centers, clean_report, has_server_metrics, reached_cap
from .runner import Plan, discover, synthetic, validate_choices
from .storage import compare, save_report
from .transport import PORTS, BenchError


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
    run = commands.add_parser("run", help=t("test one or two local models", "测试一到两个本机模型"))
    run.add_argument(
        "--models",
        type=int,
        nargs="+",
        required=True,
        metavar="N",
        help=t("one or two positions in the model list, starting at 1", "一个或两个模型编号，从 1 开始"),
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
    run.add_argument(
        "--workload",
        choices=engine.PROMPTS,
        default="paper",
        help=t("built-in prompt (default paper)", "内置任务，默认英文科普"),
    )
    run.add_argument(
        "--order",
        choices=ORDERS,
        default="grouped",
        help=t("finish A then B, or alternate AB/BA", "先测完 A 再测 B，或按 AB、BA 交替"),
    )
    saved = commands.add_parser("compare", help=t("compare two saved runs offline", "离线对比两组实测结果"))
    for ref in ("left", "right"):
        saved.add_argument(ref, help=t("run-001 or run-002:B", "例如 run-001 或 run-002:B"))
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
    for cmd in (demo, run, saved):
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
    for cmd in (root, demo, listing, run, saved, memory, gui):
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


def _progress(t):
    def show(letter, warmup, index, total):
        action = t("warm-up", "预热") if warmup else t("run", "正式")
        print(f"  {letter}  {action} {index}/{total}", flush=True)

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
    if not data["demo"] and reached_cap(data):
        print(
            t(
                "Some runs reached the output cap. Answers may be incomplete.",
                "部分轮次已达到输出上限，回答可能不完整。",
            )
        )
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
            numbers = input(t("One or two model numbers: ", "输入一个或两个模型编号："))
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
        transport.validate(args.backend, args.port, args.timeout)
        if args.action == "run":
            validate_choices(args.models)
            plan = Plan(
                args.backend,
                args.port,
                args.runs,
                args.warmups,
                args.max_tokens,
                args.timeout,
                args.workload,
                args.order,
            )
        api_key = _ask_key(args, t)
        ids = discover(backend=args.backend, port=args.port, timeout=args.timeout, api_key=api_key)
        if args.action == "models":
            _list(ids, args.show_ids, t)
            if not args.show_ids:
                print(
                    t("Use --show-ids in private to see names.", "仅在私密环境中使用 --show-ids 显示名称。")
                )
            return
        data = plan.measure(ids, args.models, api_key=api_key, progress=None if args.json else _progress(t))
    elif args.action == "demo":
        data = synthetic()
    elif args.action == "compare":
        data = compare(args.left, args.right)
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
