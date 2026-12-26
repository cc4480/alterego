#!/usr/bin/env bash
# name: local-web-datamatrix
# description: Advanced data matrix app: SearXNG-seeded search + crawl turned into timestamped entity x attribute snapshots (data numbers + masked card/ssn/token/key detection), with diff vs previous snapshot and a non-stopping --watch mode
# steps: parse criteria -> python3 datamatrix.py (fastsearch merged providers incl. local SearXNG, parallel BFS crawl via datahunt, typed extraction incl. Luhn card + validated SSN + redacted token/key, scrubbed contexts) -> JSON+markdown snapshots in matrix-data/ -> optional diff -> RECEIPT per cycle
# args: URLs positional OR --search QUERY words; --limit N seeds default 5; --depth D default 1; --max-pages N default 12; --types list default currency,percent,count,version,year,card,ssn,token,key; --providers default searxng,bing,ddg-lite,ddg-html; --out-dir DIR; --diff; --watch SECONDS continuous snapshots until killed (detached: setsid -f datamatrix.sh --watch 60 --search QUERY); --cycles N test cap
# output: snapshot JSON+MD files plus compact stdout summary and one RECEIPT per cycle; sensitive values always masked
# failure: per-page errors recorded in entities; exits nonzero only on usage/setup errors
# tier: network-read
# category: research
# usage: datamatrix.sh --search "python.org downloads" --limit 3 --depth 0
#        datamatrix.sh https://www.python.org/downloads/ --depth 1 --max-pages 6 --diff
#        datamatrix.sh --search "framework pricing" --watch 60   (runs until killed; detach with setsid)
# instructions: Full task one command. No API key; local SearXNG at SEARXNG_URL (default http://127.0.0.1:8888).
set -u
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY="$SCRIPT_DIR/datamatrix.py"
[ -f "$PY" ] || PY="$SCRIPT_DIR/research/datamatrix.py"
[ -f "$(pwd)/tools/local-web/datamatrix.py" ] && PY="$(pwd)/tools/local-web/datamatrix.py"
[ -f "$PY" ] || { echo "RECEIPT datamatrix verdict=FAIL reason=missing-datamatrix.py"; exit 3; }
exec python3 "$PY" "$@"
