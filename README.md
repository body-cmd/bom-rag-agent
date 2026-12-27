# bom-agent：BOM 选型 RAG Agent

#嘉立创EDA AI生态热身赛　AI Agent 赛道

[![tests](https://github.com/body-cmd/bom-rag-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/body-cmd/bom-rag-agent/actions/workflows/tests.yml)

**一句话：** 给它一份 BOM 或一句话需求，它去查嘉立创 SMT 的实时装配库存，告诉你每个料能不能贴、多少钱、扩展库要多交多少替代费、缺货了换什么；每个数字都带来源和查询时间，查不到就写「未核实」，大模型只能引用证据。

仓库：<https://github.com/body-cmd/bom-rag-agent>

只读工具：不登录任何账号，不复用会话，不碰订单、购物车和账号区，不调用下单接口。核心只用 Python 标准库。

## 它做什么

| 命令 | 作用 |
|---|---|
| `bom-agent doctor` | 检查数据层是否可用：实时装配库存、实时零售库存、快照、官方 API 凭证、规则库 |
| `bom-agent audit --bom x.csv` | 逐行可贴性审计：基础/扩展库、装配库存、分档价格、小计、替代费、风险清单、缺货替代件 |
| `bom-agent select --req "<需求>"` | 按约束检索，给出 3 个带引用排序的候选；需求可以是自然语言，大模型解析后打印核对表 |
| `bom-agent report --run <目录>` | 渲染 Markdown + JSON 报告，独立重算价格和替代费，并生成只引用证据的模型解读段 |

## 快速开始

只需要 Python 3（开发环境 3.12，CI 验证 3.10 和 3.12），没有第三方依赖。

**A. 先试跑（需要网络和 4.1 GB 快照）**

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent
scripts/fetch_snapshot.sh                                   # 下载公开快照（约 495 MB，解压 4.1 GB）到 data/
export BOM_AGENT_SNAPSHOT=$PWD/data/jlcparts-<日期>/cache.sqlite3

./bom-agent doctor
./bom-agent audit --bom test_cases/tc1_stm32_audit/input_bom.csv
./bom-agent select --req "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO" --qty 100
./bom-agent report --run runs/<上面输出的运行目录> --verify
```

大模型是可选的：默认用本机 OpenAI 兼容网关，别的环境设置 `BOM_AGENT_LLM_BASE_URL` / `BOM_AGENT_LLM_MODEL`；
没有模型也能跑，会降级为纯规则，并在报告里写明。

**B. 跑测试用例**

```bash
python3 -m unittest discover -s tests       # 35 个单元测试，不联网，随时可跑
test_cases/run_all.sh                       # 5 个用例，实时（只读接口；TC4/TC5 会调用大模型）
test_cases/run_all.sh --record              # 同上，并在本机生成回放数据
scripts/build_snapshot_subset.py            # 可选：生成精简快照子集，让回放不再依赖全量快照
test_cases/run_all.sh --replay              # 之后离线回放，不访问网络和模型
```

回放数据（接口原始响应、模型调用记录、精简快照子集）源自 LCSC/JLCPCB，按其条款**不随仓库分发**，由 `--record` 和 `build_snapshot_subset.py` 在你本机生成，生成顺序见 `docs/reproduce.md` 和 `fixtures/README.md`。

常用选项：`--boards N`、`--no-alt`、`--alt-extended`（为需计费的扩展库行找免替代费候选）、`--no-retail`、
`--llm auto|on|off`、`--llm-model`、`--parse-only`（只看模型把需求解析成了什么）、`--fx 7.2`（用户提供汇率，仅用于折合展示）。

## 怎么做的

```
解析清洗 BOM ─► 逐 C 码：检索（快照元数据 → 3b 装配库存 → 3a 零售库存）
             ─► 约束检查（规则库 30 条，每条带 source）
             ─► 缺货/库存不足 → 快照找替代候选 → 实时核实 → 参数比对 → 带引用排序
             ─► 汇总：分档价格、替代费、风险清单 ─► 报告 ─► 模型解读段（逐句核对证据）
```

每一步写入 `trace.jsonl`，每个数据点有证据编号，接口原始响应在 `raw/`，每次模型调用在 `llm_calls.jsonl`。

**大模型接在两处**（不是摆设）：

1. `select` 的自然语言需求：模型抽取约束，每个值必须能在原文里找到依据，否则丢弃；与规则抽取冲突时以原文为准；解析结果打印出来供核对。
2. `report` 的解读段：模型只能用「事实清单」里的料号和数字；含编造料号、编造数字、生命周期断言、「可直接替换」断言、或与证据判定冲突的段落整段丢弃并写明原因。

模型不可用时降级为纯规则模式，报告里写明。详见 `docs/week3-llm.md`。

**多模型验证**：三个模型（deepseek-v4.1-flash、glm-5.3-flash、minimax-m3.1-flash）在两处接入点都通过；qwen3.8-flash 因上游账号额度用尽（HTTP 429），两次验证都没有取得有效结果，状态是「待验证」。逐模型台账（模型 id、验证日期、两处各自结果）见 `docs/multi-model-ledger.md`。

## 数据来源与时效

| 数据 | 来源 | 用途与时效 |
|---|---|---|
| JLCPCB 装配库存、基础/扩展库、优选、阶梯价、属性 | `jlcpcb.com` SMT 选料接口（免登录） | **可贴性和价格的唯一依据**，每次运行实时查询，报告里逐行写查询时间（UTC+8） |
| LCSC 零售库存 | `wmsc.lcsc.com` 商品详情（免登录） | 仅参考。**与装配库存是两个库存池，不混用**，数值可以差几倍到几百倍 |
| 候选检索 | jlcparts 夜间快照 | 只做检索，不提供库存和价格。当前使用的快照日期是 2026-12-22，且每条记录抓取时间不同（Week 1 实测 76% 的有货记录比快照时间早 60-120 天）。回放/离线模式用本地生成的 290 行精简子集（全量 651 万行；子集源自 LCSC 数据，不随仓库分发），子集外的料号按「未核实」处理 |
| 官方 Open API | `open.jlcpcb.com` | 备用。尚未申请，未配置，MVP 不发起签名请求 |
| 生命周期（在产/停产） | 无 | **无来源，未核实**。未接入 Nexar，不由模型推断 |

实时接口是网站前端使用的公开接口，不是官方文档化的 API，可能随时变更；失败时程序降级并在报告里写明，不重试轰炸（每个请求只发 1 次，间隔 ≥ 0.6 秒，同一路由连续失败 3 次后熔断）。

## 费用参数：未核实声明

| 参数 | 当前取值 | 状态 |
|---|---|---|
| 替代费单价 | 20 元 / 种扩展库料号 | 用户指定值，**官方人民币费率未核实**。官方海外站点公布的是美元：经济型 PCBA 每种扩展库 3.07 美元（仅作对照，不进入合计） |
| 优选扩展库 | 默认免上料费，不计入替代费 | 依据官方 FAQ（优选扩展库在经济型 PCBA 免上料费）。**待用户确认口径**；若也计费，报告里同时给出另一口径的数字 |
| 物料价币种 | 按 USD 推定 | 接口响应没有币种字段，**未核实**。物料（USD）与替代费（CNY）不换算，不相加 |

这三项都写在 `rules/smt-rules.md`（FEE-01、FEE-02、PRC-02），改参数后重跑即可重算。

## 已知限制

- **生命周期**：无来源，未核实。未接入 Nexar，不由模型推断在产/停产。
- **官方 Open API 未接入**：没有凭证，`doctor` 报「未配置」，不发起签名请求；实时数据来自两个免登录的非官方接口，可能随时变更。
- **币种**：物料价格（`jlcpcb.com` 接口无币种字段）按 USD 推定，**未核实**，报告里每处都带脚注；替代费是人民币，二者不换算。
- 替代件只分「建议验证 / 需人工复核」两档，**参数相同不等于可直接替换**：属性表不含引脚排列、热设计、外围要求和认证，必须对照数据手册。
- 替代件的关键参数只登记了贴片电阻、MLCC、LDO；其他类目只做保守的逐项相同比对，一律「需人工复核」。
- `select` 只支持 LDO（固定输出）、贴片电阻、MLCC；「库存要多」「价格最低」这类偏好暂不支持。
- 价格不含 PCB、钢网、开机费、焊点费、X-ray 费；按同一 C 码的累计需求量取档，实际下单价以嘉立创下单页为准。
- 只支持 CSV 格式的 BOM。
- 大模型输出不是逐字可复现的（靠 `--replay` 复现）；校验的是「文本落地」，不是「语义正确」。
- 不画原理图/PCB，不做布局布线、DRC、SI/PI 仿真，不下单。

## 测试

| 用例 | 内容 | 断言 |
|---|---|---|
| TC1 | STM32 最小系统 BOM 可贴性审计（含 malformed 行、非法字符、4 个扩展库件） | 49 |
| TC2 | 需求选型：5V→3.3V/500mA，SOT-223，基础库优先 | 40 |
| TC3 | 缺货/低库存风险复核 + 替代件 | 37 |
| TC4 | 自然语言选型端到端：模型解析的约束与 TC2 的结构化输入一致、候选一致；模型调用记录与解读段校验 | 39 |
| TC5 | 替代件复核：档位与独立重算一致、共有属性逐项相同；解读段只引用证据 | 31 |

开发机上实时与回放结果一致，共 196 条断言全部通过；另有 35 个单元测试（含 16 个用桩模型模拟「模型胡说」的护栏测试、5 个精简子集测试）。

**持续集成**（GitHub Actions，Python 3.10 与 3.12）只跑单元测试、规则库校验、命令行启动检查和密钥扫描。5 个用例不放进 CI：实时模式要访问第三方接口和模型网关，结果随库存变化；回放模式依赖本地生成的回放数据，这些数据按 LCSC 条款不随仓库分发，CI 里没有。没有这些数据时，依赖它们的 5 个单元测试自动跳过（CI 里显示 `skipped=5`）。

## 许可证

MIT，见 `LICENSE`。仓库不含 LCSC/JLCPCB 来源的数据：不分发 jlcparts 快照及其子集，也不分发接口原始响应、含价格库存的运行报告和模型调用记录（按 LCSC 条款）。这些都由本地运行生成，已在 `.gitignore` 中排除。

## 目录

```
bom-agent                 启动脚本
bom_agent/                源码
rules/smt-rules.md        规则库（Markdown + YAML，30 条，每条带 source）
test_cases/               5 个用例：输入 + 预期 + 运行脚本（回放数据本地生成）
.github/workflows/        持续集成（单元测试、规则库校验、密钥扫描）
tests/                    单元测试
scripts/fetch_snapshot.sh 快照下载脚本
scripts/build_snapshot_subset.py 从全量快照抽取精简子集
fixtures/                 精简快照子集的说明（子集数据本地生成，不随仓库分发）
docs/reproduce.md         复现说明
docs/week1-data-spike.md  Week 1 数据核查（数据层三条路实测）
docs/week2-mvp.md         Week 2 架构、已验证命令和输出
docs/week3-llm.md         Week 3 大模型接入、护栏、多模型验证
docs/multi-model-ledger.md 多模型验证台账
docs/acceptance-table.md  验收表
docs/demo-video-script.md 演示视频脚本与分镜（2 分 55 秒）
data/  runs/              本地快照与运行产物（不入库）
```
