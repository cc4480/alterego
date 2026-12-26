#!/usr/bin/env bash
# name: local-web-advanced-crawl
# description: Advanced crawl from a URL via local engine.py crawl (depth, page cap, delay, same-domain or --any-domain), plus search-seed mode: search a query then crawl the top result(s)
# steps: validate args -> (seed mode: engine.py search -> first seed-limit result URLs) -> engine.py crawl per seed -> render numbered pages (depth,title,url,chars|skipped|error), optional --full bodies -> RECEIPT line. Orchestration runs in ONE python heredoc (keeps the script under the gate segment cap).
# args: url positional OR --seed QUERY (exactly one); --depth N (default 1, 0..5); --max-pages N (default 10, 1..100); --delay SEC (default 1.0, >=0); --any-domain; --seed-limit N (seed mode, default 1, 1..5); --search-limit N (seed mode, default 5, 1..20); --full; --out FILE; --json; --timeout SEC (default 120 per engine call); -h/--help
# output: numbered page list on stdout ending with one RECEIPT line; with --json, raw engine JSON on stdout (single crawl) or {"seed_query","results":[...]} wrapper for multiple seeds, and RECEIPT on stderr (stdout stays parseable)
# failure: exits non-zero with RECEIPT ok=false; per-page crawl errors are reported in the page list and counted in RECEIPT errors= (engine exit stays 0)
# tier: network-read
# category: research
# usage: advanced-crawl.sh https://example.com [--depth 2] [--max-pages 20] [--delay 0.5] [--any-domain] [--full] [--out crawl.txt]
#        advanced-crawl.sh --seed "duckduckgo lite" [--seed-limit 2] [--depth 1] [--max-pages 5]
#        cm script save/run: name local-web-advanced-crawl, args forwarded as "$@" (e.g. --args '{"args":["https://example.com","--depth","2"]}' or --args '{"args":["--seed","python.org","--max-pages","3"]}')
set -uo pipefail
START_MS=$(date +%s%3N)
URL=""; SEED_QUERY=""; DEPTH=1; MAX_PAGES=10; DELAY="1.0"; ANY_DOMAIN=0
SEED_LIMIT=1; SEARCH_LIMIT=5; FULL=0; OUT=""; JSON=0; TIMEOUT_S=120
show_help() { sed -n '/^# description:/,/^#        cm/p' "$0" | sed 's/^# //; s/^#//'; }
san() { printf '%s' "$1" | tr ' \t\n\r' '____'; }
emit_receipt() {
  local end=$(( $(date +%s%3N) - START_MS ))
  local line="RECEIPT advanced-crawl ok=$1 exit=$2 elapsed_ms=$end $3"
  if [ "$JSON" = 1 ]; then printf '%s\n' "$line" >&2; else printf '%s\n' "$line"; fi
}
fail() {
  local msg=$1 code=$2 extra=${3:-}
  printf 'error: %s\n' "$msg" >&2
  emit_receipt false "$code" "error=$(san "$msg") $extra"
  exit "$code"
}
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) show_help; exit 0;;
    --any-domain) ANY_DOMAIN=1; shift; continue;;
    --full) FULL=1; shift; continue;;
    --json) JSON=1; shift; continue;;
    --) shift; [ $# -eq 1 ] || fail "expected exactly one url after --" 2; URL=$1; shift; break;;
    --*=*) A=${1%%=*}; B=${1#*=}; shift;;
    --*) A=$1; [ $# -ge 2 ] || fail "missing value for $1" 2; B=$2; shift 2;;
    -*) fail "unknown option: $1" 2;;
    *) [ -n "$URL" ] && fail "unexpected extra argument: $1" 2; URL=$1; shift; continue;;
  esac
  declare -A OPTMAP=([--seed]=SEED_QUERY [--depth]=DEPTH [--max-pages]=MAX_PAGES [--delay]=DELAY [--seed-limit]=SEED_LIMIT [--search-limit]=SEARCH_LIMIT [--out]=OUT [--timeout]=TIMEOUT_S)
  V=${OPTMAP[$A]:-}
  [ -n "$V" ] || fail "unknown option: $A" 2
  eval "$V=\$B"
