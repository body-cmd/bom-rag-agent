"""三态裁决：PASS / FAIL / UNMEASURED，与进程退出码绑定。

退出码约定（命令行文档与测试断言都以此为准）：
  0  PASS        全部「门控」检查项通过
  1  FAIL        至少一个门控检查项被证据判定为不通过
  2  UNMEASURED  没有 FAIL，但至少一个门控检查项因数据缺失或接口失败而无法判定
  64 用法错误（参数不合法）     65 输入数据错误（BOM/需求无法解析）
  66 运行环境缺失（快照、运行记录）  70 工具内部错误（未预期的异常）
只有 0/1/2 是「裁决」；>= 64 表示工具没能给出裁决。

规则：
  - 缺数据、接口失败、没有来源，一律 UNMEASURED，绝不并入 PASS，也不冒充 FAIL。
  - 每个检查项（outcome）带 rule_id、state，以及 gating（是否影响退出码）和 permanent（永久性未核实）两个标志。
  - 汇总：门控项里有 FAIL → FAIL；否则有 UNMEASURED → UNMEASURED；否则 PASS。
  - 非门控项（咨询性提示，如库存余量偏低）和永久性未核实项（如全局生命周期，当前没有数据源）
    只显示、不改变退出码，否则所有运行的退出码都会固定为 2，裁决层失去区分力。
"""

PASS, FAIL, UNMEASURED = "PASS", "FAIL", "UNMEASURED"
STATES = (PASS, FAIL, UNMEASURED)
EXIT_CODE = {PASS: 0, FAIL: 1, UNMEASURED: 2}
EXIT_USAGE, EXIT_INPUT, EXIT_ENV, EXIT_INTERNAL = 64, 65, 66, 70


def outcome(rule_id, state, text, gating=True, permanent=False, evidence=None, **extra):
    """一个检查项的裁决。state 必须是三态之一。"""
    if state not in STATES:
        raise ValueError("非法状态 %r" % (state,))
    o = {"rule_id": rule_id, "state": state, "gating": bool(gating and not permanent),
         "permanent": bool(permanent), "text": text, "evidence": [e for e in (evidence or []) if e]}
    o.update(extra)
    return o


def aggregate(outcomes):
    """门控项汇总。没有任何门控项时视为 UNMEASURED（什么都没测，不能说通过）。"""
    g = [o for o in outcomes if o["gating"]]
    if not g:
        return UNMEASURED
    if any(o["state"] == FAIL for o in g):
        return FAIL
    if any(o["state"] == UNMEASURED for o in g):
        return UNMEASURED
    return PASS


def exit_code(state):
    return EXIT_CODE[state]


def combine(*states):
    """把若干个裁决再合并：FAIL > UNMEASURED > PASS。"""
    if FAIL in states:
        return FAIL
    if UNMEASURED in states:
        return UNMEASURED
    return PASS


def counts(outcomes, gating_only=False):
    c = {PASS: 0, FAIL: 0, UNMEASURED: 0}
    for o in outcomes:
        if gating_only and not o["gating"]:
            continue
        c[o["state"]] += 1
    return c


def by_rule(outcomes):
    out = {}
    for o in outcomes:
        d = out.setdefault(o["rule_id"], {PASS: 0, FAIL: 0, UNMEASURED: 0})
        d[o["state"]] += 1
    return dict(sorted(out.items()))


def summarize(outcomes):
    """写入 result["verdict"] 的结构。"""
    st = aggregate(outcomes)
    return {"state": st, "exit_code": exit_code(st), "counts_all": counts(outcomes),
            "counts_gating": counts(outcomes, gating_only=True), "by_rule": by_rule(outcomes),
            "gating_rule": "门控项有 FAIL → FAIL(1)；否则有 UNMEASURED → UNMEASURED(2)；否则 PASS(0)。"
                           "非门控项与永久性未核实项只显示，不改变退出码。"}


def line_state(outcomes):
    """单行状态：同样的汇总规则，但只看本行的门控项；没有任何门控项记为 UNMEASURED。"""
    return aggregate(outcomes)
