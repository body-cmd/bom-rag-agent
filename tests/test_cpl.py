"""BOM 与贴片坐标核对。全部使用临时合成文件和 TC6 合成回放。"""
import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from bom_agent import cli, mcp, readonly
from bom_agent.bomparse import BomError
from bom_agent.cplcheck import check_cpl
from bom_agent.cplparse import parse_cpl

ROOT = Path(__file__).resolve().parents[1]
REPLAY = ROOT / "test_cases/tc6_mutants/synthetic"


class CplTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "run"
        self.bom = self.root / "bom.csv"
        self.bom.write_text("Designator,Comment,Footprint,LCSC Part #,Quantity\nR1,10kΩ,0603,C999000101,1\n", encoding="utf-8")
        self.cpl = self.root / "placement.csv"
        self.cpl.write_text("Designator,Layer\nR1,Top\n", encoding="utf-8")

    def command(self, expected, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = cli.main(list(map(str, args)))
        self.assertEqual(code, expected, output.getvalue())
        return output.getvalue()

    def read(self, file):
        return json.loads((self.out / file).read_text(encoding="utf-8"))

    def audit(self, expected, *source):
        self.command(expected, "audit", *(source or ("--bom", self.bom)), "--cpl", self.cpl,
                     "--replay", REPLAY, "--no-snapshot", "--out", self.out)
        result = self.read("run.json")["result"]
        checks = {o["rule_id"]: o for o in result["outcomes"] if o["rule_id"].startswith("CPL-")}
        self.assertEqual(result["verdict"]["exit_code"], expected)
        return result["cpl"], checks

    def test_match(self):
        summary, checks = self.audit(0)
        self.assertEqual(summary["matched_count"], 1)
        self.assertEqual(summary["layers"], {"Top": 1})
        self.assertEqual(set(checks), {"CPL-01", "CPL-02", "CPL-03"})
        evidence = self.read("evidence.json")
        for check in checks.values():
            self.assertEqual(check["state"], "PASS")
            self.assertTrue(check["gating"])
            self.assertEqual([evidence[e]["kind"] for e in check["evidence"]], ["user_input", "cpl_source"])

    def test_missing_placement(self):
        with self.bom.open("a", encoding="utf-8") as f:
            f.write("R5,10kΩ,0603,C999000101,1\n")
        summary, checks = self.audit(1)
        self.assertEqual(summary["missing_in_cpl"], ["R5"])
        self.assertEqual(checks["CPL-01"]["state"], "FAIL")

    def test_extra_placement_and_reports(self):
        self.cpl.write_text("Ref,Side\nR1,Top\nR99,Bottom\n", encoding="utf-8")
        summary, checks = self.audit(1)
        self.assertEqual(summary["missing_in_bom"], ["R99"])
        self.assertEqual(checks["CPL-02"]["state"], "FAIL")
        self.command(1, "report", "--run", self.out, "--llm", "off")
        for ext in ("md", "html"):
            text = (self.out / ("report." + ext)).read_text(encoding="utf-8")
            for item in ("placement.csv", "utf-8-sig", "BOM 缺少：R99", "匹配 1 个", "DNP 0 行", "CPL-02"):
                self.assertIn(item, text)

    def test_duplicate(self):
        self.cpl.write_text("Ref\nr1\nR1\n", encoding="utf-8")
        summary, checks = self.audit(1)
        self.assertEqual(summary["duplicates"], ["R1"])
        self.assertEqual(summary["layers"], {})
        self.assertEqual(checks["CPL-03"]["state"], "FAIL")

    def test_encodings_delimiters_and_units(self):
        for enc, prefix, delimiter in (("utf-16-le", b"\xff\xfe", "\t"), ("utf-16-be", b"\xfe\xff", ","),
                                       ("utf-8-sig", b"", ";"), ("gb18030", b"", "\t")):
            with self.subTest(enc=enc):
                text = "\n位号|面|Center-X|Pos Y|角度|封装\nr\u200b1-r3|顶层|3.2mm|100mil|90°|合成\n"
                self.cpl.write_bytes(prefix + text.replace("|", delimiter).encode(enc))
                cpl = parse_cpl(self.cpl)
                self.assertEqual(cpl["encoding"], "utf-16" if prefix else enc)
                self.assertEqual(cpl["delimiter"], delimiter)
                row, = cpl["rows"]
                self.assertEqual(row["designators"], ["R1", "R2", "R3"])
                self.assertEqual([row[k] for k in ("layer", "mid_x", "mid_y", "rotation", "footprint")],
                                 ["顶层", "3.2mm", "100mil", "90°", "合成"])

    def test_no_bom_even_length_ascii_and_quoted_lists(self):
        self.cpl.write_bytes(b'RefDes;X;Y\n"r1,r2,r3,r4";1,2;3,4\n ')
        self.assertEqual(self.cpl.stat().st_size % 2, 0)
        parsed = parse_cpl(self.cpl)
        self.assertEqual(parsed["encoding"], "utf-8-sig")
        self.assertEqual(parsed["rows"][0]["designators"], ["R1", "R2", "R3", "R4"])

    def test_only_skip_exact_mechanical_refs(self):
        self.cpl.write_text("Reference\nR1\nMH1\ntp1\nFID1\nMTG_1\nTPA3116\n", encoding="utf-8")
        summary, checks = self.audit(1)
        self.assertEqual(summary["skipped_designators"], ["FID1", "MH1", "MTG_1", "TP1"])
        self.assertEqual(checks["CPL-02"]["designators"], ["TPA3116"])

    def test_project_excludes_disabled_component(self):
        entry = self.root / "demo.eprj3"
        entry.write_text("{}", encoding="utf-8")
        sheet = self.root / "demo.esch2"
        sheet.write_text('{"type":"COMPONENT","id":"a","attrs":{"Designator":"R1","Footprint":"0603","Supplier Part":"C999000101"}}\n'
                         '{"type":"COMPONENT","id":"b","attrs":{"Designator":"h1","Add into BOM":"false"}}\n',
                         encoding="utf-8")
        self.cpl.write_text("Ref\nR1\nH1\n", encoding="utf-8")
        summary, checks = self.audit(0, "--project", entry)
        self.assertEqual(summary["skipped_designators"], ["H1"])
        self.assertEqual(checks["CPL-02"]["state"], "PASS")
        self.assertIn("eprj3_source", {e["route"] for e in self.read("manifest.json")["entries"]})

    def test_dnp_is_advisory_and_removed_from_both_diffs(self):
        self.cpl.write_text("Ref,Populate,Remarks\nR1,No,\nR7,Yes,(dNp)\nR8,Yes,do not populate\n", encoding="utf-8")
        summary, checks = self.audit(0)
        self.assertEqual((summary["bom_count"], summary["cpl_count"], summary["dnp_rows"]), (0, 0, 3))
        self.assertEqual(checks["CPL-04"]["state"], "UNMEASURED")
        self.assertFalse(checks["CPL-04"]["gating"])

    def test_dnp_polarity_and_boundaries(self):
        self.cpl.write_text("Ref,DNP,Populate,Val,备注\nR1,DNP,,,\nR2,YES,,,\nR3,true,,,\nR4,1,,,\n"
                            "R5,,false,,\nR6,,0,,\nR7,,,dnp,\nR8,no,yes,DNP123,xDNP\nR9,0,1,NDNP,\n",
                            encoding="utf-8")
        self.assertEqual([r["dnp"] for r in parse_cpl(self.cpl)["rows"]], [True] * 7 + [False, False])

    def test_bom_status_filter(self):
        rows = [{"status": status, "designators": ["R%d" % i]}
                for i, status in enumerate(("ok", "ok_cleaned", "no_ccode", "invalid", "dnp"))]
        rows.extend([{"status": "invalid"}, {"status": "dnp", "designators": []}])
        summary, _ = check_cpl(rows, parse_cpl(self.cpl))
        self.assertEqual(summary["missing_in_cpl"], ["R0", "R2"])

    def test_bad_inputs(self):
        for raw in (b"Layer,X,Y\nTop,1,2\n", b"", b"\xff\xfe\x41", None):
            with self.subTest(raw=raw):
                if raw is None:
                    self.cpl.unlink()
                else:
                    self.cpl.write_bytes(raw)
                with self.assertRaises(BomError):
                    parse_cpl(self.cpl)
                msg = self.command(65, "audit", "--bom", self.bom, "--cpl", self.cpl, "--no-live",
                                   "--no-snapshot", "--out", self.out)
                self.assertIn("CPL", msg)

    def test_tamper_fails_hash_only(self):
        self.audit(0)
        entry, = [e for e in self.read("manifest.json")["entries"] if e["route"] == "cpl_source"]
        self.assertEqual(entry["sha256"], hashlib.sha256(self.cpl.read_bytes()).hexdigest())
        self.command(0, "report", "--run", self.out, "--llm", "off", "--verify")
        self.command(0, "verify", "--run", self.out)
        self.cpl.write_bytes(self.cpl.read_bytes() + b"\n")
        msg = self.command(1, "verify", "--run", self.out)
        self.assertIn("CPL 贴片坐标文件", msg)
        self.assertIn("哈希不一致", msg)
        self.assertRegex(msg, r"第 2 步 数值.*未通过 0")

    def test_no_cpl(self):
        self.command(0, "audit", "--bom", self.bom, "--replay", REPLAY, "--no-snapshot", "--out", self.out)
        result = self.read("run.json")["result"]
        self.assertNotIn("cpl", result)
        self.assertNotIn("cpl", result["inputs"])
        self.assertFalse(any(r.startswith("CPL-") for r in result["verdict"]["by_rule"]))
        self.assertNotIn("cpl_source", {e["route"] for e in self.read("manifest.json")["entries"]})

    def test_stock_only_registers_cpl_without_checking_it(self):
        self.cpl.write_text("Ref\nR99\n", encoding="utf-8")
        self.command(0, "audit", "--bom", self.bom, "--cpl", self.cpl, "--no-rules",
                     "--replay", REPLAY, "--no-snapshot", "--out", self.out)
        run = self.read("run.json")
        self.assertEqual(set(run["result"]["verdict"]["by_rule"]), {"STK-01"})
        self.assertTrue(any("未执行位号核对" in d for d in run["degradations"]))
        self.assertIn("cpl_source", {e["route"] for e in self.read("manifest.json")["entries"]})

    def test_mcp_optional_cpl(self):
        for name, source, path in (("audit_bom", "bom_path", self.bom),
                                   ("audit_project", "project_path", ROOT / "tests/fixtures/eprj3/valid")):
            with self.subTest(name=name):
                reply = mcp.call_tool(name, {source: str(path), "cpl": str(self.cpl), "no_snapshot": True,
                                             "replay": str(REPLAY), "out": str(self.out)})
                self.assertFalse(reply["isError"], reply)
                payload = json.loads(reply["content"][0]["text"])
                self.assertEqual(payload["summary"]["cpl"]["matched_count"], 1)
                self.assertEqual(payload["exit_code"], 0 if name == "audit_bom" else 1)

    def test_readonly(self):
        check = readonly.doctor_outcome()
        self.assertEqual((check["rule_id"], check["state"]), ("DOC-READONLY", "PASS"))


if __name__ == "__main__":
    unittest.main()
