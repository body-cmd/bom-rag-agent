# bom-agent：BOM 选型 RAG Agent

#嘉立创EDA AI生态热身赛　#嘉立创EDA CLI API AI硬件开发工具生态热身赛　AI Agent 赛道

> 赛事活动页与灵感库页对统一话题给出两种写法，此处一并保留。

[![tests](https://github.com/body-cmd/bom-rag-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/body-cmd/bom-rag-agent/actions/workflows/tests.yml) [![Release](https://img.shields.io/github/v/release/body-cmd/bom-rag-agent)](https://github.com/body-cmd/bom-rag-agent/releases/latest)

**一句话：** 给它一份 BOM 或一句话需求，它去查嘉立创 SMT 的实时装配库存，告诉你每个料能不能贴、多少钱、扩展库要多交多少替代费、缺货了换什么；每个数字都带来源和查询时间，查不到就写「未核实」，大模型只能引用证据。

仓库：<https://github.com/body-cmd/bom-rag-agent>

**select 实测漏斗**（2026-12-27 实测，数字与[第 2 周记录](docs/week2-mvp.md)登记一致）：快照预筛 224 → 去重 212 → 实时核实 8 → 通过 8（淘汰 0）

![select 实测漏斗](docs/assets/select-funnel.svg)

![TC6 离线 BOM 审计报告预览](docs/assets/report-preview.png)

纯合成故障注入用例 TC6 离线 HTML 报告实拍，零外部资源加载

2026-12-27 为撤出 LCSC 数据，重建了干净仓库 `bom-rag-agent`，因此本仓库提交历史从 12 月 27 日开始。此前的开发过程见[第 1 周](docs/week1-data-spike.md)、[第 2 周](docs/week2-mvp.md)和[第 3 周](docs/week3-llm.md)记录。未补造提交或回填时间，后续持续迭代。

**评审导览（3 分钟路线 + 10 分钟深挖路线，含干净源码离线复测）：[docs/JUDGES_GUIDE.md](docs/JUDGES_GUIDE.md)**

当前版本：**v0.2.3**（[Release 说明](https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.3)；`./bom-agent --version` 输出 `bom-agent 0.2.3`，版本号单一来源是 `bom_agent/util.py` 的 `VERSION`）

**只读契约：全流程只读，不调用下单、购物车、登录、支付接口。** 运行时有端点白名单，`doctor` 每次运行都做静态自检并打印声明（细节见下文「只读契约」）。核心只用 Python 标准库。

## 状态

**已完成：**
- 命令行 `doctor / audit / select / report / verify` 全部可用，数据层三路（装配库存、零售库存、快照）与降级路径都实测过。
- 三态裁决（PASS / FAIL / UNMEASURED，退出码 0 / 1 / 2）覆盖 audit、select、report、doctor，缺数据一律 UNMEASURED。
- 证据链可证伪：审计和选型写 `manifest.json`，`bom-agent verify` 重算原始响应哈希并把报告里的库存、价格回溯到原始字段，对不上就退出 1。
- 规则库 34 条，12 条官方来源规则带逐字引文并与摘录文件对账，5 条经验规则写明数值限定。
- 8 个测试用例（TC6–TC8 纯合成，干净克隆即可离线运行）、165 个单元测试，CI 在 Python 3.10 与 3.12 上运行。
- 2026-12-29 用专业版 4.1.140 逐页导出两份开源工程的官方 BOM。**RA6E2 的 32 个位号、数量、C 码和型号全部一致。H610 的 34 页全部导出，1,033 个位号、数量、C 码和型号全部一致。** 封装另计，两者均未联网核实库存。见[复测步骤与统计](docs/JUDGES_GUIDE.md#可选复测官方-bom)和[解析限制](docs/limitations.md)。
- 大模型接在两处并有护栏；10 个模型（10 家不同厂商）跑过两张任务卡，7 个模型全部通过，同模型 A/B 对照已出报告。

**未完成：**
- 生命周期（在产/停产）没有数据源（未接入 Nexar），所有行写「无来源，未核实」。
- 官方 Open API 未接入（没有凭证），实时数据来自两个非官方的免登录接口，可能随时变更。
- 演示视频已录制动态版 v3（`v0.2.1`，175.6 秒，含 live `select` 自然语言选型、`AI Agent 赛道`、仓库地址与话题 `#嘉立创EDA AI生态热身赛`；本地 `runs/demo-video/bom-agent-demo-v0.2.1.mp4` 不入库），待上传 B 站并回填链接。报名立项已完成。
- [费用参数](#费用参数核对状态)中，国内经济型非优选扩展库换料费已核实为 20 元/种（经济型口径），基础库与 SMT 优选合作器件免收。路 3b 物料价按 USD 列示，币种未获官方明文确认，默认分币种不相加。
- qwen3.8-flash 因上游账号额度用尽（HTTP 429）没有取得有效结果，状态是「待验证」。

## 目标与验收方法

| 编号 | 目标 | 验收方法（命令 → 期望） |
|---|---|---|
| G1 | 证据链可证伪：核对库存与价格档，重算审计行小计和换料费，检测原始响应的改动和删除 | `bom-agent verify --run <运行目录>` → 退出 0；改动或删除任一原始响应后退出 1（`python3 -m unittest tests.test_verdict_manifest`） |
| G2 | 三态裁决：缺数据不冒充通过，裁决与退出码绑定 | `test_cases/tc6_mutants/run.sh` → 变异 BOM 退出 1、干净 BOM 退出 0、只含未测类变异的 BOM 退出 2；全部断言通过 |
| G3 | 规则可追溯：官方来源的规则带逐字引文，每条规则有正例、反例、检查方法 | `python3 -m unittest tests.test_rules_quality` → 引文与 `rules/excerpts/` 对不上就报错 |
| G4 | 大模型不编造：模型只能引用证据，护栏的收益与代价有实测 | `python3 scripts/ab_experiment.py`（A/B 对照）、`python3 scripts/model_taskcards.py`（多模型任务卡）；结果见 `docs/ab-report.md`、`docs/multi-model-ledger.md` |
| G5 | 只读，且不分发 LCSC 数据 | `./bom-agent doctor` 打印 `DOC-READONLY` 自检行；`python3 scripts/scan_secrets.py` 无命中；`.gitignore` 排除来源于 LCSC/JLCPCB 的数据文件 |

## 最新实测数字（2026-12-30）

以下数字都由命令实测得到，单一来源是 `docs/measured-numbers.json`，`python3 scripts/check_numbers.py` 核对全仓库文档与它一致。

| 项目 | 数字 | 怎么得到 |
|---|---|---|
| 单元测试 | 165 个（无快照跳过 5 个，未安装专业版命令行另跳过 1 个） | `python3 -m unittest discover -s tests` |
| 用例断言 | 共 399 条断言，8 个用例全部通过 | `test_cases/run_all.sh --replay` |
| 变异 BOM 故障注入（TC6） | 10 种注入故障全部检出且三态正确（召回 10/10）；6 行全部正确的对照 BOM 误报 0 | `test_cases/tc6_mutants/run.sh` |
| A/B：规则检查层 | 漏检 7/11 → 0/11；完整检出的变异 3/10 → 10/10；变异行上的多余项 2 → 0 | `python3 scripts/ab_experiment.py`，详见 `docs/ab-report.md` |
| A/B：解读证据校验层（deepseek-v4.1-flash，N=10 × 2 条件） | 正常提示词：模型 42 段，越界 0，两组无差别；压力提示词：A 组 2 段越界、B 组 0，校验层误伤 9/46 段 | 同上 |
| verify 负例 | 改动一个响应、只加一个空行、删除一个响应、改报告里的装配或零售库存、错用其他档单价、改小计或换料费总额，均被发现（退出 1）；没有清单退出 2 | `python3 -m unittest tests.test_verdict_manifest` |
| 规则 | 34 条，其中官方来源 12 条（带逐字引文）、经验规则 5 条（带数值限定） | `python3 -m unittest tests.test_rules_quality` |
| 多模型任务卡 | 10 个模型（10 家不同厂商，基线 `2dbd918`，2026-12-28）：7 个模型全部通过（DeepSeek、智谱 GLM、MiniMax、Kimi、小米 MiMo、OpenAI、商汤）；Google 解说卡 PASS、解析卡 429/超时记 UNMEASURED；NVIDIA、Liquid AI 解析卡在 `max_tokens=600` 下截断，解说卡均遇 HTTP 502，两卡记 UNMEASURED | `python3 scripts/model_taskcards.py`，详见 `docs/multi-model-ledger.md` |

## 它做什么

| 命令 | 作用 |
|---|---|
| `bom-agent doctor` | 检查数据层与只读契约：实时装配库存、实时零售库存、快照、官方 API 凭证、规则库、`DOC-READONLY` 自检；每项带 rule_id 与三态 |
| `bom-agent audit --bom x.csv` | 逐行可贴性审计：基础/扩展库、装配库存、分档价格、小计、替代费、风险清单、缺货替代件；每行带三态与 rule_id |
| `bom-agent audit --project <路径> [--verify-cli]` | 只读提取工程目录、.eprj3 入口所在目录（递归，发现多个 .eprj3 则报错拒绝）内的 `.esch2` 或单个 `.esch2`，生成 `extracted_bom.csv`。可选格式校验按文件显示，不影响审计裁决 |
| `bom-agent audit --bom x.csv --cpl placement.csv` | 也可搭配 `--project`。核对 BOM 与贴片坐标的位号，漏贴、多贴或重复报 FAIL，DNP 行单列提示，不校验坐标数值 |
| `python3 scripts/compare_cli_bom.py --project /tmp/h610-work --no-headless --timeout 180 --json` | 独立对照工具。需要本地专业版 CLI，在临时副本上逐页导出官方 BOM，与离线解析结果核对。已有编辑器进程时跳过，详见[评审导览](docs/JUDGES_GUIDE.md#可选复测官方-bom) |
| `bom-agent select --req "<需求>"` | 按约束检索，给出 3 个带引用排序的候选；需求可以是自然语言，大模型解析后打印核对表 |
| `bom-agent report --run <目录>` | 生成 Markdown、JSON 和可筛选的离线单文件 `report.html` 报告，独立重算价格和替代费，并生成只引用证据的模型解读段；`--verify` 将独立重算与清单校验结果计入退出码 |
| `bom-agent verify --run <目录>` | 证据链两步校验：重算原始响应、工程源文件和 CPL 的 SHA256；核对库存、阶梯价和取档单价，重算审计行小计及换料费总额 |
| `bom-agent mcp` | 通过标准输入输出提供自检、BOM 审计、工程审计、选型和证据校验，接入示例见 [Agent Skill](skills/bom-agent/SKILL.md) |

**退出码**（`audit`、`select`、`report --verify`、`verify`、`doctor` 一致）：

| 退出码 | 含义 |
|---|---|
| 0 | PASS：全部门控检查项通过 |
| 1 | FAIL：至少一个门控检查项被证据判定为不通过（`verify` 里是哈希或数值对不上） |
| 2 | UNMEASURED：没有 FAIL，但至少一个门控检查项因数据缺失或接口失败无法判定。**不是通过** |
| 64 / 65 / 66 / 70 | 工具没能给出裁决：用法错误 / 输入数据错误 / 环境缺失（快照、运行记录）/ 内部错误 |

只有 0 / 1 / 2 是裁决。非门控的咨询项（如库存余量偏低）和永久性未核实项（全局生命周期）只显示，不改变退出码，否则所有运行的退出码都会固定为 2。

## 快速开始

只需要 Python 3（开发环境 3.12，CI 验证 3.10 和 3.12），没有第三方依赖。

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent
python3 -m unittest discover -s tests          # 165 个单元测试，不联网
./bom-agent audit --project examples/demo-eprj3 --replay test_cases/tc6_mutants/synthetic --no-snapshot --no-retail --out /tmp/demo   # 一分钟复现：离线工程审计，退出码 0
```

- 更多离线路线（TC6/TC7/TC8 用例、变异 BOM 审计与 verify）：见上面的「一分钟复现」与 `docs/reproduce.md` 第 5 节。注意用 `;` 而不用 `&&` 串联命令：`report` 的退出码沿用审计裁决，`&&` 会短路导致后面的命令不执行。
- 查真实数据（需要网络与快照）：先 `scripts/fetch_snapshot.sh`，再见 `docs/reproduce.md` 第 2、4 节。
- 跑全部 8 个用例与离线回放（`--record` / `--replay`、`build_snapshot_subset.py`）：见 `docs/reproduce.md` 第 5 节。回放数据源自 LCSC/JLCPCB，按其条款**不随仓库分发**，由你本机生成（`fixtures/README.md`）；TC6–TC8 使用仓库内合成数据，不受此限。

大模型是可选的：默认用本机 OpenAI 兼容网关，别的环境设置 `BOM_AGENT_LLM_BASE_URL` / `BOM_AGENT_LLM_MODEL`；没有模型也能跑，会降级为纯规则，并在报告里写明。

常用选项：`--boards N`、`--no-alt`、`--alt-extended`（为需计费的扩展库行找免替代费候选）、`--no-retail`、`--llm auto|on|off`、`--llm-model`、`--parse-only`（只看模型把需求解析成了什么）、`--fx 7.2`（用户提供汇率，仅用于折合展示）。A/B 对照用的开关：`audit --no-rules`、`report --no-guard`（输出不得作为正式报告）。

BOM 的可选列：`Library`/库类型（声明基础库或扩展库，与接口比对，不一致记 `LIB-01` FAIL）、`Note`/备注（写了停产/EOL 之类，记行级 `LCY-01` UNMEASURED：本工具没有生命周期数据源，只能标记，不下结论）。

## 在线试用（公网 MCP）

已部署公网只读 MCP 服务，不用 clone 仓库也能试调：

- 落地页：<https://mcp.mingdechen.com/>；健康检查 `GET https://mcp.mingdechen.com/health` 返回 `{"ok": true}`（2026-12-30 复核，短域名 302 跳转并转发路径）
- MCP 端点：`POST https://d72af674.nameocean.app/mcp`（Streamable HTTP）
- 5 个只读工具，与仓库内 `./bom-agent mcp`（实现见 `bom_agent/mcp.py`）同名同口径：
  - `doctor`：检查数据源、规则库和只读契约
  - `audit_bom`：只读审计 BOM CSV 的装配库存、价格、替代费与风险
  - `audit_project`：从工程目录、`.eprj3` 或 `.esch2` 提取 BOM 并审计
  - `select_part`：按自然语言需求检索候选料号
  - `verify_run`：校验运行目录的原始文件哈希与报告数值

通用 MCP 客户端配置示例（字段名以你的客户端文档为准）：

```json
{
  "mcpServers": {
    "bom-agent": {
      "url": "https://d72af674.nameocean.app/mcp"
    }
  }
}
```

注：短域名 `https://mcp.mingdechen.com` 是 302 跳转入口（含路径转发，浏览器访问用它）；MCP 客户端 POST 直连请用上面配置里的长域名 `d72af674.nameocean.app`，302 跳转不适合 POST 直连。

**在线模式的边界（如实说明）**：本站运行模式为规则审计 + 实时只读查询；按合规红线**不托管 LCSC 快照子集**，因此 `select_part` 在线处于无快照模式，会如实返回不可用——不是在线可用。含快照检索的完整选型复现走本地：见上面的「快速开始」与下面的「一分钟复现」、`docs/reproduce.md`。本地 stdio 服务的配置见 `skills/bom-agent/SKILL.md` 的「MCP 配置」。

## 一分钟复现（评委路线）

仓库内置一个最小可解析的嘉立创 EDA 专业版工程样本 [`examples/demo-eprj3/`](examples/demo-eprj3/)（内容与单测夹具 `tests/fixtures/eprj3/valid` 相同，C 码为合成号段，不对应真实器件）。克隆后一条命令即可离线跑通 `audit --project`，看到逐行审计结果：

```bash
./bom-agent audit --project examples/demo-eprj3 --replay test_cases/tc6_mutants/synthetic --no-snapshot --no-retail --out /tmp/demo-eprj3
```

实测输出（2026-12-30，退出码 0，全部为仓库内合成数据）：

```text
工程提取清单：/tmp/demo-eprj3/extracted_bom.csv，跳过 5 个图元
行号  位号  型号       C码         库          装配库存  可贴性  三态  非 PASS 的 rule_id
4     R1    10kΩ       C999000101  基础        90,000    可贴    PASS  —
9     U1    SYN-LDO33  C999000103  扩展(优选)  5,000     可贴    PASS  —
4     R2    10kΩ       C999000101  基础        90,000    可贴    PASS  —
数据源：路3b装配库存=可用；路3a零售库存=无请求/已跳过；快照=不可用；官方API=未配置
物料合计 0.03（USD，币种未获官方明文确认，3/3 行有价）| 替代费 0 元 = 0 种 × 20（无）| 风险 0 条 | 可贴性 可贴:3
三态裁决：PASS（退出码 0）| 门控项 PASS 15 / FAIL 0 / UNMEASURED 0 | 永久未核实 LCY-01 不计入退出码
```

`--replay` 使用仓库内 TC6 的合成接口响应（`test_cases/tc6_mutants/synthetic/`），不访问网络，库存与价格是合成值。想生成 HTML 报告再运行 `./bom-agent report --run /tmp/demo-eprj3 --llm off`；想看真实数据流程见上面的「快速开始」B 与 `docs/reproduce.md`。

## 怎么做的

```
解析清洗 BOM ─► 逐 C 码：检索（快照元数据 → 3b 装配库存 → 3a 零售库存）
             ─► 约束检查（规则库 34 条，每条带 source；每个检查项输出 rule_id + 三态）
             ─► 缺货/库存不足 → 快照找替代候选 → 实时核实 → 参数比对 → 带引用排序
             ─► 汇总：分档价格、替代费、风险清单、总裁决 ─► 报告 ─► 模型解读段（逐句核对证据）
             ─► manifest.json：原始响应哈希 + 字段路径索引 ─► verify 两步校验
```

每一步写入 `trace.jsonl`，每个数据点有证据编号，接口原始响应在 `raw/`，每次模型调用在 `llm_calls.jsonl`。

**三态裁决。** 每个检查项是 `{rule_id, state, gating, permanent}`。缺数据、接口失败、没有来源一律 UNMEASURED，绝不并入 PASS，也不冒充 FAIL。汇总规则：门控项有 FAIL → FAIL；否则有 UNMEASURED → UNMEASURED；否则 PASS。规则编号就是规则库里的编号，报告里有按 rule_id 汇总的表和所有非 PASS 项的清单。

**证据链两步校验。** `verify` 先按 `manifest.json` 重算原始响应和工程源文件的 SHA256，再对照清单登记的原始响应核对 `report.json` 中的库存和阶梯价。审计按同一 C 码的累计需求取档，按各行数量计算小计，同时核对明细和报告表。换料费只计可贴行，按 C 码去重，再用原始库类型、优选标记和报告记录的费率与豁免参数重算。错档、改小计或换料费总额都会退出 1。缺少清单或没有可比对数值且哈希未失败时退出 2。`report --verify` 会从运行记录重新生成报告并另行重算物料合计，检查已有报告请先直接运行 `verify`。合成样例见 `docs/examples/`。

**大模型接在两处**（不是摆设）：

1. `select` 的自然语言需求：模型抽取约束，每个值必须能在原文里找到依据，否则丢弃；冲突时以从原文按规则抽取的值为准并标注冲突；解析结果打印出来供核对。
2. `report` 的解读段：模型只能用「事实清单」里的料号和数字；含编造料号、编造数字、生命周期断言、「可直接替换」断言、或与证据判定冲突的段落整段丢弃并写明原因。

模型不可用时降级为纯规则模式，报告里写明。详见 `docs/week3-llm.md`（第 3 周记录）。

**多模型验证**：两张固定任务卡（select 解析卡、report 解说卡），每项有量化标准，每个模型逐项 PASS/FAIL/UNMEASURED，并记录实际模型 id、temperature、max_tokens、日期。同一工作版本跑全部厂商，不为单个厂商改代码，失败如实记录。10 个模型的结果见 `docs/multi-model-ledger.md`（7 个模型全部通过）。

## 只读契约

**全流程只读，不调用下单、购物车、登录、支付接口。** 这是写进代码的契约，不只是承诺：

1. **运行时白名单**：`bom_agent/live.py` 的 `assert_request_allowed` 在发出任何请求之前检查，只放行两个端点：3a 商品详情（GET）和 3b 装配库存查询（POST，请求体只有关键词和分页）。白名单外的地址、方法一律抛 `ReadOnlyViolation`，请求不会发出。
2. **静态自检**：`bom_agent/readonly.py` 机械检查 `bom_agent/` 目录直属 Python 源码：端点的操作段必须是只读动词、不含 add/create/submit/pay/login/order 等禁用词；网络库只允许在 `live.py` 和 `llm.py` 导入。`subprocess` 仅允许在 `lceda_cli.py` 导入（其余模块亦禁止常见 `os.system/popen/exec*/spawn*` 调用），并检查写入及会话命令完整字面量（属于基础防误用检查，不是沙箱）。专业版命令行按 `LCEDA_PRO_BIN`、系统路径、仓库内工具的顺序查找，仅用于 `--help` 探测版本和 `format validate` 文件校验。`doctor` 每次运行都执行并打印 `DOC-READONLY` 一行；失败则 `doctor` 退出 1。
3. **如实披露一个字面量**：3b 端点的路径是 `.../overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList/v2`，路径里含 `order`、`shoppingCart` 字样。这是该站接口的命名空间；实际调用的 `selectSmtComponentList` 是只读的元件查询。自检因此只检查**操作段**，不假装路径里没有这些词。
4. 其余约束沿用第 2 周：每次请求用全新无 cookie 连接，不登录、不复用会话；间隔 ≥ 0.6 秒，每个请求只发 1 次不重试，同一路由连续失败 3 次后熔断；User-Agent 如实标明工具身份。

静态自检仅覆盖 `bom_agent/` 目录直属 Python 源码中列明的模式；它不证明对方站点的接口在服务器端没有副作用。

## 本工具不证明什么

- **不证明接口数据真实或正确。** `verify` 证明的是「已核对字段与保存下来的原始响应一致，且原始响应自清单生成后没被改动」。清单由同一个进程生成，没有第三方签名；有人同时改响应、清单和报告，`verify` 发现不了。
- **不证明下单时库存还在、价格不变。** 实时查询只代表查询那一刻；报告逐行写了查询时间。
- **不证明价格币种与下单价。** 3b 价格没有币种字段，本工具按 USD 列示，币种未获官方明文确认；实际价格以嘉立创下单页为准，且不含 PCB、钢网、开机费、焊点费、X-ray 费。
- **不证明替代件可以直接替换。** 参数相同不等于可直接替换：属性表不含引脚排列、热设计、外围要求和认证。
- **不证明元件在产。** 生命周期没有数据源，永久 UNMEASURED。
- **PASS 不等于订单会成功。** PASS 只表示本工具实现的检查项都通过；规则库只有 34 条，没覆盖的故障类型（引脚定义、电气参数等）看不见。
- **TC6 的召回 10/10 不是真实 BOM 的召回率。** 10 种变异是照着规则库设计的。
- **不证明模型输出语义正确。** 校验的是文字能否落到证据上，不是推理对不对。
- **UNMEASURED 不是通过。** 它的意思是「没测到」。

## 数据来源与时效

| 数据 | 来源 | 用途与时效 |
|---|---|---|
| JLCPCB 装配库存、基础/扩展库、优选、阶梯价、属性 | `jlcpcb.com` SMT 选料接口（免登录） | **可贴性和价格的唯一依据**，每次运行实时查询，报告里逐行写查询时间（UTC+8） |
| LCSC 零售库存 | `wmsc.lcsc.com` 商品详情（免登录） | 仅参考。**与装配库存是两个库存池，不混用**，数值可以差几倍到几百倍 |
| 候选检索 | jlcparts 夜间快照 | 只做检索，不提供库存和价格。当前使用的快照日期是 2026-12-22，且每条记录抓取时间不同（Week 1 实测 76% 的有货记录比快照时间早 60-120 天）。回放/离线模式用本地生成的 290 行精简子集（全量 651 万行；子集源自 LCSC 数据，不随仓库分发），子集外的料号按「未核实」处理 |
| 官方 Open API | `open.jlcpcb.com` | 备用。尚未申请，未配置，MVP 不发起签名请求 |
| 生命周期（在产/停产） | 无 | **无来源，未核实**。未接入 Nexar，不由模型推断 |

实时接口是网站前端使用的公开接口，不是官方文档化的 API，可能随时变更；失败时程序降级并在报告里写明，不重试轰炸。

## 费用参数：核对状态

| 参数 | 当前取值 | 依据与核对状态（2026-12-30 复核） |
|---|---|---|
| 经济型换料费（报告称替代费） | 非优选扩展库 20 元/种（**经济型口径**） | **已核对国内官方口径**：[《SMT下单教程》](https://www.jlc.com/portal/server_guide_19326.html)（2025-04-23 更新）载明「扩展库换料费：20元每种物料」；[基础库和扩展库的区别](https://m.jlc.com/portal/q2i38538.html) 官方工作人员回复给出经济型/标准型区分（经济型扩展库 20 元/种；标准型两类均 8 元/种，仅作对照）。本工具按经济型计价，故用 20 元/种。海外站 JLCPCB 公布经济型为 3.07 美元（仅作对照，不进入合计） |
| 经济型基础库和 SMT 优选合作器件（优选扩展库） | 免收换料费 | 国内官方公告（同上）注明「经济型：基础库物料或 SMT 优选合作器件，无需收取换料费」；海外站 FAQ 明确说明优选扩展库（Preferred Extended）免经济型上料费。**如实标注：海外官网口径明确；大陆官网未检索到「优选扩展库」免上料费的明文**（国内公告以「SMT 优选合作器件」表述免收，两处是否同一口径未核实）。报告里仍同时给出计费时的另一口径数字供核对 |
| 物料价币种 | USD（**币种未获官方明文确认**） | 路 3b 来自海外站 `jlcpcb.com`，JSON 响应本身没有币种字段，本工具按 USD 列示，**币种未获官方明文确认**。默认与人民币换料费分列，不相加。仅在用户提供 `--fx` 时另列折合参考值 |

这三项都写在 `rules/smt-rules.md`（FEE-01、LIB-02、FEE-02、PRC-02），改参数后重跑即可重算。

## 已知限制

完整的四部分清单（明确不做 / 模型兼容性 / 其他已知限制 / 实测踩坑录）见 [`docs/limitations.md`](docs/limitations.md)。最重要的几条：

- 生命周期无来源；官方 Open API 未接入；价格币种按 USD 列示（币种未获官方明文确认）。
- 替代件只分「建议验证 / 需人工复核」两档，参数相同不等于可直接替换；关键参数只登记了贴片电阻、MLCC、LDO。
- `select` 只支持 LDO（固定输出）、贴片电阻、MLCC。
- 支持 CSV 格式的 BOM，也可从 `.eprj3` 工程或单张 `.esch2` 图页只读提取 BOM。官方 BOM 对照单独统计封装差异，详见[解析限制](docs/limitations.md)。C 码格式按 `C` 加 2–10 位数字识别（见 BOM-05）。
- 不画原理图/PCB，不做布局布线、DRC、SI/PI 仿真，不下单。

## 测试

| 用例 | 内容 | 断言 |
|---|---|---|
| TC1 | STM32 最小系统 BOM 可贴性审计（含 malformed 行、非法字符、4 个扩展库件） | 62 |
| TC2 | 需求选型：5V→3.3V/500mA，SOT-223，基础库优先 | 51 |
| TC3 | 缺货/低库存风险复核 + 替代件 | 50 |
| TC4 | 自然语言选型端到端：模型解析的约束与 TC2 的结构化输入一致、候选一致；模型调用记录与解读段校验 | 61 |
| TC5 | 替代件复核：档位与独立重算一致、共有属性逐项相同；解读段只引用证据 | 44 |
| TC6 | 变异 BOM 故障注入集（合成数据）：10 种注入故障 + 6 行全对的对照 BOM；三态、退出码、证据链 | 91 |
| TC7 | 合成工程审计、跨页累计取档、损坏行隔离和图页篡改检测 | 17 |
| TC8 | 真实 MCP 子进程通信、五工具清单、业务失败和协议错误恢复 | 23 |

开发机上共 399 条断言全部通过（TC1–TC5 的实时与回放结果一致；TC6–TC8 只用合成回放）；另有 165 个单元测试，含用桩模型模拟「模型胡说」的护栏测试、证据链负例测试、规则库质量测试、判官测试、中文数量词回归测试；其中 5 个精简子集测试依赖本地数据，没有数据时自动跳过。未安装专业版命令行时，另跳过 1 个格式校验测试。

**持续集成**（GitHub Actions，Python 3.10 与 3.12）跑：单元测试、TC6–TC8、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计。TC1–TC5 不放进 CI：实时模式要访问第三方接口和模型网关，结果随库存变化；回放模式依赖本地生成的回放数据，这些数据按 LCSC 条款不随仓库分发，CI 里没有。

## 许可证

MIT，见 `LICENSE`。仓库不含 LCSC/JLCPCB 来源的数据：不分发 jlcparts 快照及其子集，也不分发接口原始响应、含价格库存的运行报告和模型调用记录（按 LCSC 条款）。这些都由本地运行生成，已在 `.gitignore` 中排除。入库的 A/B、任务卡结果只含计数与状态，TC6–TC8 与示例清单只含合成数据。

## 目录

```
bom-agent                 启动脚本
bom_agent/                源码（verdict.py 三态；manifest.py 证据链；readonly.py 只读自检）
rules/smt-rules.md        规则库（Markdown + YAML，34 条）
rules/excerpts/           官方文档摘录（规则 citation 的对账文件）
test_cases/               8 个用例：输入 + 预期 + 运行脚本；tc6_mutants 含合成数据与生成器
.github/workflows/        持续集成
tests/                    单元测试
scripts/                  fetch_snapshot.sh、build_snapshot_subset.py、scan_secrets.py、
                          ab_experiment.py（A/B 对照）、model_taskcards.py（多模型任务卡）、check_numbers.py（数字审计）
fixtures/                 精简快照子集的说明（子集数据本地生成，不随仓库分发）
docs/reproduce.md         复现说明
docs/limitations.md       限制与实测踩坑录
docs/acceptance-table.md  验收表（带复现命令与量化标准）
docs/ab-report.md         同模型 A/B 对照报告；ab-evidence.md 逐项判定依据
docs/multi-model-ledger.md 多模型任务卡台账
docs/measured-numbers.json 数字单一来源
docs/examples/            样例运行清单（合成数据）
docs/week1-data-spike.md  Week 1 数据核查（历史记录）
docs/week2-mvp.md         Week 2 架构与已验证命令（历史记录）
docs/week3-llm.md         Week 3 大模型接入与护栏（历史记录）
docs/demo-video-script.md 演示视频脚本与分镜
data/  runs/              本地快照与运行产物（不入库）
```
