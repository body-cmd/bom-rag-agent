# SMT 选型规则库（Markdown + YAML）

本文件是 `bom-agent` 的规则来源。每条规则由一个标题、一段说明和一个 ```yaml 块组成；程序在启动时解析 YAML 块，
`check.type` 决定由哪段代码执行，`check.params` 里的数值（费率、阈值）可直接修改后重算。

每条规则都有 `source`：

- `official`：嘉立创国内公告及 JLCPCB 海外站帮助页，阅读日期见各条来源。
- `measured`：本项目 Week 1 在本机实测得到（见 `docs/week1-data-spike.md`）。
- `user`：用户在任务书中指定的参数，官方来源未核实。
- `heuristic`：项目自行设定的经验阈值，没有官方来源，用户可调。
- `engineering`：物理或算术恒等式，以及项目定义的工程一致性检查。

每条规则还有三类可读性字段，由 `bom_agent/rules.py` 的 `validate()` 强制检查（缺失或对不上即报错，CI 会失败）：

- `citation`（12 条 `official` 规则）：官方页面的逐字短引文。必须是 `rules/excerpts/jlcpcb-official-excerpts.md` 里同一页面小节某条摘录的子串（空白归一化后比较）。
- `examples`（全部 34 条）：`positive` 正例、`negative` 反例、`method` 检查方法（对应的代码位置或数据字段）。
- `numeric_note`（5 条 `heuristic` 规则：STK-02、BOM-02、BOM-04、BOM-05、LDO-04）：数值限定，写明经验来源和不确定性。

三态裁决：每条规则的检查结果是 PASS / FAIL / UNMEASURED 之一（退出码 0 / 1 / 2），缺数据一律 UNMEASURED。
规则编号就是裁决里的 `rule_id`。

生命周期（在产/停产）在接入 Nexar 并核实之前一律输出「无来源，未核实」，不由模型推断（规则 LCY-01）。

---

## 一、基础库 / 扩展库 / 替代费

## LIB-01 基础库优先

基础库元件已装在贴片机上，无需换料人工；扩展库每种需要人工上料。因此同等条件下基础库优先。

```yaml
id: LIB-01
title: 基础库优先
scope: line
severity: info
check:
  type: library
  params:
    base_label: 基础库
    extended_label: 扩展库
rationale: 官方 FAQ 说明基础库元件已装在贴片机上，没有人工成本；使用扩展库元件时操作员需要手工装料，需另收费。
source:
  kind: official
  title: JLCPCB PCB Assembly FAQs，问题 6
  url: https://jlcpcb.com/help/article/pcb-assembly-faqs
  retrieved: 2026-12-27
citation: |
  Basic components are those frequently used parts like chip resistors, chip capacitors etc. They have already been loaded on P&P machines and occupy the same feeder, so the operator don't need to keep swapping them in and out, thus there's no labor cost.
examples:
  positive: "BOM 声明库类型 base，接口 componentLibraryType 也是 base：LIB-01 PASS；BOM 没写库类型列时只记录接口返回的库类型，同样 PASS。"
  negative: "BOM 声明 base，接口返回 expand：LIB-01 FAIL（TC6 M05）；接口库类型字段异常：UNMEASURED。"
  method: "checks.check_line 比较 BOM 可选列「库类型」与 3b 的 componentLibraryType；非法或缺失的接口字段记 UNMEASURED。"
```

## LIB-02 优选扩展库免上料费

优选扩展库（Preferred Extended）在经济型 PCBA 中免上料费。接口字段 `preferredComponentFlag` 为 true 时视为优选扩展库。依据如实标注：海外官网（jlcpcb.com FAQ 问题 7）口径明确；大陆官网未检索到「优选扩展库」免上料费的明文（国内公告以「SMT 优选合作器件」表述免收，两处是否同一口径未核实）。

```yaml
id: LIB-02
title: 优选扩展库在经济型 PCBA 免上料费
scope: line
severity: info
check:
  type: preferred_exempt
  params: {}
rationale: 官方 FAQ 问题 7 说明优选扩展库可免除经济型 PCB 装配的上料费。依据标注：海外官网口径明确，大陆官网未检索到「优选扩展库」明文（国内公告以「SMT 优选合作器件」表述免收，是否同一口径未核实）。标准型 PCBA 的收费不同，见 FEE-02。
source:
  kind: official
  title: JLCPCB PCB Assembly FAQs，问题 7
  url: https://jlcpcb.com/help/article/pcb-assembly-faqs
  retrieved: 2026-12-27
citation: |
  The advantage of Preferred Extended Parts is that they are exempt from the Feeders Loading fee for Economic PCB assembly.
examples:
  positive: "接口 preferredComponentFlag=true 的扩展库件：不计入替代费，报告注明依据官方 FAQ（TC1 含 1 个优选扩展库）。"
  negative: "preferredComponentFlag=false 的扩展库件：计入替代费种类数（TC1/TC3 的非优选扩展库）。"
  method: "pricing.compute_fee 按 FEE-01.preferred_exempt 排除优选件；report.verify 从原始响应重取标记再算一遍并比对。"
