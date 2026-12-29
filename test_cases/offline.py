"""TC7、TC8 共用的合成回放路径、命令与断言汇总。"""
import json
import subprocess
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "tests/fixtures/eprj3"
TC6 = ROOT / "test_cases/tc6_mutants"
REPLAY = TC6 / "synthetic"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def command(*args):
    proc = subprocess.run(["./bom-agent", *args], cwd=ROOT, capture_output=True, text=True, timeout=30)
    for line in proc.stdout.splitlines():
        if line.startswith(("独立重算校验", "证据链校验", "裁决：")):
            print(line)
    if proc.stderr:
        print(proc.stderr)
    return proc


def run_case(name, scenario):
    checks = []

    def check(label, passed):
        checks.append(bool(passed))
        print("PASS" if passed else "FAIL", label)

    print("== 模式：合成回放，禁用快照和实时查询")
    try:
        with tempfile.TemporaryDirectory(prefix=name) as tmp:
            scenario(Path(tmp), check)
    except Exception:
        traceback.print_exc()
        check("用例执行异常", False)
    failed = checks.count(False)
    print("== 汇总 %s：断言 %d，通过 %d，失败 %d" % (name, len(checks), sum(checks), failed))
    raise SystemExit(1 if failed or not checks else 0)
