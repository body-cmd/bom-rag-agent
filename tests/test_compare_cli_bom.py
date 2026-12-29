"""独立 BOM 对照工具的合成测试，不启动编辑器。"""
import argparse
import io
import json
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bom_agent.readonly import doctor_outcome
from scripts import compare_cli_bom as cli

HEADER = "Quantity\tDesignator\tComment\tManufacturer Part\tSupplier Part\tFootprint\n"
TSV = HEADER + "2\tR1, R2\t10k\tSYN-R\tC123\tR0402\n"


def parsed(ref, model="SYN-R", footprint="0402"):
    return dict(designators=[ref], qty=1, ccode="C123", footprint=footprint, model=model)


class TestComparison(unittest.TestCase):
    def setUp(self):
        self.official = cli.parse_official_csv("\ufeff" + TSV)
        self.rows = [parsed("R1"), parsed("R2", "10k")]

    def compare(self):
        return cli.compare_boms(self.official, {"rows": self.rows})

    def test_bom_header_group_and_either_model(self):
        result = self.compare()
        self.assertEqual(result["state"], "PASS")
        self.assertEqual((result["official_groups"], result["compared_refs"]), (1, 2))
        self.assertFalse(any(result["differences"].values()))

    def test_missing_and_extra(self):
        self.rows[0] = parsed("R3")
        result = self.compare()
        self.assertEqual(result["state"], "FAIL")
        self.assertEqual(result["differences"]["missing_in_parser"], ["R1"])
        self.assertEqual(result["differences"]["extra_in_parser"], ["R3"])

    def test_ccode_and_model(self):
        for key in ("ccode", "model"):
            with self.subTest(key=key):
                self.rows[0] = dict(parsed("R1"), **{key: "other"})
                result = self.compare()
                self.assertEqual(result["state"], "FAIL")
                self.assertEqual(result["differences"][key], ["R1"])
                self.assertNotIn("other", json.dumps(result))

    def test_empty_comment_does_not_match_missing_model(self):
        self.rows[0]["model"] = self.official[0]["Comment"] = ""
        self.assertIn("R1", self.compare()["differences"]["model"])

    def test_group_quantity(self):
        self.official[0]["Quantity"] = "3"
        result = self.compare()
        self.assertEqual(result["state"], "FAIL")
        self.assertEqual(result["differences"]["qty"], [["R1", "R2"]])
        self.official[0]["Quantity"] = "2"
        self.rows[1]["qty"] = 2
        self.assertEqual(self.compare()["state"], "FAIL")

    def test_footprints_non_gating(self):
        self.rows[0]["footprint"] = "R0402"
        self.rows.append(parsed("U1", footprint="QFN-32"))
        self.official.append(dict(self.official[0], Designator="U1", Quantity="1", Footprint="QFN-48"))
        result = self.compare()
        self.assertEqual(result["state"], "PASS")
        self.assertEqual(result["footprints"], dict(exact=1, normalized=1, different=1))
        self.assertEqual(cli.normalize_footprint("C0603"), "0603")
        self.assertEqual(cli.normalize_footprint("C0603-X"), "C0603-X")

    def test_conflicting_or_invalid_parsed_row(self):
        self.rows.extend([parsed("R1"), {"designators": []}])
        result = self.compare()
        self.assertEqual(result["state"], "FAIL")
        self.assertEqual(result["differences"]["conflicts"], ["R1"])
        self.assertEqual(result["invalid_rows"], 1)

    def test_invalid_header_vs_empty_page(self):
        self.assertEqual(cli.parse_official_csv(HEADER), [])
        with self.assertRaises(cli.Unmeasured):
            cli.parse_official_csv("Designator\nR1\n")

    def test_repeated_exports_only_fold_within_same_schematic(self):
        pages = [dict(parentSchematicUuid=p, uuid=str(i)) for i, p in enumerate("AAB")]
        progress = dict(exported_pages=0, repeated_exports=0, empty_pages=0)
        invoke = Mock(side_effect=[pages, TSV, TSV, TSV])
        self.official = cli._export(invoke, progress)
        self.assertEqual((progress["exported_pages"], progress["repeated_exports"]), (3, 1))
        self.assertEqual(self.compare()["differences"]["conflicts"], ["R1", "R2"])

    def test_empty_tree(self):
        with self.assertRaisesRegex(cli.Unmeasured, "getAllSchematicPagesInfo"):
            cli._export(Mock(return_value=[]), {})

    def test_partial_export_records_where_it_stopped(self):
        pages = [dict(parentSchematicUuid="A", uuid=str(i)) for i in range(2)]
        progress = dict(exported_pages=0, repeated_exports=0, empty_pages=0)
        invoke = Mock(side_effect=[pages, TSV, cli.Unmeasured("超时")])
        with self.assertRaises(cli.Unmeasured):
            cli._export(invoke, progress)
        self.assertEqual(progress["exported_pages"], 1)
        self.assertIn("第 2 页", progress["stage"])

    def test_readonly(self):
        outcome = doctor_outcome()
        self.assertEqual((outcome["rule_id"], outcome["state"]), ("DOC-READONLY", "PASS"))


