"""三态裁决、退出码、证据链两步校验（含负例）、只读契约的单元测试。

全部使用提交在仓库里的合成数据（test_cases/tc6_mutants），不联网，CI 可跑。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bom_agent import live, readonly  # noqa: E402
from bom_agent.manifest import verify_run  # noqa: E402
from bom_agent.verdict import FAIL, PASS, UNMEASURED, aggregate, combine, outcome, summarize  # noqa: E402

TC6 = os.path.join(ROOT, "test_cases", "tc6_mutants")
SYN = os.path.join(TC6, "synthetic")
BOM_AGENT = os.path.join(ROOT, "bom-agent")


def cli(args):
    return subprocess.run([sys.executable, BOM_AGENT] + args, capture_output=True, text=True)


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jdump(p, o):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1)


class TestVerdictLayer(unittest.TestCase):
    def test_aggregate_rules(self):
        o = outcome
        self.assertEqual(aggregate([o("A", PASS, "")]), PASS)
        self.assertEqual(aggregate([o("A", PASS, ""), o("B", UNMEASURED, "")]), UNMEASURED)
        self.assertEqual(aggregate([o("A", UNMEASURED, ""), o("B", FAIL, "")]), FAIL)     # FAIL 优先于 UNMEASURED
        self.assertEqual(aggregate([]), UNMEASURED)                                       # 什么都没测不能算通过
        # 非门控与永久项不影响汇总
        self.assertEqual(aggregate([o("A", PASS, ""), o("B", FAIL, "", gating=False)]), PASS)
        self.assertEqual(aggregate([o("A", PASS, ""), o("LCY-01", UNMEASURED, "", permanent=True)]), PASS)
        self.assertEqual(combine(PASS, UNMEASURED, FAIL), FAIL)
        with self.assertRaises(ValueError):
            o("A", "MAYBE", "")

    def test_summarize_exit_codes(self):
        self.assertEqual(summarize([outcome("A", PASS, "")])["exit_code"], 0)
        self.assertEqual(summarize([outcome("A", FAIL, "")])["exit_code"], 1)
        self.assertEqual(summarize([outcome("A", UNMEASURED, "")])["exit_code"], 2)


class TestExitCodes(unittest.TestCase):
    """进程退出码：0/1/2 是裁决，>=64 是工具错误；argparse 的默认 2 已改为 64。"""

    def _audit(self, bom, out, extra=()):
        return cli(["audit", "--bom", os.path.join(TC6, bom), "--replay", SYN, "--no-snapshot", "--out", out] + list(extra))

    def test_audit_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._audit("input_clean.csv", os.path.join(tmp, "c")).returncode, 0)
            self.assertEqual(self._audit("input_mutants.csv", os.path.join(tmp, "m"), ["--no-retail"]).returncode, 1)
            self.assertEqual(self._audit("input_unmeasured.csv", os.path.join(tmp, "u"), ["--no-retail"]).returncode, 2)

    def test_tool_errors_are_not_verdicts(self):
        self.assertEqual(cli(["audit"]).returncode, 64)                       # 缺必需参数
        self.assertEqual(cli(["nosuchcmd"]).returncode, 64)
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "bad.csv")
            with open(bad, "w") as f:
                f.write("foo,bar\n1,2\n")
            r = cli(["audit", "--bom", bad, "--no-live", "--no-snapshot", "--out", os.path.join(tmp, "o")])
            self.assertEqual(r.returncode, 65, r.stderr)                      # 表头无法识别
            r = cli(["audit", "--bom", os.path.join(tmp, "nope.csv"), "--no-live", "--no-snapshot", "--out", os.path.join(tmp, "o2")])
            self.assertIn(r.returncode, (65, 66), r.stderr)

    def test_outcomes_carry_rule_id_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "m")
            self._audit("input_mutants.csv", out, ["--no-retail"])
            res = jload(os.path.join(out, "run.json"))["result"]
            self.assertTrue(res["outcomes"])
            for o in res["outcomes"]:
                self.assertTrue(o["rule_id"])
                self.assertIn(o["state"], (PASS, FAIL, UNMEASURED))
            # 永久未核实的生命周期不计入退出码
            lcy = [o for o in res["outcomes"] if o["rule_id"] == "LCY-01" and o["permanent"]]
            self.assertEqual(len(lcy), 1)
            self.assertFalse(lcy[0]["gating"])

    def test_no_data_is_never_pass(self):
        """--no-live：所有库存/价格无法取得，裁决必须是 UNMEASURED（退出码 2），不是 PASS。"""
        with tempfile.TemporaryDirectory() as tmp:
            r = cli(["audit", "--bom", os.path.join(TC6, "input_clean.csv"), "--no-live", "--no-snapshot",
                     "--out", os.path.join(tmp, "o")])
            self.assertEqual(r.returncode, 2, r.stdout[-400:])
            res = jload(os.path.join(tmp, "o", "run.json"))["result"]
            self.assertTrue(all(l["tri_state"] == UNMEASURED for l in res["lines"]))

    def test_no_rules_mode_only_checks_stock(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "a")
            self._audit("input_mutants.csv", out, ["--no-retail", "--no-rules"])
            res = jload(os.path.join(out, "run.json"))["result"]
            self.assertEqual({o["rule_id"] for o in res["outcomes"]}, {"STK-01", "STK-03"})


class TestEvidenceChain(unittest.TestCase):
    """manifest 两步校验与负例：改动/删除一个响应、改动报告里的数字，verify 必须失败（退出码 1）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fx = os.path.join(self.tmp, "fx")
        shutil.copytree(SYN, self.fx)                      # 回放目录的副本：可以放心篡改
        self.run = os.path.join(self.tmp, "run")
        r = cli(["audit", "--bom", os.path.join(TC6, "input_clean.csv"), "--replay", self.fx, "--no-snapshot", "--out", self.run])
        self.assertEqual(r.returncode, 0, r.stdout[-300:] + r.stderr)
        r = cli(["report", "--run", self.run, "--llm", "off"])
        self.assertEqual(r.returncode, 0, r.stdout[-300:] + r.stderr)
        self.raw = os.path.join(self.fx, "raw")

    def test_untampered_passes(self):
        r = cli(["verify", "--run", self.run])
        self.assertEqual(r.returncode, 0, r.stdout)
        res = verify_run(self.run, jload(os.path.join(self.run, "report.json")))
        self.assertEqual(res["state"], PASS)
        self.assertEqual(res["step1"]["failed"], 0)
        self.assertGreater(res["step2"]["total"], 20)

    def test_manifest_has_hashes_and_paths_but_no_values(self):
        m = jload(os.path.join(self.run, "manifest.json"))
        self.assertFalse(m["values_included"])
        self.assertEqual(len(m["entries"]), 12)           # 6 个 3b + 6 个 3a
        for e in m["entries"]:
            self.assertRegex(e["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(e["field_paths"])
        paths = [p for e in m["entries"] for p in e["field_paths"]]
        self.assertTrue(any(p.endswith(".stockCount") for p in paths))
        self.assertTrue(any(p.endswith("body.result.stockNumber") for p in paths))
        text = json.dumps(m)
        for secret in ("90000", "SYN-R-10K"):              # 清单里不含接口数值
            self.assertNotIn(secret, text)

    def test_tamper_fixture_response_fails_step1(self):
        p = os.path.join(self.raw, "assembly_C999000101.json")
        rec = jload(p)
        rec["body"]["data"]["componentPageInfo"]["list"][0]["stockCount"] += 1
        jdump(p, rec)
        r = cli(["verify", "--run", self.run])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("哈希不一致", r.stdout)
        res = verify_run(self.run, jload(os.path.join(self.run, "report.json")))
        self.assertEqual(res["state"], FAIL)
        self.assertEqual(res["step1"]["failed"], 1)
        self.assertGreaterEqual(res["step2"]["failed"], 1)   # 数值也对不上了

    def test_whitespace_only_tamper_still_fails(self):
        """哈希按字节算：内容语义不变、只改格式也会被发现（说明校验的是文件而不是解析结果）。"""
        p = os.path.join(self.raw, "assembly_C999000102.json")
        with open(p, "a", encoding="utf-8") as f:
            f.write("\n")
        self.assertEqual(cli(["verify", "--run", self.run]).returncode, 1)

    def test_delete_fixture_response_fails(self):
        os.remove(os.path.join(self.raw, "assembly_C999000103.json"))
        r = cli(["verify", "--run", self.run])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("不存在", r.stdout)
        # report --verify 在原始响应被删之后重新生成报告：同样失败
        r = cli(["report", "--run", self.run, "--llm", "off", "--verify"])
        self.assertEqual(r.returncode, 1, r.stdout[-500:])

    def test_tamper_reported_stock_fails_step2_only(self):
        p = os.path.join(self.run, "report.json")
        rep = jload(p)
        rep["result"]["lines"][0]["asm"]["stock"] += 123
        jdump(p, rep)
        res = verify_run(self.run, jload(p))
        self.assertEqual(res["step1"]["failed"], 0)          # 原始响应没动，哈希仍然一致
        self.assertGreaterEqual(res["step2"]["failed"], 1)
        self.assertEqual(res["state"], FAIL)
        self.assertEqual(cli(["verify", "--run", self.run]).returncode, 1)

    def test_tamper_reported_price_fails_step2(self):
        p = os.path.join(self.run, "report.json")
        rep = jload(p)
        rep["rows"][0]["unit_price"] = "0.0001"              # 报告表里的单价不在原始响应的任何价格档里
        jdump(p, rep)
        res = verify_run(self.run, jload(p))
        self.assertEqual(res["state"], FAIL)
        self.assertTrue(any("unit_price" in c["name"] for c in res["step2"]["checks"] if not c["pass"]))

    def test_wrong_tier_subtotal_and_fee_fail_step2(self):
        path = os.path.join(self.run, "report.json")
        original = jload(path)
        # 首行只需两件，故意改用十件档。每次只改一个字段。
        wrong_price = original["result"]["lines"][0]["asm"]["prices"][1][2]
        for target, field, value in (("lines", "unit_price", wrong_price), ("rows", "unit_price", wrong_price),
                                     ("lines", "subtotal", "1"), ("rows", "subtotal", "1"),
                                     ("fee", "total_cny", "0")):
            with self.subTest(target=target, field=field):
                rep = json.loads(json.dumps(original))
                obj = {"lines": rep["result"]["lines"][0], "rows": rep["rows"][0],
                       "fee": rep["result"]["totals"]["fee"]}[target]
                self.assertNotEqual(obj[field], value)
                obj[field] = value
                jdump(path, rep)
                result = cli(["verify", "--run", self.run])
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("FAIL", result.stdout)
                self.assertIn(field, result.stdout)
                self.assertEqual(verify_run(self.run, rep)["step1"]["failed"], 0)

    def test_tamper_reported_retail_stock_fails_step2(self):
        p = os.path.join(self.run, "report.json")
        rep = jload(p)
        rep["rows"][1]["retail_stock"] = 1
        jdump(p, rep)
        res = verify_run(self.run, jload(p))
        self.assertEqual(res["state"], FAIL)
        self.assertTrue(any("retail_stock" in c["name"] for c in res["step2"]["checks"] if not c["pass"]))

    def test_no_manifest_is_unmeasured_not_pass(self):
        os.remove(os.path.join(self.run, "manifest.json"))
        r = cli(["verify", "--run", self.run])
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(verify_run(self.run, None)["state"], UNMEASURED)

    def test_manifest_without_entries_is_unmeasured(self):
        """全部走 --no-live 的运行没有任何原始响应：没有可校验的东西，必须是 UNMEASURED。"""
        out = os.path.join(self.tmp, "nolive")
        cli(["audit", "--bom", os.path.join(TC6, "input_clean.csv"), "--no-live", "--no-snapshot", "--out", out])
        self.assertEqual(verify_run(out, None)["state"], UNMEASURED)


class TestSampleManifest(unittest.TestCase):
    """提交在仓库里的样例清单必须与提交的合成响应一致，且只含合成数据。"""

    def test_sample_manifest_matches_synthetic_fixtures(self):
        from bom_agent.manifest import verify_hashes
        m = jload(os.path.join(ROOT, "docs", "examples", "run-manifest.sample.json"))
        self.assertEqual(len(m["entries"]), 12)
        self.assertEqual([c for c in verify_hashes(m) if not c["pass"]], [])
        for e in m["entries"]:
            self.assertTrue(e["path"].startswith("test_cases/tc6_mutants/synthetic/raw/"), e["path"])
            self.assertRegex(e["code"], r"^C9990\d{5}$")      # 合成 C 码，不对应真实料号
        self.assertFalse(m["values_included"])


class TestReadOnlyContract(unittest.TestCase):
    def test_allowlist_blocks_write_like_endpoints(self):
        ok = [("POST", live.URL_ASSEMBLY), ("GET", live.URL_RETAIL % "C25804")]
        for m, u in ok:
            live.assert_request_allowed(m, u)
        bad = [("POST", "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/addSmtComponent"),
               ("POST", "https://jlcpcb.com/api/overseas-pcb-order/v1/order/submit"),
               ("PUT", live.URL_ASSEMBLY), ("DELETE", live.URL_ASSEMBLY), ("GET", live.URL_ASSEMBLY),
               ("GET", "https://passport.jlcpcb.com/login"), ("GET", "https://wmsc.lcsc.com/ftps/wm/cart/add"),
               ("GET", "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=C1;rm")]
        for m, u in bad:
            with self.assertRaises(live.ReadOnlyViolation, msg="%s %s" % (m, u)):
                live.assert_request_allowed(m, u)

    def test_http_layer_enforces_allowlist_before_any_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            from bom_agent.trace import Trace
            tr = Trace(tmp)
            self.addCleanup(tr.close)
            c = live.LiveClient(tr, os.path.join(tmp, "raw"))
            with self.assertRaises(live.ReadOnlyViolation):
                c._http("POST", "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/addToCart", body={})
            self.assertEqual(c.requests_made, 0)

    def test_static_self_check_passes_and_detects_violations(self):
        r = readonly.self_check()
        self.assertEqual(r["state"], PASS, r["problems"])
        self.assertEqual(len(r["endpoints"]), 2)
        saved = live.READONLY_ENDPOINTS
        try:
            live.READONLY_ENDPOINTS = saved + (("POST", "exact", "https://jlcpcb.com/api/x/shoppingCart/addToCart"),)
            r = readonly.self_check()
            self.assertEqual(r["state"], FAIL)
            self.assertTrue(r["problems"])
        finally:
            live.READONLY_ENDPOINTS = saved

    def test_doctor_prints_readonly_declaration(self):
        r = cli(["doctor", "--no-network", "--json"])
        self.assertIn(r.returncode, (0, 1, 2), r.stderr)
        out = json.loads(r.stdout)
        ro = [c for c in out["checks"] if c["rule_id"] == "DOC-READONLY"]
        self.assertEqual(len(ro), 1)
        self.assertEqual(ro[0]["state"], PASS)
        self.assertIn("全流程只读", ro[0]["detail"])
        # 没有网络时接口项是 UNMEASURED，不是 FAIL
        self.assertEqual({c["rule_id"]: c["state"] for c in out["checks"]}["DOC-3B"], UNMEASURED)


if __name__ == "__main__":
    unittest.main()