```

## FEE-01 替代费（扩展种类 × 单价，可重算）

替代费 = 去重后的「需计费扩展库料号种类数」× 单价。**本工具按经济型口径计价**：国内经济型非优选扩展库按 20 元/种收取换料费，基础库和 SMT 优选合作器件（优选扩展库，见 LIB-02）免收。来源为两处嘉立创官方页面：jlc.com《SMT下单教程》（2025-04-23 更新）载明「扩展库换料费：20元每种物料」；《基础库和扩展库的区别》官方工作人员回复给出经济型与标准型的区分原文（见下方 citation 与 rules/excerpts）。国内标准型基础库和扩展库均为 8 元/种，仅作对照，不参与计价。
报告 JSON 里保存了参与计算的料号清单，`bom-agent report --verify` 会独立重算并比对。

```yaml
id: FEE-01
title: 替代费 = 扩展库料号种类 × 单价（经济型口径）
scope: global
severity: info
check:
  type: fee_model
  params:
    per_extended: 20
    currency: CNY
    preferred_exempt: true
    count_by: distinct_ccode
rationale: 采用嘉立创国内经济型正常收费标准（经济型口径）。来源为 jlc.com《SMT下单教程》（2025-04-23 更新，原文「扩展库换料费 20元每种物料」）与《基础库和扩展库的区别》官方工作人员回复（经济型扩展库 20 元/种、基础库与 SMT 优选合作器件免收；标准型两类均 8 元/种）。海外站经济型 3.07 美元/种仅作对照（FEE-02），不参与合计。
source:
  kind: official
  title: 嘉立创《基础库和扩展库的区别》官方工作人员回复（经济型/标准型收费标准），另见《SMT下单教程》2025-04-23
  url: https://m.jlc.com/portal/q2i38538.html
  retrieved: 2026-12-30
citation: |
  基础库物料或SMT优选合作器件，无需收取换料费；扩展库物料按 20元/种 收取。
examples:
  positive: "2 种非优选扩展库件 × 20 元 = 40 元，报告与独立重算一致（TC3）。"
  negative: "篡改 report.json 的换料费总额，或对同一 C 码重复计费，verify 重算不一致，退出码 1。"
  method: "pricing.compute_fee 按去重 C 码计数；verify 从原始响应重取库类型和优选标记，核对计费清单与总额。"
```

## FEE-02 官方公布费率对照（不进入合计）

jlcpcb.com 价格页公布的上料费是美元：经济型 PCBA 每种扩展库 3.07 美元；标准型 PCBA 每种基础库或扩展库 1.53 美元。仅作对照。

```yaml
id: FEE-02
title: 官方公布费率对照
scope: global
severity: info
check:
  type: reference
  params:
    economic_extended_usd: 3.07
    standard_any_usd: 1.53
rationale: 价格页数值可能随汇率浮动（页面注明 Prices may vary slightly due to exchange rate fluctuations）。本规则只用于提示与 FEE-01 的差异。
source:
  kind: official
  title: JLCPCB PCB Assembly Cost 价格页
  url: https://jlcpcb.com/help/article/pcb-assembly-price
  retrieved: 2026-12-27
citation: |
  Feeder Loading$3.07 Extend$1.53 Basic/Extend
examples:
  positive: "报告在替代费旁并列官方美元费率（经济型扩展库 3.07 美元，标准型 1.53 美元），不进入合计。"
  negative: "把官方美元费率按某个汇率折成人民币后与替代费相加：本工具不做（PRC-02）。"
  method: "参考类规则，只在说明文字中引用；citation 与 rules/excerpts 对账。FAQ 写的是 3 美元，价格页写 3.07 美元，以价格页为准。"
```

---

## 二、封装与型号匹配

## PKG-01 BOM 封装与库内封装一致

BOM 的 Footprint 列与接口返回的封装规范化后（去括号尺寸、去空白、转大写）不互相包含时，提示需要人工核对。

```yaml
id: PKG-01
title: BOM 封装与库内封装一致性
scope: line
severity: warn
check:
  type: package_match
  params: {}
rationale: 官方 BOM 说明 Footprint 列填写元件封装；匹配系统依据 BOM 信息识别元件，信息不一致会导致匹配失败或选错。
source:
  kind: official
  title: Bill of Materials (BOM) File for PCB Assembly；Component Matching Guidelines
  url: https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly
  retrieved: 2026-12-27
citation: |
  Footprint - The part package. (e.g. 0402, 0805, SSOP-8)
examples:
  positive: "BOM 封装 0603，库内封装 0603：PKG-01 PASS。"
  negative: "BOM 写 0805、库内 0603：FAIL（TC6 M01）；BOM 没填封装：UNMEASURED。"
  method: "util.norm_package 去括号尺寸、空白并转大写后，判断两者是否互相包含。"
```

## PKG-02 插件件需手工或波峰焊

快照的 `assembly_process` 为 THT 的元件，官方 FAQ 说明标注波峰焊的元件会手工装配，另收人工费和每焊点费。

```yaml
id: PKG-02
title: 插件件（THT）按手工焊处理
scope: line
severity: warn
check:
  type: tht_manual
  params:
    field: assembly_process
    value: THT
