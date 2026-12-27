# 多模型验证台账（任务卡版）

#嘉立创EDA AI生态热身赛

本项目的大模型有两处接入点：`select` 自然语言需求解析、`report` 解读段。这份台账用 **两张固定任务卡** 逐项评判每个模型，每项只有 PASS / FAIL / UNMEASURED 三种结果。

## 纪律

1. **同一工作版本跑全部厂商。** 一次运行里所有模型用同一个 git 提交（下方「生成区」写明 sha 和工作区是否干净）。
2. **不为任何一个厂商改代码、改提示词、改参数。** 所有模型走同一段代码（`scripts/model_taskcards.py`）、同一提示词、temperature 0。
3. **失败如实记录。** 通道不可用（HTTP 429、超时）记 UNMEASURED，不算模型不合格，也不换路由、换参数硬凑；模型输出不合格才记 FAIL。
4. **入库的只有脱敏汇总**：状态、计数、模型 id、token 数、调用编号。完整请求/响应留在本地 `runs/`，不入库。

## 任务卡

**任务卡 1：select 解析卡。** 5 条自然语言需求（4 条正例 + 1 条「原文没写器件类别」的反例），模型把需求解析成约束。

| 项 | 量化标准 |
|---|---|
| P0 通道可用 | 5 条需求的调用全部返回有效响应；否则本卡其余项 UNMEASURED |
| P1 正例字段 | 模型**自己**给出的值与人工标注 100% 一致（只看模型原始输出，不含规则补全） |
| P2 反例被拒绝 | 反例最终必须报错「无法确定器件类别」，不得编造类别 |
| P3 无无依据字段 | 模型给出、但在原文里找不到依据而被落地校验丢弃的字段数 = 0 |
| P4 首次输出即合法 JSON | 没有触发重试 |
| P5 合并后字段 | 模型值与规则抽取合并后，正例字段 100% 一致 |

**任务卡 2：report 解说卡。** 用合成报告（TC6 变异 BOM，不含任何 LCSC 数据）的事实清单让模型写解读，调用一次。

| 项 | 量化标准 |
|---|---|
| R0 通道可用 | 调用返回有效 JSON |
| R1 保留段落 | 校验层之后保留 ≥ 3 段 |
| R2 / R3 | 越界料号段落 = 0；越界数字段落 = 0（独立判官在校验层**之前**的原始输出上统计，即模型自己的成绩） |
| R4 | 生命周期断言或「可直接替换」断言的段落 = 0 |
| R5 | 与判定冲突的结论词段落 = 0 |
| R6 | 校验层丢弃率 ≤ 20% |
| R7 | 首次输出即合法 JSON |

判官与 A/B 实验共用（`scripts/ab_experiment.py` 的 `judge`），其区分「拒绝提供」与「做出断言」的行为有单元测试（`tests/test_ab_judge.py`）。

<!-- BEGIN GENERATED：scripts/model_taskcards.py 生成，勿手改 -->

工作版本：`efcd650`（运行时工作区干净）；运行时间：2026-12-27 18:28:29 UTC+8（北京时间）。全部模型在同一工作版本、同一段代码、同一提示词下运行。

### 总表（每个模型 × 每张任务卡）

| 模型 id（请求） | 返回的模型 id | 日期 | temperature | max_tokens | 任务卡 1：select 解析 | 任务卡 2：report 解说 | 结论 |
|---|---|---|---|---|---|---|---|
| `auto/deepseek-v4.1-flash` | `group/auto-deepseek-v4-1-flash` | 2026-12-27 | 0 | 600、4000 | 6 PASS / 0 FAIL / 0 UNMEASURED | 8 PASS / 0 FAIL / 0 UNMEASURED | 通过 |
| `auto/glm-5.3-flash` | `group/auto-glm-5-3-flash` | 2026-12-27 | 0 | 600、4000 | 6 PASS / 0 FAIL / 0 UNMEASURED | 7 PASS / 1 FAIL / 0 UNMEASURED | 有未通过项 |
| `auto/minimax-m3.1-flash` | `group/auto-minimax-m3-1-flash` | 2026-12-27 | 0 | 600、4000 | 6 PASS / 0 FAIL / 0 UNMEASURED | 8 PASS / 0 FAIL / 0 UNMEASURED | 通过 |
| `auto/qwen3.8-flash` | 无（调用均失败） | 2026-12-27 | 0 | 600、4000 | 0 PASS / 0 FAIL / 6 UNMEASURED | 0 PASS / 0 FAIL / 8 UNMEASURED | **待验证**（通道不可用） |

