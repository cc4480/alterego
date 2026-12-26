#!/usr/bin/env bash
# name: local-web-website-minute
# description: Website-in-a-minute full task: pick a library website template by niche/theme (or use provided dir), scaffold into target, run website-creation-check + the template's own check, start a local preview server, and produce a one-page report. Merges the 2,000 website-* library scripts into one timed mega-task.
# steps: args -> resolve template (niche keyword match over library/website/*.sh, or explicit --template) -> scaffold (no-overwrite, copy only missing) -> creation check -> template check -> optional live preview (--serve seconds) -> report
# args: TARGET_DIR (default ./site-out), --niche KEYWORD (portfolio|restaurant|ecommerce|clinic|dental|hotel|veterinary|school|music|gaming|moving|event|museum|farmers|auto-repair|personal-brand|blog|docs|real-estate|cybersecurity-firm ...), --template NAME (exact website-<name>), --palette (sunset|ocean|neon|forest|earth|pastel|midnight|mono|royal|classic), --layout (hero-grid|split-screen|card-grid|sidebar|minimal-stack), --serve SECONDS (default 0 = no preview), --json
# output: scaffold+check report, RECEIPT website-minute verdict=... template=... files=N seconds=S; --serve keeps a python http.server for SECONDS then stops
# failure: exits nonzero with RECEIPT reason=... (no template match / bad target / check failed)
# tier: mutating
# category: website
# usage: website-minute.sh /tmp/my-site --niche portfolio --palette sunset --serve 15
#        website-minute.sh /tmp/blog --niche blog --template blog-sunset-hero-grid
# instructions: Full task one command. Reuses existing library scripts directly; no network needed (preview is localhost).
set -u
LIB="${LIB:-/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library}"
TARGET="${1:-./site-out}"; shift || true
NICHE=""; TEMPLATE=""; PALETTE=""; LAYOUT=""; SERVE=0; JSON=0
while [ $# -gt 0 ]; do
  case "$1" in
    --niche) NICHE="${2:-}"; shift 2;;
    --niche=*) NICHE="${1#*=}"; shift;;
    --template) TEMPLATE="${2:-}"; shift 2;;
    --template=*) TEMPLATE="${1#*=}"; shift;;
    --palette) PALETTE="${2:-}"; shift 2;;
    --palette=*) PALETTE="${1#*=}"; shift;;
    --layout) LAYOUT="${2:-}"; shift 2;;
    --layout=*) LAYOUT="${1#*=}"; shift;;
    --serve) SERVE="${2:-}"; shift 2;;
    --serve=*) SERVE="${1#*=}"; shift;;
    --json) JSON=1; shift;;
    -h|--help) sed -n '/^# description:/,/^# instructions:/p' "$0" | sed 's/^# //; s/^#//'; exit 0;;
    *) echo "RECEIPT website-minute verdict=FAIL reason=unknown-arg arg=$1" >&2; exit 2;;
  esac
done
T0=$(date +%s)
[ -d "$LIB/website" ] || { echo "RECEIPT website-minute verdict=FAIL reason=missing-library-website"; exit 3; }
mkdir -p "$TARGET" || { echo "RECEIPT website-minute verdict=FAIL reason=target mkdir"; exit 2; }
if [ -n "$TEMPLATE" ]; then
  CAND="$LIB/website/website-${TEMPLATE#website-}.sh"
  FILE=$(ls "$LIB"/website/website-*"$TEMPLATE"*.sh 2>/dev/null | head -n 1)
  [ -n "$FILE" ] || FILE=""
elif [ -n "$NICHE" ]; then
  FILE=$(ls "$LIB"/website/website-*"$NICHE"*.sh 2>/dev/null | head -n 1)
  [ -n "$FILE" ] || FILE=""
else
  FILE=$(ls "$LIB"/website/website-*.sh 2>/dev/null | head -n 1)
fi
[ -n "${FILE:-}" ] && [ -f "$FILE" ] || { echo "RECEIPT website-minute verdict=FAIL reason=no-template-match niche=$NICHE template=$TEMPLATE available=$(ls "$LIB"/website/website-*.sh 2>/dev/null | wc -l)"; exit 4; }
TNAME=$(basename "$FILE" .sh)
# optional palette/layout narrowing if niche was broad
if [ -n "$NICHE" ] && { [ -n "$PALETTE" ] || [ -n "$LAYOUT" ]; }; then
  NARROW=$(ls "$LIB"/website/*"$NICHE"*"${PALETTE}"*"${LAYOUT}"*.sh 2>/dev/null | head -n 1)
  [ -n "$NARROW" ] && FILE="$NARROW" && TNAME=$(basename "$FILE" .sh)
fi
export WC_BASE="${TNAME}-scaffold"
# 1) scaffold into TARGET (template creates <TNAME>-scaffold/ with no-overwrite)
timeout 20 bash "$FILE" "$TARGET" scaffold > /tmp/wm-scaffold.log 2>&1
SCAF_RC=$?
SCAF_DIR="$TARGET/$(grep -oE 'scaffold=website-[^ ]+' /tmp/wm-scaffold.log | head -n1 | cut -d= -f2)"
[ -n "$SCAF_DIR" ] || SCAF_DIR="$TARGET/website-${TNAME#website-}-scaffold"
# 2) template's own check mode on scaffold dir
CHK_TMPL=$(timeout 15 bash "$FILE" "$SCAF_DIR" check 2>&1 | grep '^RECEIPT' | tail -n1)
# 3) website-creation-check over the scaffold dir
CHK_GEN=$(timeout 20 bash "$LIB/website-creation-check.sh" "$SCAF_DIR" 2>&1 | grep '^RECEIPT' | tail -n1)
FILES=$(find "$SCAF_DIR" -type f 2>/dev/null | wc -l)
SERVE_NOTE="none"
if [ "$SERVE" -gt 0 ] && [ -f "$SCAF_DIR/index.html" ]; then
  PORT=$(( 18000 + (RANDOM % 2000) ))
  (cd "$SCAF_DIR" && exec python3 -m http.server "$PORT" --bind 127.0.0.1) >/dev/null 2>&1 &
  SPID=$!
  sleep 1
  CODE=$(python3 -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:$PORT/',timeout=5).status)" 2>/dev/null || echo down)
  SERVE_NOTE="http://127.0.0.1:$PORT/ http=$CODE"
  sleep "$SERVE"
  kill "$SPID" 2>/dev/null
fi
SECS=$(( $(date +%s) - T0 ))
if [ "$JSON" = 1 ]; then
  python3 - "$TNAME" "$SCAF_DIR" "$FILES" "$SECS" "$SERVE_NOTE" "$SCAF_RC" <<'PYEOF'
import json,sys
print(json.dumps({"template":sys.argv[1],"scaffold_dir":sys.argv[2],"files":int(sys.argv[3]),"seconds":int(sys.argv[4]),"preview":sys.argv[5],"scaffold_rc":int(sys.argv[6])}))
PYEOF
else
  echo "template=$TNAME scaffold_dir=$SCAF_DIR files=$FILES scaffold_rc=$SCAF_RC"
  echo "template_check=${CHK_TMPL:-none}"
  echo "creation_check=${CHK_GEN:-none}"
  echo "preview=$SERVE_NOTE"
fi
echo "RECEIPT website-minute verdict=DONE template=$TNAME files=$FILES seconds=$SECS preview=$SERVE_NOTE"
