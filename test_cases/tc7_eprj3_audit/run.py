"""TC7：工程审计、跨页取档、损坏行隔离与源文件篡改。"""
import csv
import shutil
from decimal import Decimal

from offline import PROJECT, REPLAY, command, read_json, run_case


def scenario(tmp, check):
    project = tmp / "工程副本"
    shutil.copytree(PROJECT / "valid", project)
    out = tmp / "有效"
    args = ["--replay", REPLAY, "--no-snapshot"]
    result = command("audit", "--project", project / "demo.eprj3", "--boards", "5", *args, "--out", out)
    check("从工程入口审计退出 0", result.returncode == 0)
    with (out / "extracted_bom.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    check("两页共三行，跨页 U1 只计一次", [(r["Designator"], r["Quantity"]) for r in rows] ==
          [("R1", "1"), ("U1", "1"), ("R2", "1")])
    check("关闭模型生成报告退出 0", command("report", "--run", out, "--llm", "off").returncode == 0)
    report = read_json(out / "report.json")
    check("全程无网络、无快照、无模型调用", report["meta"]["live_status"]["requests_made"] == 0
          and report["meta"]["snapshot_path"] is None and not report["llm_calls"])
    check("跳过五个非装配图元", len(report["result"]["parse"]["skipped"]) == 5)
    check("十五项门控全部通过", report["verdict"]["counts_gating"] == {"PASS": 15, "FAIL": 0, "UNMEASURED": 0})
    resistors = [r for r in report["rows"] if r["ccode"] == "C999000101"]
    check("两行各五件，合并按十件档计价", len(resistors) == 2 and all(
        r["qty_total"] == 5 and Decimal(r["unit_price"]) == Decimal("0.008")
        and Decimal(r["subtotal"]) == Decimal("0.04") for r in resistors))
    check("独立重算全部通过", report["verification"]["passed"] == report["verification"]["total"] == 16)
    entries = read_json(out / "manifest.json")["entries"]
    check("清单登记入口、两页和四份回放", len(entries) == 7 and
          {e["path"] for e in entries if e["route"] == "eprj3_source"} ==
          {str(project / path) for path in ("demo.eprj3", "sheets/01.esch2", "sheets/02.esch2")})
    check("未改动的工程校验退出 0", command("verify", "--run", out).returncode == 0)
    with (project / "sheets/02.esch2").open("ab") as stream:
        stream.write(b"\n")
    tampered = command("verify", "--run", out)
    check("只改副本的空行，校验退出 1", tampered.returncode == 1)
    check("定位图页哈希不一致", "02.esch2" in tampered.stdout and "哈希不一致" in tampered.stdout)

    broken = tmp / "损坏"
    result = command("audit", "--project", PROJECT / "broken.esch2", *args, "--out", broken)
    check("损坏图页审计退出 1", result.returncode == 1)
    bad, good = read_json(broken / "run.json")["result"]["lines"]
    check("第四行格式错误被隔离", bad["line_no"] == 4 and bad["parse_status"] == "invalid" and not bad["counted"])
    check("后续 R5 仍能回放", good["designators"] == ["R5"] and good["asm"]["replayed"] and good["asm"]["found"])
    check("报告保留审计失败裁决", command("report", "--run", broken, "--llm", "off").returncode == 1)
    check("损坏行如实记录，证据校验仍通过", command("verify", "--run", broken).returncode == 0)


if __name__ == "__main__":
    run_case("tc7_eprj3_audit", scenario)
