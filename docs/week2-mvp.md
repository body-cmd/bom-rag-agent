# Week 2 MVP：BOM 选型 RAG Agent

#嘉立创EDA AI生态热身赛　AI Agent 赛道

> **历史记录（Week 2 当周的快照）。** 本文里的测试数、断言数、模型结论是当周的数字，之后已变化（现行：82 个单元测试、共 359 条断言、6 个用例、4 个模型任务卡）。现行数字以 `README.md` 和 `docs/measured-numbers.json` 为准，退出码语义以 README 为准（第 5 周起 0/1/2 是三态裁决）。本文保留原样，不再更新。


- 日期：2026-12-27（北京时间，UTC+8）
- 范围：本地开发的 MVP。没有建 GitHub 仓库，没有报名立项，没有调用任何下单接口，没有登录任何账号。
- Week 1 的报告和证据（`docs/week1-data-spike.md`、`docs/evidence/`）没有改动；本周新增内容都在 `bom_agent/`、`rules/`、`tests/`、`test_cases/`、`docs/week2-*`。
- 说明：本文提到的 `docs/week2-evidence/`、`test_cases/*/fixtures/raw`、`docs/evidence/probe-raw-1.json` 等含 LCSC/JLCPCB 价格库存数据的运行产物，按其条款不随公开仓库分发，只在本地生成；文中粘贴的是节选。
- 依据：Week 1 结论「路 3 为主，快照做检索，官方 API 备用」（用户已接受）。

## 1. 交付物对照

| 要求 | 位置 | 状态 |
|---|---|---|
| CLI `bom-agent`：doctor / audit / select / report | `bom-agent`、`bom_agent/cli.py` | 完成，见 §7 实测输出 |
| BOM CSV 解析清洗，保留原始行号和清洗说明 | `bom_agent/bomparse.py` | 完成，见 §6 |
| 数据层三层（路 3 为主 / 快照检索 / 官方 API 备用） | `bom_agent/live.py`、`snapshot.py`、`official.py` | 路 3、快照完成；官方 API 只做凭证状态检测 |
| 规则库 20-30 条，Markdown + YAML，带 source | `rules/smt-rules.md`（30 条） | 完成，见 §5 |
| 报告：逐行表 + 合计 + 风险清单 + 替代件表 | `bom_agent/report.py` | 完成；样例报告由本地运行生成，不随仓库分发（含 LCSC 来源数据） |
| 3 个可运行测试用例 | `test_cases/tc1…tc3`（输入 + expected.json + run.sh + fixtures） | 完成，见 §8 |
| README + 本文档 | `README.md`、`docs/week2-mvp.md` | 完成（草稿） |

## 2. 架构

```
                 ┌────────────────────────── bom-agent (cli.py) ───────────────────────────┐
 BOM CSV ──────► │ bomparse   清洗/行号/说明                                                │
 需求文本/YAML ─► │ req        需求解析（不猜测，缺信息就报错）                                │
                 │                                                                          │
                 │ Agent 循环（audit.py / select.py / alts.py）                              │
                 │   检索 ──► 检查 ──► 决策/排序 ──► 汇总                                    │
                 │    │         │          │                                                │
                 │    │      checks.py   rules/smt-rules.md（30 条，YAML 参数 + source）       │
                 │    │      categories.py（电阻 / MLCC / LDO 的关键参数与比对）               │
                 │    ▼                                                                      │
                 │ 数据层                                                                    │
                 │   live.py      路 3b 装配库存 + 路 3a 零售库存（限速/熔断/降级/回放）       │
                 │   snapshot.py  jlcparts 只读 sqlite（仅检索）                             │
                 │   official.py  官方 API 凭证状态（不发请求）                              │
                 │                                                                          │
                 │ trace.py   trace.jsonl + 证据编号 Exxxx + raw/ 原始响应                   │
                 │ report.py  report.md + report.json + 独立重算（verify）                   │
                 └──────────────────────────────────────────────────────────────────────────┘
```

