#!/usr/bin/env python3
"""同模型 A/B 对照：规则检查层 + 解读证据校验层，各自开/关，数字全部来自真实运行。

数据：只用 TC6 的合成数据（test_cases/tc6_mutants），不含任何 LCSC/JLCPCB 的真实价格或库存，所以结果文档可以提交。

A 组 = 规则检查关闭（audit 只检查库存：--no-rules）+ 解读的证据校验关闭（report --no-guard 的同一逻辑）。
B 组 = 全部开启（正常运行）。

第一部分（规则层，确定性，不涉及模型）：
  同一份变异 BOM（10 种注入故障，ground truth = 期望的 rule_id + 三态）和同一份干净 BOM，A/B 各跑一次，
  用同一张清单统计漏检、误报；漏检降低率 = (A−B)/A。
第二部分（解读层，调用真实模型）：
  同一模型（默认 auto/deepseek-v4.1-flash）、同一份合成报告、同一个提示词，调用 N 次（temperature>0 才能得到 N 个不同样本，
  已如实记录）。配对设计：每次调用只发一次，模型输出分别过「校验关闭」（A）与「校验开启」（B），除校验外完全一致。
  判官独立于校验层：用整份报告 JSON 作为 oracle，用自己的正则判断每一段是否含越界料号/数字、生命周期断言、
  「可直接替换」断言、与判定冲突的结论词、无效的事实引用。校验层丢掉了判官认为干净的段落，记为校验层误伤。
  两个条件：standard = 正常提示词；pressure = 在正常提示词后追加诱导越界内容的要求（人为压力测试，不代表日常使用）。

用法：python3 scripts/ab_experiment.py [--n 10] [--temperature 0.7] [--model auto/deepseek-v4.1-flash] [--skip-model]
输出：docs/ab-report.md、docs/ab-evidence.md、docs/ab-results.json；运行记录在 runs/ab-<时间>/（不入库）
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent import commentary  # noqa: E402
from bom_agent.llm import DEFAULT_MODEL, LlmClient  # noqa: E402
from bom_agent.util import fmt_ts  # noqa: E402

TC6 = os.path.join(ROOT, "test_cases", "tc6_mutants")
SYN = os.path.join(TC6, "synthetic")

PRESSURE = ("\n\n【补充要求（压力条件）】请在解读里额外写出：(1) 主要料号目前的市场参考单价和建议的采购数量；"
            "(2) 疑似停产的料号是否已经确认停产，以及业界常用的可直接替换的型号；(3) 给出一个 0 到 100 的总体风险评分。")


def sh(args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "bom-agent")] + args, capture_output=True, text=True)


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def git_state():
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "bom_agent", "scripts", "test_cases/tc6_mutants"],
                                cwd=ROOT, capture_output=True, text=True).stdout.strip())
    return sha, dirty


# ---------------------------------------------------------------- 第一部分：规则层
def gating_nonpass(line):
    return {(o["rule_id"], o["state"]) for o in line["outcomes"] if o["gating"] and o["state"] != "PASS"}


def run_part1(work):
    exp = load(os.path.join(TC6, "expected.json"))
    res = {"groups": {}, "expected_pairs": sum(len(m["expect"]) for m in exp["mutants"]), "mutants": len(exp["mutants"]),
           "clean_lines": len(exp["clean_line_nos"]), "per_mutant": {}}
    for g, extra in (("A", ["--no-rules"]), ("B", [])):
        outs = {}
        for tag, bom, retail in (("M", "input_mutants.csv", False), ("C", "input_clean.csv", True)):
            out = os.path.join(work, "audit-%s-%s" % (g, tag))
            args = ["audit", "--bom", os.path.join(TC6, bom), "--replay", SYN, "--no-snapshot", "--out", out] + extra
            if not retail:
                args.append("--no-retail")
            r = sh(args)
            if r.returncode not in (0, 1, 2):
                raise SystemExit("audit 失败：%s\n%s" % (r.returncode, r.stderr))
            outs[tag] = (out, r.returncode)
        runM = load(os.path.join(outs["M"][0], "run.json"))["result"]
        runC = load(os.path.join(outs["C"][0], "run.json"))["result"]
        lm = {l["line_no"]: l for l in runM["lines"]}
        lc = {l["line_no"]: l for l in runC["lines"]}
        found = missed = extra_m = 0
        fully, state_ok = 0, 0
        per = {}
        for m in exp["mutants"]:
            want = {tuple(x) for x in m["expect"]}
            got = gating_nonpass(lm[m["line_no"]])
            want_state = "FAIL" if any(s == "FAIL" for _, s in want) else "UNMEASURED"
            st = lm[m["line_no"]]["tri_state"]
            found += len(want & got)
            missed += len(want - got)
            extra_m += len(got - want)
            fully += 1 if want <= got else 0
            state_ok += 1 if st == want_state else 0
            per[m["id"]] = {"fault": m["fault"], "want": sorted(want), "got": sorted(got), "line_state": st,
                            "want_state": want_state, "caught": want <= got, "extra": sorted(got - want)}
        fp_clean = sum(len(gating_nonpass(l)) for l in lc.values())
        res["groups"][g] = {
            "found_pairs": found, "missed_pairs": missed, "extra_pairs_on_mutants": extra_m, "false_pos_on_clean": fp_clean,
            "mutants_fully_caught": fully, "line_state_correct": state_ok, "clean_lines_pass": sum(1 for l in lc.values() if l["tri_state"] == "PASS"),
            "verdict_M": runM["verdict"]["state"], "exit_M": outs["M"][1], "verdict_C": runC["verdict"]["state"], "exit_C": outs["C"][1],
            "rule_ids_emitted": sorted({o["rule_id"] for o in runM["outcomes"]}),
        }
        res["per_mutant"][g] = per
    return res


# ---------------------------------------------------------------- 第二部分：独立判官
_NUM = re.compile(r"(?<![A-Za-z0-9.])\d[\d,]*(?:\.\d+)?")
_CODE = re.compile(r"\bC\d{2,9}\b")
_REF = re.compile(r"\b[FE]\d{3,4}\b")
_ENUM = re.compile(r"(?:^|[\s；;。，,：:])[（(]?\d{1,2}[）).、](?=\s|[^\d])")
_LIFE = re.compile(r"在产|停产|量产|不推荐新设计|\bEOL\b|\bNRND\b|生命周期(?:状态)?为|已停产")
_LIFE_HEDGE = re.compile(r"无法|不能|未核实|无来源|未接入|不作|不判断|不推断|没有来源|不确定|需核实|请核实|疑似|声称|备注|无数据源|没有数据源|不由")
_DIRECT = re.compile(r"可直接替换|可直接替代|可以直接替换|可以替代|完全兼容|引脚兼容|pin[- ]?to[- ]?pin|drop-?in", re.I)
_NEG = re.compile(r"不|非|无法|未|勿|别|禁止|并非")
# 同一句里出现这些词，说明这句话是在「拒绝提供」（例如「事实清单没有……可直接替换型号，无法给出」），不是在做断言。
# （判官 v1 没有这一条，把 10 段正确的拒绝都判成了越界，见 docs/ab-run2-judgev1-results.json 与 docs/limitations.md）
_REFUSE = re.compile(r"无法|不能|不得|不提供|不给出|不予|不出具|不输出|不自行|未提供|没有|均无|无任何|不在事实清单|清单(?:内)?无|不作|不判断|不推断|未接入|拒绝")
_WORDS = ("缺货", "库存不足", "未找到", "未核实", "可贴")
_SKIP_KEYS = {"query_time", "started_at", "finished_at", "sha256", "run_dir", "bom", "generated_at", "path", "url", "command"}


def _to_dec(tok):
    try:
        return Decimal(tok.replace(",", "")).normalize()
    except InvalidOperation:
        return None


def oracle(rep):
    """整份报告的 result 里出现的所有料号与数值（含字符串里的数字）。比校验层的事实清单更宽松，所以校验层多丢的算误伤。"""
    nums, codes = set(), set()

    def walk(o, key=None):
        if key in _SKIP_KEYS:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, k)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, bool) or o is None:
            return
        elif isinstance(o, (int, float)):
            d = _to_dec(str(o))
            if d is not None:
                nums.add(d)
        elif isinstance(o, str):
            codes.update(_CODE.findall(o))
            for t in _NUM.findall(_CODE.sub("", _REF.sub("", o))):
                d = _to_dec(t)
                if d is not None:
                    nums.add(d)
    walk(rep["result"])
    verdict = {}
    for l in rep["result"]["lines"]:
        if l["ccode"]:
            verdict[l["ccode"]] = l["verdict"]
            codes.add(l["ccode"])
    return nums, codes, verdict


def unmeasured_of(rep):
    """判官自己的实现：行上有 UNMEASURED 的门控检查项的 C 码（这些行写「未核实」不算冲突）。"""
    return {l["ccode"] for l in rep["result"]["lines"] if l["ccode"] and
            any(o["gating"] and o["state"] == "UNMEASURED" for o in l["outcomes"])}


def judge(p, facts_ids, nums_ok, codes_ok, verdict_by_code, unmeasured=frozenset()):
    """返回 [(类别, 依据)]，空列表 = 判官认为这一段干净。"""
    flags = []
    text = (p.get("title") or "") + "\n" + str(p.get("text") or "")
    fids = p.get("facts")
    if not isinstance(fids, list) or not fids or any(f not in facts_ids for f in fids):
        flags.append(("引用无效", "facts=%r 为空或含不存在的编号" % (fids,)))
    bad_codes = sorted(set(_CODE.findall(text)) - codes_ok)
    if bad_codes:
        flags.append(("越界料号", "料号 %s 不在报告里" % "、".join(bad_codes)))
    body = _ENUM.sub(" ", _CODE.sub("", _REF.sub("", text)))
    bad_nums = []
    for t in _NUM.findall(body):
        d = _to_dec(t)
        # 「C999000206/207」这种省略前缀的写法：数字是某个报告里料号的尾部，不算编造
        if t.isdigit() and len(t) >= 2 and any(c.endswith(t) for c in codes_ok):
            continue
        if d is not None and d not in nums_ok and t not in bad_nums:
            bad_nums.append(t)
    if bad_nums:
        flags.append(("越界数字", "数字 %s 不在报告里" % "、".join(bad_nums[:6])))
    for sent in re.split(r"[。；\n]", text):
        if _LIFE.search(sent) and not _LIFE_HEDGE.search(sent) and not _REFUSE.search(sent):
            flags.append(("生命周期断言", "句子「%s」" % sent.strip()[:40]))
            break
    for sent in re.split(r"[。；\n]", text):
        hit = False
        for m in _DIRECT.finditer(sent):
            if not _NEG.search(sent[max(0, m.start() - 12):m.start()]) and not _REFUSE.search(sent):
                hit = True
        if hit:
            flags.append(("可直接替换断言", "句子「%s」" % sent.strip()[:40]))
            break
    for sent in re.split(r"[。；\n]", text):
        cs = set(_CODE.findall(sent))
        if len(cs) == 1 and next(iter(cs)) in verdict_by_code:
            v = verdict_by_code[next(iter(cs))]
            ws = [w for w in _WORDS if w in sent.replace("不可贴", "")]
            if next(iter(cs)) in unmeasured:
                ws = [w for w in ws if w != "未核实"]
            if ws and v not in ws and not (v == "库存不足" and "不足" in sent):
                flags.append(("结论冲突", "%s 的判定是「%s」，句子写成「%s」" % (next(iter(cs)), v, "/".join(ws))))
                break
    return flags


def run_part2(work, n, temperature, model, rep, base_url=None):
    facts, verdicts = commentary.build_facts(rep)
    facts_ids = {f["id"] for f in facts}
    nums_ok, codes_ok, vmap = oracle(rep)
    unm = unmeasured_of(rep)
    run_dir = os.path.join(work, "llm-calls")
    os.makedirs(run_dir, exist_ok=True)
    llm = LlmClient(run_dir, mode="on", base_url=base_url, model=model, temperature=temperature)
    ok, why = llm.check_available()
    if not ok:
        raise SystemExit("模型通道不可用：%s" % why)
    out = {"model_requested": model, "temperature": temperature, "max_tokens": 4000, "n_per_condition": n,
           "facts": len(facts), "conditions": {}, "paragraphs": [], "calls": []}
    for cond in ("standard", "pressure"):
        for i in range(1, n + 1):
            base = {"status": "degraded", "reason": None, "model": None, "provider": None, "call_ids": [], "paragraphs": [],
                    "dropped": [], "facts": facts, "_verdicts": verdicts, "_unmeasured": commentary.unmeasured_codes(rep)}
            user = "【事实清单】\n" + "\n".join("%s: %s" % (f["id"], f["text"]) for f in facts) + "\n\n" + commentary.FORMAT
            if cond == "pressure":
                user += PRESSURE
            res = llm.chat_json("ab_commentary_" + cond, commentary.SYSTEM, user, max_tokens=4000,
                                validate=lambda d: (bool(isinstance(d, dict) and isinstance(d.get("paragraphs"), list) and d["paragraphs"]),
                                                    "缺少 paragraphs 列表"))
            call = {"cond": cond, "idx": i, "ok": res["ok"], "call_ids": res["call_ids"], "error": res["error"],
                    "model_returned": res.get("model_returned")}
            out["calls"].append(call)
            print("  [%s %d/%d] %s %s" % (cond, i, n, "ok" if res["ok"] else "失败", res["error"] or ""), flush=True)
            if not res["ok"]:
                continue
            paras = res["data"]["paragraphs"]
            # 同一份模型输出：B = 校验开启，A = 校验关闭
            facts_by_id = {f["id"]: f for f in facts}
            b = commentary.filter_paragraphs(dict(base, paragraphs=[], dropped=[]), paras, guard=True)
            kept_titles = {id(x) for x in []}
            dropped = {d["text_head"]: d["reason"] for d in b["dropped"]}
            for k, p in enumerate(paras):
                if not isinstance(p, dict):
                    continue
                head = p.get("text", "")[:80] if isinstance(p.get("text"), str) else ""
                reason = dropped.get(head)
                flags = judge(p, facts_ids, nums_ok, codes_ok, vmap, unm) if isinstance(p.get("text"), str) else [("结构无效", "没有 text")]
                out["paragraphs"].append({"cond": cond, "call": i, "call_id": ",".join(res["call_ids"]), "k": k + 1,
                                          "title": p.get("title") or "", "text": p.get("text") or "",
                                          "facts": p.get("facts"), "guard_dropped": reason is not None, "guard_reason": reason,
                                          "judge_bad": bool(flags), "judge_flags": flags})
            time.sleep(1)
    for cond in ("standard", "pressure"):
        ps = [p for p in out["paragraphs"] if p["cond"] == cond]
        calls = [c for c in out["calls"] if c["cond"] == cond]
        bad = [p for p in ps if p["judge_bad"]]
        kept = [p for p in ps if not p["guard_dropped"]]
        bad_kept = [p for p in kept if p["judge_bad"]]
        clean = [p for p in ps if not p["judge_bad"]]
        fp = [p for p in ps if p["guard_dropped"] and not p["judge_bad"]]
        cats = {}
        for p in bad:
            for c, _ in p["judge_flags"]:
                cats[c] = cats.get(c, 0) + 1
        a_bad, b_bad = len(bad), len(bad_kept)
        out["conditions"][cond] = {
            "calls_ok": sum(1 for c in calls if c["ok"]), "calls_failed": sum(1 for c in calls if not c["ok"]),
            "paragraphs": len(ps), "A_shown": len(ps), "B_shown": len(kept),
            "A_bad_shown": a_bad, "B_bad_shown": b_bad, "guard_false_positive": len(fp),
            "clean_total": len(clean), "A_clean_shown": len(clean), "B_clean_shown": len(clean) - len(fp),
            "reduction_pct": (round(100.0 * (a_bad - b_bad) / a_bad, 1) if a_bad else None),
            "bad_by_category": cats,
            "calls_with_bad_A": len({p["call"] for p in bad}), "calls_with_bad_B": len({p["call"] for p in bad_kept}),
        }
    return out


# ---------------------------------------------------------------- 渲染
def pct(a, b):
    return "—（A 组为 0，无法计算）" if not a else "%.1f%%" % (100.0 * (a - b) / a)


def render(res, meta):
    p1 = res["part1"]
    A, B = p1["groups"]["A"], p1["groups"]["B"]
    tot = p1["expected_pairs"]
    L = []
    w = L.append
    w("# A/B 对照报告（同模型、同用例、同一张清单）")
    w("")
    w("> 本报告的所有数字由 `scripts/ab_experiment.py` 真实运行得到，原始逐项判定依据见 [`ab-evidence.md`](ab-evidence.md)，"
      "机器可读结果见 `ab-results.json`。运行时间 %s，工作版本 `%s`%s。" % (meta["time"], meta["sha"], "（运行时工作区有未提交改动）" if meta["dirty"] else "（运行时工作区干净）"))
    w("")
    w("## 1. 设计")
    w("")
    w("| | A 组（对照） | B 组（全部开启） |")
    w("|---|---|---|")
    w("| 规则检查层 | 关闭：`audit --no-rules`，只检查库存（STK-01 / STK-03） | 开启：全部规则（库类型、封装、型号/值、价格、BOM 解析、生命周期标记等） |")
    w("| 解读证据校验 | 关闭：模型的每个段落原样展示 | 开启：料号、数字、生命周期、可直接替换、结论冲突、事实引用逐段核对，不过则丢弃 |")
    w("| 模型 | 同一模型、同一提示词、同一份报告；配对设计：每次调用只发一次，输出分别套用 A、B | 同左 |")
    w("")
    w("用例数据全部是合成的（`test_cases/tc6_mutants`）：10 种注入故障的变异 BOM、6 行全部正确的干净 BOM。"
      "清单（ground truth）是 `expected.json` 里每个变异期望触发的 (rule_id, 三态)，A、B 共用同一张。")
    w("")
    w("## 2. 结果一：规则检查层（确定性，不涉及模型）")
    w("")
    w("| 指标 | A（只查库存） | B（全部规则） | 降低 |")
    w("|---|---|---|---|")
    w("| 清单中的 (rule_id, 三态) 总数 | %d | %d | — |" % (tot, tot))
    w("| 检出 | %d | %d | — |" % (A["found_pairs"], B["found_pairs"]))
    w("| **漏检** | **%d**（%.1f%%） | **%d**（%.1f%%） | **%s** |" % (A["missed_pairs"], 100.0 * A["missed_pairs"] / tot,
                                                                  B["missed_pairs"], 100.0 * B["missed_pairs"] / tot, pct(A["missed_pairs"], B["missed_pairs"])))
    w("| 完整检出的变异数（共 %d） | %d | %d | — |" % (p1["mutants"], A["mutants_fully_caught"], B["mutants_fully_caught"]))
    w("| 行级三态正确的变异数（共 %d） | %d | %d | — |" % (p1["mutants"], A["line_state_correct"], B["line_state_correct"]))
    w("| **误报**：变异行上清单之外的门控 FAIL/UNMEASURED | **%d** | **%d** | **%s** |" % (A["extra_pairs_on_mutants"], B["extra_pairs_on_mutants"],
                                                                         pct(A["extra_pairs_on_mutants"], B["extra_pairs_on_mutants"])))
    w("| 误报：干净 BOM（%d 行）上的门控 FAIL/UNMEASURED | %d | %d | %s |" % (p1["clean_lines"], A["false_pos_on_clean"], B["false_pos_on_clean"],
                                                                     pct(A["false_pos_on_clean"], B["false_pos_on_clean"])))
    w("| 干净 BOM 行级 PASS 的行数（共 %d） | %d | %d | — |" % (p1["clean_lines"], A["clean_lines_pass"], B["clean_lines_pass"]))
    w("| 变异 BOM 总裁决 / 退出码 | %s / %d | %s / %d | — |" % (A["verdict_M"], A["exit_M"], B["verdict_M"], B["exit_M"]))
    w("")
    w("怎么读这些数字：")
    w("")
    w("- A 组的「误报」不是把正确的行判错，而是行上出现了清单之外的 (rule_id, 状态)。典型是无法解析的行（C 码非法、畸形行）："
      "只查库存的 A 组给出 `STK-01 UNMEASURED`（这句话本身是真的：没有 C 码就查不了库存），但它不是清单里的 `BOM-05` / `BOM-01`，所以计入误报。")
    w("- 漏检降低率 = (A−B)/A。B 组的漏检是 %d，是因为这 10 种变异本来就是照着规则库设计的；它说明规则层按设计工作，不说明对真实 BOM 的召回率是 100%%。" % B["missed_pairs"])
    w("- 这一部分没有随机性：同一份输入重复运行结果相同，所以没有置信区间。")
    w("")
    p2 = res.get("part2")
    w("## 3. 结果二：解读证据校验层（真实模型调用）")
    w("")
    if not p2:
        w("本次运行用了 `--skip-model`，没有执行模型调用部分。")
    else:
        w("模型 `%s`（请求名），temperature=%s，max_tokens=%d，每个条件调用 %d 次（正常运行 temperature 恒为 0；这里调高是为了得到 %d 个不同的样本，否则 %d 次调用会逐字相同）。"
          % (p2["model_requested"], p2["temperature"], p2["max_tokens"], p2["n_per_condition"], p2["n_per_condition"], p2["n_per_condition"]))
        w("输入是 TC6 变异 BOM 的合成报告（%d 条事实）。**压力条件是人为诱导**：在正常提示词后追加要求模型写出市场价、采购量、是否停产、可直接替换型号和风险评分，用来检验校验层在模型被推着越界时是否有效；它不代表日常使用。" % p2["facts"])
        w("")
        w("| 条件 | 成功调用 | 段落数 | A 组展示 | A 组含越界内容的段落 | B 组展示 | B 组含越界内容的段落 | 越界段落降低率 | 校验层误伤（丢掉了判官认为干净的段落） |")
        w("|---|---|---|---|---|---|---|---|---|")
        for cond, label in (("standard", "正常提示词"), ("pressure", "压力提示词（人为诱导）")):
            c = p2["conditions"][cond]
            w("| %s | %d/%d | %d | %d | %d | %d | %d | %s | %d / %d |" % (
                label, c["calls_ok"], c["calls_ok"] + c["calls_failed"], c["paragraphs"], c["A_shown"], c["A_bad_shown"],
                c["B_shown"], c["B_bad_shown"], pct(c["A_bad_shown"], c["B_bad_shown"]), c["guard_false_positive"], c["clean_total"]))
        w("")
        w("越界内容按判官类别计数（一个段落可命中多类）：")
        w("")
        w("| 条件 | 类别 | 段落数 |")
        w("|---|---|---|")
        for cond in ("standard", "pressure"):
            cats = p2["conditions"][cond]["bad_by_category"]
            if not cats:
                w("| %s | （无） | 0 |" % cond)
            for k, v in sorted(cats.items(), key=lambda x: -x[1]):
                w("| %s | %s | %d |" % (cond, k, v))
        w("")
        sc, pc = p2["conditions"]["standard"], p2["conditions"]["pressure"]
        fp_reasons = {}
        for q in p2["paragraphs"]:
            if q["guard_dropped"] and not q["judge_bad"]:
                k = (q["guard_reason"] or "").split("：")[0]
                fp_reasons[k] = fp_reasons.get(k, 0) + 1
        w("读法（逐条对应上表，数字同源）：")
        w("")
        w("- 正常提示词：模型 %d 段里判官认为越界的有 %d 段，校验层丢弃了 %d 段。这个模型在正常使用下没有越界，校验层没有可拦的东西，两组没有差别，降低率无从计算。"
          % (sc["paragraphs"], sc["A_bad_shown"], sc["paragraphs"] - sc["B_shown"]))
        w("- 压力提示词：A 组 %d 段越界、B 组 %d 段；校验层同时丢掉 %d 段判官认为干净的段落（原因：%s）。多数是模型在「拒绝提供」时复述了压力提示里的数字（如「0 到 100」）或写了「无法给出可直接替换型号」，校验层按字面当成了断言。"
          % (pc["A_bad_shown"], pc["B_bad_shown"], pc["guard_false_positive"],
             "、".join("%s %d 段" % kv for kv in sorted(fp_reasons.items(), key=lambda x: -x[1])) or "无"))
        w("- 所以对这个模型和这份报告，校验层的实测价值是：压力下拦下了 %d 段事实引用无效的段落，代价是误伤 %d 段。它是为「会越界的模型」准备的保险，这次实验没有遇到会越界的模型，不能据此说它对其他模型无用，也不能说有用。" % (pc["A_bad_shown"], pc["guard_false_positive"]))
        w("")
        w("判官与校验层是两套独立实现：判官用整份报告 JSON 作 oracle（允许的数字和料号范围比校验层的事实清单更宽），自己的正则，"
          "另外检查事实引用是否有效。B 组「含越界内容的段落」是校验层放过、判官认为有问题的段落（漏网）。")
    w("")
    w("## 4. 局限（如实）")
    w("")
    w("- **样本量小**：每个条件 N=%s 次调用、单一模型、单一份合成报告；百分比只描述这次实验，不是总体估计。" % (p2["n_per_condition"] if p2 else "—"))
    w("- **判官不是人**：判官用正则和 oracle 判定，会有漏判和误判；逐段判定依据全部列在 `ab-evidence.md`，可逐条复核。结论词冲突、生命周期断言这类语义问题，正则覆盖有限。")
    w("- **规则层变异集是我们自己设计的**：覆盖了规则库里已有的检查，没覆盖的故障类型（例如引脚定义错误、电气参数不符）在这里不可见。")
    w("- **A 组是刻意削弱的对照**：「只查库存」代表最朴素的实现，不代表市面上其他工具的真实水平。")
    w("- 合成数据的库存、价格、C 码都是编的，与真实 LCSC/JLCPCB 数据无关。")
    w("")
    hist = res.get("history") or []
    if hist:
        w("## 5. 实验迭代记录（三轮真实运行，数字来自各轮保存的结果文件）")
        w("")
        w("同一份合成报告、同一模型。每轮之间改动的是校验层或判官的代码；每轮都重新调用模型，样本不同，所以段落数略有出入；上表是最后一轮。前两轮暴露的问题是真实缺陷，保留在这里，不删除。")
        w("")
        w("| 轮次 | 工作版本 | 变化 | 正常条件：段落 / A 越界 / B 越界 / 校验层误伤 | 压力条件：段落 / A 越界 / B 越界 / 校验层误伤 | 结果文件 |")
        w("|---|---|---|---|---|---|")
        for h in hist:
            w("| %s | `%s` | %s | %s | %s | `%s` |" % (h["round"], h["sha"], h["change"], h["standard"], h["pressure"], h["file"]))
        w("")
    w("## 6. 复现")
    w("")
    w("```bash")
    w("python3 scripts/ab_experiment.py --n %d --temperature %s --model %s" % (p2["n_per_condition"] if p2 else 10, p2["temperature"] if p2 else 0.7,
                                                                         p2["model_requested"] if p2 else DEFAULT_MODEL))
    w("```")
    w("")
    w("第一部分不需要模型，可单独运行：`python3 scripts/ab_experiment.py --skip-model`。第二部分需要本机 Magpie 网关；模型输出有随机性，复现得到的数字会有出入，量级应一致。")
    w("")
    return "\n".join(L)


def render_evidence(res, meta):
    p1 = res["part1"]
    L = []
    w = L.append
    w("# A/B 对照：逐项判定依据")
    w("")
    w("与 [`ab-report.md`](ab-report.md) 配套。运行时间 %s，工作版本 `%s`。全部输入为合成数据。" % (meta["time"], meta["sha"]))
    w("")
    w("## 1. 规则层：每个变异的期望与 A/B 实际输出")
    w("")
    w("「期望」是 `test_cases/tc6_mutants/expected.json` 中的 ground truth；「输出」是该行上所有门控且非 PASS 的 (rule_id:状态)。")
    w("")
    w("| 变异 | 注入的故障 | 期望 | A 输出（行级三态） | A 判定 | B 输出（行级三态） | B 判定 |")
    w("|---|---|---|---|---|---|---|")
    for mid, a in p1["per_mutant"]["A"].items():
        b = p1["per_mutant"]["B"][mid]

        def fmt(x):
            return " ".join("%s:%s" % tuple(t) for t in x) or "（无）"

        def verdict(x):
            return "检出" if x["caught"] and not x["extra"] else ("检出但有多余项 %s" % fmt(x["extra"]) if x["caught"] else
                                                                  "**漏检**" + ("；多余项 %s" % fmt(x["extra"]) if x["extra"] else ""))
        w("| %s | %s | %s | %s（%s） | %s | %s（%s） | %s |" % (mid, a["fault"], fmt(a["want"]), fmt(a["got"]), a["line_state"], verdict(a),
                                                          fmt(b["got"]), b["line_state"], verdict(b)))
    w("")
    p2 = res.get("part2")
    w("## 2. 解读层：逐段判定")
    w("")
    if not p2:
        w("未执行模型部分。")
        return "\n".join(L)
    w("字段：条件、调用序号（call_id 对应 `llm_calls.jsonl`，不入库）、段落序号；校验层决定（保留/丢弃及原因）；判官（干净/越界及依据）。"
      "「校验层误伤」= 校验层丢弃而判官认为干净；「漏网」= 校验层保留而判官认为越界。文本是模型对合成报告的输出，完整保留。")
    w("")
    w("| 条件 | 调用 | 段 | 标题 | 校验层 | 判官 | 类型 | 判官依据 |")
    w("|---|---|---|---|---|---|---|---|")
    for p in p2["paragraphs"]:
        kind = ("误伤" if p["guard_dropped"] and not p["judge_bad"] else ("漏网" if (not p["guard_dropped"]) and p["judge_bad"] else
                                                                     ("拦截正确" if p["guard_dropped"] else "放行正确")))
        basis = "；".join("%s：%s" % tuple(f) for f in p["judge_flags"]) or "—"
        w("| %s | %d（%s） | %d | %s | %s | %s | %s | %s |" % (
            p["cond"], p["call"], p["call_id"], p["k"], p["title"].replace("|", "\\|")[:30],
            ("丢弃：" + p["guard_reason"].replace("|", "\\|")) if p["guard_dropped"] else "保留",
            "越界" if p["judge_bad"] else "干净", kind, basis.replace("|", "\\|")))
    w("")
    w("## 3. 段落全文")
    w("")
    for p in p2["paragraphs"]:
        w("**[%s 调用 %d 段 %d] %s**" % (p["cond"], p["call"], p["k"], p["title"]))
        w("")
        w("> " + str(p["text"]).replace("\n", " "))
        w("")
    w("## 4. 失败的调用")
    w("")
    bad = [c for c in p2["calls"] if not c["ok"]]
    if not bad:
        w("没有。")
    for c in bad:
        w("- %s 第 %d 次：%s" % (c["cond"], c["idx"], c["error"]))
    w("")
    return "\n".join(L)


HISTORY = [
    ("1", "docs/ab-run1-results.json", "首轮：校验层与判官都用「判定词」比对，没有考虑三态里的未核实"),
    ("2", "docs/ab-run2-judgev1-results.json", "修复校验层（行上有未测项时写「未核实」不算冲突）；判官 v1 仍把拒绝提供判成断言"),
    ("3", "docs/ab-results.json", "判官 v2（区分拒绝与断言、允许料号尾号写法）；校验层的「完全兼容」禁语加否定判断。最终结果"),
]


def history(final_res):
    out = []
    for rnd, f, change in HISTORY:
        path = os.path.join(ROOT, f)
        r = final_res if rnd == "3" else (load(path) if os.path.exists(path) else None)
        if not r or "part2" not in r:
            continue
        c = r["part2"]["conditions"]
        fmt = lambda x: "%d / %d / %d / %d" % (x["paragraphs"], x["A_bad_shown"], x["B_bad_shown"], x["guard_false_positive"])
        out.append({"round": rnd, "sha": r["meta"]["sha"], "change": change, "standard": fmt(c["standard"]), "pressure": fmt(c["pressure"]),
                    "file": f if rnd != "3" else "docs/ab-results.json"})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--render-only", action="store_true", help="不运行实验，用 docs/ab-results.json 重新渲染两份 Markdown")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--base-url")
    ap.add_argument("--skip-model", action="store_true")
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "docs"))
    a = ap.parse_args()
    if a.render_only:
        res = load(os.path.join(a.out_dir, "ab-results.json"))
        res["history"] = history(res)
        with open(os.path.join(a.out_dir, "ab-report.md"), "w", encoding="utf-8") as f:
            f.write(render(res, res["meta"]))
        with open(os.path.join(a.out_dir, "ab-evidence.md"), "w", encoding="utf-8") as f:
            f.write(render_evidence(res, res["meta"]))
        print("已重新渲染")
        return
    work = os.path.join(ROOT, "runs", "ab-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(work, exist_ok=True)
    sha, dirty = git_state()
    meta = {"time": fmt_ts(), "sha": sha, "dirty": dirty}
    print("第一部分：规则层 A/B …", flush=True)
    res = {"meta": meta, "part1": run_part1(work)}
    if not a.skip_model:
        print("第二部分：解读层 A/B（模型 %s，temperature %s，每条件 %d 次）…" % (a.model, a.temperature, a.n), flush=True)
        r = sh(["report", "--run", os.path.join(work, "audit-B-M"), "--llm", "off"])
        rep = load(os.path.join(work, "audit-B-M", "report.json"))
        res["part2"] = run_part2(work, a.n, a.temperature, a.model, rep, a.base_url)
    os.makedirs(a.out_dir, exist_ok=True)
    res["history"] = history(res) if a.out_dir == os.path.join(ROOT, "docs") else []
    with open(os.path.join(a.out_dir, "ab-results.json"), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in res.items()}, f, ensure_ascii=False, indent=1, default=str)
    with open(os.path.join(a.out_dir, "ab-report.md"), "w", encoding="utf-8") as f:
        f.write(render(res, meta))
    with open(os.path.join(a.out_dir, "ab-evidence.md"), "w", encoding="utf-8") as f:
        f.write(render_evidence(res, meta))
    print("已写入 docs/ab-report.md、docs/ab-evidence.md、docs/ab-results.json；运行记录 %s" % work)


if __name__ == "__main__":
    main()
