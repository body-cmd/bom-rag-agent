# 目标验收表（第 5 周更新）

#嘉立创EDA AI生态热身赛　AI Agent 赛道　项目：BOM 选型 RAG Agent（`bom-agent`）

- 更新时间：2026-12-27（北京时间；第 5 周更新，同日晚追加：中文数量词修复、任务卡重跑、评审导览、Release v0.1.0）；按用户决定，源自 LCSC 的数据文件不进公开仓库；因无法删除旧仓库，改用新仓库 `bom-rag-agent` 发布干净历史
- 复核方法：逐项对照当前仓库内容，表中引用的文件路径已逐个核对存在（见各行；刻意不随仓库分发的运行产物除外，表中已注明）
- 说明：「官方要求」一列按任务书给出的七项逐项列出。我没有拿到官方评分细则和提交格式原文，下表里凡是官方要求的细节（字数、格式、提交入口）都没有写，需要用户提供后再对表。
- 状态取值：已完成 / 进行中 / 待用户操作。
- **新增两列**：「复现命令」是在仓库根目录能直接运行的命令；「量化标准」是通过与否的数字标准。数字（单元测试数、断言数、规则数、模型数）的单一来源是 `docs/measured-numbers.json`，`python3 scripts/check_numbers.py` 核对本表与 README、台账、复现说明一致。

## 一、官方要求逐项

