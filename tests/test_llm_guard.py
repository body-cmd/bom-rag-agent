"""大模型护栏单元测试：用桩模型模拟「胡说」，验证被丢弃/以证据为准/降级。不访问任何网络或真实模型。"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent.commentary import make_commentary, asserts_lifecycle, asserts_direct_replacement  # noqa: E402
from bom_agent.llm import LlmClient  # noqa: E402
from bom_agent.nlparse import parse_nl  # noqa: E402
from bom_agent.req import ReqError  # noqa: E402


class StubLlm:
    """桩：check_available 恒为真，chat_json 返回预设内容。"""
    mode = "auto"
    base_url = "http://stub/v1"
    model = "stub-model"
    run_dir = tempfile.gettempdir()

    def __init__(self, data, ok=True, available=True, error=None):
        self.data, self.ok, self.available, self.error = data, ok, available, error

    def enabled(self):
        return True

    def check_available(self):
        return (self.available, None if self.available else "桩：模型不可用")

    def chat_json(self, purpose, system, user, max_tokens=0, validate=None):
        return {"ok": self.ok, "data": self.data, "call_ids": ["L0001"], "error": self.error,
                "model_returned": "stub-returned"}


def _rep():
    return {"result": {
        "kind": "audit",
        "totals": {"total_lines": 2, "materials_usd_presumed": "0.0200", "priced_lines": 1,
                   "fee": {"total_cny": "0", "charged_count": 0, "unit_cny": "20", "charged_codes": [],
                           "exempt_preferred_codes": [], "if_preferred_charged_total_cny": "0"}},
        "verdict_counts": {"可贴": 1, "缺货": 1},
        "lines": [
            {"line_no": 2, "ccode": "C25804", "designators": ["R1"], "qty_total": 1, "verdict": "可贴",
             "asm": {"ok": True, "found": True, "stock": 12345678, "library_type": "base", "preferred": False,
                     "evidence": "E0001"}, "findings": [], "alternatives": None},
            {"line_no": 3, "ccode": "C4944897", "designators": ["C1"], "qty_total": 4, "verdict": "缺货",
             "asm": {"ok": True, "found": True, "stock": 0, "library_type": "expand", "preferred": False,
                     "evidence": "E0002"}, "findings": [], "alternatives": None}],
        "risks": []}}


def para(text, facts=("F001",), title="t"):
    return {"title": title, "text": text, "facts": list(facts)}


class TestCommentaryGuard(unittest.TestCase):
    def run_with(self, paragraphs):
        return make_commentary(_rep(), StubLlm({"paragraphs": paragraphs}))

    def test_good_paragraph_kept(self):
        c = self.run_with([para("本次审计 2 行，其中缺货 1。", ["F001"])])
        self.assertEqual(c["status"], "ok")

    def test_fabricated_code_dropped(self):
        c = self.run_with([para("建议改用 C99999 作为替代。", ["F001"])])
        self.assertEqual(c["status"], "degraded")
        self.assertIn("不存在的料号", c["dropped"][0]["reason"])

    def test_fabricated_number_dropped(self):
        c = self.run_with([para("C25804 的装配库存为 99999999。", ["F001"])])
        self.assertIn("不存在的数字", c["dropped"][0]["reason"])

    def test_verdict_conflict_dropped(self):
        c = self.run_with([para("C4944897 判定可贴。", ["F001"])])   # 证据判定是缺货
        self.assertIn("与证据冲突", c["dropped"][0]["reason"])

    def test_lifecycle_and_direct_replace_dropped(self):
        c = self.run_with([para("C25804 仍在产。", ["F001"]), para("C25804 可直接替换 C4944897。", ["F001"])])
        self.assertEqual(len(c["dropped"]), 2)

    def test_unmeasured_word_allowed_only_when_line_has_unmeasured_outcome(self):
        """可贴行的价格未测（PRC-01 UNMEASURED）时，写「价格未核实」是对的；没有未测项的行写「未核实」仍算冲突。"""
        text = "C25804 的价格未核实。"
        c = self.run_with([para(text, ["F001"])])
        self.assertIn("与证据冲突", c["dropped"][0]["reason"])              # 该行没有未测项：冲突
        rep = _rep()
        rep["result"]["lines"][0]["outcomes"] = [{"rule_id": "PRC-01", "state": "UNMEASURED", "gating": True}]
        rep["result"]["lines"][0]["tri_state"] = "UNMEASURED"
        c = make_commentary(rep, StubLlm({"paragraphs": [para(text, ["F001"])]}))
        self.assertEqual(c["status"], "ok")                                # 该行有未测项：放行
        self.assertTrue(any("三态裁决 UNMEASURED" in f["text"] for f in c["facts"]))   # 事实清单里写明了三态

    def test_negated_compat_phrase_allowed_but_claim_dropped(self):
        ok = self.run_with([para("参数相同不等于可直接替换，也不能据此认定完全兼容。", ["F001"])])
        self.assertEqual(ok["status"], "ok")
        bad = self.run_with([para("C25804 与 C4944897 完全兼容。", ["F001"])])
        self.assertIn("完全兼容", bad["dropped"][0]["reason"])

    def test_guard_off_keeps_everything_structurally_valid(self):
        """guard=False 只在 A/B 对照里用：不做证据校验，结构有效的段落全部保留。"""
        paras = [para("建议改用 C99999 作为替代。", ["F001"]), para("C25804 仍在产。", ["F001"])]
        c = make_commentary(_rep(), StubLlm({"paragraphs": paras}), guard=False)
        self.assertEqual(len(c["paragraphs"]), 2)
        self.assertEqual(c["dropped"], [])
        self.assertFalse(c["guard"])

    def test_bad_fact_reference_dropped(self):
        c = self.run_with([para("本次审计 2 行。", ["F999"])])
        self.assertIn("事实编号", c["dropped"][0]["reason"])

    def test_partial(self):
        c = self.run_with([para("本次审计 2 行。", ["F001"]), para("C99999 很好。", ["F001"])])
        self.assertEqual(c["status"], "partial")
        self.assertEqual(len(c["paragraphs"]), 1)

    def test_unavailable_degrades(self):
        c = make_commentary(_rep(), StubLlm(None, available=False))
        self.assertEqual(c["status"], "degraded")
        self.assertIn("不可用", c["reason"])

    def test_call_failure_degrades(self):
        c = make_commentary(_rep(), StubLlm(None, ok=False, error="boom"))
        self.assertEqual(c["status"], "degraded")

    def test_negated_phrases_allowed(self):
        self.assertFalse(asserts_direct_replacement("参数相同不等于可直接替换"))
        self.assertFalse(asserts_lifecycle("生命周期无来源，未核实，无法判断在产"))


class TestNlParseGuard(unittest.TestCase):
    TEXT = "5V 转 3.3V，500mA，SOT-223，优先基础库的 LDO"

    def test_consistent(self):
        llm = StubLlm({"category": "ldo", "vin_v": 5, "vout_v": 3.3, "iout_a": 0.5, "package": "SOT-223",
                       "library_preference": "base"})
        req, info = parse_nl(self.TEXT, llm)
        self.assertEqual(info["status"], "llm+rules")
        self.assertEqual(str(req["iout_a"]), "0.5")

    def test_ungrounded_value_dropped(self):
        # 模型编造了 12V 输入：原文没有 12，必须丢弃，以原文的 5V 为准
        llm = StubLlm({"category": "ldo", "vin_v": 12, "vout_v": 3.3, "iout_a": 0.5, "package": "SOT-223"})
        req, info = parse_nl(self.TEXT, llm)
        self.assertEqual(str(req["vin"]), "5")
        row = next(r for r in info["rows"] if r["field"] == "vin_v")
        self.assertIn("丢弃", row["basis"])

    def test_llm_fills_gap_only_if_grounded(self):
        text = "帮我找个 LDO，输入 5 伏，输出 3.3 伏，最大 0.5 安，SOT223 封装"
        llm = StubLlm({"category": "ldo", "vin_v": 5, "vout_v": 3.3, "iout_a": 0.5, "package": "SOT-223"})
        req, info = parse_nl(text, llm)
        self.assertEqual((str(req["vin"]), str(req["vout"]), str(req["iout_a"])), ("5", "3.3", "0.5"))
        self.assertTrue(any("仅模型解析" in r["basis"] for r in info["rows"]))

    def test_invented_field_not_in_text(self):
        # 模型给了原文没有的电流：丢弃后缺少必要信息，报错而不是采用
        llm = StubLlm({"category": "ldo", "vin_v": 5, "vout_v": 3.3, "iout_a": 2.0, "package": "SOT-223"})
        with self.assertRaises(ReqError):
            parse_nl("5V 转 3.3V，SOT-223 的 LDO", llm)

    def test_unavailable_falls_back_to_rules(self):
        req, info = parse_nl(self.TEXT, StubLlm(None, available=False))
        self.assertEqual(info["status"], "rules_only")
        self.assertIn("不可用", info["degrade_reason"])
        self.assertEqual(str(req["vout"]), "3.3")

    def test_real_client_unreachable_degrades(self):
        d = tempfile.mkdtemp()
        llm = LlmClient(d, base_url="http://127.0.0.1:1/v1")
        req, info = parse_nl(self.TEXT, llm)
        self.assertEqual(info["status"], "rules_only")


if __name__ == "__main__":
    unittest.main()
