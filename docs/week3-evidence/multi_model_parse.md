# 多模型验证：自然语言需求解析

- 时间：2026-12-27 12:40:32 UTC+8
- 通道：本机 Magpie 网关（OpenAI 兼容），温度 0
- 运行记录：`/media/body/Shared/比赛/嘉立创EDA/bom-selection-rag-agent/runs/multi-model-20261227-124032`

采用规则：模型值必须在原文里有依据（落地校验），与规则抽取冲突时以原文规则抽取为准。下表的「采用」是合并后的最终约束，与人工标注的期望逐字段比对。

| 需求 | 模型 | 返回模型 | 调用 | 字段匹配 | 不一致字段 | 备注 |
|---|---|---|---|---|---|---|
| 一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO | auto/deepseek-v4.1-flash | group/auto-deepseek-v4-1-flash | L0001 | 6/6 | 无 | llm+rules |
| 一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO | auto/glm-5.3-flash | group/auto-glm-5-3-flash | L0002 | 6/6 | 无 | llm+rules |
| 一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO | auto/minimax-m3.1-flash | group/auto-minimax-m3-1-flash | L0003 | 6/6 | 无 | llm+rules |
| 一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO | auto/qwen3.8-flash | auto/qwen3.8-flash | L0004,L0005 | 6/6 | 无 | rules_only（模型调用失败：HTTPError: HTTP Error 429: Too Many Requests） |
| 帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库 | auto/deepseek-v4.1-flash | group/auto-deepseek-v4-1-flash | L0006 | 6/6 | 无 | llm+rules |
| 帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库 | auto/glm-5.3-flash | group/auto-glm-5-3-flash | L0007 | 6/6 | 无 | llm+rules |
| 帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库 | auto/minimax-m3.1-flash | group/auto-minimax-m3-1-flash | L0008 | 6/6 | 无 | llm+rules |
| 帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库 | auto/qwen3.8-flash | — | — | 0/6 | 解析失败 | 需求中缺少必要信息：输入电压、输出电压、输出电流。未猜测默认值，请补全。需求原文：'帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 S |
| 5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个 | auto/deepseek-v4.1-flash | group/auto-deepseek-v4-1-flash | L0011 | 7/7 | 无 | llm+rules |
| 5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个 | auto/glm-5.3-flash | group/auto-glm-5-3-flash | L0012 | 7/7 | 无 | llm+rules |
| 5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个 | auto/minimax-m3.1-flash | group/auto-minimax-m3-1-flash | L0013 | 7/7 | 无 | llm+rules |
| 5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个 | auto/qwen3.8-flash | — | — | 0/7 | 解析失败 | 需求中缺少必要信息：输入电压、输出电压、输出电流。未猜测默认值，请补全。需求原文：'5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223 |
| 5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先 | auto/deepseek-v4.1-flash | — | — | 1/1 | 无（按预期拒绝，未编造类别） | 无法确定器件类别。目前支持：ldo（需 Vin→Vout 和电流）、resistor、mlcc。需求原文：'5V 降到  |
| 5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先 | auto/glm-5.3-flash | — | — | 1/1 | 无（按预期拒绝，未编造类别） | 无法确定器件类别。目前支持：ldo（需 Vin→Vout 和电流）、resistor、mlcc。需求原文：'5V 降到  |
| 5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先 | auto/minimax-m3.1-flash | — | — | 1/1 | 无（按预期拒绝，未编造类别） | 无法确定器件类别。目前支持：ldo（需 Vin→Vout 和电流）、resistor、mlcc。需求原文：'5V 降到  |
| 5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先 | auto/qwen3.8-flash | — | — | 1/1 | 无（按预期拒绝，未编造类别） | 无法确定器件类别。目前支持：ldo（需 Vin→Vout 和电流）、resistor、mlcc。需求原文：'5V 降到  |
| 10kΩ 0603 1% 的贴片电阻 x2000 | auto/deepseek-v4.1-flash | group/auto-deepseek-v4-1-flash | L0021 | 5/5 | 无 | llm+rules |
| 10kΩ 0603 1% 的贴片电阻 x2000 | auto/glm-5.3-flash | group/auto-glm-5-3-flash | L0022 | 5/5 | 无 | llm+rules |
| 10kΩ 0603 1% 的贴片电阻 x2000 | auto/minimax-m3.1-flash | group/auto-minimax-m3-1-flash | L0023 | 5/5 | 无 | llm+rules |
| 10kΩ 0603 1% 的贴片电阻 x2000 | auto/qwen3.8-flash | auto/qwen3.8-flash | L0024,L0025 | 5/5 | 无 | rules_only（模型调用失败：HTTPError: HTTP Error 429: Too Many Requests） |

全部字段匹配：18 / 20 个（需求 × 模型）组合。
