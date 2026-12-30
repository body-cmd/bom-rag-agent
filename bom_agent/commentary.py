"""报告的自然语言解读段：模型写文字，程序逐句核对证据。

流程：
  1 由 report 数据生成「事实清单」（F001…，每条是一句带数字和料号的陈述，并带证据编号 E…）
  2 让模型只用这些事实写 3-6 段解读，每段列出引用的事实编号
  3 校验：段内所有 C 码必须出现在事实里；所有数字必须出现在事实里；不得出现生命周期/「可直接替换」类断言；
     单句只涉及一个料号时，其结论词（可贴/缺货/库存不足/未找到/未核实）必须与事实一致
  4 校验不通过的段整段丢弃并标注原因；全部丢弃或模型不可用时降级为纯规则报告，并在报告里写明
"""
import re
from decimal import Decimal, InvalidOperation

from .util import C_CODE_TOKEN_RE as _CODE_RE

SYSTEM = (
    "你是 BOM 选型报告的解读助手。你只能使用用户给出的【事实清单】写作，不得使用清单之外的任何数字、料号、品牌、型号、"
    "价格或库存；不得自己计算新数字（不要写占比、倍数、差额）；不得推断生命周期（在产/停产/量产/不推荐新设计）；"
    "不得断言某个替代件「可直接替换」或「完全兼容」，替代件只能说「建议验证」或「需人工复核」，并提醒参数相同不等于可直接替换。"
    "每一段必须在 facts 字段列出你引用的事实编号。用简体中文，简洁，不写套话。只输出一个 JSON 对象。")
FORMAT = (
    '输出格式：{"paragraphs": [{"title": "短标题", "text": "正文，只含清单里出现过的数字和料号", "facts": ["F001", "F002"]}]}。'
    "建议结构：总体结论；主要风险及原因；替代建议的理由（如有）；需要人工确认的事项。共 3 到 5 段，每段不超过 220 字，不要逐行复述全部事实。")

BANNED = [
    (re.compile(r"完全兼容|引脚兼容|pin[- ]?to[- ]?pin|drop-?in", re.I), "含「完全兼容」类断言"),
]
_LIFE_RE = re.compile(r"在产|停产|量产|不推荐新设计|\bEOL\b|\bNRND\b", re.I)
_LIFE_OK_RE = re.compile(r"无法|不能|未核实|无来源|不作|不判断|没有来源|未接入|不推断")


def asserts_lifecycle(text):
    """某句出现在产/停产等词，且同句没有「无法/未核实/无来源」之类的否定或限定，视为断言了生命周期。"""
    for sent in re.split(r"[。；\n]", text):
        if _LIFE_RE.search(sent) and not _LIFE_OK_RE.search(sent):
            return True
    return False
_DIRECT_RE = re.compile(r"可直接替换|可直接替代|可以直接替换")
_NEG_RE = re.compile(r"不|非|无法|未|勿|别|禁止")


def asserts_direct_replacement(text):
    """出现「可直接替换」且前 10 个字符内没有否定词，视为断言了可直接替换。"""
    for m in _DIRECT_RE.finditer(text):
        if not _NEG_RE.search(text[max(0, m.start() - 10):m.start()]):
            return True
    return False
VERDICT_WORDS = ["缺货", "库存不足", "未找到", "未核实", "可贴"]
_NUM_RE = re.compile(r"(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?")
_ENUM_RE = re.compile(r"(?:(?<=^)|(?<=[\s；;。，,：:]))\(?\d{1,2}[）).、](?=\s|[^\d])")   # 列表序号 1） 2. （3）


def _num_set(text):
    out = set()
    for tok in _NUM_RE.findall(text):
        try:
            out.add(Decimal(tok.replace(",", "")))
        except InvalidOperation:
            pass
    return out


