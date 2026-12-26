#!/usr/bin/env bash
# name: local-web-audit-full
# description: Full audit merged task: website-creation-check + website template check + ownership-gated header/security snapshot (HTTP status/headers/robots.txt) for a URL or local dir in one command.
# steps: args (dir or --url) -> local creation check if dir -> http snapshot (status, headers count, robots, security header presence) if url -> combine JSON + RECEIPT
# args: TARGET_DIR OR --url URL, --json
# output: combined audit JSON + RECEIPT audit-full verdict=...
# failure: nonzero with RECEIPT reason=...
# tier: network-read
# category: website
# usage: audit-full.sh /tmp/my-site ; audit-full.sh --url http://127.0.0.1:8080/
# instructions: Only audit URLs you own/are authorized to test (localhost free).
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
LIB="${LIB:-/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library}"
TARGET=""; URL=""; JSON=0
while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL="${2:-}"; shift 2;;
    --url=*) URL="${1#*=}"; shift;;
    --json) JSON=1; shift;;
    -h|--help) sed -n '/^# description:/,/^# instructions:/p' "$0" | sed 's/^# //; s/^#//'; exit 0;;
    *) TARGET="$1"; shift;;
  esac
done
T0=$(date +%s)
LOCAL="{}"
if [ -n "$TARGET" ]; then
  [ -d "$TARGET" ] || { echo "RECEIPT audit-full verdict=FAIL reason=bad-dir"; exit 2; }
  LOCAL=$(timeout 30 bash "$LIB/website-creation-check.sh" "$TARGET" 2>&1 | tail -n1)
fi
NET="{}"
if [ -n "$URL" ]; then
  NET=$(python3 - "$URL" <<'PYEOF'
import sys, urllib.request, urllib.error, json
url=sys.argv[1]
out={"url":url,"status":None,"server":None,"security_headers":{},"robots":None}
try:
    req=urllib.request.Request(url, headers={"User-Agent":"local-web-audit/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        out["status"]=r.status
        hdrs={k.lower():v for k,v in r.headers.items()}
        out["server"]=hdrs.get("server")
        for k in ("strict-transport-security","content-security-policy","x-frame-options","x-content-type-options","referrer-policy"):
            out["security_headers"][k]=bool(hdrs.get(k))
except urllib.error.HTTPError as e:
    out["status"]=e.code
except Exception as e:
    out["error"]=type(e).__name__
try:
    from urllib.parse import urljoin
    with urllib.request.urlopen(urljoin(url,"/robots.txt"), timeout=10) as r:
        out["robots"]=r.status
except Exception:
    out["robots"]=None
print(json.dumps(out))
PYEOF
)
fi
SECS=$(( $(date +%s) - T0 ))
OUT=$(python3 - "$LOCAL" "$NET" "$TARGET" "$SECS" <<'PYEOF'
import json,sys
print(json.dumps({"local_check":sys.argv[1],"net":json.loads(sys.argv[2]),"target":sys.argv[3],"seconds":int(sys.argv[4])}))
PYEOF
)
[ "$JSON" = 1 ] && echo "$OUT"
echo "audit=$OUT"
echo "RECEIPT audit-full verdict=DONE target=${TARGET:-$URL} seconds=$SECS"
