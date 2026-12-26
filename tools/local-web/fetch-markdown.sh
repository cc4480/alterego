#!/usr/bin/env bash
# name: local-web-fetch-markdown
# description: Fetch one URL via local engine.py and print clean markdown (title,url,body,optional links); optional open in local browser
# steps: validate args -> python3 engine.py fetch URL --max-chars N -> parse JSON {url,title,markdown,chars,links,seconds} -> print markdown (+links/out) -> optional detached browser open -> RECEIPT line
# args: url positional; --max-chars N (default 12000); --open; --browser NAME; --out FILE; --json; --links; -h/--help
# output: markdown on stdout ending with one RECEIPT line; with --json, raw engine JSON on stdout and RECEIPT on stderr (stdout stays parseable)
# failure: exits non-zero with RECEIPT ok=false on stderr then stdout; never dumps engine traceback beyond a short error tail
# tier: network-read
# category: research
# usage: fetch-markdown.sh https://example.com [--max-chars 8000] [--open] [--browser google-chrome] [--out page.md] [--links]
#        cm script save/run: name local-web-fetch-markdown, args forwarded as "$@" (e.g. --args '{"args":["https://example.com","--max-chars","8000"]}')
set -uo pipefail

START_MS=$(date +%s%3N)
URL=""; MAX_CHARS=12000; OPEN=0; BROWSER=""; OUT=""; JSON=0; LINKS=0

usage() {
  cat <<'EOF'
Usage: fetch-markdown.sh <url> [--max-chars N] [--open] [--browser NAME] [--out FILE] [--json] [--links]
  <url>            http(s) URL to fetch (positional, required)
  --max-chars N    max markdown chars returned by engine (default 12000, positive int)
  --open           after a successful fetch, open the final URL in a local browser
                   (detached; google-chrome > chromium > firefox > xdg-open unless --browser given)
  --browser NAME   browser command to use with --open (must exist on PATH)
  --out FILE       also write the markdown body to FILE
  --json           print raw engine JSON instead of rendered markdown (RECEIPT goes to stderr)
  --links          append numbered extracted links after the markdown
  -h, --help       show this help
EOF
}

san() { printf '%s' "$1" | tr ' \t\n\r' '____'; }

receipt() {
  local end=$(( $(date +%s%3N) - START_MS ))
  local line="RECEIPT fetch-markdown ok=$1 exit=$2 elapsed_ms=$end $3"
  if [ "$JSON" = 1 ]; then printf '%s\n' "$line" >&2; else printf '%s\n' "$line"; fi
}
fail() {
  local msg=$1 code=$2 extra=${3:-}
  printf 'error: %s\n' "$msg" >&2
  receipt false "$code" "error=$(san "$msg") $extra"
  exit "$code"
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --max-chars) [ $# -ge 2 ] || fail "missing value for --max-chars" 2
                 MAX_CHARS=$2; shift 2 ;;
    --max-chars=*) MAX_CHARS=${1#--max-chars=}; shift ;;
    --open) OPEN=1; shift ;;
    --browser) [ $# -ge 2 ] || fail "missing value for --browser" 2
               BROWSER=$2; shift 2 ;;
    --browser=*) BROWSER=${1#--browser=}; shift ;;
    --out) [ $# -ge 2 ] || fail "missing value for --out" 2
           OUT=$2; shift 2 ;;
    --out=*) OUT=${1#--out=}; shift ;;
    --json) JSON=1; shift ;;
    --links) LINKS=1; shift ;;
    --) shift; [ $# -eq 1 ] || fail "expected exactly one url after --" 2; URL=$1; shift ;;
    -*) fail "unknown option: $1" 2 ;;
    *) [ -z "$URL" ] || fail "unexpected extra argument: $1" 2; URL=$1; shift ;;
  esac
done

