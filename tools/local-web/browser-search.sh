#!/usr/bin/env bash
# name: local-web-browser-search
# description: Search using THIS machine's real Chrome browser (headless rendered DOM, persistent profile): bing lane with unwrapped redirects+snippets; brave/google attempted with honest captcha/blocked reporting; --gui opens a visible Chrome window
# steps: parse criteria -> python3 browsersearch.py (chrome --headless=new --dump-dom per engine, parse rendered results) -> numbered results + RECEIPT; --gui detached visible Chrome
# args: query words/operators positional; --engine auto|bing|brave|google default auto; --limit N default 10; --gui visible local Chrome window; --json
# output: numbered title/url/snippet lines + RECEIPT with lane=local-chrome; --json one JSON object
# failure: blocked lanes listed in RECEIPT blocked=...; nonzero only on usage errors
# tier: network-read
# category: research
# usage: browser-search.sh [--engine bing] QUERY... ; browser-search.sh --gui "entity resolution deduplication"
# instructions: Full task one command. Real local browser lane; slower than urllib bing (~5-8s) but rendered DOM. No API key.
set -u
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY="$SCRIPT_DIR/browsersearch.py"
[ -f "$PY" ] || PY="$SCRIPT_DIR/research/browsersearch.py"
[ -f "$PY" ] || PY="$(pwd)/tools/local-web/browsersearch.py"
[ -f "$PY" ] || { echo "RECEIPT browser-search verdict=FAIL reason=missing-browsersearch.py"; exit 3; }
command -v timeout >/dev/null 2>&1 && TMO=(timeout 90) || TMO=()
"${TMO[@]}" python3 "$PY" "$@"
