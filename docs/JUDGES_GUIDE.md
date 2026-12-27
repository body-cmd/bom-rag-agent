# 评审导览：3 分钟路线 + 10 分钟深挖路线

#嘉立创EDA AI生态热身赛　AI Agent 赛道　项目：BOM 选型 RAG Agent（`bom-agent`）

本文每条命令都在 **2026-12-27 的全新克隆**里实际运行过一遍，下方的输出与退出码是实测值，不是推测。全新克隆里没有本地生成的回放数据、没有快照、没有模型通道配置——这正是评审 `git clone` 后拿到的状态，3 分钟路线不依赖它们。

```bash
git clone https://github.com/body-cmd/bom-rag-agent.git && cd bom-rag-agent
```

环境：只要 Python 3（3.10 以上），零第三方依赖。退出码约定：**0 = PASS，1 = FAIL，2 = UNMEASURED（没测到，不是通过）**，64 及以上才是工具错误。

## 一、3 分钟路线（不联网也能走完）

| # | 命令 | 实测输出（2026-12-27，全新克隆） | 退出码 |
|---|---|---|---|
| 1 | `python3 -m unittest discover -s tests` | `Ran 95 tests … OK (skipped=5)`。跳过的 5 个是精简快照子集测试：子集按 LCSC 条款不随仓库分发，本地生成后自动参与 | 0 |
| 2 | `test_cases/tc6_mutants/run.sh` | `== 汇总 tc6_mutants：断言 91，通过 91，失败 0`。TC6 是合成数据的变异 BOM 故障注入集：10 种注入故障（错封装、库存为 0、价格字段缺失、库类型标错等）全部检出且三态正确，6 行全对的对照 BOM 误报 0 | 0 |
| 3 | `./bom-agent audit --bom test_cases/tc6_mutants/input_mutants.csv --replay test_cases/tc6_mutants/synthetic --no-snapshot --no-retail --out /tmp/judge-demo` | 末行：`三态裁决：FAIL（退出码 1）\| 门控项 PASS 24 / FAIL 7 / UNMEASURED 4`；上方汇总行：`可贴性 可贴:4, 缺货:1, 库存不足:1, 未找到:1, 未核实:1, 无法审计:2`。注意「未核实」与「无法审计」没有被算进通过 | 1（FAIL 是裁决，不是错误） |
| 4 | `./bom-agent report --run /tmp/judge-demo --llm off` | `独立重算校验：通过 28 / 28；替代费 报告 20 元 / 重算 20 元 → 一致`；`证据链校验（manifest）：PASS；第 1 步哈希 7 项未通过 0；第 2 步数值 37 项未通过 0`。退出码沿用审计裁决 | 1 |
| 5 | `./bom-agent verify --run /tmp/judge-demo` | `第 1 步 哈希…：7 项，通过 7，未通过 0`；`第 2 步 数值…：37 项，通过 37，未通过 0`；`裁决：PASS（退出码 0）` | 0 |

第 3–5 步连起来看就是本工具的核心卖点：**审计判 FAIL（变异被抓出来）→ 报告独立重算价格与替代费 → verify 把报告里每个库存/价格数字回溯到原始响应字段**。第 4 步注意用 `;` 而不是 `&&` 连接第 5 步：`report` 的退出码沿用审计裁决（这里是 1），`&&` 会短路。

## 二、关键证据在哪几个文件

| 想看什么 | 看这里 |
|---|---|
| 项目状态、目标与验收方法、最新实测数字、「本工具不证明什么」、只读契约 | `README.md`（顶部状态块、G1–G5 表、带日期的实测数字块） |
| 同模型 A/B 对照的真实数字与逐项判定依据（规则层漏检 7→0；解读校验层的收益与误伤） | `docs/ab-report.md`、`docs/ab-evidence.md` |
| 多模型验证：两张固定任务卡、每模型逐项 PASS/FAIL/UNMEASURED、参数列与纪律 | `docs/multi-model-ledger.md` |
| 已知限制四部分（明确不做 / 模型兼容性 / 其他限制 / 实测踩坑录） | `docs/limitations.md` |
| 官方要求逐项验收、复现命令、量化标准、待用户事项 | `docs/acceptance-table.md` |
| 30 条规则的出处、逐字引文、正反例、检查方法 | `rules/smt-rules.md`、`rules/excerpts/`（官方文档摘录，引文与摘录由测试对账） |
| 证据链清单的样例（合成数据，可公开） | `docs/examples/run-manifest.sample.json` |
| 变异 BOM 集怎么来的 | `test_cases/tc6_mutants/make_synthetic.py`（生成器与合成数据都在仓库里） |
| 全仓库数字的单一来源 | `docs/measured-numbers.json` |

