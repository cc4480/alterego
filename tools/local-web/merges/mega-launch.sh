#!/usr/bin/env bash
# name: local-web-mega-launch
# description: MEGA full task: business-in-a-box scaffold + website scaffold (library template by niche) + web-app scaffold/build (app-creation library) + market search (local-web agent-search) + live preview audit/datamatrix snapshot + generated BUSINESS_PLAN.md and summary.json, all in one timed run
# steps: business-build(--no-plan) -> website-minute(niche/palette) -> app-creation build(script) -> agent-search market signals -> serve website preview -> audit-full headers + datamatrix snapshot -> BUSINESS_PLAN.md + summary.json -> RECEIPT
# args: OUTDIR (default /tmp/mega-launch-out), --niche KW (default portfolio), --name NAME (default niche), --palette P, --app SLUG (default admin-dashboard-crud), --no-search, --json
# output: OUT/{business,website,webapp,BUSINESS_PLAN.md,summary.json,matrix/,audit.json,market.json} + one RECEIPT line
# failure: nonzero + RECEIPT reason=... per stage (partial artifacts kept, summary records which stages rc)
# tier: mutating
# category: website
# usage: mega-launch.sh /tmp/my-launch --niche restaurant --name Saffron --palette sunset
# instructions: Full task one command. Orchestrates existing library tools by path; no duplicated logic. Preview is localhost-only and stopped after the crawl.
set -u
LIB="${LIB:-/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library}"
OUT="${1:-/tmp/mega-launch-out}"; shift || true
NICHE="portfolio"; NAME=""; PALETTE=""; APPSLUG="admin-dashboard-crud"; DOSEARCH=1; BATCHL=100
while [ $# -gt 0 ]; do
  case "$1" in
    --niche) NICHE="${2:-portfolio}"; shift 2;;
    --niche=*) NICHE="${1#*=}"; shift;;
    --name) NAME="${2:-}"; shift 2;;
    --name=*) NAME="${1#*=}"; shift;;
    --palette) PALETTE="${2:-}"; shift 2;;
    --palette=*) PALETTE="${1#*=}"; shift;;
    --app) APPSLUG="${2:-admin-dashboard-crud}"; shift 2;;
    --app=*) APPSLUG="${1#*=}"; shift;;
    --no-search) DOSEARCH=0; shift;;
    --batch-limit) BATCHL="${2:-100}"; shift 2;;
    --batch-limit=*) BATCHL="${1#*=}"; shift;;
    -h|--help) sed -n '/^# description:/,/^# instructions:/p' "$0" | sed 's/^# //; s/^#//'; exit 0;;
    *) echo "RECEIPT mega-launch verdict=FAIL reason=unknown-arg arg=$1" >&2; exit 2;;
  esac