rationale: FAQ 问题 2：库中标注为波峰焊的元件手工装配，成本为 3.5 美元人工费加每焊点费用，工期在 SMT 基础上加 1 天。THT 标志取自快照，实时接口没有该字段。
source:
  kind: official
  title: JLCPCB PCB Assembly FAQs，问题 2
  url: https://jlcpcb.com/help/article/pcb-assembly-faqs
  retrieved: 2026-12-27
citation: |
  The part's assembly type marked with "wave soldering" in our assembly parts library will be assembled manually.
examples:
  positive: "快照 assembly_process 不是 THT：没有提示。"
  negative: "快照标注 THT：给出手工装配提示，记为咨询性（非门控）FAIL。"
  method: "读取快照字段 assembly_process；实时接口没有该字段，报告注明标志来自快照、未经实时核实。"
```

## PKG-03 无引脚封装需 X-ray 检查

BGA、QFN 等焊点在贴装后不可见的封装需要 X-ray 检查，另收费。封装名匹配列表是本项目对「无引脚封装」的近似。

```yaml
id: PKG-03
title: BGA/QFN 类封装需 X-ray 检查
scope: line
severity: info
check:
  type: xray_pkg
  params:
    patterns: [BGA, QFN, DFN, LGA, WLCSP]
rationale: 价格页说明 BGA、QFN 以及其他焊点不可见的无引脚封装需要 X-ray 检查。封装名匹配列表为本项目近似，可能漏判或误判。
source:
  kind: official
  title: JLCPCB PCB Assembly Cost 价格页，X-ray Inspection Fee 说明
  url: https://jlcpcb.com/help/article/pcb-assembly-price
  retrieved: 2026-12-27
citation: |
  X-ray inspection is required for components such as BGA, QFN, and other leadless packages whose solder joints are not visible after SMT assembly.
examples:
  positive: "封装 SOT-23：没有 X-ray 提示。"
  negative: "封装名含 QFN、BGA、DFN、LGA、WLCSP 之一：提示需 X-ray 检查（本工具不计价）。"
  method: "把封装名转大写后做子串匹配；匹配列表是对「无引脚封装」的近似，可能漏判或误判。"
```

## MAT-01 型号或值与 C 码一致

BOM 的型号/值与实时接口返回的型号或参数不一致时，提示可能填错了 C 码。通用值（如 100nF、10k）与实时属性比对；具体型号与实时型号比对。

```yaml
id: MAT-01
title: BOM 型号/值与 C 码一致性
scope: line
severity: warn
check:
  type: model_match
  params: {}
rationale: 官方匹配说明指出 BOM 信息不规范会导致无法准确识别；C 码与描述不符是常见错误。本规则只检测文字与参数是否互相吻合，不判断电气等价。
source:
  kind: official
  title: Component Matching Guidelines for PCBA Orders
  url: https://jlcpcb.com/help/article/component-matching-guidelines-for-pcba-orders
  retrieved: 2026-12-27
citation: |
  The common reasons include insufficient component stock, non-standard BOM information that prevents accurate recognition, or incomplete BOM details that make it difficult to match suitable components.
examples:
  positive: "BOM 值 10kΩ，C 码属性 Resistance=10kΩ：PASS。"
  negative: "BOM 值 10kΩ，C 码属性 Resistance=1kΩ：FAIL（TC6 M08）；BOM 值在该类目没有可比属性：咨询性 UNMEASURED。"
  method: "先比型号（互相包含且长度不少于 4）；否则把 BOM 值按 Ω、F、Hz 解析，与实时属性的数值比较。只比文字与参数是否吻合，不判断电气等价。"
```

---

## 三、库存

## STK-01 装配库存不低于需求量

可贴性只看 JLCPCB 装配库存（3b 的 stockCount）。需求量 = 每板数量 × 板数。装配库存小于需求量时判为库存不足，为 0 时判为缺货。

```yaml
id: STK-01
title: 装配库存 >= 需求量
scope: line
severity: block
check:
  type: stock_min
  params: {}
rationale: Week 1 实测同一料号 LCSC 零售库存与 JLCPCB 装配库存是两个池，数量差几倍到几百倍；官方匹配说明表明库存不足的位号不会自动匹配。
source:
  kind: measured
  title: Week 1 数据核查 §2、§3.3
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "装配库存不小于该 C 码的累计需求量：STK-01 PASS。"
  negative: "库存为 0 或小于需求：FAIL（TC6 M02、M03）；接口失败或没有响应记录：UNMEASURED（TC6 M07），不能用快照库存顶替。"
  method: "checks.check_line 只看 3b 的 stockCount，需求量为同一 C 码各行数量之和乘板数；零售库存不参与。"
```

## STK-02 库存余量系数

装配库存虽然够用，但小于需求量的若干倍时提示余量偏低。倍数是本项目经验值。

```yaml
id: STK-02
title: 库存余量系数
scope: line
severity: warn
check:
  type: stock_margin
  params:
    factor: 10
rationale: 库存是实时变化的快照；订单提交到匹配之间库存可能下降。系数 10 是项目经验阈值，没有官方依据。
source:
  kind: heuristic
  title: 项目自设阈值（可调）
  url: rules/smt-rules.md
  retrieved: 2026-12-27
