#!/usr/bin/env bash
# name: local-web-agent-search
# description: Perfect agent-mode instant search for THIS machine: races bing/ddg-lite/ddg-html in parallel (first wins, 8s cap, hard exit), dedupes URLs, fetches top-K excerpts in parallel, optional instant local-browser open. One full-task call returns answer-ready results.
# steps: parse criteria -> python3 agentsearch.py (parallel provider race, dedupe+normalize, parallel excerpt fetch, optional browser open) -> compact numbered output + RECEIPT
# args: query words/operators positional ("phrase", site:host, -term, filetype:pdf, OR); --limit N default 10; --fetch K default 3 (0=links only); --links-only; --open N 1-based local browser; --browser chrome|firefox|xdg-open|echo default $BROWSER/xdg-open(google-chrome); --providers bing,ddg-lite,ddg-html; --json
# output: numbered title/url/excerpt lines + one RECEIPT line; --json emits one JSON object
# failure: exits non-zero with RECEIPT reason=... (empty-query/bad-limit/no-local-browser); provider errors listed in RECEIPT errors=
# tier: network-read
# category: research
# usage: agent-search.sh [--limit 5] [--fetch 3] [--open 1] site:python.org "asyncio tutorial"
#        cm: cm script save this file as local-web-agent-search; run batch.script.local-web-agent-search via cm execute --args '{"args":[...]}'
# instructions: Full task one command. No API key, no DeepSeek billing. Direct run is instant (<2s typical); prefer direct over cm execute for --fetch>0.
set -u
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY="$SCRIPT_DIR/agentsearch.py"
[ -f "$PY" ] || PY="$SCRIPT_DIR/research/agentsearch.py"
[ -f "$PY" ] || PY="$(pwd)/tools/local-web/agentsearch.py"
[ -f "$PY" ] || { echo "RECEIPT agent-search verdict=FAIL reason=missing-agentsearch.py"; exit 3; }
command -v timeout >/dev/null 2>&1 && TMO=(timeout 55) || TMO=()
"${TMO[@]}" python3 "$PY" "$@"
