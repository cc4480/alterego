#!/usr/bin/env bash
# name: local-web-instant-search
# description: Instant web search via local engine.py search; numbered results, --limit criteria, query operators passthrough, optional --open N in local browser
# steps: parse criteria (--limit/--open/--browser/--timeout/--json, alias limit=N) -> timeout python3 engine.py search --limit N QUERY -> parse JSON {provider,query,results[{title,url,snippet}]} -> print numbered results -> optional detached local-browser open of result N -> RECEIPT line
# args: query words/operators positional ("phrase", site:host, -term, OR, filetype:pdf); --limit N 1-50 default 10; --open N 1-based; --browser NAME|echo; --json; --timeout SEC default 75; -h/--help
# output: numbered results on stdout ending with one RECEIPT line; with --json raw engine JSON before RECEIPT
# failure: exits non-zero with RECEIPT reason=... (empty-query/bad-limit/engine-failed/bad-json/open-out-of-range/no-local-browser)
# tier: network-read
# category: research
# usage: instant-search.sh [--limit 5] [--open 1] [--browser firefox] site:python.org "asyncio tutorial"
#        cm script save/run: name local-web-instant-search, args forwarded as "$@" (e.g. --args '{"args":["--limit","5","python asyncio"]}')
set -u
START_TS=$(date -Is); T0=$(date +%s)
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
ENGINE="${ENGINE:-$SCRIPT_DIR/fastsearch.py}"
[ -f "$ENGINE" ] || ENGINE="$SCRIPT_DIR/research/fastsearch.py"
[ -f "$ENGINE" ] || ENGINE="$SCRIPT_DIR/../../../web-research/engine.py"
[ -f "$ENGINE" ] || ENGINE=/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py
LIMIT=10; OPEN_N=""; BROWSER_ARG=""; WANT_JSON=0; TIMEOUT=75; QUERY_PARTS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT="${2:?--limit needs N}"; shift 2;;
    --limit=*) LIMIT="${1#--limit=}"; shift;;
    limit=*) LIMIT="${1#limit=}"; shift;;
    --open) OPEN_N="${2:?--open needs N}"; shift 2;;
    --open=*) OPEN_N="${1#--open=}"; shift;;
    --browser) BROWSER_ARG="${2:?--browser needs NAME}"; shift 2;;
    --browser=*) BROWSER_ARG="${1#--browser=}"; shift;;
    --timeout) TIMEOUT="${2:?--timeout needs SEC}"; shift 2;;
    --timeout=*) TIMEOUT="${1#--timeout=}"; shift;;
    --json) WANT_JSON=1; shift;;
    -h|--help) awk 'NR>=2 && /^#/{print} /^set -u/{exit}' "$0"; echo "RECEIPT instant-search help exit=0"; exit 0;;
    --) shift; while [ $# -gt 0 ]; do QUERY_PARTS+=("$1"); shift; done;;
    *) QUERY_PARTS+=("$1"); shift;;
  esac
done
QUERY=$(printf '%s ' "${QUERY_PARTS[@]+"${QUERY_PARTS[@]}"}" | sed 's/[[:space:]]*$//')
fail(){ echo "RECEIPT instant-search query=\"$QUERY\" limit=$LIMIT count=0 provider=none seconds=$(( $(date +%s)-T0 )) open=${OPEN_N:-none} exit=$1 reason=$2"; exit "$1"; }
[ -n "$QUERY" ] || fail 2 "empty-query"
case "$LIMIT" in *[!0-9]*|'') fail 2 "bad-limit";; esac
[ "$LIMIT" -ge 1 ] && [ "$LIMIT" -le 50 ] || fail 2 "limit-out-of-range-1-50"
[ -f "$ENGINE" ] || fail 3 "engine-missing:$ENGINE"
TMP=$(mktemp "${TMPDIR:-/tmp}/instant-search.XXXXXX.json") || fail 3 "mktemp"
trap 'rm -f "$TMP"' EXIT
ERRF=$(mktemp "${TMPDIR:-/tmp}/instant-search.XXXXXX.err") || fail 3 "mktemp"
trap 'rm -f "$TMP" "$ERRF"' EXIT
if command -v timeout >/dev/null 2>&1; then
  timeout "$TIMEOUT" python3 "$ENGINE" search --limit "$LIMIT" "$QUERY" >"$TMP" 2>"$ERRF"; RC=$?
else
  python3 "$ENGINE" search --limit "$LIMIT" "$QUERY" >"$TMP" 2>"$ERRF"; RC=$?
fi
[ "$RC" -eq 0 ] || { cat "$ERRF" >&2; fail "$RC" "engine-failed"; }
META=$(python3 - "$TMP" <<'METAPY'
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    sys.exit(4)
print(len(d.get("results", [])))
print(d.get("provider", "?"))
METAPY
) || fail 4 "bad-json"
COUNT=$(printf '%s\n' "$META" | sed -n '1p')
PROVIDER=$(printf '%s\n' "$META" | sed -n '2p')
python3 - "$TMP" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
for i,r in enumerate(d.get("results",[]),1):
    print(f"{i}. {r.get('title','')}")
    print(f"   {r.get('url','')}")
    if r.get("snippet"): print(f"   {r['snippet'][:200]}")
if not d.get("results"): print("(no results)")
PY
OPENED="none"
if [ -n "$OPEN_N" ]; then
  case "$OPEN_N" in *[!0-9]*|'') fail 2 "bad-open";; esac
  URL=$(python3 - "$TMP" "$OPEN_N" <<'URLPYE'
import json, sys
d = json.load(open(sys.argv[1])); n = int(sys.argv[2]); rs = d.get("results", [])
print(rs[n-1]["url"] if 1 <= n <= len(rs) else "")
URLPYE
)
  [ -n "$URL" ] || fail 2 "open-out-of-range"
  BIN="${BROWSER_ARG:-${BROWSER:-}}"
  case "$BIN" in
    chrome|google-chrome) BIN=$(command -v google-chrome || command -v chromium || command -v chromium-browser || true);;
    chromium) BIN=$(command -v chromium || command -v google-chrome || true);;
    firefox) BIN=$(command -v firefox || true);;
    xdg-open|"") BIN=$(command -v xdg-open || command -v google-chrome || command -v firefox || true);;
  esac
  [ -n "$BIN" ] || fail 3 "no-local-browser"
  if [ "$BIN" = "echo" ]; then echo "$URL"; else setsid -f "$BIN" "$URL" >/dev/null 2>&1 || nohup "$BIN" "$URL" >/dev/null 2>&1 & fi
  OPENED="$OPEN_N:$URL"
fi
[ "$WANT_JSON" -eq 1 ] && cat "$TMP"
echo "RECEIPT instant-search query=\"$QUERY\" limit=$LIMIT count=$COUNT provider=$PROVIDER seconds=$(( $(date +%s)-T0 )) open=$OPENED exit=0 start=$START_TS"