examples:
  positive: "库存不小于需求的 10 倍：咨询性 PASS。"
  negative: "库存够用但小于需求的 10 倍：提示余量偏低，咨询性 FAIL，不改变可贴性与退出码。"
  method: "比较 stockCount 与 需求量 × factor，factor 在 check.params 里，可改。"
numeric_note: "数值限定：10 倍。来源：项目经验值，没有官方依据，也没有用历史订单数据标定。不确定性：库存波动快慢因料号而异，10 倍对热门料号可能偏松、对长尾料号可能偏紧；只作咨询提示，不影响可贴性与退出码。可在 check.params.factor 修改。"
```

## STK-03 库中未找到该 C 码

3b 接口按 C 码查询，没有返回该编码的记录时判为「未找到」。未找到的元件不会进入装配匹配。

```yaml
id: STK-03
title: 装配库未找到该 C 码
scope: line
severity: block
check:
  type: not_found
  params: {}
rationale: 官方匹配说明：只处理匹配列表中被选中的元件；匹配不到的元件默认不装配。未找到也可能是接口临时异常，实时源失败时判为「未核实」而不是「未找到」。
source:
  kind: official
  title: Component Matching Guidelines for PCBA Orders
  url: https://jlcpcb.com/help/article/component-matching-guidelines-for-pcba-orders
  retrieved: 2026-12-27
citation: |
  we only process the components that are selected in the customer’s PCBA component matching list.
examples:
  positive: "接口正常返回且列表中有该 C 码条目：不触发。"
  negative: "接口正常返回、列表里没有该 C 码：FAIL（TC6 M06）；接口失败不算未找到，记为 STK-01 UNMEASURED。"
  method: "live.assembly 在响应的 componentPageInfo.list 里按 componentCode 精确查找。"
```

## STK-04 缺货后的官方途径

缺货或库存不足时，官方提供预订购（到货后才能用）、全球采购（官方写明周期 9-15 天）、寄售等途径。本工具只列出途径，不下单。

```yaml
id: STK-04
title: 缺货时的官方途径（仅提示，不下单）
scope: line
severity: info
check:
  type: shortage_options
  params:
    global_sourcing_days: "9-15"
rationale: PCBA Parts Sourcing Instruction 列出 JLCPCB 库存件、全球采购件、预订购件、寄售件和新品申请；预订购件到货入库后才可用于装配订单。
source:
  kind: official
  title: PCBA Parts Sourcing Instruction
  url: https://jlcpcb.com/help/article/pcba-parts-sourcing-instruction
  retrieved: 2026-12-27
citation: |
  Global sourcing parts: These parts are sourced by JLCPCB from global distributors, offering a wide range of options. (Lead time: 9-15 days)
examples:
  positive: "缺货或库存不足的行：提示预订购、全球采购（官方写明 9-15 天）、寄售，不下单。"
  negative: "任何下单、加购物车、登录动作：不允许（只读契约，运行时端点白名单拦截，见 DOC-READONLY）。"
  method: "checks.check_line 在缺货/库存不足/未找到时追加 info finding；文字固定，不调用任何接口。"
```

## STK-05 两个库存池不混用

wmsc.lcsc.com 返回 LCSC 零售库存，jlcpcb.com 接口返回 JLCPCB 装配库存。零售库存只作参考展示，永不参与可贴性判断。

```yaml
id: STK-05
title: 零售库存与装配库存隔离
scope: line
severity: info
check:
  type: pool_separation
  params: {}
rationale: Week 1 实测同一料号的零售库存与装配库存相差约 4 倍到数百倍（C14663 约 3 个数量级，C8734 约 3 个数量级）。
source:
  kind: measured
  title: Week 1 数据核查 §3.3 两个库存池对比
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "零售库存不足但装配库存充足：以装配库存为准，可贴。"
  negative: "零售库存充足但装配库存不足：仍判库存不足，并提示零售库存不能用于 SMT 贴片。"
  method: "3a 的 stockNumber 只出现在 STK-05 的提示和报告的零售库存列，不进入 STK-01 的判断。"
```

---

## 四、价格分档

## PRC-01 阶梯价按累计数量取档

同一 C 码在 BOM 中出现多行时，累计数量决定所在价格档。每行小计 = 该行数量 × 该 C 码累计数量所在档的单价。

```yaml
id: PRC-01
title: 阶梯价按同一 C 码的累计数量取档
scope: line
severity: info
check:
  type: price_tier
  params:
    aggregate_by: ccode
rationale: 3b 接口返回 componentPrices（起止数量 + 单价）。按累计数量取档是本工具的口径，实际下单价格以嘉立创下单页为准。
source:
  kind: measured
  title: jlcpcb.com selectSmtComponentList/v2 返回的 componentPrices（Week 1 实测）
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "累计需求 10：取起止数量包含 10 的价格档（合成夹具中为 10-99 档，单价 0.0080）。"
  negative: "componentPrices 为空：UNMEASURED（TC6 M04），不用快照价格补。"
  method: "pricing.pick_tier 按同一 C 码累计数量取档；report.verify 与 manifest 第 2 步从原始响应字段回溯单价。"