done
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ENGINE_PY=""
for cand in "${ENGINE_PY:-}" "$SCRIPT_DIR/fastsearch.py" "$SCRIPT_DIR/research/fastsearch.py" "$SCRIPT_DIR/../../../web-research/engine.py" "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py"; do
  [ -n "$cand" ] && [ -f "$cand" ] && { ENGINE_PY=$cand; break; }
done
[ -n "$ENGINE_PY" ] || fail "engine.py not found (set ENGINE_PY=/path/to/engine.py)" 2
command -v python3 >/dev/null 2>&1 || fail "python3 not found" 2
TMP=$(mktemp -d) || fail "mktemp failed" 1
trap 'rm -rf "$TMP"' EXIT
export ADV_ENGINE="$ENGINE_PY" ADV_TMP="$TMP" ADV_URL="$URL" ADV_SEED_QUERY="$SEED_QUERY" ADV_DEPTH="$DEPTH" ADV_MAX_PAGES="$MAX_PAGES" ADV_DELAY="$DELAY" ADV_ANY="$ANY_DOMAIN" ADV_SEED_LIMIT="$SEED_LIMIT" ADV_SEARCH_LIMIT="$SEARCH_LIMIT" ADV_FULL="$FULL" ADV_OUT="$OUT" ADV_JSON="$JSON" ADV_TIMEOUT="$TIMEOUT_S" ADV_START_MS="$START_MS"
python3 - <<'PY'
import hashlib, json, os, subprocess, sys, time
E = os.environ
def san(s): return str(s).replace(" ", "_").replace("\t", "_")
def receipt(ok, code, extra):
    end = int(time.time() * 1000) - int(E["ADV_START_MS"])
    line = f"RECEIPT advanced-crawl ok={str(ok).lower()} exit={code} elapsed_ms={end} {extra}"
    print(line, file=sys.stderr if E["ADV_JSON"] == "1" else sys.stdout)
def fail(msg, code, extra=""):
    print(f"error: {msg}", file=sys.stderr)
    receipt(False, code, f"error={san(msg)} {extra}")
    sys.exit(code)
import re as _re
for _var, _nm, _lo, _hi in [("ADV_DEPTH","depth",0,5),("ADV_MAX_PAGES","max-pages",1,100),("ADV_SEED_LIMIT","seed-limit",1,5),("ADV_SEARCH_LIMIT","search-limit",1,20),("ADV_TIMEOUT","timeout",5,600)]:
    _v = E[_var]
    if not _v.isdigit(): fail(f"{_nm} must be an integer", 2)
    if not (_lo <= int(_v) <= _hi): fail(f"{_nm} must be between {_lo} and {_hi}", 2)
if not _re.fullmatch(r"[0-9]+([.][0-9]+)?", E["ADV_DELAY"]): fail("delay must be a non-negative number", 2)
if E["ADV_SEED_QUERY"] and E["ADV_URL"]: fail("give either a url or --seed QUERY, not both", 2)
if not E["ADV_SEED_QUERY"] and not E["ADV_URL"]:
    print("error: missing url (or --seed QUERY)", file=sys.stderr); fail("missing url (or --seed QUERY)", 2)
if E["ADV_URL"] and not E["ADV_URL"].startswith(("http://", "https://")): fail("url must start with http:// or https://", 2)
def clean(s): return str(s).replace("\t", " ").replace("\n", " ").replace('"', "'")[:300]
def run_engine(args):
    return subprocess.run(["python3", E["ADV_ENGINE"]] + args, capture_output=True, text=True, timeout=int(E["ADV_TIMEOUT"]) + 10)
seeds = []
if E["ADV_SEED_QUERY"]:
    r = run_engine(["search", E["ADV_SEED_QUERY"], "--limit", E["ADV_SEARCH_LIMIT"]])
    if r.returncode != 0:
        tail = san((r.stderr or "")[:300])
        fail("engine search failed", r.returncode, f"err_tail={tail}")
    try:
        d = json.loads(r.stdout)
        seeds = [x.get("url", "") for x in d.get("results", []) if str(x.get("url", "")).startswith(("http://", "https://"))][:int(E["ADV_SEED_LIMIT"])]
    except Exception:
        fail("could not parse engine search JSON", 1)
    if not seeds: fail("search returned no crawlable results", 1, f"seed_query={san(E['ADV_SEED_QUERY'])}")
