"""TC8：通过同一个真实子进程逐行收发 JSON-RPC，验证工具语义和错误恢复。"""
import json
import select
import subprocess

from offline import PROJECT, REPLAY, ROOT, TC6, command, read_json, run_case


def scenario(tmp, check):
    proc = subprocess.Popen(["./bom-agent", "mcp"], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")

    def exchange(line):
        print(line, file=proc.stdin, flush=True)
        if not select.select([proc.stdout], [], [], 30)[0]:
            raise TimeoutError("等待 MCP 响应超时")
        return json.loads(proc.stdout.readline())

    def rpc(ident, method, **params):
        reply = exchange(json.dumps(dict(jsonrpc="2.0", id=ident, method=method, params=params)))
        if reply.get("id") != ident or reply.get("jsonrpc") != "2.0" or "result" not in reply:
            raise ValueError("响应编号或结构有误：%s" % reply)
        return reply["result"]

    def call(ident, name, **args):
        result = rpc(ident, "tools/call", name=name, arguments=args)
        check(name + " 的 isError 符合约定", result["isError"] is (name == "unknown"))
        return json.loads(result["content"][0]["text"])

    try:
        init = rpc(1, "initialize", protocolVersion="2024-11-05", capabilities={},
                   clientInfo={"name": "tc8", "version": "1"})
        check("协商协议版本并声明工具能力", init["protocolVersion"] == "2024-11-05" and "tools" in init["capabilities"])
        check("服务名称与命令行版本一致", init["serverInfo"]["name"] == "bom-agent" and
              command("--version").stdout.strip() == "bom-agent " + init["serverInfo"]["version"])
        print(json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")), file=proc.stdin, flush=True)
        check("初始化通知无回复，心跳返回空对象", rpc(2, "ping") == {})
        tools = rpc(3, "tools/list")["tools"]
        check("恰好五个工具", len(tools) == 5 and {t["name"] for t in tools} ==
              {"doctor", "audit_project", "audit_bom", "select_part", "verify_run"})
        doctor = call(4, "doctor", no_network=True, no_snapshot=True)
        check("离线自检返回未测", (doctor["state"], doctor["exit_code"]) == ("UNMEASURED", 2))
        check("自检零请求且禁用快照", doctor["summary"]["requests_made"] == 0 and
              any(c["rule_id"] == "DOC-SNAP" and c["state"] == "UNMEASURED" for c in doctor["summary"]["checks"]))
        check("只读自检通过", doctor["summary"]["read_only"]["state"] == "PASS")
        args = dict(no_snapshot=True, replay=str(REPLAY))
        out = tmp / "工程"
        project = call(5, "audit_project", project_path=str(PROJECT / "valid"), out=str(out), **args)
        check("工程审计通过", (project["state"], project["exit_code"], project["run_dir"]) == ("PASS", 0, str(out)))
        check("工程提取三行可贴", project["summary"]["verdict_counts"] == {"可贴": 3})
        mutants = tmp / "变异"
        bom = call(6, "audit_bom", bom_path=str(TC6 / "input_mutants.csv"), no_retail=True, out=str(mutants), **args)
        check("变异 BOM 返回业务失败 1", (bom["state"], bom["exit_code"]) == ("FAIL", 1))
        check("两次审计均为零请求且不加载快照", all(
            meta["live_status"]["requests_made"] == 0 and meta["snapshot_path"] is None
            for meta in (read_json(d / "run.json")["meta"] for d in (out, mutants))))
        check("工程生成离线报告", command("report", "--run", out, "--llm", "off").returncode == 0)
        verified = call(7, "verify_run", run_dir=str(out))
        check("证据链通过", (verified["state"], verified["exit_code"]) == ("PASS", 0))
        check("两步均有实测且无失败", all(verified["summary"][k]["total"] > 0 and
              verified["summary"][k]["failed"] == 0 for k in ("step1", "step2")))
        error = exchange("{")
        check("非法 JSON 返回 -32700", error["id"] is None and error["error"]["code"] == -32700)
        unknown = call(8, "unknown")
        check("未知工具返回用法错误", (unknown["state"], unknown["exit_code"]) == ("ERROR", 64))
        check("错误后仍可心跳", rpc(9, "ping") == {})
        proc.stdin.close()
        check("输入结束后服务正常退出", proc.wait(timeout=10) == 0)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdin.close()
        proc.stdout.close()


if __name__ == "__main__":
    run_case("tc8_mcp_smoke", scenario)
