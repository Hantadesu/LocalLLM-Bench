# LocalLLM-Bench 中文指南

**哪个本地模型先出字？哪一个更快答完？** 用同一项任务对比 1 到 8 个本机聊天模型，查看首段正文延迟、并发吞吐、缓存命中与波动。可选监控显存、CPU、GPU 和功耗，保存后能离线查看历史趋势。

[English](README.md) · [发布版本](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest) · [源码 ZIP](https://github.com/Hantadesu/LocalLLM-Bench/archive/refs/heads/main.zip) · [隐私说明](#隐私边界) · [更新记录](CHANGELOG.md)

Python 3.10 及以上 · 标准库 · Windows、macOS、Linux · [MIT 许可](LICENSE)

![离线模拟报告中，两组输出长度相同。B 提前 85 毫秒显示正文，总耗时少 900 毫秒。](docs/demo-zh.png)

上图是内置模拟数据。完整报告还会列出每轮结果。

## 一分钟上手

**Windows x64 免安装版**　[下载便携 ZIP](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest/download/LocalLLM-Bench-Windows-x64.zip)，完整解压到可写的本地目录，双击 `Start-Windows-ZH.cmd` 打开中文桌面版。`Start-Windows.cmd` 打开英文桌面版，`Terminal.cmd` 打开终端菜单。包内已有 Python 和 Tcl/Tk。请保留完整目录。演示无需模型、联网或管理员权限。

**已有 Python 3.10 或更高版本**　可[下载单文件应用](https://github.com/Hantadesu/LocalLLM-Bench/releases/latest/download/LocalLLM-Bench.pyz)，运行 `python -I -S -B LocalLLM-Bench.pyz gui --lang zh`。下方示例基于源码版，单文件版请把 `bench.py` 换为 `LocalLLM-Bench.pyz`。

- **Windows 源码版**可双击 `Start-Windows-ZH.cmd` 打开中文桌面，需要 Python 自带的 Tcl/Tk。源码版的 `Start-Windows.cmd` 打开终端菜单。使用中文菜单可运行 `python bench.py --lang zh`。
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
3. 选择 A，按需选择 B。在“更多模型 · 上下文 · 并发与监控”中可以继续追加 C 到 H 的编号，设置并发、采样、缓存请求和模型核验。避开嵌入模型，确认所选模型在本机运行。
4. 选择任务、轮数和输出上限，点“开始测试”。“私有文本”任务会在开始时让你选择文件。界面会自动隐藏模型名。点“停止”可中断全部客户端等待。服务端是否立即停止生成取决于后端。
5. 查看中位数，点“响应核验、负载与稳定性”核对截断、实际输入长度和资源读数。需要留存时点“保存 HTML 和 JSON”，也可勾选“另存 CSV”。文件夹编号显示在窗口底部。

### LM Studio、llama.cpp 和兼容接口

在 [LM Studio 的 Developer 页面](https://lmstudio.ai/docs/developer/core/server) 启动本机服务。也可以使用提供 `/v1/models` 和流式 `/v1/chat/completions` 的其他服务。使用其他端口时，请给 `models` 和 `run` 都加上相同的 `--port`，例如 `--port 8080`。

```sh
python bench.py models --lang zh
python bench.py run --pick --runs 6 --lang zh --save
python bench.py run --models 1 --lang zh --save
python bench.py run --models 1 2 3 --runs 20 --order alternate --max-tokens 256 --lang zh --save --csv
```

- **交互选择**时可用 `run --pick` 在私密终端查看模型 ID 并从同一份列表中选择。交互菜单中也可输入 `show`。录屏或重定向时请勿显示 ID。
- **锁定编号**能避免两次命令之间模型顺序变化造成误选。编号从 1 开始，普通 `--models` 对应本次获取的列表。运行 `python bench.py models --show-ids` 后，将打印的完整 `--expect-list` 选项附在 `run --models 1 2` 后。列表、端口或后端改变时，程序在发送生成请求前停止。校验值能关联同一列表，请勿公开。
- **按名称批量测试**可用 `python bench.py run --model-file models.local.txt --strict-model`。在私有 UTF-8 文件里按目标顺序每行填写一个完整 ID，最多 8 个。严格核验要求每次响应均提供匹配的 ID，别名不一致也会停止。名称一致无法证明权重文件相同。
- **需要认证**时，请保留服务的认证设置，在 `models` 和 `run` 后分别加 `--ask-key`，按隐藏输入提示键入专用于该本机服务的密钥。不要把密钥贴进命令、截图、模型名或公开反馈中。该选项仅供命令行的 OpenAI 兼容接口使用。

### 原生 Ollama

先在 [Ollama](https://docs.ollama.com/api) 中准备好本机模型。客户端使用 `/api/tags` 和流式 `/api/chat`。它会跳过带有远程元数据或常见云端标记的条目。模型名无法证明实际推理位置，需要严格离线时请在服务端禁用云功能。

```sh
python bench.py models --backend ollama --lang zh
python bench.py run --backend ollama --models 1 --workload chinese --lang zh --save
python bench.py run --backend ollama --models 1 --workload long --input-tokens 4096 --num-ctx 8192 --lang zh --save
```

## 怎样公平地对比

| 设置 | 默认值 | 含义 |
| --- | --- | --- |
| `--workload` | `paper` | 英文科普。还可选 `chinese` 中文科普、`code` Python 编程或 `long` 长上下文。[内置任务](llmbench/workloads.py)和私有文本均使用温度 0。 |
| `--runs` / `--warmups` | `3` / `1` | 每组正式测试 1 到 50 轮，预热 0 到 5 次。预热不计入统计。 |
| `--max-tokens` | `128` | 输出上限可设为 1 到 65,536。推理模型长时间没有正文时可调高。 |
| `--order` | `grouped` | 每次完整测完一个模型。`alternate` 每批反转顺序，例如 ABC、CBA、ABC。模型无法同时驻留时，切换可能引起重复加载。 |
| `--concurrency` | `1` | 同一模型每批并发 1 到 16 个请求，不超过正式请求总数。预热始终串行。 |
| `--monitor` | 关闭 | 采集系统负载、显存和功率。`--sample-interval` 范围为 0.1 到 10 秒，默认 0.5 秒。 |
| `--timeout` | `run` 为 120 秒 | 每次请求的超时设置，大于 0 且不超过 3,600 秒。`models` 默认为 10 秒。 |
| `--lang` | `en` | 使用 `zh` 显示中文菜单、提示和报告。 |

**首段正文延迟**从发起请求计时，到收到首段包含非空白字符的正文。单独的推理字段不算正文。**总耗时**包括首段等待和后续生成，直至收到正常结束标记。**端到端速度**等于服务返回的输出 token 数除以总秒数。**解码速度**只在后端明确返回生成计时的情况下计算。

先检查截断、输出长度和缓存命中。上下文耗尽可能使模型在低于输出上限时提前结束。后端没有提供结束原因或缓存计数时，报告标为未知。2 次起计算样本变异系数，6 次起显示中位数 95% 置信区间，20 次起显示 P5 和 P95。任何一轮缺失某项，该项统计值就显示 `N/A`。比较时请固定模型版本、上下文、缓存、GPU 卸载和电源设置。速度无法代表回答质量。

## 长输入、自定义任务与并发负载

```sh
python bench.py run --models 1 --port 8080 --workload long --input-tokens 4096 --no-cache-prompt --lang zh --save
python bench.py run --models 1 --prompt-file task.local.txt --runs 8 --concurrency 2 --lang zh --save
python bench.py run --models 1 --runs 20 --concurrency 4 --monitor --sample-interval 0.5 --lang zh --save --csv
```

- **长上下文**使用可重复生成的英文段落。输入目标范围为 256 到 131,072，默认 4,096。不同分词器的实际计数会有差异，需给输出预留空间。原生 Ollama 可用 `--num-ctx` 设置上下文窗口，其他服务需在服务端设置。
- **缓存**默认遵循服务配置。`--no-cache-prompt` 向 llama.cpp 等兼容接口发送 `cache_prompt=false`。请核对实际命中，其他服务可能忽略或拒绝该参数。命中 0 与后端未返回计数会分开显示。
- **自定义任务**使用非空 UTF-8 普通文件，最大 256 KiB，不能同时指定内置任务。每次请求都会把文本发给本机服务。请将文件放在私密目录，远离版本库和云同步目录。
- **并发**示例中的每个模型共发 20 次正式请求，每批 4 个，共 5 批。总吞吐按各批实际用时计算。请同时观察单请求延迟，服务端可能排队。
- **监控**会增加开销。CPU 利用率支持 Linux、Windows 和 macOS。显存及 GPU 读数支持可用的 NVIDIA 工具和 Linux AMD 驱动接口。Linux 能读取 RAPL 计数器时会显示 CPU 封装功率。读数包含其他进程，CPU 与 GPU 的焦耳数和每焦耳 token 数分开计算，采样不足时显示 `N/A`。

## 分别测试，再离线对比

每次保存都会在当前目录的 `reports/` 下创建新的编号文件夹。`report.html` 是无脚本的独立网页，`metrics.json` 保存设置和逐轮数值，`--save --csv` 会额外生成 `metrics.csv`。需要给其他工具读结果时，`--json` 可让标准输出只包含匿名 JSON。

```sh
python bench.py run --models 1 --save
python bench.py run --models 2 --save
python bench.py compare run-001 run-002 --lang zh --save
python bench.py history --lang zh
python bench.py history run-001 run-002 run-003:B --lang zh --save
```

请使用真实报告编号。多模型报告必须指定组别，例如 `run-003:B`。单独运行 `history` 列出最近的本机报告。按时间顺序传入 2 到 8 组数据即可画出趋势图，桌面版在“历史对比”页选择。“历史趋势”使用选择顺序，导出时省略时间戳和原始编号。

可以读取 0.2.0 和 0.3.0 的实测报告。接口、任务、输出上限、预热、并发、上下文和缓存请求设置须一致。旧版缺少的记录按未知处理。程序不访问模型服务，无法自动核对硬件、权重和服务配置。对比不同报告中的私有任务前，请确认原文一致，再勾选确认项或添加 `--same-prompt`。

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

- 客户端没有遥测、上传、自动下载模型或更新检查。它忽略系统代理，拒绝重定向。测试时，所选模型 ID、任务文本及生成设置会发往指定的本机端口。若主动选择密钥认证，密钥仅通过请求头发送。
- [导出字段白名单](llmbench/metrics.py) 排除模型名、密钥、提示词与回答正文、路径、主机名、硬件标识和时间戳。性能数值本身仍可能反映设备特征。
- 需要严格保密时，请使用不参与云同步的文件夹，核对本机服务的日志和转发设置。终端历史、系统备份、截图、浏览器记录和文件系统时间戳由本机环境管理。分享前请检查文件内容。

## 常见问题

| 现象 | 建议 |
| --- | --- |
| 无法连接 | 确认服务已启动、接口类型正确、端口与 IPv4 回环设置一致。 |
| 没有正文 | 选择聊天模型，或提高输出上限。 |
| 没有速度数据 | 检查后端是否在流式响应中返回 token 计数或生成耗时。 |
| 打不开桌面版或中文空白 | 使用中文终端菜单，或选择支持中文字体的系统 Python 和 Tcl/Tk。 |
| 无法保存或对比 | 确认工作目录可写，`reports/` 为普通目录，未使用符号链接或目录联接。 |

[开发与测试](CONTRIBUTING.md) · [测量细节](docs/measurements.md) · [安全说明](SECURITY.md) · [MIT 许可](LICENSE)
