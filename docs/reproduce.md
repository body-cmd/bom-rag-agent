# 复现说明

#嘉立创EDA AI生态热身赛

测试环境：Ubuntu 24.04、Python 3.12.3。只用 Python 标准库，没有 `pip install`。需要 `curl` 和 `7z`（`p7zip-full`）用于下载解压快照。

## 1. 获取代码

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent   # 仓库根目录
python3 --version                   # 3.10 以上；开发环境 3.12.3
```

只验证合成用例时可直接跳到第 5 节，运行 TC6–TC8，无需快照、网络和模型。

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

预期输出：`doctor` 在网络、快照、只读自检都通过时退出码 0（接口不可达时是 2 = UNMEASURED，不是失败）；`audit`/`select` 打印审计表或候选表，并给出运行目录；
`report --verify` 打印「独立重算校验：通过 N / N；替代费 报告 X 元 / 重算 X 元 → 一致」和「证据链校验（manifest）：PASS」。

## 5. 测试

```bash
python3 -m unittest discover -s tests            # 165 个单元测试，不联网（没有子集或全量快照时，5 个子集测试自动跳过，未安装专业版命令行另跳过 1 个）
test_cases/tc6_mutants/run.sh                    # TC6：变异 BOM 故障注入集，合成数据，不联网，91 条断言
test_cases/tc7_eprj3_audit/run.sh                # TC7：工程审计与防篡改，17 条断言
test_cases/tc8_mcp_smoke/run.sh                  # TC8：MCP 子进程通信，23 条断言
python3 scripts/check_numbers.py                 # 全仓库数字单一来源审计（文档数字 ↔ docs/measured-numbers.json）

test_cases/run_all.sh                            # 8 个用例，仅 TC1–TC5 实时请求（只读，间隔 ≥0.6s），TC4/TC5 调用大模型；需要全量快照
test_cases/run_all.sh --record                   # 同上，并把原始响应和模型调用保存成本地回放数据（fixtures/raw、fixtures/llm）
scripts/build_snapshot_subset.py                 # 可选：生成精简快照子集，让回放不再依赖全量快照
test_cases/run_all.sh --replay                   # 8 个用例，回放本地数据，不访问网络和模型
```

预期汇总（2026-12-29 开发机回放，TC1–TC5 需本地记录，TC6–TC8 始终使用合成回放）：

```
用例                     断言  通过  失败  快照来源        替代费重算
tc1_stm32_audit          62    62    0     全量快照/子集   一致（1/1 次重算）
tc2_ldo_select           51    51    0     全量快照/子集   一致（1/1 次重算）
tc3_shortage_alt         50    50    0     全量快照/子集   一致（1/1 次重算）
tc4_nl_select            61    61    0     全量快照/子集   一致（2/2 次重算）
tc5_alt_review           44    44    0     全量快照/子集   一致（1/1 次重算）
tc6_mutants              91    91    0     无(合成数据)    一致（3/3 次重算）
tc7_eprj3_audit          17    17    0     无(合成数据)    一致（2/2 次重算）
tc8_mcp_smoke            23    23    0     无(合成数据)    一致（1/1 次重算）
```

共 399 条断言。持续集成（`.github/workflows/tests.yml`）跑：单元测试、TC6–TC8、规则库校验、命令行启动检查、密钥扫描、数字审计；不跑 TC1–TC5：实时模式要访问第三方接口和模型网关，回放模式要本地生成的数据（按 LCSC 条款不随仓库分发）。CI 里有 5 项依赖这些数据的单元测试会自动跳过。

**退出码**：`audit`、`select`、`report --verify`、`verify`、`doctor` 的 0/1/2 是三态裁决（PASS/FAIL/UNMEASURED），不是错误；64/65/66/70 才是工具错误。`run_all.sh` 与各 `run.sh` 把 0/1/2 都当作正常结果，按断言检查各场景的预期裁决。

**证据链校验**（任何一次运行目录都可以做）：

```bash
./bom-agent verify --run runs/<运行目录>          # 第 1 步：重算原始响应 SHA256；第 2 步：核对库存和价格档，重算审计行小计及换料费总额
```

**A/B 对照与多模型任务卡**（第二部分需要模型通道）：

```bash
python3 scripts/ab_experiment.py --skip-model     # 只跑规则层 A/B，确定性，不联网
python3 scripts/ab_experiment.py                  # 完整 A/B（每条件调用模型 10 次），写 docs/ab-report.md 等
python3 scripts/model_taskcards.py                # 10 个模型 × 2 张任务卡，写 docs/multi-model-ledger.md 的生成区
```

说明：

- 回放的是你自己 `--record` 时的实测记录，只验证程序逻辑，不代表当前市场数据。
- **任何改动事实清单或提示词的提交，都要重新 `--record` TC4/TC5**：模型调用的记录键是请求内容的哈希，提示词一变旧记录就对不上。
- 实时模式的断言只涉及稳定性质，不涉及具体库存数字；TC3 里「缺货」的料如果恰好补货了，对应断言会提示，这是数据变了，不是程序错了。
- 回放时若存在精简子集就只读子集：子集里没有的料号按「未核实」处理，不会回落到全量快照；没有子集时回放用全量快照。
- 没有生成回放数据时：`--replay` 找不到记录会按设计降级或报错；`select`（TC2、TC4）在既无子集也无全量快照时会提示先生成。

## 6. 运行记录

每次运行产生 `runs/<时间>-<类型>/`：`trace.jsonl`（每一步）、`evidence.json`（证据编号）、`raw/`（接口原始响应）、
`llm_calls.jsonl` 与 `llm/`（模型调用）、`run.json`、`report.md`、`report.json`。
