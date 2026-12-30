# JLCPCB 官方文档摘录（规则 citation 的对账文件）

用途：规则库里每条 `source.kind: official` 的规则都带 `citation` 字段，内容必须是本文件中同一页面小节里的原文摘录。
`bom_agent/rules.py` 的 `validate()` 会逐条核对：citation（空白归一化后）必须是对应 `source.url` 小节里某条摘录的子串，
对不上就报错，`bom-agent doctor` 与 CI 都会失败。

约定：

- 摘录是官方页面的短句，逐字复制，不翻译、不改写；中英文原文，标点保持原样（含弯引号）。
- 每个小节标题是页面 URL；`retrieved` 是抓取阅读日期。页面可能随后更新，核对结论只对该日期有效。
- 只摘录规则依据的那一句。完整内容请读原页面；原文版权归相应发布方所有。
- 抓取方式：直接访问公开页面读取文本，没有登录。表格行的文本是抓取工具拼接的结果，单元格之间没有分隔符（见 FEE-02 的摘录）。

## https://m.jlc.com/portal/q2i38538.html

retrieved: 2026-12-28（2026-12-30 复核，经济型与标准型两句原文均仍在页面）

《基础库和扩展库的区别》精选留言中官方工作人员回复，经济型与标准型正常收费标准（去掉网页中的零宽排版字符）。

> 基础库物料或SMT优选合作器件，无需收取换料费；扩展库物料按 20元/种 收取。

> 标准型：基础库与扩展库物料，均按 8元/种 收取。

## https://www.jlc.com/portal/server_guide_19326.html

retrieved: 2026-12-30

《SMT下单教程》（页面标注「更新时间：2025-04-23 15:08」）「SMT (贴片) 是怎么收费的呢」一节的换料费原文（原文中的不换行空格 U+00A0 按空白归一化处理）。注意：该页正文只有这一句换料费原文，不含「经济型 / 标准型」区分；区分原文见上一小节。

> 扩展库换料费：20元每种物料. 需要焊接一些不太常用的元件,需要加收元件换料的费用. 这些需要人工更换物料,比较费人工

## https://jlcpcb.com/help/article/pcb-assembly-faqs

retrieved: 2026-12-27

> Basic components are those frequently used parts like chip resistors, chip capacitors etc. They have already been loaded on P&P machines and occupy the same feeder, so the operator don't need to keep swapping them in and out, thus there's no labor cost.

> When a part from the Extended Components Library is used, the operator needs to mount the feeders manually, which increases the labor cost, we charge $3 per extended component.

> The advantage of Preferred Extended Parts is that they are exempt from the Feeders Loading fee for Economic PCB assembly.

> The part's assembly type marked with "wave soldering" in our assembly parts library will be assembled manually.

## https://jlcpcb.com/help/article/pcb-assembly-price

retrieved: 2026-12-27

> Prices may vary slightly due to exchange rate fluctuations.

> Feeder Loading$3.07 Extend$1.53 Basic/Extend

> Extended Components Fee: For Economic PCBA orders, an additional labor fee applies to extended components that require extra feeder setup or changeover on pick-and-place machines.

> X-ray inspection is required for components such as BGA, QFN, and other leadless packages whose solder joints are not visible after SMT assembly.

## https://jlcpcb.com/help/article/bill-of-materials-for-pcb-assembly

retrieved: 2026-12-27

> The Bill of Materials (BOM) must contain the information below:

> Footprint - The part package. (e.g. 0402, 0805, SSOP-8)

> Please don't use case distinction to specify your different components, we will turn all the letters into Capital case when using it for production.

## https://jlcpcb.com/help/article/component-matching-guidelines-for-pcba-orders

retrieved: 2026-12-27

> The common reasons include insufficient component stock, non-standard BOM information that prevents accurate recognition, or incomplete BOM details that make it difficult to match suitable components.

> we only process the components that are selected in the customer’s PCBA component matching list.

> For unmatched components, shortfalls, and unselected components are considered not required for processing by default.

## https://jlcpcb.com/help/article/pcba-parts-sourcing-instruction

retrieved: 2026-12-27

> Global sourcing parts: These parts are sourced by JLCPCB from global distributors, offering a wide range of options. (Lead time: 9-15 days)