```

## PRC-02 币种分开列示，不求和

海外站 jlcpcb.com 路 3b 的 JSON 响应无币种字段，本工具物料价按 USD 列示；**币种未获官方明文确认**（接口没有币种字段，USD 是本工具的设定，不是官方确认）。替代费是人民币，默认分币种列示，不换算、不相加。

```yaml
id: PRC-02
title: 物料价（USD，币种未获官方明文确认）与替代费（CNY）分币种列示
scope: global
severity: info
check:
  type: currency_note
  params:
    materials_currency_label: USD（币种未获官方明文确认，接口无币种字段）
rationale: 3b 物料价按 USD 列示，币种未获官方明文确认。汇率没有可靠来源。需要折算时由用户通过 --fx 传入汇率，报告会标注为用户提供。
source:
  kind: measured
  title: Week 1 实测：C25804 在 3b 与 3a 的首档价一致，3b 响应无币种字段
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "物料价（USD）与替代费（CNY）分列展示，并带「币种未获官方明文确认」注脚。"
  negative: "把两者相加：本工具不做；只有用户用 --fx 给出汇率时才折合，并标注为用户提供。"
  method: "audit.run_audit 汇总时分币种；3b 响应没有币种字段，USD 为本工具设定并带未获官方明文确认注脚。"
```

---

## 五、快照

## SNP-01 快照只用于检索，并标明日期

快照可离线关键词与参数检索，但库存和价格以路 3 实测为准。报告里写明快照日期。

```yaml
id: SNP-01
title: 快照仅作检索层，库存价格以实时为准
scope: global
severity: info
check:
  type: snapshot_role
  params: {}
rationale: Week 1 实测快照里 C25804 的库存与实时装配库存不同（同一量级，相差约 1.7 倍），被动件价格相差约 3.4 到 3.7 倍。
source:
  kind: measured
  title: Week 1 数据核查 §3.2
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "快照用来检索候选与补充属性、THT 标志。"
  negative: "把快照库存或价格当作可贴性或计价依据：不允许；实时源失败时记 UNMEASURED。"
  method: "audit 与 select 的库存、价格只读 3b 记录；快照字段只写入 snapshot 子对象并注明仅供参考。"
```

## SNP-02 快照逐条记录陈旧提示

快照里每条记录有各自的抓取时间。距今超过阈值天数的记录，其属性、库存、价格都可能已变化。

```yaml
id: SNP-02
title: 快照逐条记录陈旧提示
scope: line
severity: info
check:
  type: snapshot_age
  params:
    max_age_days: 30
rationale: Week 1 实测快照有货记录中 76% 比快照时间早 60 到 120 天。阈值 30 天为项目设定。
source:
  kind: measured
  title: Week 1 数据核查 §3.2
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "快照该行抓取时间在 30 天内：没有提示。"
  negative: "超过 30 天：给出陈旧提示（信息项）。"
  method: "checks.check_line 比较 fetched_at 与当前时间，阈值 max_age_days 在 check.params。"
```

## SNP-03 快照与实时冲突以实时为准

快照与实时接口在基础/扩展、优选标记、封装上不一致时，以实时为准，并在报告里记录冲突。

```yaml
id: SNP-03
title: 快照与实时冲突，以实时为准
scope: line
severity: warn
check:
  type: snapshot_conflict
  params: {}
rationale: 快照可能陈旧；实时接口是 JLCPCB 当前装配库口径。
source:
  kind: measured
  title: Week 1 数据核查 §3.2
  url: docs/week1-data-spike.md
  retrieved: 2026-12-27
examples:
  positive: "快照与实时的库类型、优选标记、封装一致：咨询性 PASS。"
  negative: "任一项不一致：咨询性 FAIL，报告以实时为准。"
  method: "checks.check_line 逐项比较快照行与 3b 返回值。"
```

---

## 六、BOM 解析与清洗

## BOM-01 必需列

BOM 必须能识别出位号（Designator）、型号或值（Comment）、封装（Footprint）。C 码列可选，缺失时尝试按型号在快照中精确匹配。

```yaml
id: BOM-01
title: BOM 必需列
scope: bom
severity: block
check:
  type: bom_columns
  params:
    required_any: [designator, ccode]
    recommended: [model, footprint, qty]
rationale: 官方 BOM 说明必须包含 Comment、Designator、Footprint 三列。
source:
  kind: official
  title: Bill of Materials (BOM) File for PCB Assembly
  url: https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly
  retrieved: 2026-12-27
citation: |
  The Bill of Materials (BOM) must contain the information below:
examples:
  positive: "表头含 Designator 或 LCSC Part #：解析通过。"
  negative: "表头两者都没有：退出码 65（输入错误，不是裁决）；字段数多于表头的行：该行 FAIL（TC6 M10）。官方要求 Comment、Designator、Footprint 三列，本工具对 C 码驱动的审计放宽为任一列。"
  method: "bomparse.parse_bom 按别名表识别表头；字段数多于表头的行拒绝而不猜测合并。"
```

## BOM-02 非法字符清洗

移除控制字符、零宽字符和 BOM 标记，把不间断空格换成普通空格，并在该行记录清洗说明。清洗不改变可见内容。

```yaml
id: BOM-02
title: 非法字符清洗
scope: bom
severity: info
check:
  type: clean_chars
  params: {}