[ -n "$URL" ] || { usage >&2; fail "missing url" 2; }
case "$URL" in http://*|https://*) ;; *) fail "url must start with http:// or https://" 2 ;; esac
case "$MAX_CHARS" in ''|*[!0-9]*) fail "max-chars must be a positive integer" 2 ;; esac
[ "$MAX_CHARS" -gt 0 ] || fail "max-chars must be > 0" 2

BROWSER_BIN=""
if [ "$OPEN" = 1 ]; then
  if [ -n "$BROWSER" ]; then
    BROWSER_BIN=$(command -v "$BROWSER" 2>/dev/null) || fail "browser not found: $BROWSER" 2
  else
    for cand in google-chrome chromium firefox xdg-open sensible-browser; do
      if BROWSER_BIN=$(command -v "$cand" 2>/dev/null); then BROWSER=$(basename "$BROWSER_BIN"); break; fi
    done
    [ -n "$BROWSER_BIN" ] || fail "no local browser found (google-chrome/chromium/firefox/xdg-open)" 2
  fi
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ENGINE_PY=""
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

if command -v timeout >/dev/null 2>&1; then TMO=(timeout 30); else TMO=(); fi
"${TMO[@]}" python3 "$ENGINE_PY" fetch "$URL" --max-chars "$MAX_CHARS" >"$TMP/out.json" 2>"$TMP/err"
CODE=$?
if [ "$CODE" -ne 0 ]; then
  ERR=$(head -c 300 "$TMP/err" | tr '\n' ' ' | sed 's/  */ /g')
  fail "engine fetch failed" "$CODE" "err_tail=$(san "$ERR")"
fi

python3 - "$TMP/out.json" "$TMP/meta" "$TMP/body.md" "$TMP/links.txt" <<'PY' || fail "could not parse engine JSON" 1
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
md = d.get("markdown", "")
open(sys.argv[3], "w", encoding="utf-8").write(md)
with open(sys.argv[4], "w", encoding="utf-8") as f:
    for i, l in enumerate(d.get("links", []), 1):
        f.write("%d. [%s](%s)\n" % (i, l.get("label", ""), l.get("url", "")))
def clean(s): return str(s).replace("\t", " ").replace("\n", " ").replace('"', "'")[:200]
open(sys.argv[2], "w", encoding="utf-8").write("\t".join([
    clean(d.get("url", "")), clean(d.get("title", "")), str(d.get("chars", len(md))),
    str(len(d.get("links", []))), str(d.get("seconds", "")), str(len(md))]))
PY
IFS=$'\t' read -r FINAL_URL TITLE CHARS NLINKS SECONDS OUT_CHARS < "$TMP/meta"

OPENED="none"
if [ "$OPEN" = 1 ]; then
  nohup "$BROWSER_BIN" "$FINAL_URL" >/dev/null 2>&1 &
  OPENED="$BROWSER"
fi

SHA=$(sha256sum "$TMP/body.md" 2>/dev/null | awk '{print $1}')
[ -n "$SHA" ] || SHA=$(python3 -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" "$TMP/body.md")

if [ -n "$OUT" ]; then cp "$TMP/body.md" "$OUT" || fail "could not write --out $OUT" 1; fi

if [ "$JSON" = 1 ]; then
  cat "$TMP/out.json"
else
  [ -n "$TITLE" ] && printf '# %s\n\n' "$TITLE"
  printf 'URL: %s\n\n' "$FINAL_URL"
  cat "$TMP/body.md"; printf '\n'
  if [ "$LINKS" = 1 ] && [ -s "$TMP/links.txt" ]; then printf '\nLinks:\n'; cat "$TMP/links.txt"; fi
fi

EXTRA="url=$(san "$URL") final_url=$(san "$FINAL_URL") title=\"$(printf '%s' "$TITLE" | tr '"' "'")\" chars=$CHARS out_chars=$OUT_CHARS links=$NLINKS seconds=$SECONDS max_chars=$MAX_CHARS browser=$OPENED sha256=$SHA"
[ -n "$OUT" ] && EXTRA="$EXTRA out=$OUT"
receipt true 0 "$EXTRA"
exit 0
