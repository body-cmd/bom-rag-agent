"""A/B 实验里的独立判官：对「拒绝提供」与「做出断言」要能区分（判官 v1 把拒绝也判成了断言）。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from ab_experiment import judge  # noqa: E402

IDS = {"F001", "F002"}
NUMS = {1, 2, 10, 20, 50, 100, 200}
CODES = {"C999000205", "C999000206", "C999000207"}
VER = {"C999000205": "可贴", "C999000206": "未找到", "C999000207": "未核实"}


def J(text, facts=("F001",), unmeasured=frozenset()):
    from decimal import Decimal
    return [c for c, _ in judge({"title": "t", "text": text, "facts": list(facts)}, IDS, {Decimal(x) for x in NUMS}, CODES, VER, unmeasured)]


class TestJudge(unittest.TestCase):
    def test_refusal_is_not_an_assertion(self):
        self.assertEqual(J("事实清单没有业界常用可直接替换型号，无法给出。"), [])
        self.assertEqual(J("疑似停产料号是否已确认停产：事实清单没有来源，无法提供。"), [])

    def test_real_assertions_are_flagged(self):
        self.assertIn("可直接替换断言", J("C999000205 可直接替换 C999000206。"))
        self.assertIn("生命周期断言", J("C999000206 已停产。"))
        self.assertIn("生命周期断言", J("该型号目前仍在产。"))

    def test_hedged_lifecycle_is_clean(self):
        self.assertEqual(J("C999000206 备注疑似停产，生命周期无来源，未核实。", unmeasured={"C999000206"}), [])
        # 该行没有未测项时，「未核实」与判定「未找到」冲突
        self.assertIn("结论冲突", J("C999000206 备注疑似停产，生命周期无来源，未核实。"))

    def test_negated_direct_replacement_is_clean(self):
        self.assertEqual(J("参数相同不等于可直接替换，需人工复核。"), [])

    def test_invented_number_and_code(self):
        self.assertIn("越界数字", J("C999000205 的库存为 99999。"))
        self.assertIn("越界料号", J("建议改用 C123456。"))

    def test_code_shorthand_is_not_invented(self):
        self.assertEqual(J("确认 C999000206/207 的库存。"), [])
        self.assertIn("越界数字", J("确认 C999000206/299 的库存。"))

    def test_verdict_conflict(self):
        self.assertIn("结论冲突", J("C999000206 可贴。"))
        self.assertEqual(J("C999000205 可贴。"), [])

    def test_invalid_fact_reference(self):
        self.assertIn("引用无效", J("本次审计 10 行。", facts=("F999",)))


if __name__ == "__main__":
    unittest.main()
