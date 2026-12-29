#!/usr/bin/env bash
# 不论总脚本选择何种模式，本用例始终只用合成回放。
set -eu
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec python3 -m tc7_eprj3_audit.run
