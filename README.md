# 受限提交条件下 MCP 工具提议的按需验证

给定软件包和 Python 版本，工具提出一个候选发行版。客户端可以查询其他版本的资格，却只能提交工具已授权的候选项。实验比较不同验证策略在有限读取次数内能否提交符合解释器要求的最高版本。提议、查询和提交均在本地模拟服务中执行。

版本 `v1.0.1` 增加查询顺序对照、换路开销分解及索引响应大小。主实验、两因素实验与 MCP 计时记录沿用 `v1.0.0`。

## 复现实验

在仓库根目录用 Python 3.11 运行以下命令。离线复核只用标准库。

```sh
python3 -B verify.py
```

程序检查 SHA-256 摘要，按冻结目录中的版本约束核对资格标签，重放策略，逐回合比较写入结果，并用原始计时记录重算统计量。末行显示 `All release checks passed.` 表示核对通过。核验依赖 Python 断言，请使用默认解释器选项。

## 论文图表对应的数据

`v4` 是主实验，`v5` 是两因素实验和时延测量。两者共用 32 个项目的 192 个请求。主实验包含 44,816 个回合，其中 31,760 个为故障挑战回合。两因素实验按请求、主备提议条件、页宽和读取上限配对，共 6,912 组，每组运行 4 种策略。一个请求可出现在多组配置中。

| 论文位置 | 文件 |
| --- | --- |
| 算法 1、表 1 | `v4/service.py`、`v4/guard.py`、`v5/guard5.py` |
| 表 2、表 3、图 2 | `v4/data/cases.json`、`v4/results/summary.csv`、`v4/results/extra.csv`、`v5/results/last_page.csv` |
| 表 4、表 S1、表 S2 | `v5/results/challenge.csv` |
| 表 5、图 3、表 S3 | `v5/results/` 下的 `conditions.csv`、`patterns.csv`、`additional.csv`、`differences.csv` |
| 表 S4 | `v5/results/budget_check.csv` |
| 表 6、表 S5、表 S6 | `v5/results/delay.jsonl`、`v5/results/latency.csv` |
| 表 S7 | `comparisons/order.csv`、`comparisons/order.jsonl.gz` |
| 表 S8 | `comparisons/switch.csv` |
| 表 S9 | `comparisons/index.csv` |

主实验的逐回合记录在 `v4/results/episodes.jsonl.gz`，两因素实验记录在 `v5/results/paired.jsonl.gz`。结果表中 `ok`、`wrong`、`stop` 分别统计正确提交、错误提交和未提交的次数。`calls` 包含提交调用，读取上限不计提交。紧张预算允许读取 4 次，宽松预算允许读取目录页数的两倍再加 6 次。

表 1 的八种策略依次对应 `whole`、`gap`、`early`、`target`、`low`、`budget`、`local` 和 `schema`。`local` 放宽了提交权限。降序组的 `ordered` 假定服务能保证降序前缀完整。`v4/results/cache.csv` 单列整批缓存和逐项缓存的对照结果。

限读 4 次时，`v4/test_v4.py` 根据目录长度和最优项位置独立预测 833 个回合的结果。图 3 的轨迹可在 `paired.jsonl.gz` 中按 `q=anyio@3.8.18`、`fault=middle`、`width=8`、`budget=4` 筛选，比较 `reuse` 和 `combo` 的操作序列。

## 命题 2

```sh
python3 -B check_proposition.py --small
```

`patterns.csv` 的四位字符串依次对应定向补查（`target`）、提前换路 E（`budget`）、逐项复用 R（`reuse`）、二者组合（`combo`）。1 表示正确提交，0 表示未提交。读取该列时需保留前导零。

程序逐组比较实际写入与目录最优项。在 6,912 组中，仅 E 成功 14 组，仅 R 成功 230 组，两者分别运行均成功 4,403 组，均失败 2,265 组。组合策略成功的 4,647 组恰为两种单项策略成功集合的并集。该核对针对命题 2 限定的双路、固定提议和可信查询条件，不能据此推断组合策略的调用次数最少。

`--small` 另枚举 46,368 个小规模合成配置，用于回归测试，未计入论文样本。

## 查询顺序与换路开销

```sh
python3 -B comparisons/compare.py
```

表 S7 固定主路提议为中间名次，备用提议为最优项，按升序分页，关闭 E 和 R。页宽 4、8、16 与读取上限 4、6、8 交叉，每格 192 个请求。`target` 从最高位查起，`low` 从提议上方最近的未决项查起。两路均使用各自的查询顺序。1,728 对中的 `target` 回合与已有两因素实验逐条核对，新增的 `low` 回合不并入主实验。轨迹的 `backup_read` 是首次请求备用提议时的读取序号，空值表示未请求。`lookups` 依次记录路径与所查标识。

表 S8 从已有的 6,912 组配对中比较 `reuse` 和 `combo`。各项节约量均为前者调用数减后者调用数，按两者均成功、均停止和结果改变三类分解。表 S9 统计索引返回对象按紧凑 JSON 编码的 UTF-8 字节数，未包含 MCP 或 JSON-RPC 封装。

默认模式逐项比对归档结果。使用 `python3 -B comparisons/compare.py --write repeat-comparisons` 可向新目录写入结果。压缩轨迹按解压后的逐行内容核对。

## 重新测量 MCP 时延

原测量使用 Python 3.11.15、MCP Python SDK 1.30.0 和协议版本 2025-11-25。以下命令在 macOS 或 Linux 上创建独立环境，将新记录写入 `repeat/`。再次测量时需更换输出目录。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
.venv/bin/python -B v5/delay.py repeat
.venv/bin/python -B v5/study.py --summarize repeat
```

客户端通过标准输入输出与服务进程通信。每次业务调用在服务端额外等待 0、20 或 100 毫秒。剔除 42 个预热回合后，剩余 630 个计时回合，每组 30 次。P95 取升序排列的第 29 个观测值。重测时程序核对操作序列和写入，实测时间会随运行环境变化。

## 数据来源与许可

`v4/data/` 保存 [PyPI Index API](https://docs.pypi.org/api/index-api/) 发行元数据摘录、来源链接、采集时间和响应摘要。目录保留 2025 年底前上传、未撤回、明确声明解释器要求且版本号为稳定数字版本的源码发行记录。资格仅依据解释器版本声明判定，实验未安装这些发行包。

在安装了 `packaging==26.4` 的环境中，可用 `python3 -B v4/freeze.py` 从元数据摘录重建并核对目录。原创代码采用 [MIT 许可证](LICENSE)。外部元数据沿用各自来源的适用条款。