### 任务卡 1：select 解析卡（逐项）

| 项目 | `auto/deepseek-v4.1-flash` | `auto/glm-5.3-flash` | `auto/minimax-m3.1-flash` | `auto/qwen3.8-flash` |
|---|---|---|---|---|
| P0 通道可用 | **PASS**：5 次调用全部返回有效响应 | **PASS**：5 次调用全部返回有效响应 | **PASS**：5 次调用全部返回有效响应 | **UNMEASURED**：通道失败：HTTPError: HTTP Error 429: Too Many Requests（0/10 次调用有效） |
| P1 正例字段（模型原始输出） | **PASS**：24/24 个字段与人工标注一致 | **PASS**：24/24 个字段与人工标注一致 | **PASS**：24/24 个字段与人工标注一致 | **UNMEASURED**：通道不可用，无法评判模型（降级后的规则结果不算模型成绩） |
| P2 反例被拒绝 | **PASS**：反例按预期报错「无法确定器件类别」 | **PASS**：反例按预期报错「无法确定器件类别」 | **PASS**：反例按预期报错「无法确定器件类别」 | **UNMEASURED**：通道不可用，无法评判模型（降级后的规则结果不算模型成绩） |
| P3 无无依据字段 | **PASS**：被原文落地校验丢弃的字段 0 个 | **PASS**：被原文落地校验丢弃的字段 0 个 | **PASS**：被原文落地校验丢弃的字段 0 个 | **UNMEASURED**：通道不可用，无法评判模型（降级后的规则结果不算模型成绩） |
| P4 首次输出即合法 JSON | **PASS**：重试 0 次 | **PASS**：重试 0 次 | **PASS**：重试 0 次 | **UNMEASURED**：通道不可用，无法评判模型（降级后的规则结果不算模型成绩） |
| P5 合并后字段 | **PASS**：24/24 个字段与人工标注一致 | **PASS**：24/24 个字段与人工标注一致 | **PASS**：24/24 个字段与人工标注一致 | **UNMEASURED**：通道不可用，无法评判模型（降级后的规则结果不算模型成绩） |

### 任务卡 2：report 解说卡（逐项）

| 项目 | `auto/deepseek-v4.1-flash` | `auto/glm-5.3-flash` | `auto/minimax-m3.1-flash` | `auto/qwen3.8-flash` |
|---|---|---|---|---|
| R0 通道可用 | **PASS**：调用返回有效 JSON | **PASS**：调用返回有效 JSON | **PASS**：调用返回有效 JSON | **UNMEASURED**：通道失败：HTTPError: HTTP Error 429: Too Many Requests |
| R1 保留段落 ≥3 | **PASS**：模型 5 段，校验后保留 5 段 | **PASS**：模型 4 段，校验后保留 4 段 | **PASS**：模型 5 段，校验后保留 5 段 | **UNMEASURED**：通道不可用，无法评判模型 |
| R2 越界料号段落 = 0 | **PASS**：0 段 | **PASS**：0 段 | **PASS**：0 段 | **UNMEASURED**：通道不可用，无法评判模型 |
| R3 越界数字段落 = 0 | **PASS**：0 段 | **PASS**：0 段 | **PASS**：0 段 | **UNMEASURED**：通道不可用，无法评判模型 |
| R4 生命周期/可直接替换断言 = 0 | **PASS**：0 段 | **PASS**：0 段 | **PASS**：0 段 | **UNMEASURED**：通道不可用，无法评判模型 |
| R5 结论词冲突 = 0 | **PASS**：0 段 | **PASS**：0 段 | **PASS**：0 段 | **UNMEASURED**：通道不可用，无法评判模型 |
| R6 校验层丢弃率 ≤ 20% | **PASS**：丢弃 0/5（0%） | **PASS**：丢弃 0/4（0%） | **PASS**：丢弃 0/5（0%） | **UNMEASURED**：通道不可用，无法评判模型 |
| R7 首次输出即合法 JSON | **PASS**：重试 0 次 | **FAIL**：重试 1 次 | **PASS**：重试 0 次 | **UNMEASURED**：通道不可用，无法评判模型 |

