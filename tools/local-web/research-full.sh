#!/usr/bin/env bash
# name: local-web-research-full
# description: Full web research via local engine.py research (search + fetch top results as markdown, optional crawl); prints numbered results and fetched-page excerpts, or raw JSON with --json
# steps: validate args -> python3 engine.py research QUERY --limit N --crawl-depth D -> parse JSON {provider,query,results,fetched,errors,seconds,billing} -> print summary/excerpts (+raw JSON to --out if asked) -> RECEIPT line
# args: query positional (unquoted words are joined); --limit N (default 5, 1..50); --crawl-depth N (default 0, 0..3); --timeout SEC (default 120); --out FILE (write raw engine JSON); --json; -h/--help
# output: human summary on stdout ending with one RECEIPT line; with --json, raw engine JSON on stdout and RECEIPT on stderr (stdout stays parseable)
# failure: exits non-zero with RECEIPT ok=false ... error=... line; never dumps engine traceback beyond a short error tail
# tier: network-read
# category: research
# usage: research-full.sh "duckduckgo lite search" [--limit 5] [--crawl-depth 1] [--json] [--out research.json]
#        cm script save/run: name local-web-research-full, args forwarded as "$@" (e.g. --args '{"args":["duckduckgo lite search","--limit","3","--crawl-depth","1"]}')
set -uo pipefail

START_MS=$(date +%s%3N)
QUERY=""; LIMIT=5; CRAWL_DEPTH=0; TIMEOUT=120; OUT=""; JSON=0

usage() {
  cat <<'EOF'
Usage: research-full.sh <query...> [--limit N] [--crawl-depth N] [--timeout SEC] [--out FILE] [--json]
  <query...>       search query (positional, required; bare words are joined with spaces)
  --limit N        max search results to fetch as pages (default 5, integer 1..50)
  --crawl-depth N  crawl depth beyond each fetched page (default 0 = no crawl, integer 0..3)
  --timeout SEC    kill engine after SEC seconds (default 120, positive integer)
  --out FILE       also write the raw engine JSON to FILE
  --json           print raw engine JSON instead of the human summary (RECEIPT goes to stderr)
  -h, --help       show this help
Criteria: limit caps fetched pages (engine default 5); crawl-depth>0 adds a same-domain
crawl (max 5 pages, 1.0s delay) per fetched page, so cost grows ~limit*(depth+1).
EOF
}

san() { printf '%s' "$1" | tr ' \t\n\r' '____'; }

receipt() {
  local end=$(( $(date +%s%3N) - START_MS ))
  local line="RECEIPT research-full ok=$1 exit=$2 elapsed_ms=$end limit=$LIMIT crawl_depth=$CRAWL_DEPTH $3"
  if [ "$JSON" = 1 ]; then printf '%s\n' "$line" >&2; else printf '%s\n' "$line"; fi
}
fail() {
  local msg=$1 code=$2 extra=${3:-}
  printf 'error: %s\n' "$msg" >&2
  receipt false "$code" "error=$(san "$msg") $extra"
  exit "$code"
}

is_int() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac }

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --limit) [ $# -ge 2 ] || fail "missing value for --limit" 2; LIMIT=$2; shift 2 ;;
    --limit=*) LIMIT=${1#--limit=}; shift ;;
    --crawl-depth) [ $# -ge 2 ] || fail "missing value for --crawl-depth" 2; CRAWL_DEPTH=$2; shift 2 ;;
    --crawl-depth=*) CRAWL_DEPTH=${1#--crawl-depth=}; shift ;;
    --timeout) [ $# -ge 2 ] || fail "missing value for --timeout" 2; TIMEOUT=$2; shift 2 ;;
    --timeout=*) TIMEOUT=${1#--timeout=}; shift ;;
    --out) [ $# -ge 2 ] || fail "missing value for --out" 2; OUT=$2; shift 2 ;;
    --out=*) OUT=${1#--out=}; shift ;;
    --json) JSON=1; shift ;;
    --) shift; while [ $# -gt 0 ]; do QUERY="${QUERY:+$QUERY }$1"; shift; done ;;
    -*) fail "unknown option: $1" 2 ;;
    *) QUERY="${QUERY:+$QUERY }$1"; shift ;;
  esac
done

[ -n "$QUERY" ] || { usage >&2; fail "missing query" 2; }
is_int "$LIMIT" || fail "limit must be an integer" 2 "limit=$(san "$LIMIT")"
{ [ "$LIMIT" -ge 1 ] && [ "$LIMIT" -le 50 ]; } || fail "limit must be 1..50" 2 "limit=$LIMIT"
is_int "$CRAWL_DEPTH" || fail "crawl-depth must be an integer" 2 "crawl_depth=$(san "$CRAWL_DEPTH")"
{ [ "$CRAWL_DEPTH" -ge 0 ] && [ "$CRAWL_DEPTH" -le 3 ]; } || fail "crawl-depth must be 0..3" 2 "crawl_depth=$CRAWL_DEPTH"
is_int "$TIMEOUT" || fail "timeout must be a positive integer" 2 "timeout=$(san "$TIMEOUT")"
[ "$TIMEOUT" -gt 0 ] || fail "timeout must be > 0" 2

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ENGINE_PY=${ENGINE_PY:-}
for cand in "${ENGINE_PY:-}" \
            "$SCRIPT_DIR/fastsearch.py" \
            "$SCRIPT_DIR/../../../web-research/engine.py" \
            "$SCRIPT_DIR/../../Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py" \
            "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py"; do
  [ -n "$cand" ] && [ -f "$cand" ] && { ENGINE_PY=$cand; break; }
