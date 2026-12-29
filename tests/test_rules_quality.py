"""规则库质量：官方规则的 citation 必须与摘录文件逐字对得上；每条规则有正例/反例/检查方法；经验规则有数值限定说明。"""
import copy
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent.rules import RuleSet, load_rules  # noqa: E402
from scripts.check_numbers import load_registry  # noqa: E402


class TestRuleQuality(unittest.TestCase):
    def setUp(self):
        self.rs = load_rules()
        self.counts = load_registry(ROOT)["rules"]

    def _mutated(self, rid, fn):
        rules = copy.deepcopy(self.rs.rules)
        fn(next(r for r in rules if r["id"] == rid))
        return RuleSet(rules, self.rs.files, self.rs.excerpt_path)

    def test_repo_rules_are_valid(self):
        self.assertEqual(self.rs.validate(), [])
        self.assertEqual(len(self.rs.rules), self.counts["total"])

    def test_counts(self):
        kinds = [r["source"]["kind"] for r in self.rs.rules]
        self.assertEqual(kinds.count("official"), self.counts["official"])
        self.assertEqual(kinds.count("heuristic"), self.counts["heuristic"])
        self.assertEqual(sum(1 for r in self.rs.rules if r.get("citation")), self.counts["official"])
        self.assertEqual(sum(1 for r in self.rs.rules if r.get("examples")), self.counts["total"])
        self.assertEqual(sum(1 for r in self.rs.rules if r.get("numeric_note")), self.counts["heuristic"])

    def test_citation_mismatch_is_an_error(self):
        rs = self._mutated("LIB-02", lambda r: r.__setitem__("citation", "Preferred Extended Parts are always free."))
        errs = rs.validate()
        self.assertTrue(any("LIB-02" in e and "citation 与摘录文件不符" in e for e in errs), errs)

    def test_one_word_change_is_detected(self):
        orig = self.rs.get("PKG-03")["citation"]
        rs = self._mutated("PKG-03", lambda r: r.__setitem__("citation", orig.replace("required", "optional")))
        self.assertTrue(any("PKG-03" in e for e in rs.validate()))

    def test_citation_must_come_from_the_rules_own_page(self):
        """把另一页的摘录粘到本规则上：页面小节不同，同样判错。"""
        other = self.rs.get("PKG-03")["citation"]          # 来自价格页
        rs = self._mutated("LIB-02", lambda r: r.__setitem__("citation", other))  # LIB-02 的页面是 FAQ
        self.assertTrue(any("LIB-02" in e for e in rs.validate()))

    def test_official_rule_without_citation(self):
        rs = self._mutated("STK-04", lambda r: r.pop("citation"))
        self.assertTrue(any("STK-04" in e and "缺少 citation" in e for e in rs.validate()))

    def test_missing_excerpt_file(self):
        rs = RuleSet(self.rs.rules, self.rs.files, os.path.join(tempfile.gettempdir(), "no-such-excerpts.md"))
        self.assertTrue(any("找不到摘录文件" in e for e in rs.validate()))

    def test_edited_excerpt_file_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.md")
            with open(self.rs.excerpt_path, encoding="utf-8") as f:
                t = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(t.replace("exempt from the Feeders Loading fee", "charged the Feeders Loading fee"))
            errs = RuleSet(self.rs.rules, self.rs.files, path).validate()
            self.assertTrue(any("LIB-02" in e for e in errs), errs)

    def test_examples_required(self):
        rs = self._mutated("ALT-01", lambda r: r["examples"].pop("negative"))
        self.assertTrue(any("ALT-01" in e and "examples" in e for e in rs.validate()))
        rs = self._mutated("ALT-01", lambda r: r.pop("examples"))
        self.assertTrue(any("ALT-01" in e for e in rs.validate()))

    def test_heuristic_requires_numeric_note(self):
        for rid in ("STK-02", "BOM-02", "BOM-04", "BOM-05", "LDO-04"):
            rs = self._mutated(rid, lambda r: r.pop("numeric_note"))
            self.assertTrue(any(rid in e and "numeric_note" in e for e in rs.validate()), rid)
        rs = self._mutated("STK-02", lambda r: r.__setitem__("numeric_note", "数值限定：10。"))   # 缺来源与不确定性
        self.assertTrue(any("STK-02" in e for e in rs.validate()))

    def test_non_official_rule_must_not_claim_citation(self):
        rs = self._mutated("STK-02", lambda r: r.__setitem__("citation", "x"))
        self.assertTrue(any("STK-02" in e and "不应带 citation" in e for e in rs.validate()))


if __name__ == "__main__":
    unittest.main()
