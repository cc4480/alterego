#!/usr/bin/env bash
# name: local-web-open-local
# description: Open a URL or search result #N in THIS machine's local browser instantly (detached).
# steps: resolve URL (positional URL | --json FILE --index N | --search QUERY --index N via fastsearch.py) -> validate http/https -> pick $BROWSER or xdg-open/google-chrome/firefox -> detached launch -> OPENED + RECEIPT
# args: URL | --json FILE --index N | --search QUERY... --index N (default 1); --browser chrome|firefox|xdg-open|echo
# output: OPENED url=... browser=... then RECEIPT line
# failure: exits non-zero RECEIPT reason=bad-scheme/no-local-browser/index-out-of-range
# tier: network-read
# category: research
# usage: open-local.sh https://example.com ; open-local.sh --search "python asyncio" --index 2
set -u
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
URL=""; JSON=""; INDEX=1; MODE="url"; BROWSER_ARG=""; QUERY_PARTS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --json) JSON="${2:?}"; MODE="json"; shift 2;;
    --index) INDEX="${2:?}"; shift 2;;
    --search) MODE="search"; shift;;
    --browser) BROWSER_ARG="${2:?}"; shift 2;;
    --browser=*) BROWSER_ARG="${1#--browser=}"; shift;;
    -h|--help) sed -n '2,7p' "$0"; exit 0;;
    *) if [ "$MODE" = "search" ]; then QUERY_PARTS+=("$1"); else URL="$1"; fi; shift;;
  esac
done
extract_url() { python3 - "$1" "$2" <<'PYEOF'
import json,sys
d=json.load(open(sys.argv[1])); n=int(sys.argv[2]); rs=d.get("results",[])
print(rs[n-1]["url"] if 1<=n<=len(rs) else "")
PYEOF
}
if [ "$MODE" = "json" ]; then URL=$(extract_url "$JSON" "$INDEX"); fi
if [ "$MODE" = "search" ]; then
  Q=$(printf '%s ' "${QUERY_PARTS[@]}")
  TMP=$(mktemp); trap 'rm -f "$TMP"' EXIT
  timeout 25 python3 "$SCRIPT_DIR/fastsearch.py" search "$Q" --limit 10 > "$TMP" || { echo "RECEIPT open-local verdict=FAIL reason=search-failed"; exit 4; }
  URL=$(extract_url "$TMP" "$INDEX")
fi
case "$URL" in http://*|https://*) ;; *) echo "RECEIPT open-local verdict=FAIL reason=bad-scheme url=$URL"; exit 2;; esac
BIN="${BROWSER_ARG:-${BROWSER:-}}"
case "$BIN" in
  chrome|google-chrome) BIN=$(command -v google-chrome || command -v chromium || true);;
  firefox) BIN=$(command -v firefox || true);;
  xdg-open|"") BIN=$(command -v xdg-open || command -v google-chrome || command -v firefox || true);;
esac
[ -n "$BIN" ] || { echo "RECEIPT open-local verdict=FAIL reason=no-local-browser"; exit 3; }
echo "OPENED url=$URL browser=$BIN"
if [ "$BIN" = "echo" ]; then echo "$URL"; else setsid -f "$BIN" "$URL" >/dev/null 2>&1 < /dev/null; fi
echo "RECEIPT open-local verdict=DONE url=$URL browser=$BIN"
