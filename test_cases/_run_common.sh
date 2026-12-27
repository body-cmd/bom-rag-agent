#!/usr/bin/env bash
# 公共函数：被各用例的 run.sh source。
# run_case <用例目录> <audit|select> [--replay|--record] [-- 额外参数]
#   环境变量：REPORT_LLM=off|auto（默认 off：TC1-3 是纯规则用例）
#            RECORD_RAW=0  --record 时不覆盖 fixtures/raw
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_report() {   # _report <运行目录> <fixtures 目录或空>
  local out="$1" fx="$2" llm="${REPORT_LLM:-off}" args=()
  [ -n "$fx" ] && [ "$llm" != off ] && args=(--replay "$fx")
  "$ROOT/bom-agent" report --run "$out" --verify --llm "$llm" "${args[@]}"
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
    "$ROOT/bom-agent" audit --bom "${BOM_FILE:-$dir/input_bom.csv}" --out "$out" "${replay[@]}" "$@" || return 1
  else
    "$ROOT/bom-agent" select --req "$(cat "$dir/input_req.txt")" --out "$out" "${replay[@]}" "$@" || return 1
  fi
  _report "$out" "$fx" || return 1
  [ "$record" = 1 ] && _record "$out" "$dir"
  python3 "$ROOT/test_cases/check.py" "$dir/expected.json" "$out"
}