| # | 官方要求 | 状态 | 已有的证据或产物 | 复现命令 | 量化标准 | 还差什么 | 卡在谁 |
|---|---|---|---|---|---|---|---|
| 1 | GitHub 公开仓库 | **已完成** | **正式仓库：<https://github.com/body-cmd/bom-rag-agent>**（visibility=PUBLIC，默认分支 `main`，MIT）。推送前密钥扫描（`scripts/scan_secrets.py`，CI 里也会跑）无命中；`.gitignore` 排除全量快照 `data/`、第三方客户端 `tools/`、`runs/`、凭证类文件，以及所有源自 LCSC/JLCPCB 的数据文件（见下方「LCSC 来源数据撤出仓库」一行）；文档里的具体价格库存数字已脱敏为量级和比值。新仓库的历史是干净的：从第一个提交起就不含被撤数据文件。**首次推送后验证（2026-12-27，当时 8 个提交、68 个文件、blob 合计约 0.39 MB）**：新克隆翻全部历史，被撤类文件路径与已删除 blob 路径均为空；对全部历史 blob 比对 549 个已知库存/价格数值，无真实命中（仅 `max_tokens=4000` 与某个数值碰巧相同，不是数据）；旧 SHA `fa03c6f`、`d03ac77` 在新仓库 API 返回 404。之后的提交（CI、台账、演示脚本、README 定稿）都是人写的文档与配置 | `git clone https://github.com/body-cmd/bom-rag-agent && python3 scripts/scan_secrets.py` | 仓库公开；密钥扫描输出「没有命中」；对全部历史 blob 比对已知 LCSC 数值，真实命中 0 | 无 | — |
| 2 | 中文 README | **已完成（定稿，待用户通读措辞）** | `README.md`：话题标签 #嘉立创EDA AI生态热身赛、新仓库地址与 CI 徽章、一句话说明、**状态块**（已完成 / 未完成各一句）、**G1–G5 目标表**（目标与验收命令）、**最新实测数字块（带日期）**、命令与退出码表、快速开始（A 不联网 30 秒 / B 查真实数据 / C 跑 6 个用例）、怎么做的、**只读契约**、**「本工具不证明什么」**、数据来源与时效、费用三项未核实声明、已知限制（链到 `docs/limitations.md`）、测试表、许可证说明 | `python3 scripts/check_numbers.py`（核对 README 中数字与实测一致） | README 含话题、一句话、状态块、G1–G5 目标表、最新实测数字块（带日期）、只读契约、「本工具不证明什么」；文档数字与 `measured-numbers.json` 全部一致 | 用户通读并定稿措辞 | 用户 |
| 3 | ≥ 3 个可运行测试用例 | **已完成** | 6 个用例：`test_cases/tc1…tc6`，每个有输入、`expected.json`、运行脚本。开发机上 TC1–TC5 实时与回放结果一致，TC6（合成数据，只有回放）：共 359 条断言全部通过（TC1 62、TC2 51、TC3 50、TC4 61、TC5 44、TC6 91）；另有 109 个单元测试（含护栏桩测试、证据链负例测试、规则库质量测试、判官测试、中文数量词回归测试、5 个精简子集测试）。**CI（`.github/workflows/tests.yml`）**：Python 3.10 与 3.12 各跑单元测试（无快照跳过 5 个，无专业版命令行另跳过 1 个）、TC6、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计。TC1–TC5 不进 CI：实时模式访问第三方接口和模型网关，回放模式依赖本地生成的数据（按 LCSC 条款不随仓库分发）。**回放数据不随仓库分发**：克隆后用 `run_all.sh --record` 在本机生成（需要网络、全量快照、模型通道） | `python3 -m unittest discover -s tests`；`test_cases/tc6_mutants/run.sh`；`test_cases/run_all.sh --replay`（TC1–TC5 需先 `--record`） | 6 个用例、共 359 条断言全部通过（TC1 62、TC2 51、TC3 50、TC4 61、TC5 44、TC6 91）；109 个单元测试全部通过；CI 在 Python 3.10 与 3.12 上均为绿 | 评审要复现回放，要先联网跑一次 `--record`；无网络无快照的环境只能跑单元测试 | 用户（接受这一复现门槛） |
| 4 | 复现说明 | **已完成** | `docs/reproduce.md`、`fixtures/README.md`、`README.md` 快速开始：环境、快照获取、模型通道配置、各命令、回放数据与子集的本地生成顺序（下载快照 → `--record` → `build_snapshot_subset.py` → `--replay`）、预期输出、CI 范围说明。三处顺序一致 | `docs/reproduce.md` 逐步照做 | 三处顺序一致（reproduce / fixtures README / README）；`scripts/fetch_snapshot.sh --check` 10 个文件可达 | 未做：`scripts/fetch_snapshot.sh` 只验证了 `--check`（10 个文件都可达），整套 25 分钟的下载解压流程在 Week 1 手工跑过，脚本本身没有端到端重跑；「克隆 → 生成回放数据 → 回放」整套流程没有在全新机器上走过 | 我可以补，需要用户同意再下载 500 MB |
| 5 | 演示视频 | **脚本已定稿；视频待用户录制（待用户操作）** | `docs/demo-video-script.md`：总长 2 分 55 秒（175 秒，3 分钟以内）、7 个镜头的命令/预期输出/旁白/时长分配、应急预案；脚本里每条命令都在 2026-12-27 本机实际运行过，退出码均为 0，实测耗时已记录 | `sed -n 1,63p docs/demo-video-script.md`；逐条运行脚本里的命令 | 总长 ≤ 3 分钟（175 秒）；脚本里每条命令都在本机实际运行，退出码与耗时已记录（0/1/2 是裁决，不是错误） | 用户录屏、配音或字幕、剪辑、上传到比赛要求的平台 | **用户** |
| 6 | 话题 #嘉立创EDA AI生态热身赛 | **进行中** | `README.md`、`docs/demo-video-script.md`、`docs/week2-mvp.md`、`docs/week3-llm.md`、`docs/multi-model-ledger.md`、`docs/limitations.md` 开头都带该话题（仓库内已完成）；运行报告开头也带，但报告不随仓库分发 | `grep -l "#嘉立创EDA AI生态热身赛" README.md docs/*.md` | 仓库内文档带话题；在比赛指定位置发布（用户操作） | 在比赛要求的发布位置（社区帖/提交页/视频）使用该话题发布，需要用户的嘉立创账号 | **用户** |
| 7 | 多模型验证记录 | **已完成（任务卡版）；qwen3.8-flash 待验证** | `docs/multi-model-ledger.md`：两张固定任务卡（select 解析卡 P0–P5、report 解说卡 R0–R7），每项量化标准；逐模型逐项 PASS/FAIL/UNMEASURED，参数列含返回的模型 id、temperature、max_tokens、日期；抬头写明纪律（同一工作版本跑全部厂商、不为单个厂商改代码、失败如实记录）；只有脱敏汇总入库。结果（2026-12-27 18:28 重跑，工作版本 `efcd650`，含中文数量词修复 `3dac8b1`）：deepseek-v4.1-flash、minimax-m3.1-flash 全部 PASS；glm-5.3-flash 解说卡 R7 FAIL（首次输出非合法 JSON 触发 1 次重试，属运行间差异，与修复无关——修复只改解析链路）；qwen3.8-flash 全部 UNMEASURED（第 4 次尝试仍 HTTP 429，上游账号额度用尽）。修复前 16:10 运行中 minimax 的 P3 FAIL 是系统侧缺陷（落地校验只认阿拉伯数字，「一颗」=1 被丢弃）、已修复并带 13 个回归测试，前后对照见台账「修复记录」。旧版（第 3 周）汇总 `docs/week3-evidence/multi_model_*.md` 保留为历史记录 | `python3 scripts/model_taskcards.py`（模型通道可用时） | 4 个模型 × 2 张任务卡逐项 PASS/FAIL/UNMEASURED，带实际模型 id、temperature、max_tokens、日期；2 个模型全部通过，1 个有 1 项 FAIL，1 个因上游额度用尽 UNMEASURED | 如果评审要求「多个模型实际参与 Agent 决策」而不只是对比验证，需要用户说明；目前决策只由 deepseek-v4.1-flash 参与 | 用户（确认口径） |

