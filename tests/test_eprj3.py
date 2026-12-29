"""工程只读接入、可选校验和源文件证据链。"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bom_agent import cli, lceda_cli, readonly
from bom_agent.bomparse import BomError, parse_bom
from bom_agent.eprj3 import discover_sch_files, is_eprj3_input, parse_eprj3

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/eprj3"
PROJECT = FIX / "valid"
ENTRY = PROJECT / "demo.eprj3"
FIRST = PROJECT / "sheets/01.esch2"
SECOND = PROJECT / "sheets/02.esch2"
BROKEN = FIX / "broken.esch2"
REPLAY = ROOT / "test_cases/tc6_mutants/synthetic"


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "run"

    def command(self, expected, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = cli.main(list(map(str, args)))
            except SystemExit as err:
                code = err.code
        self.assertEqual(code, expected, stdout.getvalue() + stderr.getvalue())
        return stdout.getvalue() + stderr.getvalue()

    def write_sheet(self, name, records, empty_payload=""):
        lines = []
        for kind, ident, body in records:
            head = json.dumps({"type": kind, "id": ident})
            lines.append(head + "||" + (json.dumps(body) if body is not None else empty_payload) + "|")
        sheet = self.tmp / (name + ".esch2")
        sheet.write_text("\n".join(lines).removesuffix("|"), encoding="utf-8")
        return sheet

    def test_project_metadata_and_instance_overrides(self):
        device, footprint = "0" * 31 + "1", "0" * 31 + "2"
        self.write_sheet("01", [
            ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
            ("COMPONENT", "a", {"attrs": {}}),
            ("ATTR", "a1", {"parentId": "a", "key": "Designator", "value": "U1"}),
            ("ATTR", "a2", {"parentId": "a", "key": "Device", "value": device}),
            ("ATTR", "a3", {"parentId": "a", "key": "Name", "value": None}),
            ("ATTR", "a4", {"parentId": "a", "key": "Supplier Part", "value": " "}),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2", "DeviceName": json.dumps({"uuid": device}),
                                          "标称值": "实例值", "Supplier Footprint": "合成封装"}}),
            ("ATTR", "b1", {"parentId": "b", "key": "Device", "value": ""}),
            ("ATTR", "b2", {"parentId": "b", "key": "Supplier Part", "value": "C999000102"}),
        ])
        self.write_sheet("02", [
            ("DOCHEAD", None, {"docType": "DEVICE", "uuid": device}),
            ("META", "META", {"title": "合成器件", "attributes": {
                "Name": "={标称值}", "标称值": "库值", "Footprint": footprint, "Supplier Part": "C999000101"}}),
            ("DOCHEAD", None, {"docType": "FOOTPRINT", "uuid": footprint}),
            ("META", "META", {"title": "库封装"}),
        ])
        rows = parse_eprj3(self.tmp)["rows"]
        self.assertEqual([(r["model"], r["ccode"], r["footprint"]) for r in rows],
                         [("库值", "C999000101", "库封装"), ("实例值", "C999000102", "合成封装")])

    def test_ccode_length_and_audit(self):
        sheet = self.write_sheet("料号", [
            ("COMPONENT", "a", {"attrs": {"Designator": "U1", "Supplier Part": "C9990001001"}}),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2", "Supplier Part": "C99900010001", "Value": "合成值"}}),
        ])
        good, bad = parse_eprj3(sheet)["rows"]
        self.assertEqual(good["ccode"], "C9990001001")
        self.assertIsNone(bad["ccode"])
        self.command(2, "audit", "--project", sheet, "--no-live", "--no-snapshot", "--out", self.out)
        result = json.loads((self.out / "run.json").read_text(encoding="utf-8"))["result"]
        self.assertEqual([(o["designators"], o["state"]) for o in result["outcomes"] if o["rule_id"] == "BOM-05"],
                         [(["U2"], "UNMEASURED")])

    def test_conflicting_definitions_use_only_local_metadata(self):
        refs = {"Device": "0" * 31 + "6", "Footprint": "0" * 31 + "7", "Symbol": "0" * 31 + "8"}
        for n in (1, 2, 3):
            records = [
                ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
                ("COMPONENT", "a", {"attrs": {**refs, "Designator": "U%d" % n}}),
            ]
            if n != 3:
                records += [
                    ("DOCHEAD", None, {"docType": "DEVICE", "uuid": refs["Device"]}),
                    ("META", "META", {"title": "器件%d" % n, "attributes": {"LCSC Part": "C99900010%d" % n}}),
                    ("DOCHEAD", None, {"docType": "FOOTPRINT", "uuid": refs["Footprint"]}),
                    ("META", "META", {"title": "封装%d" % n}),
                    ("DOCHEAD", None, {"docType": "SYMBOL", "uuid": refs["Symbol"]}),
                    ("META", "META", {"title": "符号%d" % n}),
                ]
            self.write_sheet(str(n), records)
        rows = parse_eprj3(self.tmp)["rows"]
        self.assertEqual([r["ccode"] for r in rows], ["C999000101", "C999000102", None])
        self.assertEqual([r["footprint"] for r in rows], ["封装1", "封装2", ""])
        conflicts = [[n["text"] for n in r["notes"] if "跨页定义冲突" in n["text"]] for r in rows]
        self.assertEqual([len(c) for c in conflicts], [0, 0, 3])
        for kind, uid in refs.items():
            self.assertTrue(any(kind.upper() in text and uid in text for text in conflicts[2]))

    def test_model_field_priority(self):
        sheet = self.write_sheet("型号优先级", [
            ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
            ("COMPONENT", "a", {"attrs": {"Designator": "U1", "Name": "芯片", "Value": "规格"}}),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2", "Manufacturer Part": "SYN-2",
                                          "Name": "芯片", "Value": "规格"}}),
            ("COMPONENT", "c", {"attrs": {"Designator": "R1", "Value": "10k"}}),
        ])
        self.assertEqual([r["model"] for r in parse_eprj3(sheet)["rows"]], ["芯片", "SYN-2", "10k"])

    def test_partial_template_keeps_original_text(self):
        sheet = self.write_sheet("混合文本", [
            ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
            ("COMPONENT", "a", {"attrs": {"Designator": "R1", "Comment": "10k={value}", "Value": "合成值"}}),
        ])
        self.assertEqual(parse_eprj3(sheet)["rows"][0]["model"], "10k={value}")

    def test_templates_and_unknown_footprints(self):
        device = "0" * 31 + "3"
        sheet = self.write_sheet("引用", [
            ("DOCHEAD", None, {"docType": "DEVICE", "uuid": device}),
            ("META", "META", {"title": "合成器件", "attributes": {
                "Name": "={Manufacturer Part}", "Manufacturer Part": "={Name}"}}),
            ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
            ("COMPONENT", "a", {"attrs": {"Designator": "U1", "Device": device, "Footprint": "0" * 32}}),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2", "Name": "={Value}", "Package": "合成封装"}}),
            ("COMPONENT", "c", {"attrs": {"Designator": "U3", "Name": "={别名}", "别名": "={规格}", "规格": "合成值"}}),
        ])
        rows = parse_eprj3(sheet)["rows"]
        self.assertEqual([(r["model"], r["footprint"]) for r in rows],
                         [("合成器件", ""), ("", "合成封装"), ("合成值", "")])
        self.assertEqual(rows[1]["status"], "invalid")
        self.assertFalse(any("跨页定义冲突" in n["text"] for n in rows[0]["notes"]))

    def test_device_flags_power_and_simulation(self):
        device, symbol = "0" * 31 + "4", "0" * 31 + "5"
        sheet = self.write_sheet("过滤", [
            ("DOCHEAD", None, {"docType": "SYMBOL", "uuid": symbol}),
            ("META", "META", {"title": "Ground-GND"}),
            ("DOCHEAD", None, {"docType": "DEVICE", "uuid": device}),
            ("META", "META", {"title": "合成器件", "attributes": {
                "Designator": "U?", "Symbol": symbol, "Add into BOM": False, "DNP": True}}),
            ("DOCHEAD", None, {"docType": "SCH_PAGE"}),
            ("COMPONENT", "a", {"attrs": {"Designator": "U1", "Device": device}}),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2", "Device": device, "Add into BOM": True}}),
            ("COMPONENT", "c", {"attrs": {"Device": device, "Add into BOM": True, "DNP": False}}),
            ("DOCHEAD", None, {"docType": "SIMULATION"}),
            ("COMPONENT", "a", {"attrs": {"Designator": "U3"}}),
        ])
        result = parse_eprj3(sheet)
        self.assertEqual(result["rows"], [])
        self.assertEqual([(s["designator"], s["reason"]) for s in result["skipped"]],
                         [("U1", "Add into BOM 已关闭"), ("U2", "DNP 标记为不装配"), ("", "电源、地或 NC 符号")])

    def test_empty_payload_deletions(self):
        records = [
            ("COMPONENT", "a", {"attrs": {"Designator": "U1", "Value": "合成值"}}),
            ("ATTR", "a1", {"parentId": "a", "key": "Value", "value": "已删除"}),
            ("ATTR", "a1", None),
            ("COMPONENT", "b", {"attrs": {"Designator": "U2"}}),
            ("COMPONENT", "b", None),
            ("LINE", "c", None),
            ("LINE", "d", None),
        ]
        for payload in ("", "null"):
            with self.subTest(payload=payload):
                sheet = self.write_sheet("删除", records, empty_payload=payload)
                self.assertEqual([r["model"] for r in parse_eprj3(sheet)["rows"]], ["合成值"])

    def test_discovery_and_single_sheet(self):
        for path in (PROJECT, ENTRY, FIRST):
            self.assertTrue(is_eprj3_input(path))
            self.assertEqual(discover_sch_files(path), [FIRST] if path == FIRST else [FIRST, SECOND])
        self.assertFalse(is_eprj3_input(self.tmp))
        self.assertFalse(is_eprj3_input("清单.csv"))
        p = parse_eprj3(FIRST)
        self.assertEqual(p["source_kind"], "eprj3")
        self.assertEqual(p["source_files"], [str(FIRST)])
        self.assertEqual(p["entry_files"], [])
        self.assertEqual([(r["model"], r["footprint"], r["ccode"]) for r in p["rows"]],
                         [("10kΩ", "0603", "C999000101"), ("SYN-LDO33", "SOT-23-5", "C999000103")])

    def test_multipart_and_filtering(self):
        p = parse_eprj3(ENTRY)
        self.assertEqual([r["designators"] for r in p["rows"]], [["R1"], ["U1"], ["R2"]])
        self.assertEqual(sum(r["qty"] for r in p["rows"] if r["ccode"] == "C999000101"), 2)
        for r in p["rows"]:
            self.assertEqual(r["qty"], len(r["designators"]))
            self.assertTrue(any(r["source_file"] in n["text"] for n in r["notes"]))
        self.assertIn("BOM-03", [n["rule"] for n in p["rows"][1]["notes"]])
        self.assertEqual(p["rows"][2]["convert_to_pcb"], "no")
        self.assertEqual([s["designator"] for s in p["skipped"]], ["R3", "R4", "", "", ""])
        for s in p["skipped"]:
            self.assertTrue(s["reason"] and s["line_no"])
            self.assertEqual(s["source_file"], str(SECOND))

    def test_documents_nested_attrs_and_order(self):
        sheet = self.tmp / "图页.esch2"
        attrs = json.dumps({"SymbolName": json.dumps({"name": "测试||符号"}), "Supplier Part": "c123"})
        records = [["DOCTYPE", "SCH"], ["HEAD", {}],
                   {"type": "ATTR", "parentId": "a", "key": " Designator ", "value": "r1"},
                   ["COMPONENT", "a", {"attrs": attrs}],
                   {"type": "DOCHEAD", "docType": "SCH_PAGE"},
                   {"type": "COMPONENT", "id": "a", "attrs": {"Designator": "C1", "Value": "1nF"}},
                   {"type": "DOCHEAD", "docType": "SYMBOL"},
                   {"type": "COMPONENT", "id": "a", "attrs": {"Designator": "C2"}}]
        sheet.write_text("\n".join(map(json.dumps, records)), encoding="utf-8-sig")
        rows = parse_eprj3(sheet)["rows"]
        self.assertEqual([(r["designators"], r["model"], r["ccode"]) for r in rows],
                         [(["R1"], "测试||符号", "C123"), (["C1"], "1nF", None)])
        self.assertEqual(rows[1]["status"], "no_ccode")

    def test_boolean_variants(self):
        sheet = self.tmp / "布尔.esch2"
        for key, values in [(" add INTO BoM ", [False, " NO ", 0]), ("DnP", [True, " Yes ", 1])]:
            for value in values:
                with self.subTest(key=key, value=value):
                    sheet.write_text('{"type":"COMPONENT","id":"a","attrs":{"Designator":"R1"}}\n' +
                                     json.dumps(dict(type="ATTR", parentId="a", key=key, value=value)), encoding="utf-8")
                    p = parse_eprj3(sheet)
                    self.assertEqual(p["rows"], [])
                    self.assertEqual(p["skipped"][0]["designator"], "R1")

    def test_malformed_line_isolated(self):
        bad, good = parse_eprj3(BROKEN)["rows"]
        self.assertEqual((bad["line_no"], bad["status"]), (4, "invalid"))
        self.assertTrue(bad["reason"])
        self.assertEqual((good["model"], good["ccode"]), ("SYN-10K", "C999000101"))
        self.command(1, "audit", "--project", BROKEN, "--no-live", "--no-snapshot", "--out", self.out)
        self.command(1, "report", "--run", self.out, "--llm", "off")

    def test_invalid_paths_and_usage(self):
        for path in (self.tmp, self.tmp / "不存在.esch2", self.tmp / "不存在"):
            with self.assertRaises(BomError):
                discover_sch_files(path)
            self.command(65, "audit", "--project", path, "--no-live", "--no-snapshot", "--out", self.out)
        self.command(64, "audit")
        self.command(64, "audit", "--project", ENTRY, "--bom", "x.csv")
        self.command(64, "audit", "--bom", "x.csv", "--verify-cli")
        msg = self.command(65, "audit", "--bom", FIRST, "--no-live", "--no-snapshot", "--out", self.out)
        self.assertIn("--project", msg)

    def test_offline_chain_and_each_source_hash(self):
        project = Path(shutil.copytree(PROJECT, self.tmp / "工程"))
        with patch.object(lceda_cli, "validate_format") as check:
            self.command(2, "audit", "--project", project, "--no-live", "--no-snapshot", "--out", self.out)
            check.assert_not_called()
        rows = parse_bom(self.out / "extracted_bom.csv")["rows"]
        self.assertEqual([r["designators"] for r in rows], [["R1"], ["U1"], ["R2"]])
        self.command(2, "report", "--run", self.out, "--llm", "off")
        self.command(2, "verify", "--run", self.out)
        manifest = json.loads((self.out / "manifest.json").read_text(encoding="utf-8"))
        sources = [project / ENTRY.name, *discover_sch_files(project)]
        self.assertEqual({e["path"] for e in manifest["entries"] if e["route"] == "eprj3_source"},
                         set(map(str, sources)))
        for source in sources:
            with self.subTest(source=source):
                original = source.read_bytes()
                source.write_bytes(original + b"\n")
                self.assertIn(source.name, self.command(1, "verify", "--run", self.out))
                source.write_bytes(original)
        (self.out / "report.json").unlink()
        sources[-1].unlink()
        self.command(1, "verify", "--run", self.out)

    def test_replay_and_optional_check_failure(self):
        result = {"available": True, "ok": False, "state": "FAIL", "detail": "图页格式错误"}
        with patch.object(lceda_cli, "validate_format", return_value=result) as check:
            msg = self.command(0, "audit", "--project", ENTRY, "--verify-cli", "--replay", REPLAY,
                               "--no-snapshot", "--out", self.out)
            self.assertEqual([c.args[0] for c in check.call_args_list], [str(FIRST), str(SECOND)])
        self.assertIn("图页格式错误", msg)
        self.command(0, "report", "--run", self.out, "--llm", "off")
        self.assertIn("图页格式错误", (self.out / "report.md").read_text(encoding="utf-8"))
        self.command(0, "verify", "--run", self.out)

    def test_missing_cli_is_optional(self):
        with patch.object(lceda_cli, "find_lceda_cli", return_value=None), patch.object(cli, "find_snapshot", return_value=None):
            self.assertFalse(lceda_cli.validate_format(FIRST)["available"])
            msg = self.command(2, "audit", "--project", FIRST, "--verify-cli", "--no-live",
                               "--no-snapshot", "--out", self.out)
            self.assertIn("格式校验 UNMEASURED", msg)
            status = json.loads(self.command(2, "doctor", "--no-network", "--json", "--out", self.tmp / "诊断"))
        checks = {c["rule_id"]: c for c in status["checks"]}
        self.assertEqual(checks["DOC-LCEDA"]["state"], "UNMEASURED")
        self.assertFalse(checks["DOC-LCEDA"]["required"])
        self.assertIn("lceda_cli.py", checks["DOC-READONLY"]["detail"])

    def test_readonly_boundaries(self):
        with patch.object(readonly, "PKG_DIR", self.tmp):
            module = self.tmp / "lceda_cli.py"
            module.write_text('import subprocess\nargs = ["format", "validate"]', encoding="utf-8")
            self.assertEqual(readonly.self_check()["state"], "PASS")
            for bad in ('"open"', '"invoke"', '"install"', '"uninstall"', '"set-status"', '"stop"', '"abort"',
                        '"activate"', '"extension"', '"doctor"', "from urllib import request", "import socket"):
                module.write_text(bad, encoding="utf-8")
                self.assertEqual(readonly.self_check()["state"], "FAIL", bad)
            module.unlink()
            (self.tmp / "other.py").write_text("from subprocess import run", encoding="utf-8")
            self.assertEqual(readonly.self_check()["state"], "FAIL")
            (self.tmp / "other.py").write_text("import os\nos.system('echo x')", encoding="utf-8")
            self.assertEqual(readonly.self_check()["state"], "FAIL")
            (self.tmp / "other.py").write_text("from os import popen", encoding="utf-8")
            self.assertEqual(readonly.self_check()["state"], "FAIL")

    def test_no_designator_ports_and_power_named_device(self):
        sheet = self.tmp / "ports.esch2"
        records = [
            {"type": "COMPONENT", "id": "p1", "attrs": {"SymbolName": json.dumps({"name": "SDA"})}},
            {"type": "COMPONENT", "id": "p2", "attrs": {"SymbolName": json.dumps({"name": "VBUS"}), "Supplier Part": "C12345"}},
            {"type": "COMPONENT", "id": "u9", "attrs": {"DeviceName": json.dumps({"name": "3V3"}), "Designator": "U9", "Supplier Part": "C6186"}},
        ]
        sheet.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
        p = parse_eprj3(sheet)
        self.assertEqual([(r["designators"], r["ccode"]) for r in p["rows"]], [(["U9"], "C6186")])
        self.assertEqual(len(p["skipped"]), 2)
        self.assertIn("无位号图元", p["skipped"][0]["reason"])
        self.assertIn("C12345", p["skipped"][1]["reason"])
        # 无位号端口不应导致审计 BOM-01 FAIL（无数据应为 UNMEASURED=2，而非 1）
        self.command(2, "audit", "--project", sheet, "--no-live", "--no-snapshot", "--out", self.out)

    def test_multiple_schematics_and_multiple_entries(self):
        proj = self.tmp / "multi"
        sch_a, sch_b = proj / "sch/A", proj / "sch/B"
        sch_a.mkdir(parents=True)
        sch_b.mkdir(parents=True)
        item = json.dumps({"type": "COMPONENT", "id": "r1", "attrs": {"Designator": "R1", "Supplier Part": "C100"}})
        (sch_a / "01.esch2").write_text(item, encoding="utf-8")
        (sch_b / "01.esch2").write_text(item, encoding="utf-8")
        p = parse_eprj3(proj)
        self.assertEqual(sum(r["qty"] for r in p["rows"] if r["ccode"] == "C100"), 2)
        self.assertEqual(len(p["rows"]), 2)
        (proj / "a.eprj3").write_text("{}", encoding="utf-8")
        (proj / "b.eprj3").write_text("{}", encoding="utf-8")
        with self.assertRaises(BomError):
            discover_sch_files(proj)
        with self.assertRaises(BomError):
            discover_sch_files(proj / "a.eprj3")

    def test_only_fixed_commands_and_timeout(self):
        class FakeProc:
            def __init__(self, stdout="", stderr="", returncode=0, timeout=False):
                self.pid = 12345
                self.returncode = returncode
                self._stdout, self._stderr, self._timeout = stdout, stderr, timeout
                self.calls = 0

            def communicate(self, timeout=None):
                self.calls += 1
                if self._timeout and self.calls == 1:
                    raise subprocess.TimeoutExpired("测试命令", timeout)
                return self._stdout, self._stderr

        with patch.dict(os.environ, {"ELECTRON_RUN_AS_NODE": "1"}), \
                patch.object(lceda_cli, "find_lceda_cli", return_value="测试命令"), \
                patch.object(lceda_cli.subprocess, "Popen") as popen, \
                patch.object(lceda_cli.os, "killpg") as killpg:
            popen.return_value = FakeProc("JLCEDA Pro 4.1.140\n帮助")
            self.assertEqual(lceda_cli.probe_version()["version"], "4.1.140")
            self.assertEqual(popen.call_args.args[0], ["测试命令", "--help"])
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            self.assertNotIn("ELECTRON_RUN_AS_NODE", popen.call_args.kwargs["env"])
            popen.return_value = FakeProc("not json")
            self.assertEqual(lceda_cli.validate_format(FIRST)["state"], "UNMEASURED")
            self.assertEqual(popen.call_args.args[0], ["测试命令", "format", "validate", str(FIRST)])
            self.assertNotIn("ELECTRON_RUN_AS_NODE", popen.call_args.kwargs["env"])
            # 即使 CI 没有命令行，也必须识别退出码为零但文件不合法的真机返回结构。
            popen.return_value = FakeProc(json.dumps({"ok": True, "value": {
                "ok": False, "summary": {"error": 1, "warning": 0},
                "problems": [{"severity": "error", "fileLine": 4, "code": "DATA_NOT_JSON", "message": "载荷错误"}]}}))
            self.assertEqual(lceda_cli.validate_format(BROKEN)["state"], "FAIL")
            popen.return_value = FakeProc(timeout=True)
            self.assertEqual(lceda_cli.validate_format(FIRST)["state"], "UNMEASURED")
            killpg.assert_called_once()

    def test_official_validator(self):
        if not lceda_cli.find_lceda_cli():
            self.skipTest("没有可用的嘉立创专业版命令行")
        for path in (FIRST, SECOND, BROKEN):
            before = path.read_bytes()
            result = lceda_cli.validate_format(path)
            self.assertEqual(result["state"], "FAIL" if path == BROKEN else "PASS", result)
            self.assertEqual(before, path.read_bytes())