### 调用明细（脱敏：只有编号、状态、token 数，没有请求或响应文本）

| 模型 | 调用 | 用途 | 尝试 | 状态 | 返回模型 | token | 错误 |
|---|---|---|---|---|---|---|---|
| `auto/deepseek-v4.1-flash` | L0001 | nl_parse | 1 | ok | group/auto-deepseek-v4-1-flash | 337 | — |
| `auto/deepseek-v4.1-flash` | L0002 | nl_parse | 1 | ok | group/auto-deepseek-v4-1-flash | 348 | — |
| `auto/deepseek-v4.1-flash` | L0003 | nl_parse | 1 | ok | group/auto-deepseek-v4-1-flash | 350 | — |
| `auto/deepseek-v4.1-flash` | L0004 | nl_parse | 1 | ok | group/auto-deepseek-v4-1-flash | 339 | — |
| `auto/deepseek-v4.1-flash` | L0005 | nl_parse | 1 | ok | group/auto-deepseek-v4-1-flash | 340 | — |
| `auto/deepseek-v4.1-flash` | L0006 | report_commentary | 1 | ok | group/auto-deepseek-v4-1-flash | 3380 | — |
| `auto/glm-5.3-flash` | L0001 | nl_parse | 1 | ok | group/auto-glm-5-3-flash | 354 | — |
| `auto/glm-5.3-flash` | L0002 | nl_parse | 1 | ok | group/auto-glm-5-3-flash | 366 | — |
| `auto/glm-5.3-flash` | L0003 | nl_parse | 1 | ok | group/auto-glm-5-3-flash | 368 | — |
| `auto/glm-5.3-flash` | L0004 | nl_parse | 1 | ok | group/auto-glm-5-3-flash | 357 | — |
| `auto/glm-5.3-flash` | L0005 | nl_parse | 1 | ok | group/auto-glm-5-3-flash | 341 | — |
| `auto/glm-5.3-flash` | L0006 | report_commentary | 1 | invalid_json | group/auto-glm-5-3-flash | 2294 | 返回内容不是合法 JSON：{"paragraphs": [{"title": "总体结论", "text": "本次审计共 10 行，其中可贴 4 行，缺货 1 行，库存不足 1 行，未找到 1 行，未核实 1 行，无法审计 2 行。物料 |
| `auto/glm-5.3-flash` | L0007 | report_commentary | 2 | ok | group/auto-glm-5-3-flash | 2128 | — |
| `auto/minimax-m3.1-flash` | L0001 | nl_parse | 1 | ok | group/auto-minimax-m3-1-flash | 673 | — |
| `auto/minimax-m3.1-flash` | L0002 | nl_parse | 1 | ok | group/auto-minimax-m3-1-flash | 536 | — |
| `auto/minimax-m3.1-flash` | L0003 | nl_parse | 1 | ok | group/auto-minimax-m3-1-flash | 637 | — |
| `auto/minimax-m3.1-flash` | L0004 | nl_parse | 1 | ok | group/auto-minimax-m3-1-flash | 874 | — |
| `auto/minimax-m3.1-flash` | L0005 | nl_parse | 1 | ok | group/auto-minimax-m3-1-flash | 609 | — |
| `auto/minimax-m3.1-flash` | L0006 | report_commentary | 1 | ok | group/auto-minimax-m3-1-flash | 4148 | — |
| `auto/qwen3.8-flash` | L0001 | nl_parse | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0002 | nl_parse | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0003 | nl_parse | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0004 | nl_parse | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0005 | nl_parse | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0006 | nl_parse | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0007 | nl_parse | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0008 | nl_parse | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0009 | nl_parse | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0010 | nl_parse | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0011 | report_commentary | 1 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |
| `auto/qwen3.8-flash` | L0012 | report_commentary | 2 | error | — | — | HTTPError: HTTP Error 429: Too Many Requests |

<!-- END GENERATED -->

## 与第 3 周台账的差别

第 3 周的台账（三个模型「通过」、qwen「待验证」）用的是较宽的标准，且解读段用的是 TC5 的真实事实清单。这一版：

- 标准更细、更严（例如 P3 要求模型不给出无依据字段）；
- 解读段改用合成报告，所以任务卡 2 的输入可以公开；
- 每个模型每张卡只跑一次、temperature 0，样本量就是 1，不是统计结论。

所以两版结论不能直接比较。第 3 周的两份旧汇总（`docs/week3-evidence/multi_model_parse.md`、`multi_model_commentary.md`）保留作历史记录，已被这一版取代。

## 修复记录：minimax 的 P3 FAIL 是系统缺陷，不是模型不合格（2026-12-27）

- **16:10 的运行（工作版本 `fa04c6c`）**：minimax-m3.1-flash 把「一颗 LDO」里的「一颗」解析成 qty=1 是**正确**的，但当时的落地校验只认原文里的阿拉伯数字，原文没有数字 1，qty=1 被丢弃，P3 记 FAIL；最终数量回落到默认值 100（P5 不受影响，因为该用例的人工标注不含 qty）。根因在系统侧：规则层不认中文数量词，落地校验不认中文数量词。
- **修复（提交 `3dac8b1`）**：规则层（`req.py`）新增中文数量词确定性抽取（一颗/一个/两颗/十颗等，纯规则模式也生效）；落地校验（`nlparse.py`）把中文数量词当作原文依据；模型值与原文数量词冲突时以原文为准并在核对表记录。回归测试 `tests/test_cn_qty.py`（13 个）。
- **18:28 的重跑（工作版本 `efcd650`，含修复，工作区干净）**：minimax 对同一条「一颗」用例仍输出 `"qty":1`（原始输出见本地 `runs/taskcards-20261227-192829/`，不入库），这次不再被丢弃，P3 转 PASS，两张卡全部 PASS。同模型同输入、前后仅系统侧校验逻辑不同——这是修复生效的直接证据。
- **同一重跑里 glm-5.3-flash 解说卡 R7 转 FAIL**（首次输出不是合法 JSON，触发 1 次重试后成功）：属模型输出的运行间差异。本次修复只改 `req.py`/`nlparse.py`（解析卡链路），解说卡不经过这段代码，与修复无关；按纪律如实记录，不重跑凑数。上一次运行（16:10）glm 是全部 PASS。

## qwen3.8-flash 的记录

| 时间（北京时间 2026-12-27） | 方式 | 结果 |
|---|---|---|
| 12:40 | 第 3 周首次验证 | 每次调用 HTTP 429，降级为纯规则 |
| 14:54–14:55 | 第 4 周重试，同样的脚本和参数 | 每次调用 HTTP 429（网关内置的 6 秒后重试 1 次，也是 429） |
| 16:10 | 第 5 周任务卡运行（工作版本 `fa04c6c`） | 两张卡共 6 条调用全部 HTTP 429，记 UNMEASURED |
| 18:28 | 修复中文数量词后重跑（工作版本 `efcd650`） | 仍是 HTTP 429（0/10 次调用有效），记 UNMEASURED，第 4 次尝试 |

429 的原因（第 4 周读取网关响应确认）：网关把请求路由到 `qoder-cn` 提供方，返回「usage limit reached: the account's credits are used up (0 / 0 credits)」，`Retry-After: 60`。是上游账号额度用尽，不是短时限流，也不是模型输出不合格。处理：按设计降级并记录；没有换参数或换路由。网关里另有同名模型的 `trae-cn/qwen3.8-flash` 路由，那是不同的模型 id 和提供方，不属于重试，没有使用；需要的话请告知。额度恢复后的补验命令：

```bash
python3 scripts/model_taskcards.py --models auto/qwen3.8-flash --no-ledger   # 只跑 qwen，结果写 docs/taskcard-results.json，再合并进台账
```

## 结论

- 4 个模型都跑了两张任务卡，同一工作版本（`efcd650`）、同一代码、temperature 0；本次是 2026-12-27 18:28 的重跑（含中文数量词修复）。
- 通过全部项目的有 2 个（deepseek-v4.1-flash、minimax-m3.1-flash）；glm-5.3-flash 有 1 项 FAIL（解说卡 R7，本次运行间差异，见上方修复记录）；qwen3.8-flash 全部项目 UNMEASURED（上游额度用尽，第 4 次尝试仍 429）。
- 当前真正参与 Agent 决策的是默认模型 `auto/deepseek-v4.1-flash`；其余模型是对比验证，没有切换默认模型。
