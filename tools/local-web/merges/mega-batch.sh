#!/usr/bin/env bash
# name: local-web-mega-batch
# description: MEGA genre batch runner: run a whole codemode library genre at once (e.g. cybersecurity/parrot-top1000 = 1001 Parrot tools, website = 2000 templates, research, business, app-creation) in parallel with per-script timeouts, safe-tier filtering, stratified sampling, and one compact summary. No hunting through 100k scripts - pick a genre, run everything.
# steps: resolve genre dir -> header tier filter (safe read-only/audit/check unless --live) -> stratified sample to --limit -> parallel subprocess runs (timeout each) -> results.jsonl + summary.json -> RECEIPT
# args: GENRE (dir under library, nested path, or root prefix e.g. parrot), --limit N (default 100 tasks minimum per mega run, 0=all), --parallel P (default 10), --timeout S per script (default 15), --target T (passed as $1; omit for script defaults e.g. localhost/.), --live (include mutating/network tiers; authorized targets only), --out-dir DIR
# output: DIR/results.jsonl + DIR/summary.json; stdout is summary lines + one RECEIPT mega-batch verdict=... genre=... ran=... pass=... fail=... seconds=...
# failure: verdict=FAIL only if genre unresolved or zero scripts ran; per-script failures counted, batch continues
# tier: network-read
# category: research
# usage: mega-batch.sh cybersecurity/parrot-top1000 --limit 100 --timeout 10
#        mega-batch.sh website --limit 50
#        mega-batch.sh research --limit 25 --target /tmp/site
# instructions: Full task one command. Default SAFE tiers only; --live + explicit --target for authorized active runs. Localhost defaults are safe.
set -u
GENRE=""; LIMIT=100; PAR=10; TMO=15; TARGET=""; LIVE=0; OUTDIR=""
while [ $# -gt 0 ]; do
  case "$1" in
    --limit) LIMIT="${2:-0}"; shift 2;;
    --limit=*) LIMIT="${1#*=}"; shift;;
    --parallel) PAR="${2:-10}"; shift 2;;
    --parallel=*) PAR="${1#*=}"; shift;;
    --timeout) TMO="${2:-15}"; shift 2;;
    --timeout=*) TMO="${1#*=}"; shift;;
    --target) TARGET="${2:-}"; shift 2;;
    --target=*) TARGET="${1#*=}"; shift;;
    --live) LIVE=1; shift;;
    --out-dir) OUTDIR="${2:-}"; shift 2;;
    --out-dir=*) OUTDIR="${1#*=}"; shift;;
    -h|--help) sed -n '/^# description:/,/^# instructions:/p' "$0" | sed 's/^# //; s/^#//'; exit 0;;
    *) [ -z "$GENRE" ] && GENRE="$1" || { echo "RECEIPT mega-batch verdict=FAIL reason=extra-arg arg=$1"; exit 2; }; shift;;
  esac
done
[ -n "$GENRE" ] || { echo "RECEIPT mega-batch verdict=FAIL reason=missing-genre"; exit 2; }
export MB_GENRE="$GENRE" MB_LIMIT="$LIMIT" MB_PAR="$PAR" MB_TMO="$TMO" MB_TARGET="$TARGET" MB_LIVE="$LIVE" MB_OUTDIR="$OUTDIR"
python3 - <<'PYEOF'
import json, os, pathlib, subprocess, time
from concurrent.futures import ThreadPoolExecutor, as_completed
E = os.environ
LIB = pathlib.Path(E.get("MB_LIB", "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library"))
genre = E["MB_GENRE"]
gdir = LIB / genre
files = (sorted(gdir.glob("*.sh")) or sorted(gdir.rglob("*.sh"))) if gdir.is_dir() else sorted(LIB.glob(genre + "*.sh"))
if not files:
    print(f"RECEIPT mega-batch verdict=FAIL reason=genre-not-found genre={genre}")
    sys.exit(2) if False else None
import sys
if not files:
    print(f"RECEIPT mega-batch verdict=FAIL reason=genre-not-found genre={genre}"); sys.stdout.flush(); os._exit(2)
def tier_of(f):
    try: head = f.read_text(errors="ignore").split("\n")[:20]
    except Exception: return ""
    for ln in head:
        if ln.startswith("# tier:"): return ln.split(":", 1)[1].strip()
    return ""
live = E.get("MB_LIVE") == "1"
target = E.get("MB_TARGET", "")
sel, skipped_tier = [], 0
for f in files:
    t = tier_of(f)
    safe = ("read" in t) or ("audit" in f.name or "check" in f.name)
    if safe or live: sel.append(f)
    else: skipped_tier += 1
limit = int(E.get("MB_LIMIT", "0") or 0)
total_avail = len(sel)
if limit and 0 < limit < len(sel):
    step = len(sel) / limit
    sel = [sel[int(i * step)] for i in range(limit)]
outdir = pathlib.Path(E.get("MB_OUTDIR") or f"mega-out/{genre.replace('/', '_')}")
outdir.mkdir(parents=True, exist_ok=True)
tmo, par = int(E.get("MB_TMO", "15")), int(E.get("MB_PAR", "10"))
def run_one(f):
    args = ["bash", str(f)] + ([target] if target else [])
    cwd = target if target and os.path.isdir(target) else None
    t0 = time.time()
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=tmo, cwd=cwd)
        out = (r.stdout or "") + (r.stderr or "")
        rec = ""
        for ln in out.split("\n")[::-1]:
            if ln.startswith("RECEIPT"): rec = ln[:240]; break
        return {"script": f.name, "rc": r.returncode, "seconds": round(time.time() - t0, 2), "receipt": rec}
    except subprocess.TimeoutExpired:
        return {"script": f.name, "rc": -99, "seconds": round(time.time() - t0, 2), "receipt": f"TIMEOUT>{tmo}s"}
    except Exception as ex:
        return {"script": f.name, "rc": -98, "seconds": round(time.time() - t0, 2), "receipt": f"{type(ex).__name__}: {ex}"[:240]}
t0 = time.time()
results = []
with open(outdir / "results.jsonl", "w") as jf:
    with ThreadPoolExecutor(max_workers=max(1, par)) as ex:
        futs = {ex.submit(run_one, f): f for f in sel}
        for fut in as_completed(futs):
            r = fut.result(); results.append(r); jf.write(json.dumps(r) + "\n"); jf.flush()
passed = sum(1 for r in results if r["rc"] == 0)
summary = {"genre": genre, "available": len(files), "safe_selected": total_avail, "ran": len(results),
           "pass": passed, "fail": len(results) - passed, "skipped_tier": skipped_tier,
           "limit": limit, "live": live, "target": target or "(script default)",
           "seconds": round(time.time() - t0, 2)}
(outdir / "summary.json").write_text(json.dumps(summary, indent=1))
print(f"MEGA-BATCH genre={genre} available={len(files)} selected={len(sel)} ran={len(results)} pass={passed} fail={len(results)-passed} skipped_tier={skipped_tier}")
print(f"RECEIPT mega-batch verdict={'DONE' if results else 'FAIL'} genre={genre} ran={len(results)} pass={passed} fail={len(results)-passed} seconds={summary['seconds']} out={outdir}")
sys.stdout.flush(); os._exit(0 if results else 2)
PYEOF
