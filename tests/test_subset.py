"""精简快照子集测试：头信息、行内容与全量一致、子集外的料号按「未核实」处理且不回落到全量快照。"""
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBSET = (sorted(glob.glob(os.path.join(ROOT, "fixtures", "snapshot-subset-*.sqlite3"))) or [None])[-1]
FULL = os.path.join(ROOT, "data", "jlcparts-20261222", "cache.sqlite3")
BOM_AGENT = os.path.join(ROOT, "bom-agent")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(args, env_extra=None):
    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run([BOM_AGENT] + args, capture_output=True, text=True, env=env)


@unittest.skipIf(SUBSET is None, "没有精简子集")
class TestSubset(unittest.TestCase):
    def test_meta_and_rows(self):
        db = sqlite3.connect("file:%s?mode=ro" % SUBSET, uri=True)
        meta = dict(db.execute("select key, value from meta"))
        for k in ("subset", "source", "snapshot_date", "extracted_at", "extraction_rule", "full_rows", "full_size_bytes"):
            self.assertIn(k, meta)
        self.assertEqual(meta["snapshot_date"], "2026-12-22")
        n = db.execute("select count(*) from jlc_components").fetchone()[0]
        self.assertEqual(n, int(meta["subset_rows"]))
        bad = db.execute("select count(*) from jlc_components where source is null or snapshot_date != '2026-12-22'").fetchone()[0]
        self.assertEqual(bad, 0)

    @unittest.skipIf(not os.path.exists(FULL), "没有全量快照，跳过逐行比对")
    def test_rows_identical_to_full(self):
        sub = sqlite3.connect("file:%s?mode=ro" % SUBSET, uri=True)
        full = sqlite3.connect("file:%s?mode=ro&immutable=1" % FULL, uri=True)
        cols = [r[1] for r in full.execute("pragma table_info(jlc_components)")]
        for row in sub.execute("select %s from jlc_components" % ",".join(cols)):
            ref = full.execute("select %s from jlc_components where lcsc=?" % ",".join(cols), (row[0],)).fetchone()
            self.assertEqual(row, ref, "料号 C%d 与全量不一致" % row[0])

    def test_missing_code_is_unverified_not_full_fallback(self):
        """子集里删掉 C25804，并把 BOM_AGENT_SNAPSHOT 指向全量快照：回放时不得回落到全量，该料号的快照元数据按「未核实」处理。"""
        tmp = tempfile.mkdtemp()
        try:
            sub = os.path.join(tmp, "snapshot-subset-20261222.sqlite3")
            shutil.copy(SUBSET, sub)
            db = sqlite3.connect(sub)
            db.execute("delete from jlc_components where lcsc=25804")
            db.commit()
            db.close()
            out = os.path.join(tmp, "run")
            tc1 = os.path.join(ROOT, "test_cases", "tc1_stm32_audit")
            r = run(["audit", "--bom", os.path.join(tc1, "input_bom.csv"), "--replay", os.path.join(tc1, "fixtures"),
                     "--snapshot", sub, "--out", out], {"BOM_AGENT_SNAPSHOT": FULL})
            self.assertIn(r.returncode, (0, 1, 2), r.stderr)   # 0/1/2 是三态裁决，不是错误
            run_json = load(os.path.join(out, "run.json"))
            self.assertTrue(run_json["meta"]["snapshot_is_subset"])
            self.assertEqual(run_json["meta"]["snapshot_path"], sub)
            lines = [l for l in run_json["result"]["lines"] if l["ccode"] == "C25804"]
            self.assertEqual(len(lines), 2)
            for l in lines:
                self.assertNotIn("snapshot", l)                       # 没有快照数据
                self.assertTrue(any("子集中没有该料号" in f["text"] for f in l["findings"]))
                self.assertEqual(l["verdict"], "可贴")                # 可贴性来自实时记录，不受影响
            self.assertTrue(any("C25804" in d and "没有包含" in d for d in run_json["degradations"]))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_empty_pool_does_not_fall_back(self):
        """子集里没有 LDO 候选池时，select 报告没有候选，而不是去读全量快照补出候选。"""
        tmp = tempfile.mkdtemp()
        try:
            sub = os.path.join(tmp, "snapshot-subset-20261222.sqlite3")
            shutil.copy(SUBSET, sub)
            db = sqlite3.connect(sub)
            db.execute("delete from jlc_components where subcategory like 'Voltage Regulators%'")
            db.commit()
            db.close()
            out = os.path.join(tmp, "run")
            tc2 = os.path.join(ROOT, "test_cases", "tc2_ldo_select")
            r = run(["select", "--req", os.path.join(tc2, "input_req.yaml"), "--replay", os.path.join(tc2, "fixtures"),
                     "--snapshot", sub, "--llm", "off", "--out", out], {"BOM_AGENT_SNAPSHOT": FULL})
            self.assertIn(r.returncode, (0, 1, 2), r.stderr)   # 0/1/2 是三态裁决，不是错误
            res = load(os.path.join(out, "run.json"))["result"]
            self.assertEqual(res["candidates"], [])
            self.assertEqual(res["retrieval"]["snapshot_rows"], 0)
            self.assertIsNotNone(res["shortfall"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_replay_default_uses_subset(self):
        tmp = tempfile.mkdtemp()
        try:
            tc1 = os.path.join(ROOT, "test_cases", "tc1_stm32_audit")
            out = os.path.join(tmp, "run")
            r = run(["audit", "--bom", os.path.join(tc1, "input_bom.csv"), "--replay", os.path.join(tc1, "fixtures"),
                     "--out", out], {"BOM_AGENT_SNAPSHOT": FULL})
            self.assertIn(r.returncode, (0, 1, 2), r.stderr)   # 0/1/2 是三态裁决，不是错误
            meta = load(os.path.join(out, "run.json"))["meta"]
            self.assertTrue(meta["snapshot_is_subset"])
            self.assertEqual(os.path.realpath(meta["snapshot_path"]), os.path.realpath(SUBSET))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