## 三、10 分钟深挖路线

**3.1 篡改证据，verify 必须发现（约 2 分钟）** —— 在全新克隆里实测：改回放源里一个合成响应的库存字段，verify 两步都报错，退出 1；恢复后重新 verify 回到 PASS：

```bash
sed -i 's/"stockCount": [0-9]*/"stockCount": 99999999/' test_cases/tc6_mutants/synthetic/raw/assembly_C999000201.json
./bom-agent verify --run /tmp/judge-demo
# 实测输出：第 1 步「7 项，通过 6，未通过 1」FAIL 哈希不一致；
#           第 2 步「37 项，通过 35，未通过 2」FAIL 报告 90000，原始响应 stockCount=99999999；裁决 FAIL（退出码 1）
git checkout -- test_cases/tc6_mutants/synthetic/raw/assembly_C999000201.json   # 恢复
./bom-agent verify --run /tmp/judge-demo    # 恢复后重新校验：裁决 PASS（退出码 0）
```

（以上改的是仓库自带的**合成**数据，不是任何真实接口数据。）

**3.2 护栏与回归测试（约 1 分钟）** —— 模型编造料号/数字、中文数量词解析、证据链负例，全部用桩模型离线跑：

```bash
python3 -m unittest tests.test_verdict_manifest tests.test_llm_guard tests.test_cn_qty -v
# 实测：Ran 54 tests … OK
```

**3.3 自审计命令（约 1 分钟）** —— 仓库自己审计自己：

```bash
python3 scripts/check_numbers.py   # 实测退出码 0：「数字一致」；TC1–TC5 因没有本地回放日志如实标注「未重算」，不假装核对过
python3 scripts/scan_secrets.py    # 实测：没有命中
python3 -m unittest tests.test_rules_quality   # 规则引文与 rules/excerpts/ 摘录对账
```

**3.4 只读契约（约 1 分钟）** —— `./bom-agent doctor` 打印 6 行检查（`DOC-3B` 装配库存、`DOC-3A` 零售库存、`DOC-SNAP` 快照、`DOC-OFFICIAL` 官方 API、`DOC-RULES` 规则库、`DOC-READONLY` 只读自检），每行带 rule_id 与三态，末尾有只读声明行。实测（2026-12-27，本机有网络）：3B/3A/RULES/READONLY 为 PASS；全新克隆没有快照，`DOC-SNAP` 为 UNMEASURED，官方 API 未配置为 UNMEASURED，结论行「数据层降级（未测，不是失败）」，退出码 2。doctor 输出里含实时库存数字，属本机实时查询结果——与仓库「具体数值不外发」的口径一致，本文不转载这些数字。

**3.5 读两份实验报告（约 5 分钟）** —— `docs/ab-report.md`（A/B 对照：规则层漏检 7/11 → 0/11；解读校验层在压力提示词下拦下 2 段越界、误伤 9/46 段，收益与代价都如实写）与 `docs/multi-model-ledger.md`（4 个模型 × 2 张任务卡逐项结果；失败与待验证如实记录，不按厂商改代码）。再读 `README.md` 的「本工具不证明什么」一节——它明确列出本工具**不能**证明的八件事。

## 四、全新克隆里跑不了什么、为什么（如实说明）

- **TC1–TC5 的回放**：依赖 `--record` 在本机生成的接口原始响应与模型调用记录，这些数据源自 LCSC/JLCPCB，按其条款不随公开仓库分发。生成方法见 `docs/reproduce.md` 与 `fixtures/README.md`（下载公开快照 → `run_all.sh --record` → `build_snapshot_subset.py` → `--replay`）。
- **实时模式**：需要网络与约 4.1 GB 的 jlcparts 快照（`scripts/fetch_snapshot.sh`），实时结果随库存变化，不进 CI。
- **模型接入**：默认读本机 OpenAI 兼容网关（`BOM_AGENT_LLM_BASE_URL` / `BOM_AGENT_LLM_MODEL` 可覆盖）；没有模型时自动降级为纯规则并在报告里写明。CI 里不调用模型。
- CI（GitHub Actions，Python 3.10 与 3.12）跑的是：单元测试、TC6、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计——全部不联网、不依赖本地数据，所以是真绿。

## 五、版本

当前版本 **v0.1.0**（`./bom-agent --version` 输出 `bom-agent 0.1.0`，单一来源是 `bom_agent/util.py` 的 `VERSION`；Release 见仓库 Releases 页）。