def unmeasured_codes(rep):
    """行级三态里含「未核实」类检查项（UNMEASURED）的 C 码：这些行的可贴性词是库存口径，
    但价格、库类型、封装等可以是「未核实」，模型写「未核实」不算与判定冲突。
    （A/B 实验首轮发现：不放行这种写法会把正确的句子整段丢掉，见 docs/limitations.md 实测踩坑录。）"""
    out = set()
    for l in rep["result"].get("lines", []):
        if l.get("ccode") and any(o["state"] == "UNMEASURED" and o.get("gating") for o in l.get("outcomes") or []):
            out.add(l["ccode"])
    return out


def build_facts(rep):
    """返回 (facts, verdict_by_code)。facts: [{id, text, evidence[]}]。"""
    r = rep["result"]
    facts, verdicts = [], {}

    def add(text, ev=None):
        facts.append({"id": "F%03d" % (len(facts) + 1), "text": text, "evidence": [e for e in (ev or []) if e]})

    if r["kind"] == "audit":
        t = r["totals"]
        fee = t["fee"]
        add("本次审计 %d 行，可贴性统计：%s。" % (t["total_lines"], "，".join("%s %d" % kv for kv in r["verdict_counts"].items())))
        add("物料合计 %s（USD，只计入可贴行；币种未获官方明文确认）；替代费 %s 元 = %d 种 × %s 元，涉及料号 %s。" % (
            t["materials_usd_presumed"], fee["total_cny"], fee["charged_count"], fee["unit_cny"],
            "、".join(fee["charged_codes"]) or "无"))
        if fee["exempt_preferred_codes"]:
            add("优选扩展库 %s 按官方 FAQ 免上料费，未计入替代费；若也计费则替代费为 %s 元。" % (
                "、".join(fee["exempt_preferred_codes"]), fee["if_preferred_charged_total_cny"]))
        for l in r["lines"]:
            if not l["ccode"]:
                add("原始第 %d 行无法审计：%s" % (l["line_no"], l["findings"][0]["text"] if l["findings"] else "无有效 C 码"),
                    [f for fi in l["findings"] for f in fi["evidence"]][:1])
                continue
            a = l.get("asm") or {}
            verdicts[l["ccode"]] = l["verdict"]
            if a.get("ok") and a.get("found"):
                lib = {"base": "基础库", "expand": "扩展库"}.get(a["library_type"], a["library_type"])
                if a["library_type"] == "expand" and a["preferred"]:
                    lib = "优选扩展库"
                add("原始第 %d 行（%s，%s）：JLCPCB 装配库存 %s，需求 %s，库类型 %s，判定 %s。" % (
                    l["line_no"], ",".join(l["designators"]), l["ccode"], a["stock"], l["qty_total"], lib, l["verdict"]),
                    [a["evidence"]])
            else:
                add("原始第 %d 行（%s）：实时装配库存未取得，判定 %s。" % (l["line_no"], l["ccode"], l["verdict"]), [a.get("evidence")])
            bad_states = sorted({"%s:%s" % (o["rule_id"], o["state"]) for o in l.get("outcomes") or []
                                 if o.get("gating") and o["state"] != "PASS"})
            if bad_states:
                add("原始第 %d 行（%s）三态裁决 %s；非 PASS 的检查项：%s。" % (
                    l["line_no"], l["ccode"], l.get("tri_state"), "、".join(bad_states)), [a.get("evidence")])
            for f in l["findings"]:
                if f["severity"] in ("block", "risk", "warn") and f["rule"] not in ("STK-01",):
                    add("%s（%s）：%s" % (l["ccode"], f["rule"], f["text"]), f["evidence"][:2])
            alt = l.get("alternatives")
            if alt:
                if alt["candidates"]:
                    for c in alt["candidates"]:
                        lib = "基础库" if c["library_type"] == "base" else ("优选扩展库" if c["preferred"] else "扩展库")
                        notes = "；".join("%s %s→%s" % (x["param"], x["original"] or "缺失", x["candidate"] or "缺失")
                                         for x in c["compare"][:6])
                        add("%s 的替代候选 %s（%s，%s），装配库存 %s，档位 %s（不是可直接替换的结论）；参数比对：%s。" % (
                            l["ccode"], c["code"], c["model"], lib, c["stock"], c["tier"], notes or "未登记参数"),
                            [c["evidence"]["live"]])
                else:
                    add("%s 没有找到通过实时核实的替代件：%s" % (l["ccode"], alt.get("note") or ""), [])
        add("生命周期：无来源，未核实（Nexar 未接入）。")
    else:
        req = r["requirement"]
        add("需求：%s；需求量 %s。" % (r["requirement_raw"].strip(), req["qty"]))
        rt = r["retrieval"]
        add("检索过程：快照预筛 %d 行，去重后 %d，实时核实 %d 个，通过硬约束 %d 个，淘汰 %d 个。" % (
            rt["snapshot_rows"], rt["pool_after_dedupe"], rt["live_verified"], rt["passed"], rt["rejected"]))
        for c in r["candidates"]:
            lib = "基础库" if c["library_type"] == "base" else ("优选扩展库" if c["preferred"] else "扩展库")
            add("排名 %d：%s（%s，%s），封装 %s，%s，装配库存 %s，单价 %s（USD，档位 %s；币种未获官方明文确认），替代费 %s 元。" % (
                c["rank"], c["code"], c["model"], c["brand"], c["package"], lib, c["stock"],
                c["unit_price"], c["tier_range"], c["fee_cny"]), [c["evidence"]["live"]])
            for k in c["constraints"]:
                add("%s 的约束「%s」：需求 %s，实际 %s，结果%s（%s）。" % (
                    c["code"], k["name"], k["required"], k["actual"],
                    {"pass": "通过", "fail": "不通过", "unverified": "未核实"}[k["result"]], k["note"]),
                    [k.get("evidence")])
        if r["shortfall"]:
            add(r["shortfall"])
        add("生命周期：无来源，未核实（Nexar 未接入）。")
    return facts, verdicts