## 二、赛道硬性要求

| 要求 | 状态 | 证据 | 复现命令 | 量化标准 |
|---|---|---|---|---|
| 接入大模型，独立 Agent | **已完成** | `bom_agent/llm.py`、`nlparse.py`、`commentary.py`；两处接入点（`select` 自然语言解析、`report` 解读段）；`docs/week3-llm.md`（历史记录）。Agent 是独立的 CLI，不依赖开发环境里的任何编码助手 | `./bom-agent select --req "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO" --parse-only` | 打印模型解析核对表；调用记录 `llm_calls.jsonl` 含 厂商/模型/时间/输入摘要/输出摘要/状态 |
| 模型不编造料号/价格/库存 | **已完成** | 落地校验 + 逐段证据校验；`tests/test_llm_guard.py`（桩测试）、`tests/test_ab_judge.py` 和 TC4/TC5 断言；A/B 对照见 `docs/ab-report.md` | `python3 -m unittest tests.test_llm_guard tests.test_ab_judge`；`python3 scripts/ab_experiment.py` | 解读段的料号与数字 100% 出现在事实清单里；A/B 压力条件下 B 组越界段落 0（A 组 2） |
| 模型不可用时降级 | **已完成** | `--llm auto` 降级并在报告写明 | `./bom-agent report --run <运行目录> --llm-base-url http://127.0.0.1:1/v1` | 报告出现「降级为纯规则报告」；退出码仍是裁决（0/1/2），不是错误 |
| 每次模型调用有可复现记录 | **已完成** | `runs/<运行>/llm_calls.jsonl` + `llm/`；`--replay` 复现 | `test_cases/tc4_nl_select/run.sh --replay`（需先 `--record`） | 回放时模型调用 100% 命中记录，断言全过 |

## 三、与验收相关的待办和待定项

