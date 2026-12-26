#!/usr/bin/env python3
"""datamatrix - the advanced data matrix app for THIS machine.

Turns live web search + crawl into a snapshot matrix:
  entities (pages) x attributes (typed values) x source provenance x time.
Detects DATA NUMBERS (currency, percent, counts, versions, years) and
SENSITIVE VALUES (cards - Luhn-validated, SSN - format-validated,
tokens, keys) - sensitive values are ALWAYS masked (last4 / length
only), contexts scrubbed. Re-running snapshots to timestamped files
and diffing cells; --watch keeps snapshots coming until killed
(run detached with setsid for a truly non-stopping watch).

Usage:
  datamatrix.py --search QUERY... [--limit N] [--depth D] [--max-pages N]
  datamatrix.py URL [URL...] [--depth D] [--max-pages N]
  datamatrix.py --search QUERY --watch 60 [--cycles N] [--diff]
Env: SEARXNG_URL (default http://127.0.0.1:8888), DATAMATRIX_DIR
"""
import argparse, json, os, sys, time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fastsearch  # noqa: E402
import datahunt  # noqa: E402
import engines  # noqa: E402

ALL_TYPES = ["currency", "percent", "count", "version", "year", "card", "ssn", "token", "key", "hash", "pin"]

def snapshot(seeds, seed_desc, providers, depth, max_pages, types, cap_per_page=40, engine="auto"):
    t0 = time.time()
    used = "html" if engine == "auto" else engine
    if not seeds:
        pages_raw = []
    elif engine == "html":
        pages_raw = datahunt.crawl(seeds, depth, max_pages)
    elif engine == "auto":
        pages_raw = datahunt.crawl(seeds, depth, max_pages); used = "html"
        _fetched = [pg for pg in pages_raw if pg.get("markdown")]
        _avg = (sum(len(pg.get("markdown", "")) for pg in _fetched) / len(_fetched)) if _fetched else 0
        if engines.available("crawl4ai") and _avg < 400:
            try:
                _p2 = engines.crawl_bfs(seeds, depth, max_pages, "crawl4ai")
                if sum(len(x.get("markdown", "")) for x in _p2) > sum(len(x.get("markdown", "")) for x in pages_raw):
                    pages_raw, used = _p2, "crawl4ai"
            except Exception:
                pass
    else:
        pages_raw = engines.crawl_bfs(seeds, depth, max_pages, engine)
    entities, counts = [], {}
    for page in pages_raw:
        url = page.get("url", "")
        hits = datahunt.extract([page], types, cap_per_page) if page.get("markdown") else []
        values = {}
        for h in hits:
            values.setdefault(h["type"], []).append(h["value"])
            counts[h["type"]] = counts.get(h["type"], 0) + 1
        entities.append({"url": url, "title": page.get("title", ""),
                         "skipped": page.get("skipped", ""), "error": page.get("error", ""),
                         "values": values, "hits": hits})
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "seed": seed_desc, "providers": providers,
            "pages": len(entities), "counts": counts,
            "seconds": round(time.time() - t0, 2), "engine": used, "entities": entities}

def diff_snaps(old, new):
    def keys(snap):
        out = set()
        for e in snap.get("entities", []):
            for h in e.get("hits", []):
                out.add((e.get("url", ""), h["type"], h["value"]))
        return out
    o, n = keys(old), keys(new)
    fmt = lambda s: [{"url": u, "type": t, "value": v} for u, t, v in sorted(s)]
    return {"added": fmt(n - o), "removed": fmt(o - n)}

def render_md(snap, diff):
    lines = [f"# Data Matrix — {snap['generated_at']}", "",
             f"seed: `{snap['seed']}`  providers: {snap['providers']}  pages: {snap['pages']}  seconds: {snap['seconds']}", ""]
    lines.append("| type | count |")
    lines.append("|---|---|")
    for t, c in sorted(snap["counts"].items(), key=lambda kv: -kv[1]):
        lines.append(f"| {t} | {c} |")
    lines += ["", "## Entities", ""]
    for e in snap["entities"]:
        head = e["title"] or e["url"]
        lines.append(f"### {head}")
        lines.append(f"`{e['url']}`" + (f" SKIPPED({e['skipped']})" if e.get("skipped") else "") + (f" ERROR({e['error']})" if e.get("error") else ""))
        for t, vals in e["values"].items():
            lines.append(f"- [{t}] " + ", ".join(vals[:8]) + (f" (+{len(vals)-8} more)" if len(vals) > 8 else ""))
        lines.append("")
    if diff is not None:
        lines += ["## Diff vs previous snapshot", "",
                  f"added: {len(diff['added'])}  removed: {len(diff['removed'])}", ""]
        for d in diff["added"][:30]:
            lines.append(f"+ [{d['type']}] {d['value']}  ({d['url']})")
        for d in diff["removed"][:30]:
            lines.append(f"- [{d['type']}] {d['value']}  ({d['url']})")
        lines.append("")
    return "\n".join(lines)