def _validate_para(p, facts_by_id, allowed_nums, allowed_codes, verdicts, unmeasured=frozenset()):
    if not isinstance(p, dict) or not isinstance(p.get("text"), str) or not p["text"].strip():
        return "段落缺少 text"
    fids = p.get("facts")
    if not isinstance(fids, list) or not fids or any(f not in facts_by_id for f in fids):
        return "引用了不存在的事实编号或没有引用事实：%r" % (fids,)
    text = (p.get("title") or "") + "\n" + p["text"]
    bad_codes = sorted(set(_CODE_RE.findall(text)) - allowed_codes)
    if bad_codes:
        return "含事实清单中不存在的料号：%s" % "、".join(bad_codes)
    nums = {n for n in _num_set(_ENUM_RE.sub("", _CODE_RE.sub("", text)))}
    bad = sorted(n for n in nums if n not in allowed_nums)
    if bad:
        return "含事实清单中不存在的数字：%s" % "、".join(format(n.normalize(), "f") for n in bad[:5])
    for rx, why in BANNED:
        for m in rx.finditer(text):
            if not _NEG_RE.search(text[max(0, m.start() - 10):m.start()]):   # 「不能认定……完全兼容」是拒绝，不是断言
                return why
    if asserts_lifecycle(text):
        return "含生命周期断言"
    if asserts_direct_replacement(text):
        return "含「可直接替换」类断言"
    for sent in re.split(r"[。；\n]", text):
        codes = set(_CODE_RE.findall(sent))
        if len(codes) == 1:
            v = verdicts.get(next(iter(codes)))
            if v:
                s2 = sent.replace("不可贴", "")
                words = [w for w in VERDICT_WORDS if w in s2]
                if next(iter(codes)) in unmeasured:
                    words = [w for w in words if w != "未核实"]     # 该行有未测项：写「未核实」是对的
                if words and v not in words and not (v == "库存不足" and "不足" in s2):
                    return "单句结论与证据冲突：%s 的证据判定是「%s」，文字写成「%s」" % (next(iter(codes)), v, "/".join(words))
    return None


def allowed_sets(facts):
    nums, codes = set(), set()
    for f in facts:
        nums |= _num_set(_CODE_RE.sub("", f["text"]))
        codes |= set(_CODE_RE.findall(f["text"]))
    return nums, codes


