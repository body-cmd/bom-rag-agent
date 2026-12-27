# 复现说明（草稿）

#嘉立创EDA AI生态热身赛

测试环境：Ubuntu 24.04、Python 3.12.3。只用 Python 标准库，没有 `pip install`。需要 `curl` 和 `7z`（`p7zip-full`）用于下载解压快照。

## 1. 获取代码

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent   # 仓库根目录
python3 --version                   # 3.10 以上；开发环境 3.12.3
```

## 2. 获取快照（实时模式需要；回放数据的生成也需要）

```bash
scripts/fetch_snapshot.sh --check   # 只检查 10 个文件是否可达，不下载
scripts/fetch_snapshot.sh           # 下载约 495 MB，解压成 4.1 GB 的 cache.sqlite3，放到 data/jlcparts-<日期>/
export BOM_AGENT_SNAPSHOT=$PWD/data/jlcparts-<日期>/cache.sqlite3
```

默认路径是 `data/jlcparts-20261222/cache.sqlite3`（本项目开发时用的 2026-12-22 版本）。注意：

- 用 `7z x cache.zip` 解压；`zip -s 0` 对这个分卷会失败。
- 下载网络不稳时，重新运行脚本即可续传。不要并发。
- 快照只做候选检索，库存和价格以实时接口为准。

**回放数据不随仓库分发。** 公开仓库里没有接口原始响应、模型调用记录、含价格库存的运行报告，也没有快照子集：它们都含 LCSC/JLCPCB 来源的数据，按 LCSC 条款不公开托管。要离线回放，先在本机生成（步骤见第 5 节和 `fixtures/README.md`）。

## 3. 配置大模型（可选）

不配置也能跑：`select` 降级为纯规则解析，`report` 写明「降级为纯规则报告」。

```bash
export BOM_AGENT_LLM_BASE_URL=http://127.0.0.1:3425/v1   # 任何 OpenAI 兼容接口，默认就是这个本机网关
export BOM_AGENT_LLM_MODEL=auto/deepseek-v4.1-flash        # 默认值
export BOM_AGENT_LLM_API_KEY=...                           # 可选；不会写入任何记录
```

## 4. 命令

```bash
./bom-agent doctor
./bom-agent audit --bom test_cases/tc1_stm32_audit/input_bom.csv
./bom-agent select --req "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO" --qty 100
./bom-agent select --req "..." --parse-only          # 只看模型把需求解析成了什么
./bom-agent report --run runs/<运行目录> --verify     # 生成 report.md / report.json，并独立重算
```

预期输出：`doctor` 在网络与快照都可用时退出码 0；`audit`/`select` 打印审计表或候选表，并给出运行目录；
`report --verify` 打印「独立重算校验：通过 N / N；替代费 报告 X 元 / 重算 X 元 → 一致」。

## 5. 测试

```bash
python3 -m unittest discover -s tests            # 35 个单元测试，不联网（没有子集或全量快照时，对应的子集测试自动跳过）

test_cases/run_all.sh                            # 5 个用例，实时请求（只读，间隔 ≥0.6s），TC4/TC5 调用大模型；需要全量快照
test_cases/run_all.sh --record                   # 同上，并把原始响应和模型调用保存成本地回放数据（fixtures/raw、fixtures/llm）
scripts/build_snapshot_subset.py                 # 可选：生成精简快照子集，让回放不再依赖全量快照
test_cases/run_all.sh --replay                   # 5 个用例，回放本地数据，不访问网络和模型
```

预期汇总（2026-12-27 在开发机上实测，实时、回放结果相同）：

```
用例                     断言  通过  失败  快照来源        替代费重算
tc1_stm32_audit          49    49    0     全量快照/子集   一致（1/1 次重算）
tc2_ldo_select           40    40    0     全量快照/子集   一致（1/1 次重算）
tc3_shortage_alt         37    37    0     全量快照/子集   一致（1/1 次重算）
tc4_nl_select            39    39    0     全量快照/子集   一致（2/2 次重算）
tc5_alt_review           31    31    0     全量快照/子集   一致（1/1 次重算）
```

持续集成（`.github/workflows/tests.yml`）只跑单元测试、规则库校验、命令行启动检查和密钥扫描，不跑上面的 5 个用例：实时模式要访问第三方接口和模型网关，回放模式要本地生成的数据（按 LCSC 条款不随仓库分发）。CI 里依赖这些数据的 5 个单元测试会自动跳过。

说明：

- 回放的是你自己 `--record` 时的实测记录，只验证程序逻辑，不代表当前市场数据。
- 实时模式的断言只涉及稳定性质，不涉及具体库存数字；TC3 里「缺货」的料如果恰好补货了，对应断言会提示，这是数据变了，不是程序错了。
- 回放时若存在精简子集就只读子集：子集里没有的料号按「未核实」处理，不会回落到全量快照；没有子集时回放用全量快照。
- 没有生成回放数据时：`--replay` 找不到记录会按设计降级或报错；`select`（TC2、TC4）在既无子集也无全量快照时会提示先生成。

## 6. 运行记录

每次运行产生 `runs/<时间>-<类型>/`：`trace.jsonl`（每一步）、`evidence.json`（证据编号）、`raw/`（接口原始响应）、
`llm_calls.jsonl` 与 `llm/`（模型调用）、`run.json`、`report.md`、`report.json`。
