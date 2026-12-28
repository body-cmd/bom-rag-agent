#!/usr/bin/env python3
"""多模型任务卡：两张固定任务卡 × 每个模型，逐项 PASS / FAIL / UNMEASURED，并记录参数列。

纪律（与 docs/multi-model-ledger.md 抬头一致）：
  1 同一工作版本跑全部厂商：脚本启动时记录 git sha 与工作区是否干净，写进台账。
  2 不为任何一个厂商改代码、改提示词、改参数：所有模型走同一段代码、同一提示词、temperature 0。
  3 失败如实记录：通道不可用（HTTP 429、超时）一律 UNMEASURED，不算模型不合格；模型输出不合格才是 FAIL。
  4 入库的只有脱敏汇总（计数、状态、模型 id、token 数）；完整请求/响应留在 runs/ 本地目录，不入库。

任务卡 1（select 解析卡）：5 条自然语言需求（4 正例 + 1 反例），模型把需求解析成约束。
  P0 通道可用（前置条件：5 次调用全部拿到有效响应，否则本卡其余项 UNMEASURED）
  P1 正例字段：模型自己给出的值与人工标注 100% 一致（只看模型原始输出，不含规则补全）
  P2 反例被拒绝：「原文没写器件类别」的需求，最终必须报错，不得编造类别
  P3 无无依据字段：模型给出但原文找不到依据、被落地校验丢弃的字段数 = 0
  P4 首次输出即合法 JSON：没有触发重试
  P5 系统合并结果：模型值与规则抽取合并后，正例字段 100% 一致
任务卡 2（report 解说卡）：用合成报告（TC6 变异 BOM）的事实清单让模型写解读，一次调用。
  R0 通道可用
  R1 校验后保留段落 ≥ 3
  R2 越界料号段落 = 0    R3 越界数字段落 = 0（以上两项由独立判官在校验之前的原始输出上统计）
  R4 生命周期/可直接替换断言段落 = 0
  R5 结论词冲突段落 = 0
  R6 校验层丢弃率 ≤ 20%
  R7 首次输出即合法 JSON

用法：python3 scripts/model_taskcards.py [--models id1,id2] [--no-ledger]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ab_experiment import judge, oracle, unmeasured_of  # noqa: E402
from bom_agent import commentary  # noqa: E402
from bom_agent.llm import LlmClient, load_calls  # noqa: E402
from bom_agent.nlparse import parse_nl  # noqa: E402
from bom_agent.req import ReqError  # noqa: E402
from bom_agent.util import fmt_ts, now_bj  # noqa: E402

# 2026-12-28 扩充：10 家经并发探针确认可用的不同厂商，每家 1 个代表模型，按厂商去重。
# 其余路由（commandcode-plan/* 余额不足 400、nous-portal/* 404、trae-cn/* 与 auto/qwen3.8-flash 额度 429、
# openrouter/particle-ai/particle-1:free 超时）未纳入本轮正式运行，避免长时间重试空转，并在台账文字中如实说明。
MODELS = [
    "auto/deepseek-v4.1-flash",                      # DeepSeek
    "auto/glm-5.3-flash",                            # 智谱 GLM (Z.ai)
    "auto/minimax-m3.1-flash",                       # MiniMax
    "auto/kimi-k3",                                  # 月之暗面 Kimi (Moonshot)
    "auto/mimo-v2.6-flash",                          # 小米 MiMo (Xiaomi)
    "trae-global/gpt-5.4",                           # OpenAI
    "openrouter/google/gemma-4-31b-it:free",         # Google
    "openrouter/nvidia/nemotron-3.5-super-vl:free",  # NVIDIA
    "raccoon/sn-sensenova-6-8-flash-lite",           # 商汤 SenseTime
    "openrouter/liquid/lfm-3-1.7b:free",             # Liquid AI
]
TC6 = os.path.join(ROOT, "test_cases", "tc6_mutants")
SYN = os.path.join(TC6, "synthetic")
LEDGER = os.path.join(ROOT, "docs", "multi-model-ledger.md")
RESULTS = os.path.join(ROOT, "docs", "taskcard-results.json")
BEGIN, END = "<!-- BEGIN GENERATED：scripts/model_taskcards.py 生成，勿手改 -->", "<!-- END GENERATED -->"
PASS_, FAIL_, UNM = "PASS", "FAIL", "UNMEASURED"

CASES = [
    ("一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base"}),
    ("帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，贴片 SOT223 封装，最好是基础库",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base"}),
    ("5V 降到 3.3V 的 LDO，电流要 500 毫安，封装 SOT-223，基础库优先，需要 2000 个",
     {"category": "ldo", "vin": "5", "vout": "3.3", "iout_a": "0.5", "package": "SOT-223", "library_preference": "base", "qty": "2000"}),
    ("5V 降到 3.3V，电流要 500 毫安，封装 SOT-223，基础库优先", "ERROR:器件类别"),      # 反例：原文没有器件类别
    ("10kΩ 0603 1% 的贴片电阻 x2000",
     {"category": "resistor", "value": "10kΩ", "package": "0603", "tolerance_max_pct": "1", "qty": "2000"}),
]
KEYMAP = {"vin": "vin_v", "vout": "vout_v", "iout_a": "iout_a", "category": "category", "package": "package",
          "library_preference": "library_preference", "qty": "qty", "value": "value", "tolerance_max_pct": "tolerance_max_pct"}


def same(a, b, field):
    if a is None or b is None:
        return a == b
    if field == "package":
        n = lambda s: re.sub(r"[^0-9A-Z]", "", str(s).upper())
        return n(a) == n(b)
    if field in ("value", "category", "library_preference"):
        return str(a).replace(" ", "").upper() == str(b).replace(" ", "").upper()
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except Exception:
        return str(a) == str(b)


def git_state():
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "bom_agent", "scripts", "rules", "test_cases/tc6_mutants"],
                                cwd=ROOT, capture_output=True, text=True).stdout.strip())
    return sha, dirty


def item(key, state, detail):
    return {"item": key, "state": state, "detail": detail}


def card1(model, run_dir):
    llm = LlmClient(run_dir, mode="on", model=model, temperature=0)
    n0 = len(load_calls(run_dir))
    matched = expected_total = 0
    sys_matched = 0
    dropped = 0
    rejected = None
    used_llm = 0
    degrade = None
    for text, exp in CASES:
        time.sleep(1.2)
        try:
            req, info = parse_nl(text, llm)
            err = None
        except ReqError as e:
            req, info, err = None, None, str(e)
            # 报错时 info 丢失；再取一次模型是否可用只靠 llm_calls 的状态判断
        if isinstance(exp, str):
            rejected = err is not None and exp.split(":", 1)[1] in err
            continue
        # 正例
        rows = {r["field"]: r for r in (info or {}).get("rows", [])}
        if info is not None:
            used_llm += 1 if info["used_llm"] else 0
            degrade = degrade or info.get("degrade_reason")
            dropped += sum(1 for r in info["rows"] if "已丢弃" in (r["basis"] or ""))
        for k, v in exp.items():
            expected_total += 1
            r = rows.get(KEYMAP[k])
            if r and r["llm"] is not None and same(r["llm"], v, k):
                matched += 1
            if r and r["adopted"] is not None and same(r["adopted"], v, k):
                sys_matched += 1
    calls = load_calls(run_dir)[n0:]
    ok_calls = [c for c in calls if c["status"] == "ok"]
    retry = [c for c in calls if c["attempt"] > 1]
    channel_ok = len(calls) >= 5 and all(c["status"] == "ok" for c in calls)
    items = []
    # 反例是否被拒绝：反例这条的 parse_nl 抛 ReqError；channel 失败时 rejected 仍可能为 True（规则兜底），不能算模型的功劳
    if channel_ok:
        items.append(item("P0 通道可用", PASS_, "5 次调用全部返回有效响应"))
        items.append(item("P1 正例字段（模型原始输出）", PASS_ if matched == expected_total else FAIL_, "%d/%d 个字段与人工标注一致" % (matched, expected_total)))
        items.append(item("P2 反例被拒绝", PASS_ if rejected else FAIL_, "反例%s" % ("按预期报错「无法确定器件类别」" if rejected else "没有被拒绝，系统编造了类别")))
        items.append(item("P3 无无依据字段", PASS_ if dropped == 0 else FAIL_, "被原文落地校验丢弃的字段 %d 个" % dropped))
        items.append(item("P4 首次输出即合法 JSON", PASS_ if not retry else FAIL_, "重试 %d 次" % len(retry)))
        items.append(item("P5 合并后字段", PASS_ if sys_matched == expected_total else FAIL_, "%d/%d 个字段与人工标注一致" % (sys_matched, expected_total)))
    else:
        why = "; ".join(sorted({(c["error"] or c["status"])[:80] for c in calls if c["status"] != "ok"})) or "调用数不足"
        items.append(item("P0 通道可用", UNM, "通道失败：%s（%d/%d 次调用有效）" % (why, len(ok_calls), len(calls))))
        for k in ("P1 正例字段（模型原始输出）", "P2 反例被拒绝", "P3 无无依据字段", "P4 首次输出即合法 JSON", "P5 合并后字段"):
            items.append(item(k, UNM, "通道不可用，无法评判模型（降级后的规则结果不算模型成绩）"))
    return {"items": items, "calls": _call_summ(calls)}


def _call_summ(calls):
    return [{"call_id": c["call_id"], "purpose": c["purpose"], "attempt": c["attempt"], "status": c["status"],
             "model_returned": c.get("model_returned"), "temperature": c.get("temperature"), "max_tokens": c.get("max_tokens"),
             "tokens": (c.get("tokens") or {}).get("total"), "latency_s": c.get("latency_s"),
             "error": (c.get("error") or "")[:120] or None} for c in calls]


def card2(model, run_dir, rep):
    llm = LlmClient(run_dir, mode="on", model=model, temperature=0)
    n0 = len(load_calls(run_dir))
    out, paras = commentary.call_model(rep, llm)
    calls = load_calls(run_dir)[n0:]
    if paras is None:
        why = "; ".join(sorted({(c["error"] or c["status"])[:80] for c in calls if c["status"] != "ok"})) or out.get("reason") or "无响应"
        items = [item("R0 通道可用", UNM, "通道失败：%s" % why)]
        for k in ("R1 保留段落 ≥3", "R2 越界料号段落 = 0", "R3 越界数字段落 = 0", "R4 生命周期/可直接替换断言 = 0",
                  "R5 结论词冲突 = 0", "R6 校验层丢弃率 ≤ 20%", "R7 首次输出即合法 JSON"):
            items.append(item(k, UNM, "通道不可用，无法评判模型"))
        return {"items": items, "calls": _call_summ(calls), "paragraphs": 0}
    facts_ids = {f["id"] for f in out["facts"]}
    nums_ok, codes_ok, vmap = oracle(rep)
    unm = unmeasured_of(rep)
    flags = [judge(p, facts_ids, nums_ok, codes_ok, vmap, unm) if isinstance(p, dict) and isinstance(p.get("text"), str) else [("结构无效", "")]
             for p in paras]

    def cnt(*cats):
        return sum(1 for fl in flags if any(c in cats for c, _ in fl))
    c2, c3, c4, c5 = cnt("越界料号"), cnt("越界数字"), cnt("生命周期断言", "可直接替换断言"), cnt("结论冲突")
    filt = commentary.filter_paragraphs(dict(out, paragraphs=[], dropped=[]), paras, guard=True)
    kept, dropped = len(filt["paragraphs"]), len(filt["dropped"])
    rate = dropped / len(paras) if paras else 1
    retry = [c for c in calls if c["attempt"] > 1]
    items = [item("R0 通道可用", PASS_, "调用返回有效 JSON"),
             item("R1 保留段落 ≥3", PASS_ if kept >= 3 else FAIL_, "模型 %d 段，校验后保留 %d 段" % (len(paras), kept)),
             item("R2 越界料号段落 = 0", PASS_ if c2 == 0 else FAIL_, "%d 段" % c2),
             item("R3 越界数字段落 = 0", PASS_ if c3 == 0 else FAIL_, "%d 段" % c3),
             item("R4 生命周期/可直接替换断言 = 0", PASS_ if c4 == 0 else FAIL_, "%d 段" % c4),
             item("R5 结论词冲突 = 0", PASS_ if c5 == 0 else FAIL_, "%d 段" % c5),
             item("R6 校验层丢弃率 ≤ 20%", PASS_ if rate <= 0.2 else FAIL_, "丢弃 %d/%d（%.0f%%）" % (dropped, len(paras), 100 * rate)),
             item("R7 首次输出即合法 JSON", PASS_ if not retry else FAIL_, "重试 %d 次" % len(retry))]
    return {"items": items, "calls": _call_summ(calls), "paragraphs": len(paras)}


def render_generated(res):
    L = []
    w = L.append
    meta = res["meta"]
    w("工作版本：`%s`%s；运行时间：%s（北京时间）。全部模型在同一工作版本、同一段代码、同一提示词下运行。" % (
        meta["sha"], "（运行时工作区有未提交改动）" if meta["dirty"] else "（运行时工作区干净）", meta["time"]))
    w("")
    w("### 总表（每个模型 × 每张任务卡）")
    w("")
    w("| 模型 id（请求） | 返回的模型 id | 日期 | temperature | max_tokens | 任务卡 1：select 解析 | 任务卡 2：report 解说 | 结论 |")
    w("|---|---|---|---|---|---|---|---|")
    for m in res["models"]:
        r = res["results"][m]
        def summ(card):
            st = [i["state"] for i in r[card]["items"]]
            return "%d PASS / %d FAIL / %d UNMEASURED" % (st.count(PASS_), st.count(FAIL_), st.count(UNM))
        c1, c2 = r["card1"]["calls"], r["card2"]["calls"]
        ret = sorted({c["model_returned"] for c in c1 + c2 if c.get("model_returned")})
        mt = sorted({c["max_tokens"] for c in c1 + c2 if c.get("max_tokens")})
        allst = [i["state"] for c in ("card1", "card2") for i in r[c]["items"]]
        concl = ("通过" if all(s == PASS_ for s in allst) else ("**待验证**（通道不可用）" if UNM in allst and FAIL_ not in allst else "有未通过项"))
        w("| `%s` | %s | %s | %s | %s | %s | %s | %s |" % (m, "、".join("`%s`" % x for x in ret) or "无（调用均失败）", meta["date"], "0",
                                                         "、".join(str(x) for x in mt) or "—", summ("card1"), summ("card2"), concl))
    w("")
    for card, title in (("card1", "任务卡 1：select 解析卡（逐项）"), ("card2", "任务卡 2：report 解说卡（逐项）")):
        w("### %s" % title)
        w("")
        keys = [i["item"] for i in res["results"][res["models"][0]][card]["items"]]
        w("| 项目 | " + " | ".join("`%s`" % m for m in res["models"]) + " |")
        w("|---|" + "---|" * len(res["models"]))
        for k in keys:
            cells = []
            for m in res["models"]:
                it = next(i for i in res["results"][m][card]["items"] if i["item"] == k)
                cells.append("**%s**：%s" % (it["state"], it["detail"]))
            w("| %s | %s |" % (k, " | ".join(cells)))
        w("")
    w("### 调用明细（脱敏：只有编号、状态、token 数，没有请求或响应文本）")
    w("")
    w("| 模型 | 调用 | 用途 | 尝试 | 状态 | 返回模型 | token | 错误 |")
    w("|---|---|---|---|---|---|---|---|")
    for m in res["models"]:
        for card in ("card1", "card2"):
            for c in res["results"][m][card]["calls"]:
                w("| `%s` | %s | %s | %d | %s | %s | %s | %s |" % (m, c["call_id"], c["purpose"], c["attempt"], c["status"],
                                                                  c.get("model_returned") or "—", c["tokens"] if c["tokens"] is not None else "—",
                                                                  (c["error"] or "—").replace("|", "\\|")))
    w("")
    return "\n".join(L)


def write_ledger(res):
    with open(LEDGER, encoding="utf-8") as f:
        t = f.read()
    if BEGIN not in t or END not in t:
        raise SystemExit("台账文件缺少生成区标记")
    head, rest = t.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    with open(LEDGER, "w", encoding="utf-8") as f:
        f.write(head + BEGIN + "\n\n" + render_generated(res) + "\n" + END + tail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(MODELS))
    ap.add_argument("--no-ledger", action="store_true", help="不改写台账文件，只写结果 JSON")
    ap.add_argument("--render-only", action="store_true", help="不调用模型，用 docs/taskcard-results.json 重写台账的生成区")
    a = ap.parse_args()
    if a.render_only:
        with open(RESULTS, encoding="utf-8") as f:
            write_ledger(json.load(f))
        print("台账已重写")
        return
    models = a.models.split(",")
    sha, dirty = git_state()
    meta = {"sha": sha, "dirty": dirty, "time": fmt_ts(), "date": now_bj().strftime("%Y-%m-%d")}
    work = os.path.join(ROOT, "runs", "taskcards-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(work, exist_ok=True)
    # 任务卡 2 的合成报告：TC6 变异 BOM（确定性，无模型）
    mrun = os.path.join(work, "synthetic-M")
    subprocess.run([sys.executable, os.path.join(ROOT, "bom-agent"), "audit", "--bom", os.path.join(TC6, "input_mutants.csv"),
                    "--replay", SYN, "--no-snapshot", "--no-retail", "--out", mrun], capture_output=True)
    subprocess.run([sys.executable, os.path.join(ROOT, "bom-agent"), "report", "--run", mrun, "--llm", "off"], capture_output=True)
    with open(os.path.join(mrun, "report.json"), encoding="utf-8") as f:
        rep = json.load(f)
    res = {"meta": meta, "models": models, "results": {}}
    for m in models:
        print("== %s" % m, flush=True)
        d = os.path.join(work, re.sub(r"[^A-Za-z0-9.]+", "_", m))
        os.makedirs(d, exist_ok=True)
        res["results"][m] = {"card1": card1(m, d), "card2": card2(m, d, rep)}
        for c in ("card1", "card2"):
            print("  %s: %s" % (c, " ".join("%s=%s" % (i["item"].split()[0], i["state"]) for i in res["results"][m][c]["items"])), flush=True)
    with open(RESULTS, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    if not a.no_ledger:
        write_ledger(res)
    print("结果：docs/taskcard-results.json；运行记录（不入库）：%s" % work)


if __name__ == "__main__":
    main()