| 事项 | 状态 | 说明 | 卡在谁 |
|---|---|---|---|
| **Release v0.1.0** | **已完成**（2026-12-27） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.1.0>；tag 指向 `6d34fdb`（第 5 周完成版基线；最初打在 `6d1bfcc`，已按用户决定删重建修回基线），CI 全绿后所打，非草稿非预发布。说明写清四件套（doctor/audit/select/report）、verify 两步校验、三态裁决、多模型状态（如实：该基线口径为 deepseek 与 glm 全部 PASS、minimax 解析卡 P3 有 1 项 FAIL、qwen 待验证；修复与重跑结果见 main 台账）与已知限制链接。版本号单一来源是 `bom_agent/util.py` 的 `VERSION`（`--version` 输出 `bom-agent 0.1.0`），README、验收表、导览只写 v0.1.0，与 Release 对齐 | 无 |
| 费用三项（¥20/种来源；优选扩展库是否计费；3b 价格币种） | **待用户确认**，按要求保持现状 | 报告里全部标「未核实」，并给出另一口径的数字（优选扩展库也计费时为 80 元而非 60 元） | 用户 |
| 报名立项 | **待用户操作** | 需要用户的嘉立创账号 | 用户 |
| 官方 Open API 申请 | **待用户操作** | <https://api.jlcpcb.com>；审核看订单历史，不保证通过；未获批前路 3 是非官方接口 | 用户 |
| 生命周期来源（Nexar） | **待用户操作** | 需要 Nexar 账号和 API 凭证；目前所有行「无来源，未核实」 | 用户 |
| 持续集成 | **已完成** | `.github/workflows/tests.yml`：push / PR 时在 Python 3.10 与 3.12 上跑单元测试（109 个，无快照跳过 5 个，无专业版命令行另跳过 1 个）、TC6、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计。TC1–TC5 不进 CI 的原因见第 3 项 | 无 | — |
| **fixtures：精简快照子集（复现门槛）** | **已完成（不随仓库分发，本地生成）** | 开发机上已生成并验证：290 行 / 352,256 字节，全量快照 6,511,372 行 / 4,118,228,992 字节（行数占 0.00445%，大小占 0.0086%，约 1/11,700）；回放 TC1–TC5 断言全过，且与全量快照回放逐项一致。仓库里只有生成脚本和说明 | 代价：评审要离线回放，需先下载约 495 MB 的公开快照并依次运行生成命令 | 用户（接受门槛） |
| **LCSC 来源数据撤出仓库（2026-12-27）** | **已完成，附旧仓库遗留** | 按用户决定，下列文件不随仓库分发：`test_cases/*/fixtures/raw/`（接口原始响应 138 个文件）、`test_cases/*/fixtures/llm/`（模型调用记录，提示词里含接口事实）、`docs/week2-evidence/` 全部、`docs/week3-evidence/` 里的 tc4/tc5 目录与 `degraded_no_llm_report.md`、`docs/evidence/probe-raw-1.scrubbed.json`、精简快照子集；本地磁盘上这些文件都保留，`.gitignore` 已排除。保留：人写的文档与汇总（价格库存具体数字已脱敏）、代码、规则库、用例输入与 `expected.json`、`linux-cli/` 的 CLI 输出。处理经过：先在旧仓库改写历史并 force push，但旧提交仍可通过 SHA 读到；删库需要 `delete_repo` 权限而令牌没有，用户决定改为开新仓库，在新仓库推送从未含这些数据的干净历史 | 见下一行：旧仓库待用户在网页端删除 | 用户 |
| **旧仓库 `body-cmd/bom-selection-rag-agent`** | **待用户在网页端删除**（令牌无 `delete_repo` 权限） | 旧仓库仍是公开状态，历史里含已撤的 LCSC 来源数据（旧提交 `fa03c6f` 等，通过 SHA 仍可读取）。没有再动它：没有尝试删除或改名。删除路径：GitHub 网页 → 该仓库 Settings → Danger Zone → Delete this repository；或用户本人运行 `gh auth refresh -h github.com -s delete_repo` 授权后再删。删除后旧 SHA 才会失效（GitHub 侧仍可能有短暂缓存） | 用户删除旧仓库；删除前不要把旧地址写进任何对外材料 | 用户 |
| 官方评分细则与提交格式 | **待用户提供** | 我没有这份文档，不能逐条对表 | 用户 |
| qwen3.8-flash 的有效验证 | **待验证（上游额度用尽）** | 第 4 周已重试一次（2026-12-27 14:54，解析与解读两处），仍是 HTTP 429；读取网关响应确认是 `qoder-cn` 提供方「credits are used up (0 / 0)」，不是短时限流。额度恢复后重跑 `python3 scripts/model_taskcards.py --models auto/qwen3.8-flash --no-ledger`，命令见 `docs/multi-model-ledger.md`；任务卡运行共 4 次尝试（12:40、14:54、16:10、修复后 18:28）都是 HTTP 429。网关里另有 `trae-cn/qwen3.8-flash` 路由，属于不同模型 id，没有使用，需要的话请告知 | 用户（网关账号额度）；额度恢复后由我重跑 |
| DeepSeek 平台会话令牌暴露 | **待用户操作** | 盘点时打码失败，一个令牌出现在会话输出里，见 `docs/week3-llm.md` §1。建议重新登录或注销该会话 | 用户 |