| 模块 | 职责 |
|---|---|
| `bomparse.py` | CSV 解码（utf-8-sig / gb18030）、表头别名、逐行清洗、C 码规范化、数量推断、位号展开与重复检查 |
| `live.py` | 路 3a/3b 请求：全新无 cookie 连接、≥0.6 s 间隔、1 次不重试、连续 3 次失败熔断、响应落盘（清除带签名链接）、`--replay` 回放 |
| `snapshot.py` | 以 `mode=ro&immutable=1` 打开 4.1 GB 快照；`get` / `find_by_model` / `search` |
| `checks.py` | 单行约束检查：库类型、库存、封装、型号/值、THT、X-ray、快照一致性 |
| `alts.py` | 替代件：快照候选 → 3b 核实 → 参数比对 → 分档 → 排序 |
| `audit.py` / `select.py` | 两个 Agent 循环 |
| `report.py` | 渲染报告并独立重算 |
| `rules.py`、`miniyaml.py` | 规则库加载；自带的极简 YAML 子集解析器（标准库没有 YAML） |

**关于「Agent」**：循环是「检索 → 约束检查 → 带引用排序」，每一步的检索结果都可追溯（trace 事件引用证据编号，证据指向 `raw/` 下的原始响应）。
决策由确定性规则完成，没有调用大模型；这是标准库 only 与可重算要求下的选择，不是疏漏。需求解析用正则，只支持 LDO、贴片电阻、MLCC 三类。

## 3. 数据层

### 3.1 路 3（主）：免登录实时补查

| 路 | 请求 | 取什么 | 用途 |
|---|---|---|---|
| 3b | `POST https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList/v2`，body `{"keyword":"<C码>","currentPage":1,"pageSize":10}`，取 `componentCode` 精确等于 C 码的那一条 | `stockCount`（JLCPCB 装配库存）、`componentLibraryType`（base/expand）、`preferredComponentFlag`、`componentPrices`、`attributes`、封装、型号 | **可贴性、价格、属性**的唯一依据 |
| 3a | `GET https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C码>` | `stockNumber`（LCSC 零售库存）、数据手册链接 | 仅参考展示，永不参与可贴性判断 |

两个库存池的数值差几倍到几百倍（见 Week 1 §3.3，例如 C14663 的装配库存比零售库存高约 3 个数量级），混用会得出错误结论。

合规：不登录、无 cookie（每次请求全新连接）、不复用会话、不访问订单/购物车/账号接口；User-Agent 如实标明 `bom-agent/0.1 (read-only; no login; contest-mvp)`；
请求间隔从上一个请求结束起算 ≥ 0.6 s；每个请求只发 1 次；某一路由连续失败 3 次后熔断（本次运行不再请求，相关行写「未核实」）；3xx 重定向不跟随。
TC3 一次运行 48 个请求，耗时 67 秒，同一秒内最多 2 个请求。

响应落盘前清除带签名的临时链接（3b 返回的数据手册 OSS 链接带 STS 令牌）。

### 3.2 快照：只做检索

- 文件：`data/jlcparts-20261222/cache.sqlite3`（4,118,228,992 字节，6,511,372 行，有货 662,876 行）。
- 快照日期：库内最大 `fetched_at` = 2026-12-22 09:51:09 UTC+8。每条记录有各自的抓取时间，报告逐行标出陈旧记录（SNP-02，超过 30 天）。
- 用法：`search`（类目 + 封装 + 属性等值预筛）、`find_by_model`（按型号精确匹配，仅作线索）、`get`（元数据，用于一致性比对）。
- 快照中的库存、价格不进入任何计价或可贴性判断。

### 3.3 官方 API（备用）

`official.py` 只检查环境变量 `JLCPCB_APP_ID` / `JLCPCB_ACCESS_KEY` / `JLCPCB_SECRET_KEY`（别名 `JLCPCB_API_KEY` / `JLCPCB_API_SECRET`）是否存在，不读取值、不打印值、不发请求。
无凭证时 doctor 输出「未配置」。即使检测到凭证，MVP 也不构造签名请求：签名规范目前只来自第三方文档，没有官方文档可核对，也没有凭证可验证。申请入口：<https://api.jlcpcb.com>（需用户本人操作）。

## 4. Agent 循环与可追溯

`audit`：

