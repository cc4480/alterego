#!/usr/bin/env bash
# name: local-web-recon-matrix
# description: Recon-to-matrix merged full task: instant search -> merged providers, datamatrix snapshot with typed masked extraction, data-hunt number scan, and one combined JSON summary of what the domain exposes (pages, typed counts, sensitive-type presence masked).
# steps: query -> agent-search (limit, links) -> datamatrix snapshot (search seeded, engine html/auto) -> data-hunt on top result -> combined summary JSON + RECEIPT
# args: QUERY words, --limit N (default 5), --depth D (default 1), --max-pages N (default 8), --outdir DIR (default ./recon-out), --engine auto|html|jina|trafilatura|crawl4ai, --json
# output: summary JSON file + RECEIPT recon-matrix verdict=... pages=N values=N seconds=S; sensitive values never printed (masked by datahunt)
# failure: exits nonzero with RECEIPT reason=... on usage/search failures
# tier: network-read
# category: research
# usage: recon-matrix.sh "entity resolution tools" --limit 3 --depth 0 --max-pages 4
# instructions: Full task one command; reuses agent-search + datamatrix + data-hunt. Owner-authorized data only.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
SDIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
pick() { for c in "$HERE/$1" "$HERE/local-web-$1" "$SDIR/$1" "$SDIR/local-web-$1" "$SDIR/../library/local-web-$1" "$(pwd)/tools/local-web/$1" "/home/celos/alterego/tools/local-web/$1"; do [ -f "$c" ] && { echo "$c"; return; }; done; echo "$HERE/$1"; }
AS=$(pick agent-search.sh); DM=$(pick datamatrix.sh); DH=$(pick data-hunt.sh)
Q=""; LIMIT=5; DEPTH=1; MAXP=8; OUTDIR="./recon-out"; ENGINE="auto"; JSON=0
while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT="${2:-5}"; shift 2;;
    --depth) DEPTH="${2:-1}"; shift 2;;
    --max-pages) MAXP="${2:-8}"; shift 2;;
    --outdir) OUTDIR="${2:-./recon-out}"; shift 2;;
    --engine) ENGINE="${2:-auto}"; shift 2;;
    --json) JSON=1; shift;;
    -h|--help) sed -n '/^# description:/,/^# instructions:/p' "$0" | sed 's/^# //; s/^#//'; exit 0;;
    *) Q="${Q:+$Q }$1"; shift;;
  esac
done
[ -n "$Q" ] || { echo "RECEIPT recon-matrix verdict=FAIL reason=empty-query"; exit 2; }
mkdir -p "$OUTDIR"
T0=$(date +%s)
SEARCH_JSON="$OUTDIR/search.json"
timeout 55 bash "$AS" --limit "$LIMIT" --json --links-only "$Q" > "$SEARCH_JSON" 2>/dev/null || { echo "RECEIPT recon-matrix verdict=FAIL reason=search-failed"; exit 3; }
DM_DIR="$OUTDIR/matrix"; mkdir -p "$DM_DIR"
timeout 150 bash "$DM" --search "$Q" --limit "$LIMIT" --depth "$DEPTH" --max-pages "$MAXP" --engine "$ENGINE" --out-dir "$DM_DIR" > "$OUTDIR/datamatrix.log" 2>&1
DM_RC=$?
TOP_URL=$(python3 - "$SEARCH_JSON" <<'PYEOF'
import json,sys
try:
    d=json.load(open(sys.argv[1])); r=d.get("results",[])
    print(r[0]["url"] if r else "")
except Exception: print("")
PYEOF
)
DH_RC=0
if [ -n "$TOP_URL" ]; then
  timeout 55 bash "$DH" "$TOP_URL" --depth 0 --max-pages 1 --types version,year,currency,percent,count,pin,key,hash,token,card,ssn > "$OUTDIR/datahunt.log" 2>&1 || DH_RC=$?
fi
SUMMARY="$OUTDIR/summary.json"
python3 - "$SEARCH_JSON" "$DM_DIR" "$SUMMARY" "$Q" "$DM_RC" "$DH_RC" <<'PYEOF'
import json,sys,glob,os
search=json.load(open(sys.argv[1])) if os.path.exists(sys.argv[1]) else {}
snaps=sorted(glob.glob(os.path.join(sys.argv[2],"datamatrix-*.json")))
dm=json.load(open(snaps[-1])) if snaps else {}
counts=dm.get("counts",{})
sensitive_present=sorted(k for k in ("pin","key","hash","token","card","ssn") if counts.get(k))
summary={"query":sys.argv[4],"results":len(search.get("results",[])),
 "datamatrix":{"snapshot":snaps[-1] if snaps else None,"engine":dm.get("engine"),"pages":dm.get("pages",0),"counts":counts,"sensitive_types_present":sensitive_present,"rc":int(sys.argv[5])},
 "datahunt_rc":int(sys.argv[6]),
 "seconds_total":None}
json.dump(summary,open(sys.argv[3],"w"),indent=1)
print(json.dumps(summary))
PYEOF
SECS=$(( $(date +%s) - T0 ))
[ "$JSON" = 1 ] && cat "$SUMMARY"
echo "RECEIPT recon-matrix verdict=DONE query=\"$Q\" results=$(python3 -c "import json;print(json.load(open('$SEARCH_JSON')).get('results',[]) and len(json.load(open('$SEARCH_JSON'))['results']) or 0)" 2>/dev/null) sums=$SUMMARY seconds=$SECS"