rationale: 控制字符会破坏 CSV 与匹配。本规则是工程防御，只做不改变语义的清洗。
source:
  kind: heuristic
  title: 项目清洗策略
  url: rules/smt-rules.md
  retrieved: 2026-12-27
examples:
  positive: "单元格含 BEL（U+0007）等控制字符：清除并在清洗说明里记录原值（TC1 第 12 行）。"
  negative: "正常文本：不改动。"
  method: "bomparse._clean_text 移除控制字符与零宽字符，把 NBSP 换成空格；只做不改变语义的清洗。"
numeric_note: "数值限定：清除 U+0000 至 U+0008、U+000B、U+000C、U+000E 至 U+001F、U+007F 与零宽字符 U+200B 至 U+200F、U+2060、U+FEFF。来源：项目在 TC1 样例中遇到的 BEL 控制字符，加上 CSV 常见脏数据。不确定性：清单不是穷举，别的不可见字符不会被清除，会表现为型号或位号不匹配。"
```

## BOM-03 位号大写与重复

位号统一转大写（官方生产时会把字母全部转为大写），并检查跨行重复位号。

```yaml
id: BOM-03
title: 位号大写与重复检查
scope: bom
severity: warn
check:
  type: designators
  params: {}
rationale: 官方 BOM 说明：生产时所有字母会转为大写，不要靠大小写区分不同元件。
source:
  kind: official
  title: Bill of Materials (BOM) File for PCB Assembly
  url: https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly
  retrieved: 2026-12-27
citation: |
  Please don't use case distinction to specify your different components, we will turn all the letters into Capital case when using it for production.
examples:
  positive: "位号 r1 转为 R1；范围 R1-R4 展开成 4 个位号。"
  negative: "同一位号出现在两行：在清洗说明里提示重复，不自动删除。"
  method: "bomparse._expand_designators 转大写并展开范围；all_designators 记录首次出现的行号。"
```

## BOM-04 数量缺失或与位号数不符

数量缺失但有位号时，按位号个数推断并标注；数量与位号个数不一致时警告；数量无法解析且没有位号时，该行判为无效。

```yaml
id: BOM-04
title: 数量缺失与一致性
scope: bom
severity: warn
check:
  type: qty_rules
  params: {}
rationale: 数量是价格分档和库存判断的输入，推断只在位号可数时进行，且一律在清洗说明中标出。
source:
  kind: heuristic
  title: 项目清洗策略
  url: rules/smt-rules.md
  retrieved: 2026-12-27
examples:
  positive: "数量列缺失、位号有 3 个：数量推断为 3，并在清洗说明里标出请人工确认。"
  negative: "数量为 2.5、0 或 abc：忽略并说明；既没有数量也没有位号：该行无效。"
  method: "bomparse._parse_row：数量必须是正整数，推断只在位号可数时进行。"
numeric_note: "数值限定：数量必须是正整数；数量缺失时按位号个数推断。来源：BOM 文件的通行写法，没有官方数值依据。不确定性：位号个数不等于装配数量的情形（如同一位号多件、DNP 标记）无法识别，所以推断结果一律标注请人工确认。"
```

## BOM-05 C 码格式、缺失与按型号匹配

C 码必须形如 C 加 2 到 10 位数字。缺失或非法时，若有型号，则在快照中按型号精确匹配；唯一命中的结果仅作为待人工确认的建议，不自动当作确认的 C 码用于定价。

```yaml
id: BOM-05
title: C 码格式与按型号补全
scope: bom
severity: warn
check:
  type: ccode_rules
  params:
    pattern: "^C[0-9]{2,10}$"
rationale: 型号相同的元件在库里可能有多个 C 码（不同品牌、封装），不能自动选定。
source:
  kind: heuristic
  title: 项目清洗策略
  url: rules/smt-rules.md
  retrieved: 2026-12-27
examples:
  positive: "c25804 规范为 C25804；纯数字 25804 补 C 前缀并提示人工确认。"
  negative: "CXYZ（TC6 M09）和 C99900010001（11 位数字）均不符合 C 加 2 到 10 位数字的格式。有型号时忽略非法编号并记 BOM-05 UNMEASURED。"
  method: "bomparse._parse_row 用 ^C[0-9]{2,10}$ 匹配；没有 C 码时按型号在快照精确查找，只作线索，不自动采用。"
numeric_note: "数值限定：C 码为 C 加 2 到 10 位数字。来源：项目清洗策略。2026-12-27 本地 jlcparts 快照中，编号的数字部分为 4 至 10 位，其中 10 位占约 3.6%（235,453/6,511,372）。2026-12-28 在官方开源 H610 示例中也确认了 10 位 C 码。不确定性：位数范围是经验限定，10 位编号是否全部可用于装配仍须以实时接口为准。"
```

---

## 七、替代件与生命周期

## ALT-01 替代件分两档，参数相同不等于可直接替换

「建议验证」：同类目、同封装，关键参数经核对一致或更优，仍须核对数据手册（引脚排列、焊盘、温度特性、认证、外围电路要求）。
「需人工复核」：有关键参数缺失、类目没有登记关键参数、或封装写法不同。两档都不是可直接替换的结论。

```yaml
id: ALT-01
title: 替代件分档（建议验证 / 需人工复核）
scope: alt
severity: warn
check:
  type: alt_tiers
  params:
    tier_verify: 建议验证
    tier_review: 需人工复核
    max_live_verify: 6