else:
    seeds = [E["ADV_URL"]]
crawl_args = ["crawl", "--depth", E["ADV_DEPTH"], "--max-pages", E["ADV_MAX_PAGES"], "--delay", E["ADV_DELAY"]]
if E["ADV_ANY"] == "1": crawl_args.append("--any-domain")
crawls, tried = [], len(seeds)
for u in seeds:
    try:
        r = run_engine(crawl_args[:1] + [u] + crawl_args[1:])
    except subprocess.TimeoutExpired:
        print(f"warning: crawl timed out for seed {u}", file=sys.stderr); continue
    if r.returncode != 0:
        print(f"warning: crawl failed for seed {u} (exit {r.returncode})", file=sys.stderr)
        continue
    try: crawls.append(json.loads(r.stdout))
    except Exception: print(f"warning: unparseable crawl output for {u}", file=sys.stderr)
if not crawls: fail("engine crawl failed for all seeds", 1)
full = E["ADV_FULL"] == "1"
lines, n, fetched, skipped, errors, seconds, starts = [], 0, 0, 0, 0, 0.0, []
for ci, d in enumerate(crawls, 1):
    starts.append(clean(d.get("start", "")))
    seconds += float(d.get("seconds", 0) or 0)
    if len(crawls) > 1: lines.append(f"Seed {ci}: {d.get('start', '')}")
    for p in d.get("pages", []):
        n += 1
        if "markdown" in p:
            lines.append(f"{n}. [depth {p.get('depth', '?')}] {p.get('title') or '(no title)'} - {p.get('url', '')} ({p.get('chars', len(p.get('markdown', '')))} chars)")
            if full: lines += ["", f"## {p.get('title') or '(no title)'} <{p.get('url', '')}>", p.get("markdown", ""), ""]
        elif p.get("skipped"):
            skipped += 1; lines.append(f"{n}. [depth {p.get('depth', '?')}] SKIPPED({p['skipped']}) {p.get('url', '')}")
        else:
            errors += 1; lines.append(f"{n}. [depth {p.get('depth', '?')}] ERROR({p.get('error', 'unknown')}) {p.get('url', '')}")
fetched = sum(int(d.get("pages_fetched", 0) or 0) for d in crawls) or sum(1 for d in crawls for p in d.get("pages", []) if "markdown" in p)
report = "\n".join(lines) + "\n"
sha = hashlib.sha256(report.encode()).hexdigest()
if E["ADV_OUT"]:
    try: open(E["ADV_OUT"], "w").write(report)
    except OSError: fail(f"could not write --out {E['ADV_OUT']}", 1)
if E["ADV_JSON"] == "1":
    if len(crawls) == 1: print(json.dumps(crawls[0], indent=1))
    else: print(json.dumps({"seed_query": E["ADV_SEED_QUERY"], "results": crawls}, indent=1))
else:
    sys.stdout.write(report)
extra = (f"start={san(','.join(starts))} depth={E['ADV_DEPTH']} max_pages={E['ADV_MAX_PAGES']} delay={E['ADV_DELAY']} "
         f"any_domain={E['ADV_ANY']} seed_count={len(crawls)} pages={n} pages_fetched={fetched} skipped={skipped} "
         f"errors={errors} seconds={round(seconds, 2)} timeout={E['ADV_TIMEOUT']} sha256={sha}")
if E["ADV_SEED_QUERY"]:
    extra += f" seed_query={san(E['ADV_SEED_QUERY'])} seed_limit={E['ADV_SEED_LIMIT']} search_limit={E['ADV_SEARCH_LIMIT']} seeds_tried={tried}"
if E["ADV_OUT"]: extra += f" out={E['ADV_OUT']}"
receipt(True, 0, extra)
PY