class TestIsolation(unittest.TestCase):
    args = argparse.Namespace(headless=False, mode="half_offline", timeout=10)

    @patch.object(cli.subprocess, "run", return_value=Mock(returncode=1))
    def test_no_close_or_stop_for_existing_session(self, run):
        call = Mock(return_value=[dict(sessionId="other")])
        with self.assertRaises(cli.Unmeasured), cli._session(call, "copy", self.args):
            self.fail()
        call.assert_called_once_with("session", "list")

    @patch.object(cli.subprocess, "run", return_value=Mock(returncode=1))
    def test_new_foreign_window_prevents_stop(self, run):
        call = Mock(side_effect=[[], dict(sessionId="mine"), {}, [dict(sessionId="other")]])
        with cli._session(call, "copy", self.args):
            pass
        self.assertIn(unittest.mock.call("session", "close", "--session", "mine", "--destroy"),
                      call.call_args_list)
        self.assertEqual(call.call_count, 4)

    @patch.object(cli.subprocess, "run", return_value=Mock(returncode=1))
    @patch.object(cli, "find_lceda_cli", return_value="fake")
    def test_copy_and_cleanup_on_export_failure(self, binary, run):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "entry.eprj3").write_text("{}")
            (root / "sch").mkdir()
            original = root / "sch/page.esch2"
            original.write_text("")

            def fake_call(binary, timeout, *cmd):
                if cmd == ("session", "list"):
                    return []
                if cmd[0] == "open":
                    copy = Path(cmd[2]).parent / "sch/page.esch2"
                    self.assertNotEqual(original, copy)
                    self.assertTrue(copy.is_file())
                    copy.write_text("changed")
                    return {"sessionId": "mine"}
                if cmd[0] == "invoke":
                    return []

            with patch.object(cli, "_call", side_effect=fake_call) as call:
                with self.assertRaises(cli.Unmeasured):
                    cli.measure(argparse.Namespace(**vars(self.args), project=root), {})
            self.assertEqual(original.read_text(), "")
            self.assertFalse(Path(call.call_args_list[1].args[4]).exists())
            self.assertEqual(call.call_args_list[-3].args[2:], ("session", "close", "--session", "mine", "--destroy"))
            self.assertEqual(call.call_args_list[-1].args[2:], ("stop",))

    @patch.object(cli.subprocess, "run", return_value=Mock(returncode=1))
    def test_open_timeout_recovers_only_own_window(self, run):
        own = dict(path="copy", origin="cli", sessionId="mine")
        other = dict(path="unrelated", origin="cli", sessionId="other")
        call = Mock(side_effect=[[], cli.Unmeasured("超时"), [other, own], {}, [other]])
        with self.assertRaises(cli.Unmeasured), cli._session(call, "copy", self.args):
            self.fail()
        self.assertEqual(call.call_args_list[3].args, ("session", "close", "--session", "mine", "--destroy"))
        self.assertEqual(call.call_count, 5)

    @patch.object(cli, "measure")
    def test_exit_codes_and_report(self, measure):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            report = root / "report.json"
            measure.side_effect = [{"state": "PASS"}, {"state": "FAIL"}, cli.Unmeasured("空页面树")]
            for code in range(3):
                with patch("sys.stdout", new_callable=io.StringIO) as stdout:
                    self.assertEqual(cli.main(["--project", str(root / "copy/main.eprj3"),
                                               "--json", "--out", str(report)]), code)
                    self.assertEqual(json.loads(stdout.getvalue()), json.loads(report.read_text()))
            self.assertEqual(json.loads(report.read_text())["state"], "UNMEASURED")

    @patch.dict(cli.os.environ, {"ELECTRON_RUN_AS_NODE": "1"})
    @patch.object(cli.os, "killpg")
    @patch.object(cli.subprocess, "Popen")
    def test_kill_process_group_on_timeout(self, popen, killpg):
        proc = popen.return_value
        proc.communicate.side_effect = [subprocess.TimeoutExpired("fake", 1), (b"", b"")]
        with self.assertRaises(cli.Unmeasured):
            cli._call("fake", 1, "invoke")
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        self.assertNotIn("ELECTRON_RUN_AS_NODE", popen.call_args.kwargs["env"])
        killpg.assert_called_once_with(proc.pid, signal.SIGKILL)