rationale: 属性表只覆盖部分参数，不包含引脚排列、热设计、外围元件要求和品牌认证。
source:
  kind: engineering
  title: 属性比对的覆盖范围限制
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "封装相同、关键参数满足：建议验证。"
  negative: "封装不同或参数缺失：需人工复核；任何档位都不是「可直接替换」。"
  method: "alts.find_alternatives 与 categories.compare_alternative 比对属性；档位只有两档，每个候选带固定警示语。"
```

## LCY-01 生命周期未核实

在接入 Nexar 并核实通过之前，任何元件的生命周期（在产、停产、不推荐新设计）一律写「无来源，未核实」，不由模型推断。

```yaml
id: LCY-01
title: 生命周期列
scope: global
severity: info
check:
  type: lifecycle
  params:
    text: 无来源，未核实
rationale: 快照和 3a/3b 接口都没有可核实的生命周期字段。
source:
  kind: user
  title: Week 2 任务书硬性约束
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "每行与全局都输出「无来源，未核实」。"
  negative: "代码或模型推断在产或停产：不允许；BOM 备注声称停产时，行级 LCY-01 记 UNMEASURED（门控），整份 BOM 的全局 LCY-01 是永久 UNMEASURED、不计入退出码。"
  method: "audit 写入固定文字；commentary.asserts_lifecycle 丢弃含生命周期断言的模型段落。"
```

---

## 八、LDO 选型约束

## LDO-01 压差余量

输入电压减输出电压必须不小于压差（Voltage Dropout 属性的首个电压值）。属性写明压差是在某一负载电流下的值：测试电流不低于需求电流时可判定，低于需求电流时判为「未核实」。

```yaml
id: LDO-01
title: 压差余量
scope: select
severity: block
check:
  type: ldo_dropout
  params: {}
rationale: 线性稳压器在输入与输出之差小于压差时不能稳压。属性字段名取自 jlcparts/JLCPCB 属性原文，数值未与数据手册逐一核对。
source:
  kind: engineering
  title: 线性稳压器的压差定义；属性值来自 3b 接口 attributes
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "Vin−Vout 不小于压差属性：通过。"
  negative: "Vin−Vout 小于压差：不通过，淘汰候选；压差测试电流低于需求电流：UNMEASURED。"
  method: "categories.check_ldo 解析 Voltage Dropout 属性（含 @测试电流）。"
```

## LDO-02 最大输入电压

属性「Voltage - Supply」按字段名原样解读为可承受的输入电压上限，应不小于需求输入电压。该字段的精确定义没有在官方文档中核实。

```yaml
id: LDO-02
title: 输入电压上限
scope: select
severity: block
check:
  type: ldo_vin_max
  params: {}
rationale: 字段含义未核实，所以结论标注为「按字段名解读」，最终以数据手册为准。
source:
  kind: engineering
  title: 属性字段 Voltage - Supply（来自 3b 接口 attributes）
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "需求输入电压不超过 Voltage - Supply 属性：通过。"
  negative: "超过属性值：不通过；属性缺失：UNMEASURED。该字段的精确定义未经官方文档核实，按字段名解读。"
  method: "categories.check_ldo 比较需求 Vin 与属性数值。"
```

## LDO-03 输出电流

属性「Output Current」应不小于需求电流。

```yaml
id: LDO-03
title: 输出电流能力
scope: select
severity: block
check:
  type: ldo_iout
  params: {}
rationale: 额定输出电流小于负载电流时不能满足需求。额定值不含热降额，见 LDO-04。
source:
  kind: engineering
  title: 属性字段 Output Current（来自 3b 接口 attributes）
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "Output Current 属性不小于需求电流：通过。"
  negative: "小于需求电流：不通过；属性缺失：UNMEASURED。"
  method: "categories.check_ldo 比较属性与需求电流，额定值不含热降额。"
```

## LDO-04 耗散功率

线性稳压器耗散功率 P = (Vin - Vout) × Iout。超过阈值时提示需要人工做热设计复核。阈值是项目经验值，封装的热阻没有核实。

```yaml
id: LDO-04
title: 耗散功率提示
scope: select
severity: warn
check:
  type: ldo_power
  params:
    warn_watts: 0.5
rationale: P = (Vin - Vout) × Iout 是恒等式；0.5 W 阈值是项目经验值，不同封装、铜箔面积下的允许耗散不同，需查数据手册。
source:
  kind: heuristic
  title: 公式为工程恒等式，阈值为项目自设
  url: rules/smt-rules.md
  retrieved: 2026-12-27
examples:
  positive: "(Vin−Vout)×Iout 不超过 0.5 W：通过。"
  negative: "超过 0.5 W：提示需要人工热设计复核，记为 UNMEASURED（咨询，不计入退出码）。"
  method: "categories.check_ldo 计算 P=(Vin−Vout)×Iout；阈值取自 check.params.warn_watts。"
