# 演示视频脚本与分镜（定稿）

#嘉立创EDA AI生态热身赛　AI Agent 赛道　BOM 选型 RAG Agent

- **总长 2 分 55 秒**（175 秒），在 3 分钟以内。视频由用户本人录制，本文只提供脚本、命令、预期输出和时长分配。
- **走查日期与录制日期分开标注。** 2026-12-27 走查主流程，2026-12-28 补测离线自检、工程回放与单元测试，详见第五节。2026-12-29 已录制动态版 v3（`v0.2.1`，实测总长 **175.6 秒**，1920×1080，含 live `select` 自然语言选型、`AI Agent 赛道`、仓库地址与 `#嘉立创EDA AI生态热身赛`；本地 `runs/demo-video/bom-agent-demo-v0.2.1.mp4` 不入库，待用户审核上传 B 站并回填链接）。分镜表的时长为剪辑预算，实测耗时按对应走查日期列出。
- `audit`、`select`、`report`、`verify`、`doctor` 的退出码 0/1/2 分别对应 PASS、FAIL、UNMEASURED。TC1 故意包含一行坏数据，审计和报告预期退出 1。
- 实时查询、历史回放和合成样本须分别标注。录制时遮挡真实接口返回的具体价格和库存数字。

## 一、录制前准备（不计入时长）

| 项 | 做法 |
|---|---|
| 本地数据 | 本脚本的回放步骤依赖本地生成的回放数据（不随仓库分发）：已按 `docs/reproduce.md` 跑过 `test_cases/run_all.sh --record`，目录 `test_cases/tc1_stm32_audit/fixtures/` 和 `tc3_shortage_alt/fixtures/` 存在 |
| 模型通道 | `curl -s http://127.0.0.1:3425/v1/models \| head -c 80` 能返回 JSON。通道不可用时 S4 会演示降级（也可以用，见「应急」） |
| 回放汇总 | 录制前运行一次 `test_cases/run_all.sh --replay \| tee runs/demo-run_all.txt`，S5 要展示它。本次回放约 3 秒 |
| 终端 | 字号 18 以上，窗口宽度 ≥ 150 列；`cd` 到仓库根目录；`clear` |
| 浏览器 | 提前打开两个标签：仓库页 <https://github.com/body-cmd/bom-rag-agent>（露出话题与 Actions 绿标）和它的 Actions 页 |
| 隐私 | 终端环境里不要有任何令牌；命令历史里不要有账号信息 |

## 二、分镜表

