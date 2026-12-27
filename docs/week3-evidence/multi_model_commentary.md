# 多模型验证：报告解读段（证据落地校验）

- 输入：TC5（TC3 缺货/低库存 BOM）的同一份审计结果和同一份事实清单，温度 0。
- 校验：解读里的每个料号、数字都必须出现在事实清单里；不得有生命周期断言、「可直接替换」类断言；单句结论词不得与证据判定冲突。
- 时间：2026-12-27（北京时间）；通道：本机 Magpie 网关。

| 请求模型 | 返回模型 | 状态 | 通过段数 | 丢弃段数 | 调用详情（状态, token, 耗时 s） | 备注 |
|---|---|---|---|---|---|---|
| auto/deepseek-v4.1-flash | group/auto-deepseek-v4-1-flash | ok | 5 | 0 | ok, 3660, 5.63 | 无丢弃 |
| auto/glm-5.3-flash | group/auto-glm-5-3-flash | ok | 4 | 0 | ok, 3318, 11.91 | 无丢弃 |
| auto/minimax-m3.1-flash | group/auto-minimax-m3-1-flash | ok | 5 | 0 | ok, 6081, 40.68 | 无丢弃 |
| auto/qwen3.8-flash | auto/qwen3.8-flash | degraded | 0 | 0 | error, None, 3.12; error, None, 0.08 | 模型调用失败：HTTPError: HTTP Error 429: Too Many Requests |

说明：qwen3.8-flash 在本次测试时网关返回 HTTP 429（限流），重试 1 次仍失败，按设计降级为纯规则报告。这是通道限流，不是模型输出被判不合格。

三个可用模型（deepseek-v4.1-flash、glm-5.3-flash、minimax-m3.1-flash）的解读都全部通过了证据校验。
这次对比用的是临时运行目录（未保留）；同一机制在项目里的 TC4/TC5 运行目录（`runs/test-tc*-live-*/llm_calls.jsonl`、`llm/`）有完整的调用记录，样例副本在 `docs/week3-evidence/`。
