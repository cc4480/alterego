#!/usr/bin/env bash
# name: local-web-data-hunt
# description: Beneficial crawl that scans a website/web app (or search results) and extracts typed data numbers (currency, percent, counts-with-units, versions, years) with context and source URL
# steps: parse criteria -> python3 datahunt.py (parallel provider race for --search seeds, parallel BFS crawl robots-respecting same-domain, typed number extraction + dedupe) -> numbered numbers with context/source -> RECEIPT
# args: URL positional OR --search QUERY words; --limit N search seeds default 5; --depth D default 1; --max-pages N default 12; --types currency,percent,count,version,year,plain,token,key,card,ssn (token/key/card/ssn opt-in, values always redacted); --max-numbers N default 60; --open N source page in local browser; --browser chrome|firefox|xdg-open|echo; --json
# output: numbered [TYPE] value + context + src lines ending with one RECEIPT line; --json emits one JSON object
# failure: exits non-zero with error when no seed/results; per-page errors counted, crawl continues
# tier: network-read
# category: research
# usage: data-hunt.sh https://example.com --depth 1 --max-pages 8
#        data-hunt.sh --search "python framework pricing users" --limit 3 --types currency,percent,count
#        cm script save/run: name local-web-data-hunt, args forwarded as "$@" (e.g. --args '{"args":["--search","python pricing","--types","currency,percent"]}')
# instructions: Full task one command. No API key, no DeepSeek billing. Direct run preferred (instant lane).
set -u
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY="$SCRIPT_DIR/datahunt.py"
[ -f "$PY" ] || PY="$SCRIPT_DIR/research/datahunt.py"
[ -f "$(pwd)/tools/local-web/datahunt.py" ] && PY="$(pwd)/tools/local-web/datahunt.py"
[ -f "$PY" ] || { echo "RECEIPT data-hunt verdict=FAIL reason=missing-datahunt.py"; exit 3; }
command -v timeout >/dev/null 2>&1 && TMO=(timeout 120) || TMO=()
"${TMO[@]}" python3 "$PY" "$@"