| 镜头 | 时间码 | 时长 | 画面与命令 | 实测耗时 | 预期输出（要指给观众看的） | 旁白 |
|---|---|---|---|---|---|---|
| S0 | 0:00–0:12 | 12 s | 浏览器：仓库首页，README 顶部。指出：话题 `#嘉立创EDA AI生态热身赛`、一句话说明、CI 绿标 | — | 页面可见话题标签与「tests」绿色徽章 | 大家好，这是嘉立创EDA AI生态热身赛的参赛作品：BOM 选型 RAG Agent。给它一份 BOM，它告诉你每个料能不能贴，缺货了换什么。 |
| S1 | 0:12–0:30 | 18 s | 终端运行 `./bom-agent doctor` | 11.5 s（12 月 27 日旧版联网走查） | 当前预期 **7 行检查**。联网且数据齐备时，`DOC-3B` 装配库存、`DOC-3A` 零售库存（仅参考）、`DOC-SNAP` 快照、`DOC-RULES` 规则库和 `DOC-READONLY` 只读自检均 PASS。`DOC-OFFICIAL` 未配置记 UNMEASURED，新增的 `DOC-LCEDA` 显示专业版 CLI 版本或 UNMEASURED，两项均非必需。指向下方只读声明与实际裁决 | 先看七项自检。专业版命令行是可选项。工具只读查询，不下单，也不操作购物车。 |
| S2 | 0:30–1:04 | 34 s | 终端依次运行：<br>① `./bom-agent audit --bom test_cases/tc1_stm32_audit/input_bom.csv --replay test_cases/tc1_stm32_audit/fixtures --out runs/demo-a`<br>② `./bom-agent report --run runs/demo-a --llm off --verify`<br>③ `./bom-agent verify --run runs/demo-a`<br>④ `sed -n '/^## 4. 合计/,/^### 风险清单/p' runs/demo-a/report.md` | ① 0.1 s<br>② 0.1 s<br>③ 0.1 s<br>④ 即时 | ①：审计表 15 行，多了「三态」和「非 PASS 的 rule_id」两列；最后一行（原始行号 17）「无法审计」，三态 **FAIL**（`BOM-01`）；其余「可贴」、三态 PASS；汇总行：替代费 **60 元 = 3 种 × 20**；「三态裁决：FAIL（退出码 1）」。<br>②：「独立重算校验：通过 60 / 60；替代费 报告 60 元 / 重算 60 元 → 一致」「证据链校验（manifest）：PASS；第 1 步哈希 26 项未通过 0；第 2 步数值 197 项未通过 0」。<br>③：「裁决：PASS（退出码 0）」。<br>④：合计段，写着优选扩展库按官方 FAQ 免上料费、若也计费为 80 元，以及币种不同未折算 | 十五行里有一行故意写坏，程序没崩，标成无法审计，三态判 FAIL，退出码 1。十四行可贴，三种扩展库料号每种二十元，替代费六十元，重算六十项全过。再用 verify 校验证据链：哈希一致，库存、取档、小计和换料费都能核对。 |
| S3 | 1:04–1:34 | 30 s | 终端依次运行：<br>① `./bom-agent audit --bom test_cases/tc3_shortage_alt/input_bom.csv --replay test_cases/tc3_shortage_alt/fixtures --out runs/demo-c`<br>② `./bom-agent report --run runs/demo-c --llm off`<br>③ `sed -n '/^## 5. 替代件/,/^### 行 3/p' runs/demo-c/report.md` | ① 0.1 s<br>② 0.1 s<br>③ 即时 | ①：9 行；「缺货」5 行、「库存不足」1 行、「可贴」3 行（这是回放的基线数据，回放结果固定）；三态裁决 FAIL（退出码 1）。<br>③：替代件表，档位列同时出现 **建议验证** 与 **需人工复核**，末尾引用块写「参数相同或更优不等于可直接替换…」 | 这份 BOM 有五个料缺货，一个库存不足。程序检索替代件，再用回放记录核对库存，并分成建议验证和需人工复核两档。注意：参数相同不等于可直接替换，报告里每处都有这句警示。 |
| S4 | 1:34–2:20 | 46 s | 终端依次运行：<br>① `./bom-agent select --req "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO" --qty 100 --out runs/demo-s`<br>② `./bom-agent report --run runs/demo-s --verify`<br>③ `sed -n '/^## 4. 解读/,/### 大模型调用记录/p' runs/demo-s/report.md \| head -30` | ① 24.7 s（模型解析约 1 s，8 次实时核实约 20 s）<br>② 4.7 s（含模型解读）<br>③ 即时 | ①：先打印「自然语言解析（模型 …，调用 L0001；请核对）」核对表，共 7 行：category、vin_v、vout_v、iout_a、package、library_preference 每行依据「模型与规则一致」；qty 行原文「一颗」由规则确定性解析为 1（模型给出 1 时显示「模型与规则一致」，未给出时显示「规则抽取（模型未给出）」；--qty 100 在打印解析表之后覆盖需求量，演示按 100 片查库存）。随后「检索：快照预筛 224 → 去重 212 → 实时核实 8 → 通过 8」；候选表第 1 名是 **C6186（基础库，替代费 0）**，第 2、3 名是扩展库（替代费 20）；「三态裁决：PASS（退出码 0）」。<br>②：「模型解读：已生成…」「独立重算校验：通过 12 / 12；替代费 报告 0,20,20 元 / 重算 0,20,20 元 → 一致」「证据链校验（manifest）：PASS」。<br>③：解读段，标题「解读（大模型，仅引用证据）」，每段末尾有「引用事实 F… ；证据 E…」。**如果末尾有「已丢弃 N 段」就指给观众看**（本次走查 4 段全部通过、丢弃 0 段；模型输出每次略有不同）；没有也正常 | 现在用一句话选型：五伏转三点三伏、五百毫安、SOT-223、优先基础库。大模型把它解析成约束，这张表打印出来给人核对，每个值都要在原文里找到依据。三个候选里基础库排第一，每个约束都带证据编号。报告里的解读段由大模型生成，但程序逐句核对：料号和数字必须来自证据，编造的整段丢弃。 |
| S5 | 2:20–2:42 | 22 s | ① 终端：`python3 -m unittest discover -s tests`<br>② 终端：`cat runs/demo-run_all.txt`<br>③ 浏览器：切到 Actions 页，露出最新一次运行的绿色对勾 | ① 约 17 s（12 月 28 日，可 2 倍速）<br>② 即时<br>③ — | ①：开发机「Ran 129 tests … OK」。缺精简快照子集跳过 5 个，缺 `lceda-pro` CLI 另跳过 1 个。<br>②：8 个用例的汇总表，断言 62/51/50/61/44/91/17/23（共 399），失败列全是 0，替代费重算「一致」；TC6–TC8 三行的快照来源写「无(合成数据)」。<br>③：`tests` 工作流成功，Python 3.10 与 3.12 两个任务都是绿的 | 本机一百二十九个单元测试通过，八个用例共三百九十九条断言通过。十种注入故障全部检出，对照组零误报。 |
| S6 | 2:42–2:55 | 13 s | 静态字幕卡（剪辑软件里加）：四行「已知限制」+ 仓库地址 + 话题 | — | 字幕：① 生命周期：无来源，未核实 ② 官方 Open API：未接入 ③ 物料价格币种：按 USD 推定，未核实 ④ 工程解析待对照 GUI 导出的 BOM；底部 `github.com/body-cmd/bom-rag-agent`　`#嘉立创EDA AI生态热身赛` | 工程解析已测两份开源工程。生命周期和币种仍待核实，官方接口尚未接入。 |

