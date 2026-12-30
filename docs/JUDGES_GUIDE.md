# 评审导览：3 分钟路线 + 10 分钟深挖路线

#嘉立创EDA AI生态热身赛　AI Agent 赛道　项目：BOM 选型 RAG Agent（`bom-agent`）

**实测记录。** 2026-12-27 在全新克隆中走查了 CSV 路线和深挖步骤，当时没有本地回放数据、快照或模型通道。2026-12-28 在开发机补测工程输入、离线自检和单元测试。2026-12-29 用干净源码复测 v0.2.1 的单元测试和 TC6–TC8。

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent
```

环境：只要 Python 3（3.10 以上），零第三方依赖。退出码约定：**0 = PASS，1 = FAIL，2 = UNMEASURED（没测到，不是通过）**，64 及以上才是工具错误。

## 在线体验（公网 MCP，不用 clone）

不想 clone 仓库也可以先试调：把 `https://d72af674.nameocean.app/mcp`（Streamable HTTP）填进任意支持 MCP 的客户端即可调用，5 个只读工具（`doctor`、`audit_bom`、`audit_project`、`select_part`、`verify_run`）与仓库内 `./bom-agent mcp` 的实现同名同口径。落地页 <https://mcp.mingdechen.com/>，健康检查 `GET https://mcp.mingdechen.com/health` 返回 `{"ok": true}`（2026-12-30 复核）。注：短域名 `mcp.mingdechen.com` 会 302 跳转到 `d72af674.nameocean.app` 并转发路径，给人看的链接用短域名；客户端 POST 直连仍用上面的长域名（302 不适合 POST）。

在线模式与本地完整模式的差别（如实说明）：本站运行模式为规则审计 + 实时只读查询，按合规红线**不托管 LCSC 快照子集**，因此 `select_part` 在线处于无快照模式、如实返回不可用（不是在线可用）；含快照检索的完整选型复现走本地——clone 后按 README「一分钟复现」那条命令（`./bom-agent audit --project examples/demo-eprj3 --replay test_cases/tc6_mutants/synthetic --no-snapshot --no-retail --out /tmp/demo-eprj3`）或本指南第一节的路线即可。

公网实测（2026-12-30）：`initialize` 返回 200（serverInfo `bom-agent 0.2.3`、protocolVersion `2024-11-05`）、`tools/list` 返回 200（5 个工具，与 `bom_agent/mcp.py` 一致）、`tools/call doctor` 返回 200，doctor 的实时两路（路 3b 装配库存、路 3a 零售库存）在服务器上均为 PASS（带时间戳）。**预期现象，请勿误读**：在线调用 `doctor` 时整体状态显示 UNMEASURED，原因只是服务器按既定方针不托管快照、快照一路无数据；实时两路是 PASS 的——属预期降级，不是故障。

## 一、3 分钟路线（不联网也能走完）

| # | 命令 | 实测输出（2026-12-29 按 v0.2.1 复核） | 退出码 |
|---|---|---|---|
| 1 | `python3 -m unittest discover -s tests` | 当前共 165 个单元测试，开发机全部通过。干净源码环境下，无精简快照子集跳过 5 个，无 `lceda-pro` CLI 另跳过 1 个 | 0 |
| 2 | `test_cases/tc6_mutants/run.sh` | `== 汇总 tc6_mutants：断言 91，通过 91，失败 0`。TC6 是合成数据的变异 BOM 故障注入集：10 种注入故障（错封装、库存为 0、价格字段缺失、库类型标错等）全部检出且三态正确，6 行全对的对照 BOM 误报 0 | 0 |
| 3 | `./bom-agent audit --bom test_cases/tc6_mutants/input_mutants.csv --replay test_cases/tc6_mutants/synthetic --no-snapshot --no-retail --out /tmp/judge-demo` | 末行：`三态裁决：FAIL（退出码 1）\| 门控项 PASS 24 / FAIL 7 / UNMEASURED 4`；上方汇总行：`可贴性 可贴:4, 缺货:1, 库存不足:1, 未找到:1, 未核实:1, 无法审计:2`。注意「未核实」与「无法审计」没有被算进通过 | 1（FAIL 是裁决，不是错误） |
| 4 | `./bom-agent report --run /tmp/judge-demo --llm off` | `独立重算校验：通过 28 / 28；替代费 报告 20 元 / 重算 20 元 → 一致`；`证据链校验（manifest）：PASS；第 1 步哈希 7 项未通过 0；第 2 步数值 50 项未通过 0`。退出码沿用审计裁决 | 1 |
| 5 | `./bom-agent verify --run /tmp/judge-demo` | `第 1 步 哈希…：7 项，通过 7，未通过 0`；`第 2 步 数值…：50 项，通过 50，未通过 0`；`裁决：PASS（退出码 0）` | 0 |

