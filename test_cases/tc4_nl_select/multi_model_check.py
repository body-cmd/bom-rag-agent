#!/usr/bin/env python3
"""多模型验证：同一批自然语言需求，用多个模型解析，与人工标注的期望对照。只解析，不检索，不访问元器件接口。

用法：multi_model_check.py [输出 Markdown 路径] [--models id1,id2]   --models 只测指定模型（默认测全部 4 个）
每次模型调用都有运行记录（runs/multi-model-<时间>/llm_calls.jsonl）。
"""
import os
import sys
import time
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from bom_agent.llm import LlmClient  # noqa: E402
from bom_agent.nlparse import parse_nl  # noqa: E402
from bom_agent.req import ReqError  # noqa: E402
from bom_agent.util import fmt_ts, now_bj  # noqa: E402

MODELS = ["auto/deepseek-v4.1-flash", "auto/glm-5.3-flash", "auto/minimax-m3.1-flash", "auto/qwen3.8-flash"]
CASES = [
    ("一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base"}),
    ("帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base"}),
    ("5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base", "qty": "2000"}),
    # 反例：原文没有说是 LDO，也没有 LDO/稳压等词。模型不得凭空补出器件类别，应报「无法确定器件类别」
    ("5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先",
     "ERROR:器件类别"),
    ("10kΩ 0603 1% 的贴片电阻 x2000",
     {"category": "resistor", "value": "10kΩ", "package": "0603", "tolerance_max_pct": "1", "qty": "2000"}),
]


def same(a, b):
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except Exception:
        return str(a) == str(b)


def main():
    args = [a for a in sys.argv[1:]]
    models = MODELS
    if "--models" in args:
        i = args.index("--models")
        models = args[i + 1].split(",")
        del args[i:i + 2]
    out_md = args[0] if args else None
    run_dir = os.path.join(ROOT, "runs", "multi-model-" + now_bj().strftime("%Y%m%d-%H%M%S"))
    os.makedirs(run_dir, exist_ok=True)
    lines = ["# 多模型验证：自然语言需求解析", "",
             "- 时间：%s" % fmt_ts(), "- 通道：本机 Magpie 网关（OpenAI 兼容），温度 0", "- 运行记录：`%s`" % run_dir, "",
             "采用规则：模型值必须在原文里有依据（落地校验），与规则抽取冲突时以原文规则抽取为准。下表的「采用」是合并后的最终约束，与人工标注的期望逐字段比对。", "",
             "| 需求 | 模型 | 返回模型 | 调用 | 字段匹配 | 不一致字段 | 备注 |", "|---|---|---|---|---|---|---|"]
    total = ok = 0
    for text, exp in CASES:
        for m in models:
            llm = LlmClient(run_dir, model=m)
            time.sleep(1.5)
            try:
                req, info = parse_nl(text, llm)
                if isinstance(exp, str):
                    lines.append("| %s | %s | %s | %s | 0/1 | 应拒绝却解析成功：%s | %s |" % (
                        text, m, info["model"] or "—", ",".join(info["call_ids"]) or "—",
                        {k: str(v) for k, v in req.items() if k in ("category", "vin", "vout", "iout_a")}, info["status"]))
                    total += 1
                    continue
                adopted = {r["field"]: r["adopted"] for r in info["rows"]}
                keymap = {"vin": "vin_v", "vout": "vout_v", "iout_a": "iout_a", "category": "category", "package": "package",
                          "library_preference": "library_preference", "qty": "qty", "value": "value",
                          "tolerance_max_pct": "tolerance_max_pct"}
                bad = []
                for k, v in exp.items():
                    got = adopted.get(keymap[k])
                    if got is None or not same(got, v):
                        bad.append("%s 期望 %s 实得 %s" % (k, v, got))
                note = info["status"] + ("" if info["used_llm"] else "（%s）" % info["degrade_reason"])
                lines.append("| %s | %s | %s | %s | %d/%d | %s | %s |" % (
                    text, m, info["model"] or "—", ",".join(info["call_ids"]) or "—", len(exp) - len(bad), len(exp),
                    "；".join(bad) or "无", note))
                total += 1
                ok += 0 if bad else 1
            except ReqError as e:
                if isinstance(exp, str) and exp.split(":", 1)[1] in str(e):
                    lines.append("| %s | %s | — | — | 1/1 | 无（按预期拒绝，未编造类别） | %s |" % (text, m, str(e)[:60]))
                    ok += 1
                else:
                    lines.append("| %s | %s | — | — | 0/%d | 解析失败 | %s |" % (
                        text, m, len(exp) if isinstance(exp, dict) else 1, str(e)[:80]))
                total += 1
    lines += ["", "全部字段匹配：%d / %d 个（需求 × 模型）组合。" % (ok, total), ""]
    md = "\n".join(lines)
    print(md)
    if out_md:
        os.makedirs(os.path.dirname(out_md), exist_ok=True)
        with open(out_md, "w", encoding="utf-8") as f:
            f.write(md)
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
