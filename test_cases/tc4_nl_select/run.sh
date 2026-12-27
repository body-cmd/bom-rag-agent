#!/usr/bin/env bash
# TC4：自然语言选型端到端。A = 自然语言经大模型解析；B = 与 TC2 等价的结构化 YAML（不用模型）。
# 用法：./run.sh [--replay|--record]   --replay 回放本地 fixtures/ 的原始响应和模型调用，不访问网络和模型；--record 实时运行并生成它们（不随仓库分发）
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../_run_common.sh"
mode=live; fxargs=(); record=0
[ "${1:-}" = "--replay" ] && { mode=replay; fxargs=(--replay "$HERE/fixtures"); }
[ "${1:-}" = "--record" ] && record=1
ts="$(date +%Y%m%d-%H%M%S)"
A="$ROOT/runs/test-tc4_nl_select-$mode-$ts-A"; B="$ROOT/runs/test-tc4_nl_select-$mode-$ts-B"
echo "== 模式：$mode；A（自然语言+模型）：$A；B（结构化对照）：$B"
"$ROOT/bom-agent" select --req "$(cat "$HERE/input_req.txt")" --qty 100 --llm on --out "$A" "${fxargs[@]}"; verdict_ok $? select-A "$A" exit_code.txt || exit 1
"$ROOT/bom-agent" report --run "$A" --verify --llm auto "${fxargs[@]}"; verdict_ok $? report-A "$A" exit_code_report.txt || exit 1
"$ROOT/bom-agent" select --req "$HERE/../tc2_ldo_select/input_req.yaml" --qty 100 --llm off --out "$B" "${fxargs[@]}"; verdict_ok $? select-B "$B" exit_code.txt || exit 1
"$ROOT/bom-agent" report --run "$B" --verify --llm off; verdict_ok $? report-B "$B" exit_code_report.txt || exit 1
[ "$record" = 1 ] && _record "$A" "$HERE"
python3 "$ROOT/test_cases/check.py" "$HERE/expected.json" "$A" "$B"
