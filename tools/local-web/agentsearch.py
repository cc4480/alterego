#!/usr/bin/env python3
"""agentsearch - instant web search modeled for an agent, on THIS machine.

One full-task call returns answer-ready results, not just links:
  providers raced in parallel (bing ~0.3s here; DDG tries in parallel
  with an 8s cap instead of blocking 40s), URLs deduped/normalised,
  top-K pages fetched in parallel for excerpts, optional instant open
  of result N in the local browser (Chrome/Firefox/xdg-open).

Same JSON shapes as harness engine.py. No API key, no billing.

Usage:
  agentsearch.py QUERY... [--limit N] [--fetch K] [--open N]
               [--browser chrome|firefox|xdg-open|echo] [--links-only]
               [--json] [--providers bing,ddg-lite,ddg-html]
Query operators pass through: "exact phrase", site:host, -term,
filetype:pdf, OR.
"""
import argparse, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fastsearch  # noqa: E402  (same-dir: providers race + harness engine)

H = fastsearch.H

def norm_url(u):
    try:
        p = urlparse(u)
        q = [(k, v) for k, v in parse_qsl(p.query) if not k.startswith("utm_")]
        return urlunparse((p.scheme, (p.hostname or "").lower(), p.path, p.params, urlencode(q), ""))
    except Exception:
        return u

def excerpt(url):
    final, raw = H.fetch_raw(url)
    page = H.to_markdown(final, raw, 6000)
    text = re.sub(r"\s+", " ", page.get("markdown", "")).strip()
    return {"title": page.get("title") or "", "excerpt": text[:500], "chars": page.get("chars", 0)}

def resolve_browser(spec):
    if spec == "echo":
        return "echo"
    if spec in ("chrome", "google-chrome", "chromium"):
        for c in ("google-chrome", "chromium", "chromium-browser"):
            p = subprocess.run(["command", "-v", c], capture_output=True, text=True)
        # shutil.which is clearer than the shell-out above; use it directly
        import shutil
        return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser") or ""
    if spec == "firefox":
        import shutil
        return shutil.which("firefox") or ""
    import shutil
    return shutil.which("xdg-open") or shutil.which("google-chrome") or shutil.which("firefox") or ""

def open_in_browser(url, spec):
    b = os.environ.get("BROWSER") or resolve_browser(spec or "xdg-open")
    if not b:
        return "no-local-browser"
    if b == "echo":
        print(f"OPEN-ECHO {url}")
        return f"echo:{url}"
    subprocess.Popen([b, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    return f"{os.path.basename(b)}:{url}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="+")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--fetch", type=int, default=3, help="fetch excerpts for top K results (0=links only)")
    ap.add_argument("--links-only", action="store_true")
    ap.add_argument("--open", type=int, default=0, help="1-based result to open in local browser")
    ap.add_argument("--browser", default="xdg-open")
    ap.add_argument("--providers", default="searxng,bing,ddg-lite,ddg-html")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    query = " ".join(a.query)
    out = fastsearch.fast_search(query, a.limit, tuple(a.providers.split(",")))
    seen, results = set(), []
    for r in out.get("results", []):
        nu = norm_url(r.get("url", ""))
        if not nu or nu in seen:
            continue
        seen.add(nu)
        r = dict(r); r["url"] = nu
        results.append(r)
    do_fetch = 0 if a.links_only else a.fetch
    fetched = {}
    if do_fetch > 0 and results:
        todo = results[:do_fetch]
        with ThreadPoolExecutor(max_workers=min(len(todo), 5)) as ex:
            futs = {ex.submit(excerpt, r["url"]): r["url"] for r in todo}
            for fut in as_completed(futs):
                u = futs[fut]
                try:
                    fetched[u] = fut.result()
                except Exception as e:
                    fetched[u] = {"title": "", "excerpt": "", "error": type(e).__name__}
    opened = "none"
    if a.open and 1 <= a.open <= len(results):
        opened = open_in_browser(results[a.open - 1]["url"], a.browser)
    secs = round(time.time() - t0, 2)
    if a.json:
        payload = {"provider": out.get("provider"), "query": query, "seconds": secs,
                   "errors": out.get("errors", []), "opened": opened,
                   "results": [{**r, **({"fetched": fetched[r["url"]]} if r["url"] in fetched else {})}
                               for r in results]}
        print(json.dumps(payload, indent=1)[:60000])
    else:
        print(f"query: {query}  provider={out.get('provider')} seconds={secs}")
        for i, r in enumerate(results, 1):
            print(f"{i}. {r.get('title','')}")
            print(f"   {r['url']}")
            f = fetched.get(r["url"])
            body = (f or {}).get("excerpt") or r.get("snippet", "")
            if body:
                print(f"   {body[:300]}")
            if f and f.get("title") and f["title"] != r.get("title"):
                print(f"   page-title: {f['title']}")
        if not results:
            print("(no results)")
        print(f"RECEIPT agent-search verdict=DONE provider={out.get('provider')} results={len(results)} "
              f"fetched={len(fetched)} seconds={secs} open={opened} billing=none errors={','.join(out.get('errors', [])) or 'none'}")
    sys.stdout.flush()
    os._exit(0)  # never wait on stuck provider threads at interpreter exit

if __name__ == "__main__":
    main()
