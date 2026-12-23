# LocalLLM-Bench 中文指南

**哪个本地模型先出字？哪一个更快答完？** 用同一项任务实测一个模型或对比两个模型。既能查看首段正文延迟、端到端速度和每轮波动，也可以在加载模型前估算权重和 KV 缓存需要的空间。

[English](README.md) · [下载 ZIP](https://github.com/Hantadesu/LocalLLM-Bench/archive/refs/heads/main.zip) · [隐私说明](#隐私边界) · [更新记录](CHANGELOG.md)

Python 3.10 及以上 · 标准库 · Windows、macOS、Linux · [MIT 许可](LICENSE)

![离线模拟报告中，两组输出长度相同。B 提前 85 毫秒显示正文，总耗时少 900 毫秒。](docs/demo-zh.png)

上图是内置模拟数据。完整报告还会列出每轮结果。

## 一分钟上手

先完整解压 ZIP。演示无需显卡、模型、联网或安装第三方包。

- **Windows 中文桌面版**可双击 `Start-Windows-ZH.cmd`。需要 Python 自带的 Tcl/Tk。窗口右上角可以切换中英文。
- **Windows 终端菜单**可双击 `Start-Windows.cmd`。要使用中文菜单，在终端输入 `python bench.py --lang zh`。
- **macOS 或 Linux** 可在 `bench.py` 所在文件夹打开终端，按需把下方命令中的 `python` 换成 `python3`。

```sh
python bench.py gui --lang zh
python bench.py demo --lang zh --save
```

第一条打开桌面版，第二条单独生成离线示例。首次演示保存后，双击 `reports/demo-001/report.html` 即可查看。省略 `--save` 时，命令行只显示结果。桌面版和终端菜单也不会自动保存。

## 连接本机模型

请先启动可信的本机推理服务，并准备好聊天模型。客户端只连接 `127.0.0.1`。本地服务仍可能向外转发请求，请检查服务配置并关闭不需要的云功能。

### 在桌面版里测试

1. 打开“模型测试”，选择接口并确认端口。LM Studio 默认使用 `1234`，原生 Ollama 默认使用 `11434`。
2. 点“读取模型列表”。默认只显示编号。需要辨认模型时，在私密环境中勾选“显示模型 ID”。模型 ID 可能含有文件路径。
3. 选择 A。想做对比时再选择 B。避开嵌入模型，确认所选模型在本机运行。
4. 选择任务、轮数和输出上限，点“开始测试”。开始时界面会自动隐藏模型名。点“停止”可以中断客户端等待。服务端是否立即停止生成取决于后端。
5. 查看中位数和 A/B 变化。需要留存时点“保存 HTML 和 JSON”，也可勾选“另存 CSV”。文件夹编号会显示在窗口底部。

### LM Studio、llama.cpp 和兼容接口

在 [LM Studio 的 Developer 页面](https://lmstudio.ai/docs/developer/core/server) 启动本机服务。也可以使用提供 `/v1/models` 和流式 `/v1/chat/completions` 的其他服务。使用其他端口时，请给 `models` 和 `run` 都加上相同的 `--port`，例如 `--port 8080`。

```sh
python bench.py models --lang zh
python bench.py run --models 1 --lang zh --save
python bench.py run --models 1 2 --runs 5 --warmups 1 --max-tokens 256 --lang zh --save --csv
```

- **查看模型名**需要显式执行 `python bench.py models --show-ids`。请勿在录屏或保存终端输出时使用。交互菜单中可在选择模型时输入 `show`。编号从 1 开始，每次运行会重新读取当前列表，测试期间请保持列表稳定。
- **需要认证**时，请保留服务的认证设置，在 `models` 和 `run` 后分别加 `--ask-key`，按隐藏输入提示键入专用于该本机服务的密钥。不要把密钥贴进命令、截图、模型名或公开反馈中。该选项仅供命令行的 OpenAI 兼容接口使用。

### 原生 Ollama

先在 [Ollama](https://docs.ollama.com/api) 中准备好本机模型。客户端使用 `/api/tags` 和流式 `/api/chat`。它会跳过带有远程元数据或常见云端标记的条目。模型名无法证明实际推理位置，需要严格离线时请在服务端禁用云功能。

```sh
python bench.py models --backend ollama --lang zh
python bench.py run --backend ollama --models 1 --workload chinese --lang zh --save
```

## 怎样公平地对比

| 设置 | 默认值 | 含义 |
| --- | --- | --- |
| `--workload` | `paper` | 英文科普。还可选 `chinese` 中文科普或 `code` Python 编程。使用[固定任务](llmbench/engine.py)，温度为 0。 |
| `--runs` / `--warmups` | `3` / `1` | 每组正式测试 1 到 50 轮，预热 0 到 5 次。预热不计入统计。 |
| `--max-tokens` | `128` | 输出上限可设为 1 到 65,536。推理模型长时间没有正文时可调高。 |
| `--order` | `grouped` | 先测完 A 再测 B。`alternate` 按 AB、BA、AB… 交替。显存放不下两个模型时，切换可能引起重复加载。 |
| `--timeout` | `run` 为 120 秒 | 每次请求的超时设置，大于 0 且不超过 3,600 秒。`models` 默认为 10 秒。 |
| `--lang` | `en` | 使用 `zh` 显示中文菜单、提示和报告。 |

**首段正文延迟**从发起请求计时，到收到首段包含非空白字符的正文。单独的推理字段不算正文。**总耗时**包括首段等待和后续生成，直至收到正常结束标记。**端到端速度**等于服务返回的输出 token 数除以总秒数。**解码速度**只在后端明确返回生成计时的情况下计算。

报告展示逐轮结果、中位数和最小至最大值。达到 20 轮时还显示第 95 百分位数。缺少 token 计数时用 `N/A` 或空值表示。任何一轮缺失某项，该项就不计算中位数。比较时请同时看输出长度，并尽量固定模型版本、上下文、缓存、GPU 卸载和电源设置。分词方式、推理 token 计数和模型加载都会影响结果。速度无法代表回答质量。

## 分别测试，再离线对比

每次保存都会在当前目录的 `reports/` 下创建新的编号文件夹。`report.html` 是无脚本的独立网页，`metrics.json` 保存设置和逐轮数值，`--save --csv` 会额外生成 `metrics.csv`。需要给其他工具读结果时，`--json` 可让标准输出只包含匿名 JSON。

```sh
python bench.py run --models 1 --save
python bench.py run --models 2 --save
python bench.py compare run-001 run-002 --lang zh --save
```

将编号换成实际保存的文件夹名。双模型报告需要指定组别，例如 `run-003:B`。历史对比仅读取当前版本的实测结果，要求接口、任务、输出上限及预热次数一致。它不访问模型服务，无法自动核对硬件或模型身份。如需记住 A/B 对应关系，请自行在私密位置记录。

## 估算显存和内存

```sh
python bench.py memory --lang zh
python bench.py memory --params-b 7 --bits 4 5.5 8 16 --no-probe --lang zh
python bench.py memory --params-b 7 --bits 4 8 --context 8192 --kv 32 8 128 --budget-gib 8 --reserve-gib 1 --lang zh
```

最后一条命令假设 70 亿参数、8,192 个上下文 token、32 层、8 个 KV 头、每头 128 维。请按实际模型配置调整，尤其注意 KV 头数可能小于注意力头数。

- 权重占用 GiB = 参数量（十亿）× 10⁹ × 每权重平均位数 ÷ 8 ÷ 2³⁰。
- KV 缓存 GiB = 2 × 上下文长度 × 层数 × KV 头数 × 每头维度 × 位宽 × 并行序列数 ÷ 8 ÷ 2³⁰。默认 `--kv-bits 16 --parallel 1`，假设 K、V 等宽且完整保留上下文。
- 按 4 位权重计算，权重约 **3.26 GiB**，KV 缓存 **1 GiB**。另预留 1 GiB 后，8 GiB 预算还剩 **2.74 GiB**。改为 8 位权重时，预算会差 **0.52 GiB**。量化元数据、运行缓冲区、缓存分配策略和系统占用会影响实际结果。

`memory` 尝试读取物理内存总量、Apple Silicon 的统一内存，以及各张 NVIDIA 显卡的显存总量。总量不等于剩余可用空间。仅做估算时可指定 `--no-probe` 或手动设置 `--budget-gib`，两者都会跳过硬件检测。

## 隐私边界

- 客户端没有遥测、上传、自动下载模型或更新检查。它忽略系统代理，拒绝重定向。测试时，所选模型 ID、固定任务及生成设置会发往指定的本机端口。若主动选择密钥认证，密钥仅通过请求头发送。
- [导出字段白名单](llmbench/metrics.py) 排除模型名、密钥、提示词与回答正文、路径、主机名、硬件标识和时间戳。性能数值本身仍可能反映设备特征。
- 需要严格保密时，请使用不参与云同步的文件夹，核对本机服务的日志和转发设置。终端历史、系统备份、截图、浏览器记录和文件系统时间戳由本机环境管理。分享前请检查文件内容。

## 常见问题

| 现象 | 建议 |
| --- | --- |
| 无法连接 | 确认服务已启动、接口类型正确、端口与 IPv4 回环设置一致。 |
| 没有正文 | 选择聊天模型，或提高输出上限。 |
| 没有速度数据 | 检查后端是否在流式响应中返回 token 计数或生成耗时。 |
| 打不开桌面版 | 使用终端菜单，或安装带 Tcl/Tk 的 Python。 |
| 无法保存或对比 | 确认工作目录可写，`reports/` 为普通目录，未使用符号链接或目录联接。 |

[开发与测试](CONTRIBUTING.md) · [测量细节](docs/measurements.md) · [安全说明](SECURITY.md) · [MIT 许可](LICENSE)