numeric_note: "数值限定：0.5 W。来源：项目经验阈值，用于提示小封装线性稳压器的发热风险，没有对任何具体封装做热阻标定。不确定性：允许耗散随封装、铜箔面积、环境温度差异很大，可能相差数倍；超过阈值只表示需要查数据手册，不代表不可用。可在 check.params.warn_watts 修改。"
```

---

## 九、排序

## RNK-01 带引用的排序策略

候选先过硬约束，再按下列顺序比较：基础库优先；优选扩展库其次；封装与需求一致优先；装配库存满足 STK-02 余量；替代费（CNY）低者优先；单价（USD，币种未获官方明文确认）低者优先；最后按装配库存降序。
替代件（ALT-01）在以上顺序之前先按档位排序：建议验证先于需人工复核。替代费与物料价币种不同，不求和，分别比较。每个排序因子在报告里都附证据编号。

```yaml
id: RNK-01
title: 排序策略（带引用）
scope: select
severity: info
check:
  type: rank_policy
  params:
    order: [library_base_first, preferred_first, package_exact_first, stock_margin_ok, fee_cny_low, unit_price_low, stock_high]
rationale: 用户要求基础库优先；替代费与物料价币种不同，不求和，所以分别比较。
source:
  kind: user
  title: Week 2 任务书（基础库优先）与 FEE-01、PRC-02
  url: docs/week2-mvp.md
  retrieved: 2026-12-27
examples:
  positive: "候选按基础库、优选扩展库、封装一致、库存余量、替代费、单价、库存的顺序排序，每个因子带证据编号。"
  negative: "没有任何候选通过硬约束与实时核实：RNK-01 FAIL，并说明没有放宽约束。"
  method: "select.run_select 的排序键与 check.params.order 一致，报告逐因子列出依据。"
```

---

## 十、BOM 与贴片坐标（CPL / PnP）

仅在审计指定 `--cpl` 时执行。按位号核对，层信息只统计非空行，不检查坐标、角度或单位。
以下是项目的工程检查，不能代替装配工艺确认。

## CPL-01 BOM 有、CPL 缺

```yaml
id: CPL-01
title: 检查 CPL 遗漏位号
scope: bom
severity: block
check:
  type: missing_in_cpl
rationale: BOM 中待贴装的器件缺少坐标记录，可能漏贴。
source:
  kind: engineering
  title: 项目工程检查（BOM 与贴片位号差集）
  url: bom_agent/cplcheck.py
  retrieved: 2026-12-30
examples:
  positive: "BOM 中 R1、R2 在 CPL 均有记录，PASS。"
  negative: "BOM 中 R5 在 CPL 中缺失，FAIL。"
  method: "check_cpl 对有效 BOM 行的位号去重，排除跳过项和仅标为 DNP 的位号，再减去 CPL 贴装位号集合。"
```

## CPL-02 CPL 有、BOM 缺

```yaml
id: CPL-02
title: 检查缺少 BOM 对应项的贴装位号
scope: bom
severity: block
check:
  type: missing_in_bom
rationale: 贴片坐标中多出的位号可能导致多贴或无法确定物料。
source:
  kind: engineering
  title: 项目工程检查（贴片位号与 BOM 差集）
  url: bom_agent/cplcheck.py
  retrieved: 2026-12-30
examples:
  positive: "CPL 多出 MH1、TP1、FID1、MTG_1 或工程关闭 Add into BOM 的 H1，跳过这些位号。"
  negative: "CPL 多出 R99 或 TPA3116，FAIL。"
  method: "check_cpl 排除工程中关闭纳入 BOM 的位号及完整匹配 MH、TP、FID、MTG 加可选数字后缀的位号，再计算 CPL 与 BOM 的差集。"
```

## CPL-03 CPL 重复位号

```yaml
id: CPL-03
title: 检查 CPL 贴装位号唯一性
scope: bom
severity: block
check:
  type: duplicate_cpl_designator
rationale: 同一位号出现多次，无法唯一确定贴装记录。
source:
  kind: engineering
  title: 项目工程检查（贴装位号唯一性）
  url: bom_agent/cplcheck.py
  retrieved: 2026-12-30
examples:
  positive: "R1、R2 各出现一次，PASS。"
  negative: "r1 和 R1 分别出现在两条贴装记录中，FAIL。"
  method: "check_cpl 对清理、转大写并展开范围后的贴装位号计数，列出参与比对且出现多次的位号。"
```

## CPL-04 CPL 不贴装标记（DNP）

```yaml
id: CPL-04
title: 提示核对 CPL 中的 DNP 行
scope: bom
severity: info
check:
  type: cpl_dnp
rationale: 无法仅凭标记确认装配变体。DNP 行不参与双向差集，单独提醒复核，不计入退出码。
source:
  kind: engineering
  title: 项目工程检查（显式装配标记）
  url: bom_agent/cplparse.py
  retrieved: 2026-12-30
examples:
  positive: "型号为 DNP123 且没有不贴装标记，照常比对。"
  negative: "Populate 为 no 或备注含独立单词 DNP，报告 DNP 行数并记为非门控 UNMEASURED。"
  method: "parse_cpl 按列名区分 DNP 的肯定值和 Populate 的否定值，或在备注、型号中匹配独立的 DNP 或 do not populate。"
```