主剪辑合计 12 + 18 + 34 + 30 + 46 + 22 + 13 = **175 秒（2 分 55 秒）**。S5 以录制时的跳过数和实际 CI 结果为准，若有跳过，口播改为「共发现一百二十九个测试」，并报出跳过数。

### S2b 可选镜头（12 秒，替换 S4 的等待画面）

在 S2 后插入 1:04–1:16 的工程演示。S3 顺延到 1:16–1:46，S4 剪掉 12 秒等待，保留 1:46–2:20，S5、S6 时间不变。总长仍为 **175 秒**。

```bash
./bom-agent audit --project tests/fixtures/eprj3/valid --replay test_cases/tc6_mutants/synthetic --no-snapshot --out /tmp/eprj3-doc-demo
```

- 画面先指向 `--project` 和工程目录，再展示 `extracted_bom.csv` 路径、跳过 5 个图元、R1/U1/R2 三行 PASS 和门控项 15 项通过。角标全程注明「合成工程 · 合成数据回放」。
- 旁白可用「直接读嘉立创工程，两张原理图提取三行物料。这里用的是合成样本，另测过两份开源工程。」

## 三、关于「回放」和「实时」

- S2、S3 用 `--replay` 回放本地记录，是为了控制时长：同样的 TC1 审计实时跑需要约 49 秒（26 次间隔 ≥0.6 秒的只读请求）。**视频里要说明这两段是回放**（旁白里没写，建议在画面角落加字幕「回放本地记录」），不要让观众误以为是实时查询。
- 想展示实时查询：把 S2 ① 去掉 `--replay …` 即可，实录约 49 秒，后期加速 3 倍到 17 秒左右，并加字幕「3 倍速」；这样 S2 的总时长要相应调整，仍应控制在 3 分钟以内。
- S1、S4 是实时：S1 会真实访问两个免登录接口各 1 次；S4 会调用本机模型网关 2 次、访问装配库存接口 8 次。全部只读，间隔 ≥0.6 秒。

## 四、应急预案