def prev_snapshot(out_dir, exclude):
    try:
        files = sorted(f for f in os.listdir(out_dir) if f.startswith("datamatrix-") and f.endswith(".json") and f != exclude)
    except FileNotFoundError:
        return None
    if not files: return None
    try:
        return json.load(open(os.path.join(out_dir, files[-1])))
    except Exception:
        return None

def run_once(a, out_dir, cycle):
    if a.search:
        q = " ".join(a.search)
        s = fastsearch.fast_search(q, a.limit, tuple(a.providers.split(",")))
        seeds = [r["url"] for r in s.get("results", [])]
        seed_desc, providers = f"search:{q}", s.get("provider", "?")
    else:
        seeds, seed_desc, providers = list(a.urls), ",".join(a.urls), "direct"
    try:
        snap = snapshot(seeds, seed_desc, providers, a.depth, a.max_pages, a.types, engine=a.engine)
    except engines.EngineUnavailable as e:
        print(f"error: {e}", file=sys.stderr)
        print(f"RECEIPT datamatrix verdict=FAIL engine={a.engine} error={type(e).__name__} billing=none")
        sys.stdout.flush(); os._exit(3)
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    if cycle: stamp += f"-c{cycle}"
    jname = f"datamatrix-{stamp}.json"; mname = f"datamatrix-{stamp}.md"
    diff = diff_snaps(prev_snapshot(out_dir, jname), snap) if a.diff else None
    if diff is not None: snap["diff"] = diff
    jp = os.path.join(out_dir, jname)
    json.dump(snap, open(jp, "w"), indent=1)
    md = render_md(snap, diff)
    open(os.path.join(out_dir, mname), "w").write(md)
    total = sum(snap["counts"].values())
    print(f"DATAMATRIX seed={seed_desc} pages={snap['pages']} values={total} counts={snap['counts']} seconds={snap['seconds']}")
    for e in snap["entities"]:
        nv = sum(len(v) for v in e["values"].values())
        print(f"  entity {e['url'][:80]} title={(e['title'] or '')[:60]!r} values={nv}")
    if diff is not None:
        print(f"DIFF added={len(diff['added'])} removed={len(diff['removed'])}")
    print(f"RECEIPT datamatrix verdict=DONE cycle={cycle or 1} pages={snap['pages']} values={total} "
          f"counts={snap['counts']} engine={snap.get('engine', '?')} json={jp} md={os.path.join(out_dir, mname)} seconds={snap['seconds']} billing=none")
    sys.stdout.flush()
    return snap

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--search", nargs="+")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--max-pages", type=int, default=12)
    ap.add_argument("--types", default=",".join(ALL_TYPES))
    ap.add_argument("--providers", default="searxng,bing,ddg-lite,ddg-html")
    ap.add_argument("--engine", default="auto", choices=["auto", "html", "crawl4ai", "jina", "trafilatura", "firecrawl", "scrapy"])
    ap.add_argument("--out-dir", default=os.environ.get("DATAMATRIX_DIR", os.path.join(HERE, "matrix-data")))
    ap.add_argument("--diff", action="store_true")
    ap.add_argument("--watch", type=int, default=0, help="seconds between snapshots; loop until killed")
    ap.add_argument("--cycles", type=int, default=0, help="with --watch: max cycles (0=forever)")
    a = ap.parse_args()
    a.types = [t.strip() for t in a.types.split(",") if t.strip() in datahunt.PATTERNS]
    if not a.search and not a.urls:
        ap.error("give URL(s) or --search QUERY")
    if a.watch:
        cycle = 0
        while True:
            cycle += 1
            run_once(a, a.out_dir, cycle)
            if a.cycles and cycle >= a.cycles: break
            time.sleep(a.watch)
    else:
        run_once(a, a.out_dir, 0)
    sys.stdout.flush(); os._exit(0)

if __name__ == "__main__":
    main()