1. **plan**：记录输入文件哈希、步骤。
2. **ingest**：解析清洗 BOM。
3. **retrieve**（每个唯一 C 码）：快照 `get` → 3b `assembly` → 3a `retail`。每次检索产生一个证据编号和一个 trace 事件。
4. **check**：规则库 line 级规则，产出 finding（规则编号、严重度、说明、证据编号）。可贴性只由 3b 的 `stockCount` 与累计需求量比较得出。
5. **decide**：缺货/库存不足/未找到 → `alts.find_alternatives`；`--alt-extended` 时对需计费的扩展库行寻找免替代费的候选。
6. **summarize**：合计只计入「可贴」行；替代费按去重后的扩展库料号计算。

`select`：快照预筛 → 按「基础库、优选扩展库、扩展库；封装精确优先；快照库存降序」排序后逐个向 3b 核实（先 8 个，通过数不足 3 个时继续，最多 20 个）→ 逐条硬约束检查 → RNK-01 排序。
被淘汰的候选带原因写入报告。不放宽任何约束；通过的不足 3 个时如实说明。

追溯产物（每次运行一个目录 `runs/<时间>-<类型>/`）：

| 文件 | 内容 |
|---|---|
| `trace.jsonl` | 每一步的时间、步骤类型、工具、参数、结果摘要、引用的证据编号 |
| `evidence.json` | 证据编号 → 来源、查询时间、是否成功、raw 文件路径 |
| `raw/*.json` | 3a/3b 的原始响应（已清除签名链接），可用 `--replay` 回放 |
| `run.json`、`report.md`、`report.json` | 结果与报告 |

## 5. 规则库

`rules/smt-rules.md`，30 条；每条是一个 Markdown 小节加一个 YAML 块，字段：`id`、`title`、`scope`、`severity`、`check.type`、`check.params`、`rationale`、`source{kind,title,url,retrieved}`。
`source.kind` 取值：`official`（JLCPCB 官方帮助页，2026-12-27 阅读）、`measured`（Week 1 实测）、`user`（用户指定）、`heuristic`（项目经验阈值，用户可调）、`engineering`（恒等式/字段说明）。

| 规则 | 标题 | 范围 | 来源类型 | 来源 |
|---|---|---|---|---|
| LIB-01 | 基础库优先 | line | 官方 | https://jlcpcb.com/help/article/pcb-assembly-faqs |
| LIB-02 | 优选扩展库在经济型 PCBA 免上料费 | line | 官方 | https://jlcpcb.com/help/article/pcb-assembly-faqs |
| FEE-01 | 替代费 = 扩展库料号种类 × 单价 | global | 用户指定 | docs/week2-mvp.md |
| FEE-02 | 官方公布费率对照 | global | 官方 | https://jlcpcb.com/help/article/pcb-assembly-price |
| PKG-01 | BOM 封装与库内封装一致性 | line | 官方 | https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly |
| PKG-02 | 插件件（THT）按手工焊处理 | line | 官方 | https://jlcpcb.com/help/article/pcb-assembly-faqs |
| PKG-03 | BGA/QFN 类封装需 X-ray 检查 | line | 官方 | https://jlcpcb.com/help/article/pcb-assembly-price |
| MAT-01 | BOM 型号/值与 C 码一致性 | line | 官方 | https://jlcpcb.com/help/article/component-matching-guidelines-for-pcba-orders |
| STK-01 | 装配库存 >= 需求量 | line | 实测 | docs/week1-data-spike.md |
| STK-02 | 库存余量系数 | line | 经验阈值 | rules/smt-rules.md |
| STK-03 | 装配库未找到该 C 码 | line | 官方 | https://jlcpcb.com/help/article/component-matching-guidelines-for-pcba-orders |
| STK-04 | 缺货时的官方途径（仅提示，不下单） | line | 官方 | https://jlcpcb.com/help/article/pcba-parts-sourcing-instruction |
| STK-05 | 零售库存与装配库存隔离 | line | 实测 | docs/week1-data-spike.md |
| PRC-01 | 阶梯价按同一 C 码的累计数量取档 | line | 实测 | docs/week1-data-spike.md |
| PRC-02 | 物料价（推定 USD）与替代费（CNY）分币种列示 | global | 实测 | docs/week1-data-spike.md |
| SNP-01 | 快照仅作检索层，库存价格以实时为准 | global | 实测 | docs/week1-data-spike.md |
| SNP-02 | 快照逐条记录陈旧提示 | line | 实测 | docs/week1-data-spike.md |
| SNP-03 | 快照与实时冲突，以实时为准 | line | 实测 | docs/week1-data-spike.md |
| BOM-01 | BOM 必需列 | bom | 官方 | https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly |
| BOM-02 | 非法字符清洗 | bom | 经验阈值 | rules/smt-rules.md |
| BOM-03 | 位号大写与重复检查 | bom | 官方 | https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly |
| BOM-04 | 数量缺失与一致性 | bom | 经验阈值 | rules/smt-rules.md |
| BOM-05 | C 码格式与按型号补全 | bom | 经验阈值 | rules/smt-rules.md |
| ALT-01 | 替代件分档（建议验证 / 需人工复核） | alt | 工程恒等式 | docs/week2-mvp.md |
| LCY-01 | 生命周期列 | global | 用户指定 | docs/week2-mvp.md |
| LDO-01 | 压差余量 | select | 工程恒等式 | docs/week2-mvp.md |
| LDO-02 | 输入电压上限 | select | 工程恒等式 | docs/week2-mvp.md |
| LDO-03 | 输出电流能力 | select | 工程恒等式 | docs/week2-mvp.md |
| LDO-04 | 耗散功率提示 | select | 经验阈值 | rules/smt-rules.md |
| RNK-01 | 排序策略（带引用） | select | 用户指定 | docs/week2-mvp.md |