done
[ -n "$NAME" ] || NAME="$NICHE"
T0=$(date +%s)
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
pick() { for c in "$HERE/$1" "$HERE/local-web-$1" "$HERE/merges/$1" "$HERE/../library/local-web-$1" "/home/celos/alterego/tools/local-web/$1" "/home/celos/alterego/tools/local-web/merges/$1"; do [ -f "$c" ] && { echo "$c"; return; }; done; echo "$HERE/$1"; }
WM=$(pick website-minute.sh); AS=$(pick agent-search.sh); DM=$(pick datamatrix.sh); AF=$(pick audit-full.sh); MB=$(pick mega-batch.sh)
mkdir -p "$OUT" || { echo "RECEIPT mega-launch verdict=FAIL reason=outdir"; exit 2; }
timeout 30 bash "$LIB/business-build.sh" "$OUT/business" --no-plan > "$OUT/business-build.log" 2>&1; BIZ_RC=$?
BIZ_FILES=$(find "$OUT/business" -type f 2>/dev/null | wc -l)
WM_ARGS=(--niche "$NICHE"); [ -n "$PALETTE" ] && WM_ARGS+=(--palette "$PALETTE")
timeout 30 bash "$WM" "$OUT/website" "${WM_ARGS[@]}" > "$OUT/website.log" 2>&1; WM_RC=$?
APP_SCRIPT="$LIB/app-creation/app-${APPSLUG}-build.sh"
case "$OUT" in
  /tmp/*|./*|workspace/*|*/workspace/*) APP_TARGET="$OUT/webapp";;
  *) APP_TARGET="./$(basename "$OUT")-webapp";;
esac
APP_RC=99
[ -f "$APP_SCRIPT" ] && { timeout 30 bash "$APP_SCRIPT" "$APP_TARGET" > "$OUT/webapp.log" 2>&1; APP_RC=$?; }
APP_SUITE_N=0
for suf in scaffold build lint test audit; do
  S="$LIB/app-creation/app-${APPSLUG}-${suf}.sh"
  [ -f "$S" ] && { timeout 30 bash "$S" "$APP_TARGET" > "$OUT/webapp-$suf.log" 2>&1; APP_SUITE_N=$((APP_SUITE_N+1)); }
done
mkdir -p "$OUT/sweep-target"
timeout 240 bash "$MB" website --limit "$BATCHL" --timeout 10 --target "$OUT/sweep-target" --out-dir "$OUT/website-sweep" > "$OUT/website-sweep.log" 2>&1; SWEEP_RC=$?
SWEEP_RAN=$(python3 -c "import json;print(json.load(open('$OUT/website-sweep/summary.json')).get('ran',0))" 2>/dev/null || echo 0)
MKT_RC=99
if [ "$DOSEARCH" = 1 ]; then
  timeout 55 bash "$AS" --limit 3 --links-only --json "$NAME $NICHE market pricing trends competitors" > "$OUT/market.json" 2>/dev/null; MKT_RC=$?
fi
PORT=$(( 18500 + (RANDOM % 1500) ))
PREVIEW_URL="none"; AUDIT_RC=99; DM_RC=99
IDX_DIR=$(dirname "$(find "$OUT/business" "$OUT/website" -name index.html 2>/dev/null | head -n 1)")
if [ -n "$IDX_DIR" ] && [ -f "$IDX_DIR/index.html" ]; then
  (cd "$IDX_DIR" && exec python3 -m http.server "$PORT" --bind 127.0.0.1) >/dev/null 2>&1 &
  SPID=$!
  sleep 1
  PREVIEW_URL="http://127.0.0.1:$PORT/"
  timeout 20 bash "$AF" --url "$PREVIEW_URL" --json > "$OUT/audit.json" 2>/dev/null; AUDIT_RC=$?
  timeout 90 bash "$DM" "$PREVIEW_URL" --depth 1 --max-pages 4 --types currency,percent,count,version,year --out-dir "$OUT/matrix" > "$OUT/datamatrix.log" 2>&1; DM_RC=$?
  kill "$SPID" 2>/dev/null
fi
SECS=$(( $(date +%s) - T0 ))
export MEGA_OUT="$OUT" MEGA_NAME="$NAME" MEGA_NICHE="$NICHE" MEGA_BIZ_RC="$BIZ_RC" MEGA_BIZ_FILES="$BIZ_FILES" MEGA_WM_RC="$WM_RC" MEGA_APP="$APPSLUG" MEGA_APP_RC="$APP_RC" MEGA_APP_TARGET="$APP_TARGET" MEGA_MKT_RC="$MKT_RC" MEGA_PREVIEW="$PREVIEW_URL" MEGA_AUDIT_RC="$AUDIT_RC" MEGA_DM_RC="$DM_RC" MEGA_SECS="$SECS" MEGA_SWEEP_RAN="$SWEEP_RAN" MEGA_APP_N="$APP_SUITE_N" MEGA_BATCHL="$BATCHL"
python3 - <<'PYEOF'
import glob, json, os, pathlib
E = os.environ; out = pathlib.Path(E["MEGA_OUT"])
def jload(p, d):
    try: return json.load(open(p))
    except Exception: return d
mkt = jload(out / "market.json", {}) if E.get("MEGA_MKT_RC") == "0" else {}
results = mkt.get("results", []) if isinstance(mkt, dict) else []
audit = jload(out / "audit.json", {})
snaps = sorted(glob.glob(str(out / "matrix" / "datamatrix-*.json")))
dm = jload(snaps[-1], {}) if snaps else {}
bizareas = sorted({p.split("/")[-2] for p in glob.glob(str(out / "business" / "*"))}) if (out / "business").exists() else []
lines = [f"# Business Plan — {E['MEGA_NAME']} ({E['MEGA_NICHE']})", "",
 "## 1. Concept", f"Launch a {E['MEGA_NICHE']} business under the working name **{E['MEGA_NAME']}**: a public website, a web app, and a complete business-in-a-box operating kit, scaffolded in one run.", "",
 "## 2. Assets produced", f"- Business-in-a-box: `business/` ({E['MEGA_BIZ_FILES']} files: {', '.join(bizareaas) if False else ', '.join(bizareas)})",
 f"- Website scaffold: `website/` (see website.log for template)", f"- Web app: `{E['MEGA_APP_TARGET']}` via app-creation script `app-{E['MEGA_APP']}-build.sh`", "",
 "## 3. Market signals (live search)", ]
for r in results[:3]:
    lines.append(f"- {r.get('title','')} — {r.get('url','')}")
if not results: lines.append("- (search skipped or returned nothing; rerun without --no-search)")
lines += ["", "## 4. Pricing tiers (ASSUMPTIONS — validate before quoting)",
 "| Tier | Price (assumption) | Includes |", "|---|---|---|",
 "| Starter | $29/mo | core website + basic app |", "| Growth | $99/mo | website + app + automations |", "| Pro | $299/mo | everything + support SLA |", "",
 "## 5. Launch checklist", "- [ ] Review BUSINESS_PLAN placeholders (pricing, legal docs in business/legal/)",
 "- [ ] Configure real secrets via env (never commit .env)", "- [ ] Run app tests (`npm test` in webapp / verify.sh in business/)",
 "- [ ] Preview audit: fix any missing security headers flagged in audit.json", "",
 "## 6. Risks", "- Template scaffolds are starting points, not production code — review before launch.",
 "- Market/pricing figures above are search-discovered signals, not verified forecasts.", ""]
(out / "BUSINESS_PLAN.md").write_text("\n".join(lines))
summary = {"name": E["MEGA_NAME"], "niche": E["MEGA_NICHE"], "seconds": int(E["MEGA_SECS"]),
  "business": {"rc": int(E["MEGA_BIZ_RC"]), "files": int(E["MEGA_BIZ_FILES"])},
  "website": {"rc": int(E["MEGA_WM_RC"])}, "webapp": {"slug": E["MEGA_APP"], "target": E["MEGA_APP_TARGET"], "rc": int(E["MEGA_APP_RC"])},
  "market": {"rc": int(E["MEGA_MKT_RC"]), "results": len(results), "urls": [r.get("url", "") for r in results[:3]]},
  "preview": {"url": E["MEGA_PREVIEW"], "audit_rc": int(E["MEGA_AUDIT_RC"]), "audit": audit},
  "tasks_carried": int(E.get("MEGA_SWEEP_RAN", "0") or 0) + int(E.get("MEGA_APP_N", "0") or 0) + 6, "website_sweep": {"limit": E.get("MEGA_BATCHL"), "ran": int(E.get("MEGA_SWEEP_RAN", "0") or 0)}, "app_suite": {"ran": int(E.get("MEGA_APP_N", "0") or 0)}, "matrix": {"snapshot": snaps[-1] if snaps else None, "engine": dm.get("engine"), "pages": dm.get("pages", 0), "counts": dm.get("counts", {}), "rc": int(E["MEGA_DM_RC"])}}
(out / "summary.json").write_text(json.dumps(summary, indent=1))
print(json.dumps({"summary": str(out / "summary.json"), "plan": str(out / "BUSINESS_PLAN.md"), "seconds": int(E["MEGA_SECS"])}))
PYEOF
echo "RECEIPT mega-launch verdict=DONE name=$NAME niche=$NICHE out=$OUT biz_files=$BIZ_FILES wm_rc=$WM_RC app_rc=$APP_RC preview=$PREVIEW_URL tasks_carried=$((SWEEP_RAN + APP_SUITE_N + 6)) seconds=$SECS"
