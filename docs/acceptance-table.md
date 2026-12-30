# 目标验收表（第 5 周更新）

#嘉立创EDA AI生态热身赛　AI Agent 赛道　项目：BOM 选型 RAG Agent（`bom-agent`）

- 更新时间为 2026-12-29（北京时间）。在 2026-12-27 验收记录基础上追加 `.eprj3` / CLI 接入实测与官方规则核对。源自 LCSC 的数据文件不进公开仓库。
- 复核方法：逐项对照当前仓库内容，表中引用的文件路径已逐个核对存在（见各行；刻意不随仓库分发的运行产物除外，表中已注明）
- 已查阅[官方活动页](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)、[官方 FAQ](https://oshwhub.com/article/article_lmhssouw) 与[灵感库](https://oshwhub.com/article/article_lmecuseu)原文。活动页明确评分权重、难度分段及专项加分规则「将在评审前公布」。第一节逐项核对开源交付、连续开发记录、至少 3 个可运行案例、演示视频、统一话题和模型兼容计数。第二节核对实质接入嘉立创 EDA CLI 或 `.eprj3` 工程的立项要求。
- 状态取值：已完成 / 进行中 / 待用户操作。
- **新增两列**：「复现命令」是在仓库根目录能直接运行的命令；「量化标准」是通过与否的数字标准。数字（单元测试数、断言数、规则数、模型数）的单一来源是 `docs/measured-numbers.json`，`python3 scripts/check_numbers.py` 核对本表与 README、台账、复现说明一致。

## 一、官方要求逐项

| # | 官方要求 | 状态 | 已有的证据或产物 | 复现命令 | 量化标准 | 还差什么 | 卡在谁 |
|---|---|---|---|---|---|---|---|
| 1 | GitHub 公开仓库与连续开发记录 | **已完成** | **正式仓库：<https://github.com/body-cmd/bom-rag-agent>**（visibility=PUBLIC，默认分支 `main`，MIT）。推送前密钥扫描（`scripts/scan_secrets.py`，CI 里也会跑）无命中；`.gitignore` 排除全量快照 `data/`、第三方客户端 `tools/`、`runs/`、凭证类文件，以及所有源自 LCSC/JLCPCB 的数据文件（见下方「LCSC 来源数据撤出仓库」一行）；文档里的具体价格库存数字已脱敏为量级和比值。新仓库的历史是干净的：从第一个提交起就不含被撤数据文件。**首次推送后验证（2026-12-27，当时 8 个提交、68 个文件、blob 合计约 0.39 MB）**：新克隆翻全部历史，被撤类文件路径与已删除 blob 路径均为空；对全部历史 blob 比对 549 个已知库存/价格数值，无真实命中（仅 `max_tokens=4000` 与某个数值碰巧相同，不是数据）；旧 SHA `fa03c6f`、`d03ac77` 在新仓库 API 返回 404。2026-12-27 为撤出 LCSC 数据，重建了干净仓库 `bom-rag-agent`，因此本仓库提交历史从 12 月 27 日开始。此前的开发过程见[第 1 周](week1-data-spike.md)、[第 2 周](week2-mvp.md)和[第 3 周](week3-llm.md)记录。未补造提交或回填时间，后续持续迭代。 | `git log --reverse --oneline`、`python3 scripts/scan_secrets.py` | 评审期间仓库可访问，从重建之日起保留真实提交记录；密钥扫描输出「没有命中」；对全部历史 blob 比对已知 LCSC 数值，真实命中 0 | 无 | — |
| 2 | 中文 README | **已完成（定稿，待用户通读措辞）** | `README.md`：话题标签 #嘉立创EDA AI生态热身赛、新仓库地址与 CI 徽章、一句话说明、**状态块**（已完成 / 未完成各一句）、**G1–G5 目标表**（目标与验收命令）、**最新实测数字块（带日期）**、命令与退出码表、快速开始（A 不联网 30 秒 / B 查真实数据 / C 跑 8 个用例）、怎么做的、**只读契约**、**「本工具不证明什么」**、数据来源与时效、换料费与免收条件已核实（经济型口径），3b 币种按 USD 列示且未获官方明文确认、已知限制（链到 `docs/limitations.md`）、测试表、许可证说明 | `python3 scripts/check_numbers.py`（核对 README 中数字与实测一致） | README 含话题、一句话、状态块、G1–G5 目标表、最新实测数字块（带日期）、只读契约、「本工具不证明什么」；文档数字与 `measured-numbers.json` 全部一致 | 用户通读并定稿措辞 | 用户 |
| 3 | ≥ 3 个可运行测试用例 | **已完成** | 8 个用例。干净克隆可直接运行 TC6 变异 BOM、TC7 工程审计与防篡改、TC8 MCP 子进程通信，均为纯合成回放。TC1–TC5 依赖本地数据，未放进 CI | `python3 -m unittest discover -s tests`、`test_cases/tc6_mutants/run.sh`、`test_cases/tc7_eprj3_audit/run.sh`、`test_cases/tc8_mcp_smoke/run.sh`。完整回放用 `test_cases/run_all.sh --replay` | 共 399 条断言（TC1 62、TC2 51、TC3 50、TC4 61、TC5 44、TC6 91、TC7 17、TC8 23），另有 165 个单元测试。CI 直接运行三组合成用例的 131 条断言 | TC1–TC5 需先在本机生成回放数据 | 无 |
| 4 | 复现说明 | **已完成** | `docs/reproduce.md`、`fixtures/README.md`、`README.md` 快速开始：环境、快照获取、模型通道配置、各命令、回放数据与子集的本地生成顺序（下载快照 → `--record` → `build_snapshot_subset.py` → `--replay`）、预期输出、CI 范围说明。三处顺序一致 | `docs/reproduce.md` 逐步照做 | 三处顺序一致（reproduce / fixtures README / README）；`scripts/fetch_snapshot.sh --check` 10 个文件可达 | 未做：`scripts/fetch_snapshot.sh` 只验证了 `--check`（10 个文件都可达），整套 25 分钟的下载解压流程在 Week 1 手工跑过，脚本本身没有端到端重跑；「克隆 → 生成回放数据 → 回放」整套流程没有在全新机器上走过 | 我可以补，需要用户同意再下载 500 MB |
| 5 | 演示视频 | **待用户操作** | 已录制动态版 v3（`v0.2.1`，2026-12-29，175.6 秒 / 1920×1080，含 live `select` 核心镜头、`AI Agent 赛道`、仓库地址与 `#嘉立创EDA AI生态热身赛`；本地 `runs/demo-video/bom-agent-demo-v0.2.1.mp4` 不随仓库分发，字幕独立置于 `subtitles/`）。分镜见 `docs/demo-video-script.md` | 按脚本第二节走查 | 展示真实操作、异常处理、结果与复现方法，评审期间可观看 | 审核视频、上传 B 站并附完整话题，回填视频链接 | 用户 |
| 6 | 话题 #嘉立创EDA AI生态热身赛 | **进行中** | `README.md`、`docs/demo-video-script.md`、`docs/week2-mvp.md`、`docs/week3-llm.md`、`docs/multi-model-ledger.md`、`docs/limitations.md` 开头都带该话题（仓库内已完成）；运行报告开头也带，但报告不随仓库分发 | `grep -l "#嘉立创EDA AI生态热身赛" README.md docs/*.md` | 仓库内文档带话题；README 与视频发布话题或简介均完整保留该话题 | 发布视频时补齐话题 | **用户** |
| 7 | 多模型验证记录 | **已完成（10 家厂商任务卡版；7 家全 PASS）** | `docs/multi-model-ledger.md`：两张固定任务卡（select 解析卡 P0–P5、report 解说卡 R0–R7），每项量化标准；逐模型逐项 PASS/FAIL/UNMEASURED，参数列含返回的模型 id、temperature、max_tokens、日期；抬头写明纪律（同一工作版本跑全部厂商、不为单个厂商改代码、失败如实记录）；只有脱敏汇总入库。最新结果（2026-12-28 19:19 UTC+8，代码基线 `2dbd918`）：经并发探针筛除 429/400/404 死通道后，对 10 家不同厂商统一运行——**7 个模型全部通过**（DeepSeek、智谱 GLM、MiniMax、Kimi、小米 MiMo、OpenAI、商汤 SenseTime，均 14/14 PASS）；Google 解说卡 8/8 PASS、解析卡 429/超时记 UNMEASURED；NVIDIA、Liquid AI 解析卡在 `max_tokens=600` 下截断，解说卡均遇 HTTP 502，两卡记 UNMEASURED。此前第 5 周（`efcd650`，4 家 / 2 家全 PASS）与 `qwen3.8-flash` 上游 429 历史记录完整保留在台账中 | `python3 scripts/model_taskcards.py`（模型通道可用时） | 10 个模型 × 2 张任务卡逐项 PASS/FAIL/UNMEASURED，带实际模型 id、temperature、max_tokens、日期；7 个模型全部通过，0 个 FAIL，3 个 UNMEASURED | 官方要求至少验证一家厂商，同版本同样例按实测通过的厂商计数（每家计一次）。本轮计 7 家（DeepSeek、智谱 GLM、MiniMax、Kimi、小米 MiMo、OpenAI、商汤） | 无（Qwen 等通道恢复后可补测） |

## 二、赛道硬性要求

| 要求 | 状态 | 证据 | 复现命令 | 量化标准 |
|---|---|---|---|---|
| `.eprj3` / `.esch2` 只读工程接入与可选 CLI 校验 | **已完成（另见下行官方 BOM 对照）** | `bom_agent/eprj3.py` 从原理图提取 BOM，`manifest.json` 记录工程入口和两张图页的哈希。`--verify-cli` 可选调用 `lceda-pro format validate`，独立于审计裁决 | `./bom-agent audit --project tests/fixtures/eprj3/valid --replay test_cases/tc6_mutants/synthetic --no-snapshot --out /tmp/eprj3-doc-demo`，再按[评审导览](JUDGES_GUIDE.md)生成报告并校验。另跑时可加 `--verify-cli` | 2 张图页提取 3 行、跳过 5 个图元，门控 15 项全部 PASS，重算 16/16，哈希 7/7，数值 34/34。合成样本另测 CLI 4.1.140，两页均为 0 错误、0 警告。两份开源工程各抽查一页，CLI 均提示缺少必填字段 |
| 官方 BOM 对照 | **RA6E2 与 H610 均通过** | `scripts/compare_cli_bom.py` 在临时副本上逐页执行专业版 4.1.140 的 `getBomFile`，独立于只读审计 | `python3 scripts/compare_cli_bom.py --project /tmp/h610-work --no-headless --timeout 180 --json`，样例准备见[评审导览](JUDGES_GUIDE.md#可选复测官方-bom) | 2026-12-29 实测 RA6E2 的 32 个位号、数量、C 码、型号均一致，H1/H2/H3 跳过项一致。H610 导出 34/34 页，整图去重后 167 个合并行、1,033 个位号，位号、数量、C 码和型号零差异。两份工程均退出 0。封装分档另计 |
| 接入大模型，独立 Agent | **已完成** | `bom_agent/llm.py`、`nlparse.py`、`commentary.py`；两处接入点（`select` 自然语言解析、`report` 解读段）；`docs/week3-llm.md`（历史记录）。Agent 是独立的 CLI，不依赖开发环境里的任何编码助手 | `./bom-agent select --req "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO" --parse-only` | 打印模型解析核对表；调用记录 `llm_calls.jsonl` 含 厂商/模型/时间/输入摘要/输出摘要/状态 |
| 模型不编造料号/价格/库存 | **已完成** | 落地校验 + 逐段证据校验；`tests/test_llm_guard.py`（桩测试）、`tests/test_ab_judge.py` 和 TC4/TC5 断言；A/B 对照见 `docs/ab-report.md` | `python3 -m unittest tests.test_llm_guard tests.test_ab_judge`；`python3 scripts/ab_experiment.py` | 解读段的料号与数字 100% 出现在事实清单里；A/B 压力条件下 B 组越界段落 0（A 组 2） |
| 模型不可用时降级 | **已完成** | `--llm auto` 降级并在报告写明 | `./bom-agent report --run <运行目录> --llm-base-url http://127.0.0.1:1/v1` | 报告出现「降级为纯规则报告」；退出码仍是裁决（0/1/2），不是错误 |
| 每次模型调用有可复现记录 | **已完成** | `runs/<运行>/llm_calls.jsonl` + `llm/`；`--replay` 复现 | `test_cases/tc4_nl_select/run.sh --replay`（需先 `--record`） | 回放时模型调用 100% 命中记录，断言全过 |

## 三、与验收相关的待办和待定项

| 事项 | 状态 | 说明 | 卡在谁 |
|---|---|---|---|
| **Release v0.2.3** | **已完成**（2026-12-30） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.3>。本版新增 `--cpl` 贴片坐标一致性检查（CPL-01 BOM 有、CPL 缺；CPL-02 CPL 有、BOM 缺；CPL-03 CPL 重复位号；CPL-04 不贴装标记 DNP）与证据链校验（`bom_agent/cplparse.py`、`bom_agent/cplcheck.py`、`tests/test_cpl.py`，audit/report/离线 HTML/stdio MCP 同步接入，功能原提交 `d8ee3eb`），其余为 v0.2.2 全部内容；已知事项如实：多模型 10 家中 7 家全 PASS、3 家 UNMEASURED、0 FAIL。该版本 `./bom-agent --version` 输出 `bom-agent 0.2.3` | 无 |
| **Release v0.2.2** | **已完成**（2026-12-30） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.2>。新增 README 首屏 TC6 离线报告实拍图、独立官方 BOM 对照脚本 `scripts/compare_cli_bom.py`、修复无 MPN 型号回退为 `Name` 优先（`RA6E2` 与 `H610` 共 1,065 行位号/数量/C 码/型号全部零差异），回填官方 `easyeda-client-cli` Issue #10 / #11。`./bom-agent --version` 输出 `bom-agent 0.2.2` | 无 |
| **Release v0.2.1** | **已完成**（2026-12-29） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.1>。统一国内经济型换料费与规则引文，增强 `verify` 取档、小计和换料费校验，保留混合模板原文，新增 TC7、TC8。该版本 `./bom-agent --version` 输出 `bom-agent 0.2.1` | 无 |
| **Release v0.2.0** | **已完成**（2026-12-28） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.2.0>；新增 `.eprj3`/`.esch2` 只读解析与可选 `lceda-pro` 格式校验（已实测官方开源 `RA6E2` 与 `H610` 主板）、C 码正则统一至 2–10 位、只读 stdio MCP 服务（5 工具）、离线单文件 `report.html`、Agent `SKILL.md`、10 家不同厂商多模型任务卡（**7 家全 PASS**）。该版本的 `bom_agent/util.py`（当时 `--version` 输出 `bom-agent 0.2.0`） | 无 |
| **Release v0.1.0** | **已完成**（2026-12-27） | <https://github.com/body-cmd/bom-rag-agent/releases/tag/v0.1.0>；tag 指向 `6d34fdb`（第 5 周完成版基线；最初打在 `6d1bfcc`，已按用户决定删重建修回基线），CI 全绿后所打，非草稿非预发布。说明写清四件套（doctor/audit/select/report）、verify 两步校验、三态裁决、多模型状态（如实：该基线口径为 deepseek 与 glm 全部 PASS、minimax 解析卡 P3 有 1 项 FAIL、qwen 待验证；修复与重跑结果见 main 台账）与已知限制链接 | 无 |
| 费用三项（¥20/种来源；优选扩展库是否计费；3b 价格币种） | **已完成核对并按 1A/2A/3B 落地（2026-12-30）** | 2026-12-28 与 2026-12-30 两次核对嘉立创官方页面：① 经济型扩展库换料费 **20 元/种（经济型口径）**——<https://www.jlc.com/portal/server_guide_19326.html>《SMT下单教程》（2025-04-23 更新）原文「扩展库换料费：20元每种物料」；<https://m.jlc.com/portal/q2i38538.html> 官方回复给出经济型/标准型区分（标准型两类均 8 元/种、海外经济型 3.07 美元/种均仅作对照）；② 优选扩展库经济型免上料费豁免不变——海外官网 FAQ 口径明确，大陆官网未检索到「优选扩展库」明文（国内公告以「SMT 优选合作器件」表述免收，是否同一口径未核实）；③ 路 3b 币种按 **USD** 列示，JSON 响应无币种字段，**币种未获官方明文确认**，默认分币种不相加，仅用户提供 `--fx` 时另列折合参考值。落地见 rules/smt-rules.md 的 FEE-01、LIB-02、PRC-02 | 无 |
| 报名立项 | **已完成**（2026-12-28 用户确认） | 已通过用户嘉立创账号完成报名立项 | 无 |
| 官方 Open API 申请 | **待用户操作** | <https://api.jlcpcb.com>；审核看订单历史，不保证通过；未获批前路 3 是非官方接口 | 用户 |
| 生命周期来源（Nexar） | **待用户操作** | 需要 Nexar 账号和 API 凭证；目前所有行「无来源，未核实」 | 用户 |
| 持续集成 | **已完成** | `.github/workflows/tests.yml`：push / PR 时在 Python 3.10 与 3.12 上跑单元测试（165 个，无快照跳过 5 个，无专业版命令行另跳过 1 个）、TC6–TC8、规则库校验、命令行启动检查、密钥扫描、数字单一来源审计。TC1–TC5 不进 CI 的原因见第 3 项 | 无 |
| **fixtures：精简快照子集（复现门槛）** | **已完成（不随仓库分发，本地生成）** | 开发机上已生成并验证：290 行 / 352,256 字节，全量快照 6,511,372 行 / 4,118,228,992 字节（行数占 0.00445%，大小占 0.0086%，约 1/11,700）；回放 TC1–TC5 断言全过，且与全量快照回放逐项一致。仓库里只有生成脚本和说明。评审要离线回放，需先下载约 495 MB 的公开快照并依次运行生成命令 | 用户（接受门槛） |
| **LCSC 来源数据撤出仓库（2026-12-27）** | **已完成** | 按用户决定，下列文件不随仓库分发：`test_cases/*/fixtures/raw/`（接口原始响应 138 个文件）、`test_cases/*/fixtures/llm/`（模型调用记录，提示词里含接口事实）、`docs/week2-evidence/` 全部、`docs/week3-evidence/` 里的 tc4/tc5 目录与 `degraded_no_llm_report.md`、`docs/evidence/probe-raw-1.scrubbed.json`、精简快照子集；本地磁盘上这些文件都保留，`.gitignore` 已排除。保留：人写的文档与汇总（价格库存具体数字已脱敏）、代码、规则库、用例输入与 `expected.json`、`linux-cli/` 的 CLI 输出。处理经过：先在旧仓库改写历史并 force push，但旧提交仍可通过 SHA 读到；删库需要 `delete_repo` 权限而令牌没有，用户决定改为开新仓库，在新仓库推送从未含这些数据的干净历史。旧仓库处理结果见下一行 | 无 |
| **旧仓库 `body-cmd/bom-selection-rag-agent`** | **已完成** | 用户已删除旧仓库。2026-12-28 复核 GitHub API，旧仓库地址返回 HTTP 404 | 无 |
| 官方评分细则与提交格式 | **已完成（评分权重待官方评审前公布）** | [活动页](https://oshwhub.com/activities/ai-hardware-tool-ecosystem)列出材料、视频、模型计数和评审安排。[FAQ](https://oshwhub.com/article/article_lmhssouw)明确提交时须在 GitHub 公开源码。[灵感库](https://oshwhub.com/article/article_lmecuseu)列明未实质接入工程或以预设假结果代替运行不予立项 | 主办方公布权重后复核 |
| qwen3.8-flash 的有效验证 | **待验证（上游额度用尽）** | 第 4 周已重试一次（2026-12-27 14:54，解析与解读两处），仍是 HTTP 429；读取网关响应确认是 `qoder-cn` 提供方「credits are used up (0 / 0)」，不是短时限流。额度恢复后重跑 `python3 scripts/model_taskcards.py --models auto/qwen3.8-flash --no-ledger`，命令见 `docs/multi-model-ledger.md`；任务卡运行共 4 次尝试（12:40、14:54、16:10、修复后 18:28）都是 HTTP 429。网关里另有 `trae-cn/qwen3.8-flash` 路由，属于不同模型 id，没有使用，需要的话请告知 | 用户（网关账号额度）；额度恢复后由我重跑 |
| DeepSeek 平台会话令牌暴露 | **本机已清理，建议注销服务端会话** | 暴露经过见 `docs/week3-llm.md` §1。已按用户要求卸载本机 `dsh`（DeepSeek Harness）并删除 `~/.dsh`。建议在 [DeepSeek 平台](https://platform.deepseek.com)账号设置中退出所有登录会话 | 用户 |

## 四、第 5 周新增验收项

| 项 | 状态 | 落地文件 | 复现命令 | 量化标准 |
|---|---|---|---|---|
| 1 证据链可证伪 | **已完成** | `bom_agent/manifest.py`、`cli.py`（`verify`）、`docs/examples/run-manifest.sample.json`（合成数据）、`tests/test_verdict_manifest.py` | `./bom-agent verify --run <运行目录>`；`python3 -m unittest tests.test_verdict_manifest` | 改动/删除一个响应、改报告里的库存、错用另一档单价、改小计或换料费总额均退出 1。无清单退出 2 |
| 2 三态裁决层 | **已完成** | `bom_agent/verdict.py`、`checks.py`、`audit.py`、`select.py`、`cli.py`、`report.py` | `test_cases/tc6_mutants/run.sh` | 变异 BOM 退出 1、干净 BOM 退出 0、仅未测类退出 2；每个检查项带 rule_id 与三态；缺数据行不并入 PASS |
| 3 变异 BOM 故障注入集 TC6 | **已完成** | `test_cases/tc6_mutants/`（`make_synthetic.py` 生成合成数据与 `expected.json`） | `test_cases/tc6_mutants/run.sh` | 10 种变异召回 10/10 且三态正确；对照 BOM 6 行误报 0；91 条断言全过；CI 里运行 |
| 4 同模型 A/B 对照 | **已完成** | `scripts/ab_experiment.py`、`docs/ab-report.md`、`docs/ab-evidence.md`、`docs/ab-results.json` | `python3 scripts/ab_experiment.py` | 规则层漏检 7/11 → 0/11；解读校验层 N=10×2 条件：正常 A/B 均 0 越界，压力 A 2 → B 0，误伤 9/46；数字全部来自真实运行 |
| 5 文档结构 | **已完成** | `README.md`（状态块/G1–G5/实测数字块）、`docs/limitations.md`（四部分）、`bom_agent/readonly.py`、`doctor` 的 `DOC-READONLY` | `./bom-agent doctor`；`python3 -m unittest tests.test_verdict_manifest.TestReadOnlyContract` | doctor 打印只读声明行；白名单外的端点 100% 被拦截（4 项只读契约测试） |
| 6 规则出处与可读性 | **已完成** | `rules/smt-rules.md`、`rules/excerpts/jlcpcb-official-excerpts.md`、`bom_agent/rules.py` | `python3 -m unittest tests.test_rules_quality` | 12 条官方来源规则，citation 与摘录 100% 对账；34 条规则都有正例/反例/检查方法；5 条经验规则有数值限定 |
| 7 多模型台账任务卡化 | **已完成（qwen 待验证）** | `scripts/model_taskcards.py`、`docs/multi-model-ledger.md`、`docs/taskcard-results.json` | `python3 scripts/model_taskcards.py` | 见第一节第 7 行 |
| 8 验收表与数字单一来源 | **已完成** | 本表、`docs/measured-numbers.json`、`scripts/check_numbers.py` | `python3 scripts/check_numbers.py` | 输出「数字一致」，退出 0；CI 里也跑 |

## 五、总体判断

工程只读提取、审计、报告、离线 HTML、stdio MCP、Agent Skill 与证据校验已就绪，已在合成样本和两份官方开源工程上运行；`RA6E2` 已完成与 `JLCEDA Pro 4.1.140` `getBomFile` 官方导出的 32 个位号逐项对照（位号、数量、C 码、型号零差异，`H1/H2/H3` 跳过项一致）。`H610` 已完成 34 页对照，1,033 个位号的四项检查均通过。10 家不同厂商多模型任务卡验证中 **7 家全部通过**；报名立项已完成。演示视频已录制动态版 v3（`v0.2.1`，175.6 秒，含 live `select` 核心镜头），待用户审核上传 B 站并附完整话题，并在官网提交仓库与视频链接，保持评审期间可访问。

TC6–TC8 可直接离线运行，TC1–TC5 仍需本地回放数据。官方 API 与 Nexar 待申请，Qwen 待额度恢复后补验。建议在 DeepSeek 平台退出所有登录会话。