替代费（FEE-01）的参数在 YAML 里：`per_extended: 20`、`currency: CNY`、`preferred_exempt: true`。改参数后重新运行即可重算；`bom-agent report --verify` 会从 raw 响应独立重算。

## 6. BOM 解析与清洗

| 情形 | 处理 |
|---|---|
| 空行（含 `,,,,`） | 跳过，记录原始行号 |
| 控制字符（如 BEL）、零宽字符、BOM、不间断空格 | 清洗并记录 `已移除非法字符 U+0007（原值 …）` |
| 缺字段（行比表头短） | 缺的字段按空处理并记录 |
| 字段数多于表头 | 判为无效行，不猜测合并（常见于位号没加引号） |
| C 码小写、全角、缺前缀 C | 规范化并记录；格式不合法的 C 码忽略 |
| 数量缺失/非数字 | 有位号则按位号个数推断并标注「请人工确认」；否则判为无效行 |
| 位号范围 `C1-C4` | 展开；位号转大写；跨行重复位号提示 |
| 无 C 码 | 不参与计价；快照按型号精确匹配只作线索，不自动采用 |

每行保留 `line_no`（原始文件行号）、`raw`（原文）、`clean_notes`（带规则编号的清洗说明）。

## 7. 已验证的命令与输出

以下全部是 2026-12-27 在本机的实测输出（节选关键行），完整日志由本地运行生成（`runs/`），不随仓库分发（含 LCSC 来源的价格库存数据）。

> 以下输出里的库存、价格、物料合计是 LCSC/JLCPCB 来源的数据，按其条款不随公开仓库分发，已替换为 `<略>` 或 `<见本地运行结果>`；其余字段（可贴性、替代费、检索统计）保留。

### 7.1 `bom-agent doctor`

```
路 3b 装配库存 jlcpcb.com     可用    查 C25804：装配库存 <数值见本地运行结果>，base，2026-12-27 04:14:24 UTC+8，E0001
路 3a 零售库存 wmsc.lcsc.com  可用    查 C25804：零售库存 <数值见本地运行结果>（仅参考），2026-12-27 04:14:25 UTC+8，E0002
快照 jlcparts（检索）         可用    日期 2026-12-22；6,511,372 行，有货 662,876；按 C 码查 C25804 命中
官方 Open API（备用）         未配置  缺少变量：app_id,access_key,secret_key；申请入口 https://api.jlcpcb.com；MVP 不构造签名请求
规则库 rules/*.md             可用    30 条规则；校验通过
结论：数据层就绪：实时装配库存可用 + 快照可用（实时请求 2 次，间隔 ≥ 0.6s）
```