## 四、第 5 周新增验收项

| 项 | 状态 | 落地文件 | 复现命令 | 量化标准 |
|---|---|---|---|---|
| 1 证据链可证伪 | **已完成** | `bom_agent/manifest.py`、`cli.py`（`verify`）、`docs/examples/run-manifest.sample.json`（合成数据）、`tests/test_verdict_manifest.py` | `./bom-agent verify --run <运行目录>`；`python3 -m unittest tests.test_verdict_manifest` | 改动/删除一个响应、改报告里的库存/单价/零售库存都退出 1；无清单退出 2；8 项负例测试全部按预期失败 |
| 2 三态裁决层 | **已完成** | `bom_agent/verdict.py`、`checks.py`、`audit.py`、`select.py`、`cli.py`、`report.py` | `test_cases/tc6_mutants/run.sh` | 变异 BOM 退出 1、干净 BOM 退出 0、仅未测类退出 2；每个检查项带 rule_id 与三态；缺数据行不并入 PASS |
| 3 变异 BOM 故障注入集 TC6 | **已完成** | `test_cases/tc6_mutants/`（`make_synthetic.py` 生成合成数据与 `expected.json`） | `test_cases/tc6_mutants/run.sh` | 10 种变异召回 10/10 且三态正确；对照 BOM 6 行误报 0；91 条断言全过；CI 里运行 |
| 4 同模型 A/B 对照 | **已完成** | `scripts/ab_experiment.py`、`docs/ab-report.md`、`docs/ab-evidence.md`、`docs/ab-results.json` | `python3 scripts/ab_experiment.py` | 规则层漏检 7/11 → 0/11；解读校验层 N=10×2 条件：正常 A/B 均 0 越界，压力 A 2 → B 0，误伤 9/46；数字全部来自真实运行 |
| 5 文档结构 | **已完成** | `README.md`（状态块/G1–G5/实测数字块）、`docs/limitations.md`（四部分）、`bom_agent/readonly.py`、`doctor` 的 `DOC-READONLY` | `./bom-agent doctor`；`python3 -m unittest tests.test_verdict_manifest.TestReadOnlyContract` | doctor 打印只读声明行；白名单外的端点 100% 被拦截（4 项只读契约测试） |
| 6 规则出处与可读性 | **已完成** | `rules/smt-rules.md`、`rules/excerpts/jlcpcb-official-excerpts.md`、`bom_agent/rules.py` | `python3 -m unittest tests.test_rules_quality` | 11 条官方来源规则，citation 与摘录 100% 对账；30 条规则都有正例/反例/检查方法；5 条经验规则有数值限定 |
| 7 多模型台账任务卡化 | **已完成（qwen 待验证）** | `scripts/model_taskcards.py`、`docs/multi-model-ledger.md`、`docs/taskcard-results.json` | `python3 scripts/model_taskcards.py` | 见第一节第 7 行 |
| 8 验收表与数字单一来源 | **已完成** | 本表、`docs/measured-numbers.json`、`scripts/check_numbers.py` | `python3 scripts/check_numbers.py` | 输出「数字一致」，退出 0；CI 里也跑 |

## 五、总体判断

技术项（Agent、模型接入、三态裁决、证据链、测试用例、CI、多模型任务卡、A/B 对照、复现文档、演示脚本）已完成。剩余的都需要用户账号或决定：录制并上传演示视频、话题发布、报名立项、费用三项的口径、官方 API 与 Nexar、删除旧仓库，以及是否接受「回放数据本地生成」带来的复现门槛。qwen3.8-flash 待网关额度恢复后补验。
