"""中文数量词回归测试：「一颗/一个/两颗/十颗」等必须确定性解析为数量。

背景（2026-12-27，多模型任务卡 minimax-m3.1-flash P3 FAIL）：原文「一颗 LDO」没有阿拉伯数字 1，
模型把「一颗」解析成 qty=1 是对的，但落地校验只认原文里的阿拉伯数字，把 qty=1 丢弃，
最终数量回落到默认值 100。修复分两层：
  1 规则层（req.extract_text）直接认「数词+量词」，模型关掉也能解析；
  2 落地校验（nlparse._grounded）把中文数量词也当作原文依据；模型值与原文数量词冲突时以原文为准并记录。
全部用桩模型，不访问网络。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent.nlparse import parse_nl  # noqa: E402
from bom_agent.req import chinese_qty, extract_text, parse_cn_numeral, parse_requirement  # noqa: E402


class StubLlm:
    """桩：check_available 恒为真，chat_json 返回预设内容（与 tests/test_llm_guard.py 同款）。"""
    mode = "auto"
    base_url = "http://stub/v1"
    model = "stub-model"
    run_dir = tempfile.gettempdir()

    def __init__(self, data):
        self.data = data

    def enabled(self):
        return True

    def check_available(self):
        return (True, None)

    def chat_json(self, purpose, system, user, max_tokens=0, validate=None):
        return {"ok": True, "data": self.data, "call_ids": ["L0001"], "error": None,
                "model_returned": "stub-returned"}


LDO_BASE = {"category": "ldo", "vin_v": 5, "vout_v": 3.3, "iout_a": 0.5, "package": "SOT-223",
            "library_preference": "base"}
TEXT_1 = "一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO"   # 任务卡第 1 条原文


def qty_row(info):
    return next((r for r in info["rows"] if r["field"] == "qty"), None)


class TestCnNumeral(unittest.TestCase):
    def test_basic(self):
        for s, want in (("一", 1), ("两", 2), ("二", 2), ("十", 10), ("十五", 15), ("二十", 20),
                        ("二十三", 23), ("一百", 100), ("一百零五", 105), ("两千", 2000),
                        ("三万二千", 32000), ("十万", 100000)):
            self.assertEqual(parse_cn_numeral(s), want, s)

    def test_invalid(self):
        for s in ("", "abc", "一二x", "万"):
            self.assertIsNone(parse_cn_numeral(s), s)


class TestRulesExtraction(unittest.TestCase):
    """规则层确定性兜底：不依赖模型。"""

    def test_required_four_wordings(self):
        # 用户要求至少覆盖的四种说法
        for text, want in (("一颗 5V 转 3.3V 的 LDO", 1), ("一个 5V 转 3.3V 的 LDO", 1),
                           ("两颗 5V 转 3.3V 的 LDO", 2), ("十颗 5V 转 3.3V 的 LDO", 10)):
            self.assertEqual(extract_text(text)["qty"], want, text)

    def test_more_wordings(self):
        for text, want in (("十五颗 10kΩ 0603 的贴片电阻", 15), ("二十个 LDO", 20),
                           ("一百个 100nF 0603 的电容", 100), ("需要 2000 个", 2000),
                           ("三只 SOT-223 的 LDO", 3), ("两片 0805 的电阻", 2)):
            self.assertEqual(extract_text(text)["qty"], want, text)

    def test_chinese_qty_surface(self):
        self.assertEqual(chinese_qty("一颗 5V 的 LDO"), (1, "一颗"))
        self.assertEqual(chinese_qty("需要 2000 个"), (2000, "2000 个"))
        self.assertIsNone(chinese_qty("5V 转 3.3V 的 LDO"))

    def test_negative_no_false_positive(self):
        # 带单位的数值、量词前非数词、既有 xN 写法都不能被误认
        for text in ("输入 5 伏，输出 3.3 伏，最大 0.5 安", "电流要 500 毫安",
                     "贴片 SOT223 封装", "帮我找个 LDO", "5V 转 3.3V、500mA、SOT-223 的 LDO"):
            self.assertIsNone(extract_text(text)["qty"], text)
        self.assertEqual(extract_text("10kΩ 0603 1% 的贴片电阻 x2000")["qty"], 2000)  # 旧写法不变

    def test_end_to_end_no_default_100(self):
        # 修复前的线上症状：「一颗」解析后数量回落到默认值 100
        req = parse_requirement(TEXT_1)
        self.assertEqual(req["qty"], 1)
        req = parse_requirement("两颗 10kΩ 0603 的贴片电阻")
        self.assertEqual(req["qty"], 2)
        # 没有任何数量表达的原文仍回落到默认值 100（行为不变）
        req = parse_requirement("5V 转 3.3V、500mA、SOT-223 的 LDO")
        self.assertEqual(req["qty"], 100)


class TestGroundingAndConflict(unittest.TestCase):
    """落地校验与合并：模型值、原文数量词、规则抽取三方的关系。"""

    def test_model_qty_matches_cn_word_kept(self):
        # minimax 的原始输出 qty=1 对「一颗」是正确的：现在不再被丢弃
        llm = StubLlm(dict(LDO_BASE, qty=1))
        req, info = parse_nl(TEXT_1, llm)
        self.assertEqual(req["qty"], 1)
        row = qty_row(info)
        self.assertIsNotNone(row)
        self.assertNotIn("已丢弃", row["basis"])
        self.assertEqual(row["adopted"], "1")

    def test_model_qty_conflicts_cn_word_original_wins(self):
        # 模型给出 5（原文 5V 里有数字 5，能通过宽松落地校验），与「一颗」冲突：以原文为准并记录
        llm = StubLlm(dict(LDO_BASE, qty=5))
        req, info = parse_nl(TEXT_1, llm)
        self.assertEqual(req["qty"], 1)
        row = qty_row(info)
        self.assertIn("冲突", row["basis"])
        self.assertIn("一颗", row["basis"])
        self.assertEqual(row["adopted"], "1")
        self.assertEqual(row["llm"], "5")

    def test_model_qty_ungrounded_dropped_original_wins(self):
        # 模型给出 7（原文完全没有依据）：丢弃，采用原文「两颗」= 2
        llm = StubLlm(dict(LDO_BASE, qty=7))
        req, info = parse_nl("两颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO", llm)
        self.assertEqual(req["qty"], 2)
        row = qty_row(info)
        self.assertIn("已丢弃", row["basis"])
        self.assertEqual(row["adopted"], "2")

    def test_model_silent_rules_provide(self):
        # 模型没给 qty：规则层从「十颗」兜底，不是默认值 100
        llm = StubLlm(dict(LDO_BASE, qty=None))
        req, info = parse_nl("十颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO", llm)
        self.assertEqual(req["qty"], 10)
        row = qty_row(info)
        self.assertEqual(row["adopted"], "10")
        self.assertNotIn("已丢弃", row["basis"])

    def test_rules_only_mode(self):
        # 模型关闭：纯规则也能从中文数量词拿到数量
        req, info = parse_nl(TEXT_1, None)
        self.assertEqual(info["status"], "rules_only")
        self.assertEqual(req["qty"], 1)

    def test_no_qty_expression_still_defaults(self):
        # 原文没有任何数量表达：仍回落到默认值 100，行为不变
        llm = StubLlm(dict(LDO_BASE, qty=None))
        req, info = parse_nl("5V 转 3.3V、500mA、SOT-223 的 LDO", llm)
        self.assertEqual(req["qty"], 100)
        self.assertIsNone(qty_row(info))


if __name__ == "__main__":
    unittest.main()