### 7.2 `bom-agent audit --bom test_cases/tc1_stm32_audit/input_bom.csv`

```
行号  位号         型号            C码       库          装配库存    可贴性
2     U1           STM32F103C8T6   C8734     扩展(优选)  <略>        可贴
3     U2           AMS1117-3.3     C6186     基础        <略>        可贴
4     Y1           8MHz            C2682774  扩展        <略>        可贴
...
17    —            —               —         —           —           无法审计
物料合计 <见本地运行结果>（推定 USD，14/15 行有价）| 替代费 60 元 = 3 种 × 20（C2682774、C2691448、C2765186）| 风险 2 条 | 可贴性 可贴:14, 无法审计:1
```

### 7.3 `bom-agent select --req "5V→3.3V/500mA，SOT-223，基础库优先" --qty 100`

```
检索：快照预筛 224 → 去重 212 → 实时核实 8 → 通过 8 / 淘汰 0
排名  C码        型号         封装     库    装配库存  单价档(USD*)    替代费CNY  未核实约束
1     C6186      AMS1117-3.3  SOT-223  基础  <略>      <略>            0          1
2     C47021214  XBL1117-3.3  SOT-223  扩展  <略>      <略>            20         1
3     C347229    LD1117-3.3   SOT-223  扩展  <略>      <略>            20         1
```

「未核实约束 1」是 LDO-04：耗散 P=(5-3.3)×0.5=0.85 W 超过项目阈值 0.5 W，需要人工做热设计复核（封装热阻未核实）。

### 7.4 `bom-agent report --run <运行目录> --verify`

```
Markdown 报告：…/report.md
JSON 报告：…/report.json
独立重算校验：通过 60 / 60；替代费 报告 60 元 / 重算 60 元 → 一致
```

## 8. 测试结果

运行：`test_cases/run_all.sh`（实时）与 `test_cases/run_all.sh --replay`（回放）。另有 `python3 -m unittest discover -s tests`（14 个单元测试，全部通过）。
基线为 2026-12-27 实测；库存数字会变化，所以断言的是稳定性质和不变式，不是具体库存数。

| 用例 | 输入 | 断言 | 通过 | 失败 | 替代费重算 |
|---|---|---|---|---|---|
| TC1 STM32 最小系统可贴性审计 | 17 个文件行：表头 1 + 数据行 15（14 条有效 + 1 条 malformed）+ 空行 1；含 4 个扩展库件（1 个优选）、1 行含 BEL 字符、同一 C 码出现 2 行 | 49 | 49 | 0 | 60 元 = 3 × 20，重算一致 |
| TC2 LDO 选型（5V→3.3V/500mA，SOT-223，基础库优先） | 1 条需求，需求量 100 | 40 | 40 | 0 | 3 个候选的替代费 0 / 20 / 20，重算一致 |
| TC3 缺货/低库存复核 + 替代件 | 9 行：5 个快照中近期缺货的料（实测 5 个缺货）、1 个需求量大于库存（库存不足）、2 个低库存余量、1 个对照 | 37 | 37 | 0 | 40 元 = 2 × 20，重算一致 |

实时模式和回放模式的结果相同。TC1、TC3 的校验项（独立重算）分别是 60 项、40 项，TC2 是 12 项，全部通过：替代费重算 3/3 个用例 100% 通过。

断言覆盖：解析（行数、无效行号、清洗行号、空行行号）、库类型与优选标记（3b 实时，并与快照独立来源交叉核对）、可贴性只由装配库存决定、
零售库存不让不足的装配库存变成可贴、每行带 source 与查询时间、生命周期一律「无来源，未核实」、替代费清单与总额、
替代件档位与「参数相同≠可直接替换」警示、替代件实时库存 ≥ 需求量、trace 步骤顺序与证据引用、raw 文件存在。

## 9. 降级验证

