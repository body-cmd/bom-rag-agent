"""标准输入输出协议、离线报告与操作说明。仅使用合成数据。"""
import contextlib
import csv
import html
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from bom_agent import cli, mcp, miniyaml, report
from bom_agent.categories import SPECS
from bom_agent.html_report import render_html
from bom_agent.rules import load_rules
from bom_agent.snapshot import COLS
from bom_agent.util import VERSION

ROOT = Path(__file__).resolve().parents[1]
TC6 = ROOT / "test_cases/tc6_mutants"
REPLAY = str(TC6 / "synthetic")
PROJECT = str(ROOT / "tests/fixtures/eprj3/valid")


def rpc(method, **params):
    return {"jsonrpc": "2.0", "method": method, "id": 1, "params": params}


def pipe(*messages):
    data = "".join((m if isinstance(m, str) else json.dumps(m, ensure_ascii=False)) + "\n" for m in messages)
    stdout = io.StringIO()
    with patch("sys.stdin", io.StringIO(data)), contextlib.redirect_stdout(stdout):
        assert cli.main(["mcp"]) == 0
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


class ShellTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "运行记录"
        self.audit = dict(out=str(self.out), no_snapshot=True, replay=REPLAY)

    def call(self, tool, code, **args):
        response, = pipe(rpc("tools/call", name=tool, arguments=args))
        result = response["result"]
        self.assertIs(result["isError"], code >= 64, result)
        content, = result["content"]
        self.assertEqual(content["type"], "text")
        body = json.loads(content["text"])
        self.assertEqual(body["exit_code"], code, body)
        self.assertTrue({"summary", "state", "run_dir"} <= body.keys())
        if code < 64 and not args.get("parse_only"):
            self.assertEqual(body["state"], ["PASS", "FAIL", "UNMEASURED"][code])
        return body

    def render(self):
        def read(name):
            return json.loads((self.out / name).read_text(encoding="utf-8"))

        mp, jp, rep = report.write_report(self.out, read("run.json"), read("evidence.json"),
                                          load_rules(), manifest_dir=self.out)
        self.assertTrue(Path(mp).is_file() and Path(jp).is_file())
        doc = (self.out / "report.html").read_text(encoding="utf-8")
        self.assertEqual(doc, render_html(rep))
        self.assertTrue(doc.startswith("<!doctype html>"))
        self.assertNotRegex(doc.lower(), r"<(?:script|img)\b[^>]*\bsrc\s*=|<link\b|@import|url\s*\(|<iframe\b")
        self.assertIn("default-src 'none'", doc)
        for label in ("PASS", "FAIL", "UNMEASURED", "独立重算校验", "证据链校验（manifest）", "本工具不证明什么"):
            self.assertIn(label, doc)
        return doc, rep

    def test_handshake_notifications_and_tools(self):
        init, negotiated, pong, listing = pipe(
            rpc("initialize"), rpc("initialize", protocolVersion="2025-06-18"),
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, rpc("ping"), rpc("tools/list"))
        self.assertEqual(init["result"], {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                                          "serverInfo": {"name": "bom-agent", "version": VERSION}})
        self.assertEqual(negotiated["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(pong["result"], {})
        tools = listing["result"]["tools"]
        self.assertEqual({t["name"] for t in tools},
                         {"doctor", "audit_project", "audit_bom", "select_part", "verify_run"})
        for t in tools:
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertFalse(t["inputSchema"]["additionalProperties"])

    def test_bad_json_unknown_method_and_eof(self):
        bad, unknown, pong = pipe("{", rpc("未知"), dict(rpc("ping"), id=0))
        self.assertEqual(bad["error"]["code"], -32700)
        self.assertEqual(unknown["error"]["code"], -32601)
        self.assertEqual(pong, {"jsonrpc": "2.0", "id": 0, "result": {}})
        self.assertEqual(pipe(), [])

    def test_tool_errors(self):
        self.call("未知", 64)
        self.call("audit_project", 64)
        self.call("audit_bom", 64, bom_path="清单", boards=True)
        self.call("select_part", 64, req="需求", llm="无效")
        self.call("doctor", 64, no_network="false")
        self.call("doctor", 64, out="错误参数")
        self.call("select_part", 65, req="未知", llm="off", out=str(self.out))
        self.call("verify_run", 66, run_dir=str(self.root / "不存在"))
        with patch.object(cli, "doctor_result", side_effect=RuntimeError), contextlib.redirect_stderr(io.StringIO()):
            self.call("doctor", 70, no_network=True)

    def test_doctor_offline_and_stdout_isolation(self):
        def probe():
            print("误写的诊断信息")
            return {"state": "UNMEASURED", "detail": "模拟缺少命令行"}

        err = io.StringIO()
        with patch.object(cli, "RUNS", str(self.root)), patch.object(cli, "find_snapshot", return_value=None), \
                patch.object(cli.lceda_cli, "probe_version", probe), contextlib.redirect_stderr(err):
            body = self.call("doctor", 2, no_network=True, interval=0)
        self.assertIn("误写的诊断信息", err.getvalue())
        self.assertEqual(body["summary"]["requests_made"], 0)
        self.assertEqual(body["summary"]["read_only"]["state"], "PASS")

    def test_project_and_verify(self):
        check = {"state": "UNMEASURED", "detail": "模拟格式校验缺失"}
        with patch.object(cli.lceda_cli, "validate_format", return_value=check):
            body = self.call("audit_project", 0, project_path=PROJECT, verify_cli=True, **self.audit)
        self.assertEqual(body["run_dir"], str(self.out))
        self.assertEqual(self.call("verify_run", 2, run_dir=str(self.out))["summary"]["step2"], None)
        doc, rep = self.render()
        self.assertIn("demo.eprj3", doc)
        self.assertIn("原理图 2 张", doc)
        self.assertIn("模拟格式校验缺失", doc)
        self.assertEqual(rep["manifest_verify"]["state"], "PASS")
        self.assertGreater(self.call("verify_run", 0, run_dir=str(self.out),
                                     report_path=str(self.out / "report.json"))["summary"]["step2"]["total"], 0)

    def test_mutants_fail_is_a_verdict(self):
        self.call("audit_bom", 1, bom_path=str(TC6 / "input_mutants.csv"), no_retail=True, **self.audit)
        doc, rep = self.render()
        self.assertEqual(rep["verdict"]["state"], "FAIL")
        for key in ("", "PASS", "FAIL", "UNMEASURED"):
            self.assertIn('<button type="button" data-filter="%s"' % key, doc)
        for label in ("全部", "搜索位号", "风险清单", "替代件", "SYN-R-ZERO", "rule_id"):
            self.assertIn(label, doc)

    def test_unmeasured_is_a_verdict(self):
        self.call("audit_bom", 2, bom_path=str(TC6 / "input_unmeasured.csv"), no_retail=True, **self.audit)

    def test_html_injection(self):
        model = "<script>alert(1)</script>"
        note = '" onerror="alert(2)'
        bom = self.root / "测试<文件>&.csv"
        with bom.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Designator", "Comment", "Footprint", "LCSC Part #", "Quantity", "Note"])
            writer.writerow(["R1", model, "0603", "C999000101", "1", note])
        self.call("audit_bom", 1, bom_path=str(bom), **self.audit)
        doc, rep = self.render()
        for attack in (model, note, bom.name):
            self.assertIn(html.escape(attack, quote=True), doc)
            self.assertNotIn(attack, doc)
        rep["commentary"].update(reason=None, model="模拟", dropped=[{"reason": "无依据"}],
                                 paragraphs=[dict(title=note, text=model, facts=["F001"], evidence=["E0001"])])
        rendered = render_html(rep)
        self.assertNotIn(model, rendered)
        self.assertIn("引用事实 F001 · 证据 E0001", rendered)
        self.assertIn("已丢弃 1 段", rendered)

    def test_select_synthetic_snapshot(self):
        # 只在临时目录构造一行合成快照，从真实检索流程生成候选和报告。
        snap = self.root / "合成.sqlite3"
        with contextlib.closing(sqlite3.connect(snap)) as db:
            db.execute("CREATE TABLE meta (key, value)")
            db.execute("CREATE TABLE jlc_components (%s)" % COLS)
            db.execute("INSERT INTO jlc_components VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (999000101, 1700000000, "合成", SPECS["resistor"]["type_name"], "合成电阻", "0603",
                        "合成品牌", "base", 0, 10, None, '{"Resistance":"10kΩ"}', None, None))
            db.commit()
        args = dict(req="10kΩ 电阻 0603", llm="off", out=str(self.out))
        body = self.call("select_part", 0, parse_only=True, **args)
        self.assertEqual(body["state"], "PARSED")
        self.call("select_part", 0, snapshot=str(snap), qty=2, top=1, replay=REPLAY, **args)
        doc, rep = self.render()
        self.assertEqual(rep["manifest_verify"]["state"], "PASS")
        for text in ("快照预筛", "去重", "核实", "候选明细", "C999000101", "RNK-01"):
            self.assertIn(text, doc)

    def test_skill_contract(self):
        text = (ROOT / "skills/bom-agent/SKILL.md").read_text(encoding="utf-8")
        start, front, body = text.split("---\n", 2)
        self.assertEqual(start, "")
        meta = miniyaml.loads(front)
        self.assertEqual(meta["name"], "bom-agent")
        self.assertTrue(meta["description"])
        for term in ("只读契约", "0=PASS", "1=FAIL", "2=UNMEASURED 绝不是通过", ">=64", "不要编造", "证据", "退出码"):
            self.assertIn(term, body)
        config = json.loads(body.split("```json\n")[1].split("\n```")[0])
        self.assertEqual(config["args"], ["-m", "bom_agent", "mcp"])
