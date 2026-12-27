#!/usr/bin/env bash
# TC6：变异 BOM 故障注入集（合成数据）。三次审计：M 变异 BOM（期望 FAIL=1）、C 干净对照 BOM（期望 PASS=0）、
# U 只含「未测」类变异的子集（期望 UNMEASURED=2）。
# 全部使用提交在仓库里的合成响应（test_cases/tc6_mutants/synthetic/raw），不联网、不依赖本地生成数据，CI 里可直接跑。
# 用法：./run.sh [--replay]   （--replay 只是兼容 run_all.sh 的参数；本用例永远是回放）
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../_run_common.sh"
FX="$HERE/synthetic"
ts="$(date +%Y%m%d-%H%M%S)"
M="$ROOT/runs/test-tc6_mutants-replay-$ts-M"; C="$ROOT/runs/test-tc6_mutants-replay-$ts-C"; U="$ROOT/runs/test-tc6_mutants-replay-$ts-U"
echo "== 模式：replay（合成数据）；M（变异）：$M；C（对照）：$C；U（仅未测类）：$U"
for pair in "M:input_mutants.csv:noretail" "C:input_clean.csv:retail" "U:input_unmeasured.csv:noretail"; do
  IFS=: read -r tag file extra <<< "$pair"
  out="${!tag}"
  args=(audit --bom "$HERE/$file" --out "$out" --replay "$FX" --no-snapshot)
  [ "$extra" = noretail ] && args+=(--no-retail)
  "$ROOT/bom-agent" "${args[@]}"; verdict_ok $? "audit-$tag" "$out" exit_code.txt || exit 1
  "$ROOT/bom-agent" report --run "$out" --verify --llm off; verdict_ok $? "report-$tag" "$out" exit_code_report.txt || exit 1
done
python3 "$ROOT/test_cases/check.py" "$HERE/expected.json" "$M" "$C" "$U"