- **真实故障**：开发中跑 TC1 时，3a 对 C8734 出现过一次 `URLError: _ssl.c:984: The handshake operation timed out`。按设计只记录、不重试，报告写明「零售库存查询失败，不影响可贴性判断」，该行可贴性仍按 3b 判定。
- **模拟全断网**：`https_proxy=http://127.0.0.1:1 ./bom-agent audit --bom test_cases/tc1_stm32_audit/input_bom.csv`：3a、3b 各在连续 3 次失败后熔断，其余 10 个料号不再请求；
  14 个有 C 码的行全部判为「未核实」（不拿快照数值代替），物料合计 0，替代费 0，无效行仍判「无法审计」；降级记录按路由合并成 2 行。输出见 `docs/week2-evidence/degraded_tc1_console.txt`。
- **断网时的 select**：候选来自快照，库存显示「未核实（快照 N，不可信）」，替代费标注「按快照库类型，未核实」，独立重算跳过这些候选并说明。

## 10. 已知限制

1. **生命周期**：所有行一律写「无来源，未核实」。Nexar 未接入，不由模型推断在产/停产。
2. **币种**：3b 价格无币种字段，按 USD 推定（依据：接口名含 `overseas`，数值与 wmsc 的 `usdPrice` 同量级），未核实。替代费是 CNY。两者不换算，除非用户用 `--fx` 提供汇率。
3. **替代费口径需要用户确认**：20 元/种是任务书指定值，没有找到官方人民币费率来源。官方海外站点（jlcpcb.com）公布的是美元：经济型 PCBA 每种扩展库 3.07 美元（FEE-02，仅对照）。
   官方 FAQ 说明优选扩展库在经济型 PCBA 免上料费，所以默认把 C8734 这类优选扩展库排除在计费之外（TC1 因此是 60 元而不是 80 元）。如果你的口径是「所有扩展库都收」，把 FEE-01 的 `preferred_exempt` 改为 `false`，报告里也列出了 `if_preferred_charged_total_cny`。
4. **路 3 是非官方接口**：无文档，可能随时变更或加风控。本次开发总共发出数百个请求，没有遇到拦截；没有测试高频或批量场景。
5. **库存口径**：只用 3b 的 `stockCount`。`canPresaleNumber`、`leastPatchNumber`、`lossNumber` 字段含义未核实，只保存在 JSON 里，不参与计算。
6. **价格档位**：按同一 C 码的累计需求量取档，这是本工具的口径；实际下单价格以嘉立创下单页为准。不含 PCB、钢网、开机费、焊点费、X-ray 费。
7. **快照**：只用于检索，日期 2026-12-22（比测试日早 5 天）；逐条记录的抓取时间不同。快照里 `Voltage - Supply` 等字段的含义按字段名解读，未核实。体积 4.1 GB，需要用户自行放置。
8. **替代件**：只登记了贴片电阻、MLCC、LDO 三类关键参数；其他类目只做「共有属性逐项相同且至少 3 项可比」的保守比对，一律归「需人工复核」。
   属性表不含引脚排列、热设计、外围元件要求、认证，所以两档都不是可直接替换的结论。
9. **select 范围**：只支持 LDO（固定输出）、贴片电阻、MLCC；需求解析是正则，缺关键信息时报错而不是猜默认值。LDO 的耗散功率阈值 0.5 W 是项目经验值。
10. **BOM 输入**：只支持 CSV（utf-8 / gb18030），不支持 xls/xlsx。THT 标志来自快照，不是实时接口。
11. **官方 API**：未接入（无凭证）。
12. **回放 fixtures**：是 2026-12-27 的实测记录，回放模式只验证程序逻辑，不验证当前市场数据。这些记录含 LCSC 来源数据，**不随仓库分发**，克隆后用 `test_cases/run_all.sh --record` 在本机生成。
13. **没有大模型**：规则引擎做决策；报告文字是模板生成。

## 11. 需要用户决定或操作的事

- 替代费口径：20 元单价的来源，以及优选扩展库是否计费（见限制 3）。
- 币种：是否提供汇率，或确认 3b 价格币种。
- 官方 Open API：是否在 <https://api.jlcpcb.com> 申请（需要用户的 JLCPCB 账号，不保证通过）。
- Nexar：是否接入生命周期来源（需要 Nexar 账号与 API 凭证）。
- 报名立项、建 GitHub 公开仓库：按任务要求本周没有做。
