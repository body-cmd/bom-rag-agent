"""数字单一来源审计脚本自身的测试：能发现过期数字，不会误报。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check_numbers as cn  # noqa: E402

REG = {"unit_tests": 100, "assertions": {"tc1": 10, "tc2": 20, "tc3": 30, "tc4": 40, "tc5": 50, "tc6": 60, "total": 210},
       "rules": {"total": 30, "official": 11, "heuristic": 5}, "models": {"tested": 4, "all_pass": 2},
       "cases": {"total": 6}, "tc6": {"mutants": 10}}


class TestScan(unittest.TestCase):
    def test_consistent_text_has_no_problems(self):
        t = "100 个单元测试；共 210 条断言；30 条规则；4 个模型；2 个模型全部通过；6 个用例；TC1 10、TC6 60）；10 个变异\n| TC3 | 说明 | 30 |\n"
        self.assertEqual(cn.scan_text(t, REG), [])

    def test_stale_numbers_are_found(self):
        t = "35 个单元测试，共 196 条断言，3 个模型通过，5 个用例，TC1 49、TC2 40）\n| TC4 | x | 39 |\n"
        probs = cn.scan_text(t, REG, "x.md")
        joined = "\n".join(probs)
        for needle in ("35", "196", "3 个模型通过", "5 个用例", "TC1 的断言数写成 49", "TC4 的断言数写成 39"):
            self.assertIn(needle, joined)

    def test_repo_registry_matches_repo_docs(self):
        """仓库里真实的文档与登记值一致（不现场重算，重算由 CI 里的脚本步骤负责）。"""
        reg = cn.load_registry(ROOT)
        self.assertEqual(len(cn.scan_text("TC7 0、TC8 0）", reg)), 2)
        problems = []
        import glob
        for g in cn.SCAN_GLOBS:
            for path in glob.glob(os.path.join(ROOT, g)):
                rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
                if rel in cn.HISTORICAL or rel in cn.GENERATED:
                    continue
                with open(path, encoding="utf-8") as f:
                    problems += cn.scan_text(f.read(), reg, rel)
        self.assertEqual(problems, [])
        self.assertEqual(sum(reg["assertions"]["tc%d" % i] for i in range(1, reg["cases"]["total"] + 1)), reg["assertions"]["total"])


if __name__ == "__main__":
    unittest.main()