| 情况 | 处理 |
|---|---|
| S1 里 3a 或 3b 偶发超时 | 重跑 `./bom-agent doctor`；若仍失败，这本身就是降级演示：指出「状态：不可用」和结论行「数据层降级」，旁白改为「接口不通时程序降级并写明」 |
| S4 模型通道不可用 | `select` 会打印「自然语言解析：降级为纯规则抽取（原因…）」，候选表照常出；`report` 的解读小节写「降级为纯规则报告」。旁白改为「模型不可用时自动降级为纯规则，报告里写明」，这也是要求里的降级演示 |
| S4 解读段被丢弃 0 段 | 正常，旁白不变，不要指「已丢弃」 |
| 回放步骤报「回放目录中没有…记录」 | 本地回放数据不全，先运行 `test_cases/run_all.sh --record` 再录 |
| 时长超出 | 优先压缩 S4 ①：模型解析表出来后可以暂停，把约 20 秒的实时核实等待用转场快进 |

## 五、走查记录

### 2026-12-27 本机主流程（历史版本）

退出码 0/1/2 是三态裁决（PASS/FAIL/UNMEASURED），不是错误。

2026-12-27 晚修复中文数量词解析后重新走查了受影响的两条：S4 的解析表（`--parse-only` 复核，含新增的 qty 行）与 S5 的单元测试（95 个，11.4 s）；S4 的检索与候选部分不受修复影响（`--qty 100` 在解析表之后覆盖需求量），仍沿用当日稍早的实测。

| 命令 | 退出码 | 实测耗时 |
|---|---|---|
| `./bom-agent doctor` | 0（PASS） | 11.5 s |
| `./bom-agent audit --bom …tc1… --out …`（实时，仅供对照） | 1（FAIL：含一行故意写坏的数据） | 55.0 s |
| `./bom-agent audit --bom …tc1… --replay …`（S2 ①） | 1（FAIL） | 0.1 s |
| `./bom-agent report --run … --llm off --verify`（S2 ②，TC1） | 1（沿用审计裁决 FAIL；校验 60/60，manifest PASS） | 0.1 s |
| `./bom-agent verify --run …`（S2 ③） | 0（PASS） | 0.1 s |
| `./bom-agent audit --bom …tc3… --replay …`（S3 ①） | 1（FAIL：缺货） | 0.1 s |
| `./bom-agent report --run … --llm off`（S3 ②） | 1（FAIL） | 0.1 s |
| `./bom-agent select --req "一颗 5V 转 3.3V…" --qty 100`（S4 ①） | 0（PASS） | 24.7 s |
| `./bom-agent report --run … --verify`（S4 ②，TC4 同款，含模型解读） | 0（PASS） | 4.7 s，12/12，manifest PASS |
| `python3 -m unittest discover -s tests`（S5 ①） | 0 | 11.4 s，95 个测试 OK |
| `./bom-agent select --req "一颗 5V 转 3.3V…" --qty 100 --parse-only`（S4 ① 解析表复核） | 0 | 约 1 s，解析表 7 行，qty 行「规则抽取（模型未给出）」= 1 |
| `test_cases/run_all.sh --replay`（准备步骤） | 0 | 约 2 s，当时仅有 TC1–TC6，断言合计 359 条 |

### 2026-12-28 本机补测（未重跑整套联网流程）

| 命令 | 退出码与实测结果 | 实测耗时 |
|---|---|---|
| `./bom-agent doctor --no-network --json`（S1 离线核对） | 2，7 项检查，实时请求 0 次。`DOC-READONLY` 与 `DOC-LCEDA` 均 PASS，禁用联网使必需项 `DOC-3B` 为 UNMEASURED | 9.825 s |
| S2b 的 `audit --project` 命令 | 0，提取 3 行，跳过 5 个图元，门控 PASS 15 / FAIL 0 / UNMEASURED 0 | 0.088 s |
| `./bom-agent report --run /tmp/eprj3-doc-demo --llm off` | 0，独立重算通过 16/16 | 0.062 s |
| `./bom-agent verify --run /tmp/eprj3-doc-demo` | 0，哈希通过 7/7，数值通过 34/34 | 约 0.1 s |
| `python3 -m unittest discover -s tests`（S5 ①） | 0，录制时 129 项全部通过，无跳过。当前源码共 147 个单元测试 | 约 17 s |
| `test_cases/run_all.sh --replay`（v0.2.1） | 0，8 个用例共 399 条断言通过 | 约 3 s |
