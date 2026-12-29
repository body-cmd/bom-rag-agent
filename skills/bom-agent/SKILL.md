---
name: bom-agent
description: 用于嘉立创 SMT 的 BOM 可贴性审计、专业版工程只读提取、约束选型、缺货替代建议和报告证据复核。适用于 CSV、.eprj3、.esch2、工程目录或自然语言需求。
---

# BOM 审计与器件选型

在仓库根目录使用 Python 3。遵守只读契约（DOC-READONLY），不修改工程或输入 BOM，不登录、不下单、不访问购物车或支付接口。为每次运行指定独立输出目录，保留原始证据和报告。不要分发真实接口数据、快照或含这些数据的报告。

## 命令速查

| 任务 | 命令 |
|---|---|
| 检查规则、快照和只读契约 | `./bom-agent doctor --no-network` |
| 审计 CSV | `./bom-agent audit --bom <清单.csv> --boards <板数> --out <运行目录>` |
| 提取工程并可选校验格式 | `./bom-agent audit --project <工程路径> --verify-cli --out <运行目录>` |
| 按约束选型 | `./bom-agent select --req "5V 转 3.3V、500mA、SOT-223 的 LDO" --qty 100 --top 3 --llm off --out <运行目录>` |
| 生成 Markdown、JSON 和离线 report.html | `./bom-agent report --run <运行目录> --llm off` |
| 校验原始文件哈希和报告数值 | `./bom-agent verify --run <运行目录>` |
| 启动标准输入输出服务 | `./bom-agent mcp` |

选型需要本地快照。先用 `--parse-only --llm off` 核对需求也可以，解析成功只表示提取了约束。审计和选型默认可查询公开接口。要求离线时加 `--replay <回放目录>` 或 `--no-live`，选型和报告同时加 `--llm off`。工程格式校验依赖可选的本机专业版命令行，不参与裁决。

## 判断结果与引用证据

分别记录每一步的退出码。审计或选型返回 1、2 时仍要继续生成报告并校验，避免用 `&&` 串联。

- 0=PASS，全部门控项通过。
- 1=FAIL，至少一个门控项有证据表明失败。
- 2=UNMEASURED 绝不是通过，指出缺失的证据和受影响的检查项。
- >=64 工具错误，无业务裁决。64 核对用法，65 检查输入，66 补齐环境，70 排查内部错误。

先报告裁决、退出码和运行目录，再按位号或候选列出 rule_id、报告证据编号、来源及查询时间。用 `report.json` 的 `evidence` 复核，单独说明两步校验结果。回放须标明采集时间，缺少报告时只能校验哈希。

不要编造料号、价格、库存或生命周期。装配库存与零售库存分开，快照只用于检索。海外站 `jlcpcb.com` 路 3b 的 JSON 无币种字段，推定 USD，未核实。国内经济型非优选扩展库换料费按 20 元/种，基础库和 SMT 优选合作器件免收。未提供汇率时分币种列示，不相加。生命周期无来源，写「未核实」。替代件需核对引脚、焊盘和热设计，禁止承诺可直接替换。

干净克隆可直接运行 `test_cases/tc6_mutants/run.sh`、`test_cases/tc7_eprj3_audit/run.sh` 和 `test_cases/tc8_mcp_smoke/run.sh`。三者都用合成数据，不联网、不加载快照。

## MCP 配置

把 `<repo>` 换成仓库绝对路径。

```json
{"command": "python3", "args": ["-m", "bom_agent", "mcp"], "cwd": "<repo>"}
```

按任务调用 `doctor`、`audit_bom`（bom_path）、`audit_project`（project_path）、`select_part`（req）或 `verify_run`（run_dir）。读取 `content[0].text` 中的 JSON，核对 `state`、`exit_code`、`run_dir`、`summary`。仅解析时状态为 PARSED。业务裁决 FAIL 和 UNMEASURED 都会返回 `isError=false`。报告通过上表的 report 命令生成。
