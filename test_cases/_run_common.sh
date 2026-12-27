#!/usr/bin/env bash
# 公共函数：被各用例的 run.sh source。
# run_case <用例目录> <audit|select> [--replay|--record] [-- 额外参数]
#   环境变量：REPORT_LLM=off|auto（默认 off：TC1-3 是纯规则用例）
#            RECORD_RAW=0  --record 时不覆盖 fixtures/raw
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# 退出码约定：0=PASS 1=FAIL 2=UNMEASURED 都是「裁决」，不是脚本错误；>=64（或崩溃）才是错误。
# 用例要检查的是 check.py 的断言，所以裁决类退出码一律放行，并把裁决打印出来。
# 同时把真实退出码写进运行目录（check.py 断言它与报告里的裁决一致）：verdict_ok <退出码> <说明> [<运行目录> <文件名>]
verdict_ok() {
  local rc="$1"
  [ -n "${3:-}" ] && [ -d "$3" ] && echo "$rc" > "$3/${4:-exit_code.txt}"
  case "$rc" in
    0) echo "   [$2] 裁决 PASS（退出码 0）" ;;
    1) echo "   [$2] 裁决 FAIL（退出码 1）" ;;
    2) echo "   [$2] 裁决 UNMEASURED（退出码 2）" ;;
    *) echo "   [$2] 工具错误（退出码 $rc）" >&2; return 1 ;;
  esac
}

_report() {   # _report <运行目录> <fixtures 目录或空>
  local out="$1" fx="$2" llm="${REPORT_LLM:-off}" args=()
  [ -n "$fx" ] && [ "$llm" != off ] && args=(--replay "$fx")
  "$ROOT/bom-agent" report --run "$out" --verify --llm "$llm" "${args[@]}"
  verdict_ok $? report "$out" exit_code_report.txt
}

_record() {   # _record <运行目录> <用例目录>
  local out="$1" dir="$2"
  mkdir -p "$dir/fixtures"
  if [ "${RECORD_RAW:-1}" != 0 ]; then rm -rf "$dir/fixtures/raw"; cp -r "$out/raw" "$dir/fixtures/raw"; fi
  if [ -d "$out/llm" ] && [ -n "$(ls -A "$out/llm" 2>/dev/null)" ]; then
    rm -rf "$dir/fixtures/llm"; mkdir -p "$dir/fixtures/llm"; cp -r "$out/llm/." "$dir/fixtures/llm/"
  fi
  echo "已更新 fixtures：$dir/fixtures"
}

run_case() {
  local dir="$1" kind="$2"; shift 2
  local mode=live replay=() fx="" record=0
  if [ "${1:-}" = "--replay" ]; then mode=replay; fx="$dir/fixtures"; replay=(--replay "$fx"); shift; fi
  if [ "${1:-}" = "--record" ]; then record=1; shift; fi
  [ "${1:-}" = "--" ] && shift
  local out="$ROOT/runs/test-$(basename "$dir")-$mode-$(date +%Y%m%d-%H%M%S)"
  echo "== 模式：$mode；输出：$out"
  if [ "$kind" = "audit" ]; then
    "$ROOT/bom-agent" audit --bom "${BOM_FILE:-$dir/input_bom.csv}" --out "$out" "${replay[@]}" "$@"
    verdict_ok $? audit "$out" exit_code.txt || return 1
  else
    "$ROOT/bom-agent" select --req "$(cat "$dir/input_req.txt")" --out "$out" "${replay[@]}" "$@"
    verdict_ok $? select "$out" exit_code.txt || return 1
  fi
  _report "$out" "$fx" || return 1
  [ "$record" = 1 ] && _record "$out" "$dir"
  python3 "$ROOT/test_cases/check.py" "$dir/expected.json" "$out"
}