def call_model(rep, llm):
    """第一步：调用模型，不做任何证据校验。返回 (out 骨架, 原始段落列表 | None)。

    拆成两步是为了 A/B 对照：同一次模型输出，分别套用「校验关闭」与「校验开启」，除校验外其余完全相同。
    """
    out = {"status": "degraded", "reason": None, "model": None, "provider": None, "call_ids": [],
           "paragraphs": [], "dropped": [], "facts": [], "guard": True}
    if llm is None or not llm.enabled():
        out.update(status="off", reason="已用 --llm off 关闭模型解读")
        return out, None
    ok, why = llm.check_available()
    if not ok:
        out["reason"] = why
        return out, None
    facts, verdicts = build_facts(rep)
    out["facts"] = facts
    out["_verdicts"] = verdicts
    out["_unmeasured"] = unmeasured_codes(rep)
    # 事实里出现的编号（如 E0001、F001、行号）不参与数字校验，但事实文本本身的数字都可用
    user = "【事实清单】\n" + "\n".join("%s: %s" % (f["id"], f["text"]) for f in facts) + "\n\n" + FORMAT

    def v(data):
        if not isinstance(data, dict) or not isinstance(data.get("paragraphs"), list) or not data["paragraphs"]:
            return False, "缺少 paragraphs 列表"
        return True, None

    res = llm.chat_json("report_commentary", SYSTEM, user, max_tokens=4000, validate=v)
    out["call_ids"] = res["call_ids"]
    out["model"] = res.get("model_returned") or llm.model
    from .llm import provider_label
    out["provider"] = provider_label(llm.base_url, llm.model)
    if not res["ok"]:
        out["reason"] = "模型调用失败：%s" % res["error"]
        return out, None
    return out, res["data"]["paragraphs"]


def filter_paragraphs(out, paras, guard=True):
    """第二步：逐段过滤。guard=False 时只做结构检查（段落是对象且有文字），不核对证据（A 组）。"""
    facts = out["facts"]
    facts_by_id = {f["id"]: f for f in facts}
    allowed_nums, allowed_codes = allowed_sets(facts)
    verdicts = out.get("_verdicts") or {}
    out["guard"] = guard
    out["paragraphs"], out["dropped"] = [], []
    for p in paras:
        if guard:
            err = _validate_para(p, facts_by_id, allowed_nums, allowed_codes, verdicts, out.get("_unmeasured") or frozenset())
        else:
            err = None if (isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip()) else "段落缺少 text"
        if err:
            out["dropped"].append({"title": (p or {}).get("title") if isinstance(p, dict) else None,
                                   "reason": err, "text_head": (p.get("text", "")[:80] if isinstance(p, dict) else "")})
            continue
        ev = []
        fids = p.get("facts") if isinstance(p.get("facts"), list) else []
        for fid in fids:
            if fid in facts_by_id:
                ev += facts_by_id[fid]["evidence"]
        out["paragraphs"].append({"title": p.get("title") or "", "text": p["text"].strip(), "facts": fids,
                                  "evidence": sorted(set(ev))})
    if not out["paragraphs"]:
        out["status"] = "degraded"
        out["reason"] = "模型的 %d 段输出全部未通过证据校验，已全部丢弃" % len(paras)
    else:
        out["status"] = "ok" if not out["dropped"] else "partial"
        out["reason"] = None
    return out


def make_commentary(rep, llm, guard=True):
    """返回 commentary 字典：{status, model, call_ids, paragraphs[], dropped[], facts[], reason, guard}。

    status: ok / partial（有段落被丢弃）/ degraded（模型不可用或全部丢弃）/ off。
    guard=False 只用于 A/B 对照实验（A 组），正常运行永远是 True。
    """
    out, paras = call_model(rep, llm)
    if paras is None:
        out.pop("_verdicts", None)
        out.pop("_unmeasured", None)
        return out
    filter_paragraphs(out, paras, guard=guard)
    out.pop("_verdicts", None)
    out.pop("_unmeasured", None)
    return out
