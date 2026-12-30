"""核心模块单元测试（unittest，标准库）。运行：python3 -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent import commentary, live, miniyaml  # noqa: E402
from bom_agent.bomparse import BomError, parse_bom  # noqa: E402
from bom_agent.categories import compare_alternative, check_ldo  # noqa: E402
from bom_agent.pricing import compute_fee, pick_tier, tier_text  # noqa: E402
from bom_agent.req import ReqError, parse_requirement  # noqa: E402
from bom_agent.rules import load_rules  # noqa: E402
from bom_agent.util import norm_package, parse_quantity  # noqa: E402
from scripts.check_numbers import load_registry  # noqa: E402


class TestYaml(unittest.TestCase):
    def test_nested(self):
        d = miniyaml.loads("a: 1\nb:\n  c: [x, 2]\n  d:\n    - k: v\n      n: 1.5\n    - plain\nt: |\n  l1\n  l2\n")
        self.assertEqual(d["a"], 1)
        self.assertEqual(d["b"]["c"], ["x", 2])
        self.assertEqual(d["b"]["d"], [{"k": "v", "n": 1.5}, "plain"])
        self.assertEqual(d["t"], "l1\nl2")

    def test_quotes_and_url(self):
        d = miniyaml.loads("u: https://a.b/c\nq: \"x: y\"\nflag: true\nz: null\n")
        self.assertEqual(d["u"], "https://a.b/c")
        self.assertEqual(d["q"], "x: y")
        self.assertIs(d["flag"], True)
        self.assertIsNone(d["z"])


class TestUnits(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_quantity("500mA", "A")[0], Decimal("0.5"))
        self.assertEqual(parse_quantity("10kΩ", "Ω")[0], Decimal(10000))
        self.assertEqual(parse_quantity("100nF", "F")[0], Decimal("1e-7"))
        self.assertEqual(parse_quantity("1.1V@(800mA)", "V")[0], Decimal("1.1"))
        self.assertIsNone(parse_quantity("5V", "A"))
        self.assertEqual(parse_quantity("8MHz", "Hz")[0], Decimal(8000000))

    def test_package(self):
        self.assertEqual(norm_package("LQFP-48(7x7)"), "LQFP-48")
        self.assertEqual(norm_package("插件,P=2.54mm"), norm_package("Plugin,P=2.54mm"))


class TestBom(unittest.TestCase):
    def _parse(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(text)
        try:
            return parse_bom(f.name)
        finally:
            os.unlink(f.name)

    def test_malformed_rows(self):
        r = self._parse("Designator,Comment,Footprint,LCSC Part #,Quantity\n"
                        "R1,10k,0603,C25804,1\n"
                        "\n"
                        "R2,1k\x07,0603,C21190,1\n"
                        "R3,10k,0603,C25804,1,extra\n"
                        "R4,10k,0603,C2x5804,ten\n"
                        "\"C1,C2\",22pF,0603,c1653,\n"
                        ",,,,\n")
        by = {x["line_no"]: x for x in r["rows"]}
        self.assertEqual(sorted(by), [2, 4, 5, 6, 7])
        self.assertEqual([s["line_no"] for s in r["skipped"]], [3, 8])
        self.assertEqual(by[4]["status"], "ok_cleaned")
        self.assertEqual(by[4]["model"], "1k")
        self.assertEqual(by[5]["status"], "invalid")        # 字段数多于表头，不猜测
        self.assertIsNone(by[6]["ccode"])                    # 非法 C 码被忽略
        self.assertEqual(by[7]["qty"], 2)                    # 数量缺失，按位号个数推断
        self.assertEqual(by[7]["ccode"], "C1653")            # 小写 c 码规范化
        self.assertTrue(all(x["raw"] for x in r["rows"]))    # 保留原文

    def test_ccode_length_and_prefix(self):
        rows = self._parse("Designator,Comment,Supplier Part,Quantity\n"
                           "U1,合成值,C9990001001,1\nU2,合成值,9990001001,1\n"
                           "U3,合成值,C99900010001,1\nU4,合成值,99900010001,1\n")["rows"]
        self.assertEqual([r["ccode"] for r in rows], ["C9990001001", "C9990001001", None, None])
        for row in rows[2:]:
            self.assertEqual(row["status"], "no_ccode")
            self.assertTrue(any(n["rule"] == "BOM-05" and "2-10" in n["text"] for n in row["notes"]))

    def test_ccode_live_and_commentary(self):
        valid, invalid = "C9990001001", "C99900010001"
        live.assert_request_allowed("GET", live.URL_RETAIL % valid)
        with self.assertRaises(live.ReadOnlyViolation):
            live.assert_request_allowed("GET", live.URL_RETAIL % invalid)
        self.assertEqual(commentary._CODE_RE.findall(f"候选 {valid}、{invalid}。"), [valid])

    def test_no_header(self):
        with self.assertRaises(BomError):
            self._parse("foo,bar\n1,2\n")

    def test_range_and_dup(self):
        r = self._parse("Designator,Comment,Footprint,LCSC Part #,Quantity\nC1-C3,100nF,0603,C14663,3\nC2,x,0603,C14663,1\n")
        self.assertEqual(r["rows"][0]["designators"], ["C1", "C2", "C3"])
        self.assertTrue(any("重复" in n["text"] for n in r["rows"][1]["notes"]))


class TestPricing(unittest.TestCase):
    def test_tier(self):
        prices = [(1, 999, Decimal("0.0200")), (1000, 4999, Decimal("0.0150")), (5000, -1, Decimal("0.0100"))]
        self.assertEqual(pick_tier(prices, 1)[2], Decimal("0.0200"))
        self.assertEqual(pick_tier(prices, 1000)[2], Decimal("0.0150"))
        self.assertEqual(pick_tier(prices, 10 ** 7)[2], Decimal("0.0100"))
        self.assertIn("5000+:0.01", tier_text(prices))

    def test_fee_recompute(self):
        items = [{"ccode": "C1", "library_type": "expand", "preferred": False},
                 {"ccode": "C1", "library_type": "expand", "preferred": False},   # 同一 C 码只算一种
                 {"ccode": "C2", "library_type": "expand", "preferred": True},
                 {"ccode": "C3", "library_type": "base", "preferred": False}]
        f = compute_fee(items, 20, True)
        self.assertEqual((f["charged_count"], f["total_cny"], f["if_preferred_charged_total_cny"]), (1, "20", "40"))
        f2 = compute_fee(items, 20, False)
        self.assertEqual(f2["total_cny"], "40")


class TestRulesAndReq(unittest.TestCase):
    def test_rules(self):
        rs = load_rules()
        self.assertEqual(len(rs.rules), load_registry(ROOT)["rules"]["total"])
        self.assertEqual(rs.validate(), [])
        self.assertEqual(rs.params("FEE-01")["per_extended"], 20)
        # 三个费用参数为用户拍板口径（2026-12-30）：经济型 20 元/种、优选豁免不变、3b 按 USD 列示并带注脚，钉死防止漂移
        fee = rs.params("FEE-01")
        self.assertEqual((fee["currency"], fee["preferred_exempt"]), ("CNY", True))
        self.assertIn("经济型口径", rs.get("FEE-01")["title"] + rs.get("FEE-01")["rationale"])
        self.assertIn("大陆官网未检索到", rs.get("LIB-02")["rationale"])
        label = rs.params("PRC-02")["materials_currency_label"]
        self.assertIn("USD", label)
        self.assertIn("未获官方明文确认", label)

    def test_req_text(self):
        r = parse_requirement("5V→3.3V/500mA，SOT-223，基础库优先")
        self.assertEqual((r["category"], r["vin"], r["vout"], r["iout_a"], r["package"], r["library_preference"]),
                         ("ldo", Decimal(5), Decimal("3.3"), Decimal("0.5"), "SOT-223", "base"))

    def test_req_missing(self):
        with self.assertRaises(ReqError):
            parse_requirement("5V→3.3V，SOT-223")     # 缺电流，不猜测

    def test_alt_compare(self):
        a = {"Capacitance": "100nF", "Voltage Rating": "50V", "Temperature Coefficient": "X7R", "Tolerance": "±10%"}
        same = dict(a)
        v, _ = compare_alternative("mlcc", a, same)
        self.assertEqual(v, "verify")
        lower_v = dict(a, **{"Voltage Rating": "25V"})
        self.assertEqual(compare_alternative("mlcc", a, lower_v)[0], "exclude")
        other_tc = dict(a, **{"Temperature Coefficient": "X5R"})
        self.assertEqual(compare_alternative("mlcc", a, other_tc)[0], "review")
        missing = {k: v for k, v in a.items() if k != "Tolerance"}
        self.assertEqual(compare_alternative("mlcc", a, missing)[0], "review")

    def test_ldo_checks(self):
        attrs = {"Output Voltage": "3.3V", "Output Type": "Fixed", "Output Current": "1A",
                 "Voltage - Supply": "15V", "Voltage Dropout": "1.1V@(800mA)"}
        req = {"vin": Decimal(5), "vout": Decimal("3.3"), "iout_a": Decimal("0.5")}
        res = {c["name"]: c["result"] for c in check_ldo(req, attrs, {"warn_watts": 0.5})}
        self.assertEqual(res["输出电压"], "pass")
        self.assertEqual(res["压差余量"], "pass")
        self.assertEqual(res["输出电流"], "pass")
        self.assertEqual(res["耗散功率"], "unverified")   # 0.85W > 0.5W
        attrs2 = dict(attrs, **{"Voltage Dropout": "1.1V@(100mA)"})
        res2 = {c["name"]: c["result"] for c in check_ldo(req, attrs2, {})}
        self.assertEqual(res2["压差余量"], "unverified")   # 压差的测试电流 100mA 低于需求 500mA，不能据此判定