另外两套离线用例可直接在干净克隆中运行，均无需快照、模型或专业版客户端。

- `test_cases/tc7_eprj3_audit/run.sh` 通过 17 条断言，包括累计取档、损坏图页和篡改副本后校验退出 1。
- `test_cases/tc8_mcp_smoke/run.sh` 通过 23 条断言，使用真实 stdio 子进程验证 MCP 初始化、工具调用、业务失败与协议错误。

第 3–5 步连起来看就是本工具的核心卖点：**审计判 FAIL（变异被抓出来）→ 报告独立重算价格与替代费 → verify 核对原始库存和价格档，重算审计行小计和换料费**。第 4 步注意用 `;` 而不是 `&&` 连接第 5 步：`report` 的退出码沿用审计裁决（这里是 1），`&&` 会短路。

### 可选演示：直接只读审计 `.eprj3` 工程（2026-12-28）

在仓库根目录运行，使用随仓库提供的合成工程和合成库存回放，无需下载快照。

```bash
./bom-agent audit --project tests/fixtures/eprj3/valid --replay test_cases/tc6_mutants/synthetic --no-snapshot --out /tmp/eprj3-doc-demo
./bom-agent report --run /tmp/eprj3-doc-demo --llm off
./bom-agent verify --run /tmp/eprj3-doc-demo
```

| 步骤 | 本机耗时 | 实测输出节选 | 退出码 |
|---|---|---|---|
| 审计 | 0.088 秒 | `工程提取清单：/tmp/eprj3-doc-demo/extracted_bom.csv，跳过 5 个图元`，`门控项 PASS 15 / FAIL 0 / UNMEASURED 0` | 0 |
| 报告 | 0.062 秒 | `独立重算校验：通过 16 / 16；替代费 报告 0 元 / 重算 0 元 → 一致` | 0 |
| 校验 | 约 0.1 秒 | 哈希 7/7、数值 34/34，`裁决：PASS（退出码 0）` | 0 |

打开 `extracted_bom.csv` 可见 R1、U1、R2 共 3 行，跨两张 `.esch2` 图页的 U1 只计一件。`report.md` 的「输入与清洗」列出跳过原因，R3 关闭了加入 BOM，R4 标为不装配，另有 GND、VCC 和 NC 三个符号。`manifest.json` 中的 7 项哈希包括 `demo.eprj3` 和两张图页。

**上表为合成样本结果。** 上述命令不调用专业版 CLI。另一次审计加上 `--verify-cli` 后，`lceda-pro` 4.1.140 的 `format validate` 对两张图页均返回 PASS，各 0 错误、0 警告。格式校验不影响审计裁决。

### 可选复测官方 BOM

