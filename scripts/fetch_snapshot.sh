#!/usr/bin/env bash
# 下载 jlcparts 快照（约 495 MB，解压后 4.1 GB）到 data/jlcparts-<日期>/。只读下载公开静态文件，每个请求间隔 ≥1 秒，支持断点续传。
# 用法：scripts/fetch_snapshot.sh [--check]      --check 只用 HEAD 检查 10 个文件是否可达，不下载
# 依赖：curl、7z（p7zip-full）。注意：用 7z 解压；zip -s 0 对该分卷会失败。
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="https://yaqwsx.github.io/jlcparts/data"
UA="bom-agent/0.1 (read-only; snapshot fetch)"
FILES="cache.z01 cache.z02 cache.z03 cache.z04 cache.z05 cache.z06 cache.z07 cache.z08 cache.z09 cache.zip"
if [ "${1:-}" = "--check" ]; then
  for f in $FILES; do
    sleep 1
    printf "%s " "$f"; curl -sSI -m 20 -A "$UA" "$BASE/$f" | tr -d '\r' | grep -i -E '^(HTTP|content-length|last-modified)' | tr '\n' ' '; echo
  done
  exit 0
fi
DEST="$ROOT/data/jlcparts-$(date +%Y%m%d)"
mkdir -p "$DEST" && cd "$DEST" || exit 1
for f in $FILES; do
  sleep 1
  # -C - 续传；网络不稳时（实测 10 个文件里 4 个首次失败）重新运行本脚本即可，不要并发
  curl -sS -m 900 -C - -A "$UA" -o "$f" "$BASE/$f" -w "$f %{http_code} %{size_download}B\n" || echo "未完成：$f（重新运行本脚本续传）"
done
7z x -y -o"$DEST/x" cache.zip && mv "$DEST/x/cache.sqlite3" "$DEST/cache.sqlite3" && rmdir "$DEST/x"
echo "快照：$DEST/cache.sqlite3（用 BOM_AGENT_SNAPSHOT 指向它，或放在 data/jlcparts-20261222/）"