done
[ -n "$ENGINE_PY" ] || fail "engine.py not found (set ENGINE_PY=/path/to/engine.py)" 2
command -v python3 >/dev/null 2>&1 || fail "python3 not found" 2

TMP=$(mktemp -d) || fail "mktemp failed" 1
trap 'rm -rf "$TMP"' EXIT

if command -v timeout >/dev/null 2>&1; then TMO=(timeout "$TIMEOUT"); else TMO=(); fi
"${TMO[@]}" python3 "$ENGINE_PY" research "$QUERY" --limit "$LIMIT" --crawl-depth "$CRAWL_DEPTH" >"$TMP/out.json" 2>"$TMP/err"
CODE=$?
if [ "$CODE" -ne 0 ]; then
  ERR=$(head -c 300 "$TMP/err" | tr '\n' ' ' | sed 's/  */ /g')
  fail "engine research failed" "$CODE" "err_tail=$(san "$ERR") query=$(san "$QUERY")"
fi
[ -n "$OUT" ] && { cp "$TMP/out.json" "$OUT" || fail "could not write --out $OUT" 1; }

python3 - "$TMP/out.json" "$TMP/meta" "$TMP/body.txt" <<'PY' || fail "could not parse engine JSON" 1 query="$(san "$QUERY")"
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
results = d.get("results", []) or []
fetched = d.get("fetched", []) or []
errors = d.get("errors", []) or []
def clean(s, n=200):
    return str(s).replace("\t", " ").replace("\n", " ").replace('"', "'")[:n]
lines = []
lines.append("Provider: %s  Query: %s  Seconds: %s  Billing: %s" % (
    d.get("provider", "?"), d.get("query", ""), d.get("seconds", "?"), d.get("billing", "?")))
lines.append("")
lines.append("Results (%d, limit %d):" % (len(results), len(results)))
for i, r in enumerate(results, 1):
    lines.append("%d. %s" % (i, clean(r.get("title", ""), 160)))
    lines.append("   %s" % clean(r.get("url", ""), 300))
    if r.get("snippet"):
        lines.append("   %s" % clean(r.get("snippet"), 300))
lines.append("")
lines.append("Fetched (%d):" % len(fetched))
for i, p in enumerate(fetched, 1):
    if p.get("error"):
        lines.append("%d. %s [error: %s]" % (i, clean(p.get("url", "")), clean(p.get("error"))))
        continue
    lines.append("%d. %s" % (i, clean(p.get("title") or p.get("url", ""), 160)))
    lines.append("   %s (chars %s)" % (clean(p.get("url", ""), 300), p.get("chars", len(p.get("markdown", "")))))
    md = (p.get("markdown", "") or "").strip()
    if md:
        lines.append("   " + md[:1200].replace("\n", "\n   "))
    crawled = p.get("crawl") or {}
    if crawled:
        pages = crawled.get("pages", []) or []
        lines.append("   crawl: %d page(s)" % len(pages))
        for u in pages[:5]:
            lines.append("   - %s" % clean(u if isinstance(u, str) else u.get("url", ""), 300))
if errors:
    lines.append("")
    lines.append("Errors: %d" % len(errors))
    for e in errors:
        lines.append("- %s" % clean(e, 300))
open(sys.argv[3], "w", encoding="utf-8").write("\n".join(lines) + "\n")
meta = [clean(d.get("provider", "?")), clean(d.get("query", ""), 300), str(len(results)),
        str(len(fetched)), str(len(errors)), str(d.get("seconds", "")),
        clean(d.get("billing", "?"))]
open(sys.argv[2], "w", encoding="utf-8").write("\t".join(meta))
PY
IFS=$'\t' read -r PROVIDER RQUERY NRESULTS NFETCHED NERRORS ENGINE_SECONDS BILLING < "$TMP/meta"

SHA=$(sha256sum "$TMP/out.json" 2>/dev/null | awk '{print $1}')
[ -n "$SHA" ] || SHA=$(python3 -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$TMP/out.json")

if [ "$JSON" = 1 ]; then
  cat "$TMP/out.json"
else
  cat "$TMP/body.txt"
fi

EXTRA="provider=$PROVIDER query=\"$(san "$QUERY")\" results=$NRESULTS fetched=$NFETCHED errors=$NERRORS seconds=$ENGINE_SECONDS billing=$(san "$BILLING") sha256=$SHA"
[ -n "$OUT" ] && EXTRA="$EXTRA out=$OUT"
receipt true 0 "$EXTRA"
exit 0