在 Linux 上安装专业版 CLI，准备 [easyeda-viewer 开源样例](https://github.com/easyeda/easyeda-viewer/tree/main/samples) 的完整工程目录，分别放在下列路径。样例、官方原始导出和本机报告均不随仓库分发。

```bash
python3 scripts/compare_cli_bom.py --project /tmp/ra6e2-work/RA6E2.eprj3 --no-headless --json
python3 scripts/compare_cli_bom.py --project /tmp/h610-work --no-headless --timeout 180 --json --out /tmp/h610-bom-compare.json
```

此脚本独立于 `bom-agent`，需要 `pgrep` 和 `lceda-pro`（可设 `LCEDA_PRO_BIN`）。它先复制完整工程，随后在副本上建立临时会话，逐页调用 `getBomFile('BOM', 'csv')`，结束后销毁本次窗口并删除副本。检测到既有进程或会话时跳过。默认 `--mode half_offline`、每条命令限时 60 秒，默认打开可见窗口，旧版 3.2.131 使用 `--headless` 曾返回空页面树。

退出码 0 表示位号集合、数量、C 码和型号一致，1 表示存在差异或位号冲突，2 表示未测（如页面树为空、CLI 不可用或导出中断）。按官方合并行核对数量，型号匹配 `Manufacturer Part` 或 `Comment` 任一非空值。封装单独计数，不参与裁决。报告只保留统计和差异位号，使用 `--out` 时请指定工程目录外的文件。

2026-12-29 使用 JLCEDA Pro 4.1.140 可见窗口实测。封装三档依次统计原文一致、去掉四位数字前的 R/C 后一致、仍有差异的位号数。

| 工程 | 已导出 / 官方图页 | 去重后官方合并行 | 官方位号 / 解析行 | 位号、数量、C 码差异 | 型号差异 | 封装三档 | 退出码 |
|---|---:|---:|---:|---:|---:|---:|---:|
| RA6E2 | 2/2 | 20 | 32/32 | 0、0、0 | 0 | 0 / 23 / 9 | 0 |
| H610 | 34/34 | 167 | 1,033/1,033 | 0、0、0 | 0 | 56 / 811 / 166 | 0 |

- RA6E2 有 4 个 `.esch2` 文件，其中 2 个属于仿真。两张原理图页中一张为空。U1 四部件合成一件，H1/H2/H3 均关闭加入 BOM。32 个位号均有有效 C 码。
- H610 共 196,847 行原始记录。34 次导出都返回同一份整图 BOM，按所属原理图和完整导出内容去掉 33 份重复结果。969 个位号有有效 C 码，另 64 个双方均无 C 码。全部 1,033 个位号的型号均与官方导出一致，详见[解析限制](limitations.md)。
- 另一次关闭实时查询和快照的审计中，两份工程的审计、报告、校验都返回 2，工程源文件哈希分别通过 5/5 和 35/35，没有可比对的库存和价格。各抽查一张图页时，专业版 CLI 格式校验均报告缺少必填字段。

## 二、关键证据在哪几个文件

| 想看什么 | 看这里 |
|---|---|
| 项目状态、目标与验收方法、最新实测数字、「本工具不证明什么」、只读契约 | `README.md`（顶部状态块、G1–G5 表、带日期的实测数字块） |
| 同模型 A/B 对照的真实数字与逐项判定依据（规则层漏检 7→0；解读校验层的收益与误伤） | `docs/ab-report.md`、`docs/ab-evidence.md` |
| 多模型验证：两张固定任务卡、每模型逐项 PASS/FAIL/UNMEASURED、参数列与纪律 | `docs/multi-model-ledger.md` |
| 已知限制四部分（明确不做 / 模型兼容性 / 其他限制 / 实测踩坑录） | `docs/limitations.md` |
| 官方要求逐项验收、复现命令、量化标准、待用户事项 | `docs/acceptance-table.md` |
| 34 条规则的出处、逐字引文、正反例、检查方法 | `rules/smt-rules.md`、`rules/excerpts/`（官方文档摘录，引文与摘录由测试对账） |
| 证据链清单的样例（合成数据，可公开） | `docs/examples/run-manifest.sample.json` |
| 变异 BOM 集怎么来的 | `test_cases/tc6_mutants/make_synthetic.py`（生成器与合成数据都在仓库里） |
| 全仓库数字的单一来源 | `docs/measured-numbers.json` |

## 三、10 分钟深挖路线

**3.1 篡改证据，verify 必须发现（约 2 分钟）** —— 在全新克隆里实测：改回放源里一个合成响应的库存字段，verify 两步都报错，退出 1；恢复后重新 verify 回到 PASS：

```bash
sed -i 's/"stockCount": [0-9]*/"stockCount": 99999999/' test_cases/tc6_mutants/synthetic/raw/assembly_C999000201.json
./bom-agent verify --run /tmp/judge-demo
# 实测输出：第 1 步「7 项，通过 6，未通过 1」FAIL 哈希不一致；
#           第 2 步「50 项，通过 48，未通过 2」FAIL 报告 90000，原始响应 stockCount=99999999；裁决 FAIL（退出码 1）
git checkout -- test_cases/tc6_mutants/synthetic/raw/assembly_C999000201.json   # 恢复
./bom-agent verify --run /tmp/judge-demo    # 恢复后重新校验：裁决 PASS（退出码 0）
```

（以上改的是仓库自带的**合成**数据，不是任何真实接口数据。）

**3.2 护栏与回归测试（约 1 分钟）** —— 模型编造料号/数字、中文数量词解析、证据链负例，全部用桩模型离线跑：

```bash
python3 -m unittest tests.test_verdict_manifest tests.test_llm_guard tests.test_cn_qty -v
# 实测：Ran 55 tests … OK
```

**3.3 自审计命令（约 1 分钟）** —— 仓库自己审计自己：

```bash
python3 scripts/check_numbers.py   # 实测退出码 0：「数字一致」；TC1–TC5 因没有本地回放日志如实标注「未重算」，不假装核对过
python3 scripts/scan_secrets.py    # 实测：没有命中
python3 -m unittest tests.test_rules_quality   # 规则引文与 rules/excerpts/ 摘录对账
```

**3.4 只读契约（约 1 分钟）** —— 当前 `./bom-agent doctor` 打印 **7 行检查**，包括 `DOC-3B` 装配库存、`DOC-3A` 零售库存、`DOC-SNAP` 快照、`DOC-OFFICIAL` 官方 API、`DOC-RULES` 规则库、`DOC-READONLY` 只读自检，以及新增的非必需项 `DOC-LCEDA`。末尾另有只读声明。缺少专业版 CLI 时，最后一项记 UNMEASURED，不影响总裁决。

- 2026-12-27 全新克隆联网走查时，3B、3A、规则库和只读自检通过。缺少快照，官方 API 未配置，总裁决 UNMEASURED，退出码 2。当时尚无 `DOC-LCEDA`。
- 2026-12-28 开发机实测 `./bom-agent doctor --no-network --json` 耗时 9.825 秒，`checks` 有 7 项，`requests_made` 为 0。快照、规则库、`DOC-READONLY` 和 `DOC-LCEDA`（`JLCEDA Pro 4.1.140.8cc86230`）均 PASS。3B、3A 和官方 API 为 UNMEASURED，其中 3B 是必需项，因此总裁决 UNMEASURED，退出码 2。

**3.5 读两份实验报告（约 5 分钟）** —— `docs/ab-report.md`（A/B 对照：规则层漏检 7/11 → 0/11；解读校验层在压力提示词下拦下 2 段越界、误伤 9/46 段，收益与代价都如实写）与 `docs/multi-model-ledger.md`（10 个模型 × 2 张任务卡逐项结果，7 个模型全部通过；失败与待验证如实记录，不按厂商改代码）。再读 `README.md` 的「本工具不证明什么」一节——它明确列出本工具**不能**证明的八件事。

## 四、全新克隆里跑不了什么、为什么（如实说明）

- **TC1–TC5 的回放**：依赖 `--record` 在本机生成的接口原始响应与模型调用记录，这些数据源自 LCSC/JLCPCB，按其条款不随公开仓库分发。生成方法见 `docs/reproduce.md` 与 `fixtures/README.md`（下载公开快照 → `run_all.sh --record` → `build_snapshot_subset.py` → `--replay`）。
- **实时模式**：需要网络与约 4.1 GB 的 jlcparts 快照（`scripts/fetch_snapshot.sh`），实时结果随库存变化，不进 CI。
- **模型接入**：默认读本机 OpenAI 兼容网关（`BOM_AGENT_LLM_BASE_URL` / `BOM_AGENT_LLM_MODEL` 可覆盖）；没有模型时自动降级为纯规则并在报告里写明。CI 里不调用模型。
- CI（GitHub Actions，Python 3.10 与 3.12）跑的是：单元测试、TC6–TC8、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计——全部不联网、不依赖本地数据，所以是真绿。

## 五、版本

当前版本 **v0.2.3**（`./bom-agent --version` 输出 `bom-agent 0.2.3`，单一来源是 `bom_agent/util.py` 的 `VERSION`；[Release 说明](https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.3)）。
