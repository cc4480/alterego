#!/usr/bin/env python3
"""Instant web search for the LOCAL machine.

Fix for the codemode lane slowness (measured 2026-12-26): harness
engine.py tries duckduckgo-lite (20s timeout), then duckduckgo-html
(20s), then bing - and DDG is unreachable from this host, so every
search took ~40s and cm execute SIGKILLs at 30s.

This races all three providers in parallel threads and returns the
first non-empty result (Bing answers in ~0.3s here). Same CLI + JSON
shape as harness web-research/engine.py `search`, so existing wrapper
scripts work unchanged by pointing ENGINE at this file.

Usage: fastsearch.py search [--limit N] QUERY...
       fastsearch.py search QUERY --providers bing,ddg-lite
Env: FASTSEARCH_TIMEOUT (per-provider seconds, default 8)
"""
import argparse, importlib.util, json, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ENGINE_HARNESS = "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py"

def load_harness():
    spec = importlib.util.spec_from_file_location("harness_engine", ENGINE_HARNESS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

H = load_harness()
H.TIMEOUT = int(os.environ.get("FASTSEARCH_TIMEOUT", "8"))

def _one(name, query, limit):
    q = __import__("urllib.parse", fromlist=["quote_plus"]).quote_plus(query)
    if name == "bing":
        _, raw = H.fetch_raw("https://www.bing.com/search?q=" + q)
        return name, H.parse_bing(raw)[:limit]
    if name == "ddg-lite":
        _, raw = H.fetch_raw("https://lite.duckduckgo.com/lite/?q=" + q)
        return name, H.parse_ddg(raw, True)[:limit]
    if name == "searxng":
        base = os.environ.get("SEARXNG_URL", "http://127.0.0.1:8888").rstrip("/")
        url = base + "/search?q=" + q + "&format=json&engines=google%20cse"
        req = urllib.request.Request(url, headers={"User-Agent": "agent-local-web/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        res = [{"title": x.get("title", ""), "url": x.get("url", ""),
                "snippet": (x.get("content") or "")[:220]} for x in d.get("results", []) if x.get("url")]
        if not res:
            req2 = urllib.request.Request(base + "/search?q=" + q + "&format=json", headers={"User-Agent": "agent-local-web/1.0"})
            with urllib.request.urlopen(req2, timeout=20) as r2:
                d2 = json.loads(r2.read().decode("utf-8", "replace"))
            res = [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": (x.get("content") or "")[:220]} for x in d2.get("results", []) if x.get("url")]
        return name, res[:limit]
    if name == "chrome-bing":
        import browsersearch
        return name, browsersearch.search_chrome_bing(query, limit)
    if name == "ddg-html":
        _, raw = H.fetch_raw("https://html.duckduckgo.com/html/?q=" + q)
        return name, H.parse_ddg(raw, False)[:limit]
    raise ValueError(name)

_PRIOR = {"searxng": 1.0, "ddg-lite": 0.9, "ddg-html": 0.9, "chrome-bing": 0.8, "bing": 0.7}

def _norm(u):
    try:
        pp = urllib.parse.urlparse(u)
        qq = [(k, v) for k, v in urllib.parse.parse_qsl(pp.query) if not k.startswith("utm_")]
        return urllib.parse.urlunparse((pp.scheme, (pp.hostname or "").lower(), pp.path, pp.params, urllib.parse.urlencode(qq), ""))
    except Exception:
        return u

def fast_search(query, limit, providers=("searxng", "bing", "ddg-lite", "ddg-html")):
    """Race providers, MERGE + RERANK (never first-wins): dedupe by canonical
    URL, score by query-term overlap in title/snippet + snippet presence +
    provider prior. Waits up to FASTSEARCH_BUDGET seconds (default 6) for
    slower-but-better lanes (local SearXNG ~3s) instead of taking Bing junk
    at 0.4s. Returns harness-search JSON shape."""
    t0 = time.time()
    budget = float(os.environ.get("FASTSEARCH_BUDGET", "3.5"))
    ex = ThreadPoolExecutor(max_workers=len(providers))
    futs = {ex.submit(_one, p, query, limit): p for p in providers}
    collected, errors = {}, []
    try:
        for fut in as_completed(futs, timeout=budget):
            name = futs[fut]
            try:
                _, results = fut.result()
                if results: collected[name] = results
                else: errors.append(f"{name}:0-results")
            except Exception as e:
                errors.append(f"{name}:{type(e).__name__}")
    except Exception:
        pass  # budget exhausted: use whatever completed
    ex.shutdown(wait=False, cancel_futures=True)
    terms = {w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2}
    best = {}
    for pname, results in collected.items():
        for rank, r in enumerate(results):
            nu = _norm(r.get("url", ""))
            if not nu: continue
            title = (r.get("title") or "").lower(); snip = (r.get("snippet") or "").lower()
            score = _PRIOR.get(pname, 0.5) + 3 * sum(1 for t in terms if t in title)                     + sum(1 for t in terms if t in snip) + (2 if snip else 0) - rank * 0.01
            _host = urllib.parse.urlparse(nu).hostname or ""
            if any(h in _host for h in ("merriam-webster.com", "dictionary.com", "cambridge.org", "vocabulary.com")) or re.search(r"definition & meaning|english meaning", title):
                score -= 8
            if nu not in best or score > best[nu][0]:
                rr = dict(r); rr["url"] = nu
                best[nu] = (score, rr)
    merged = [r for _, r in sorted(best.values(), key=lambda x: -x[0])][:limit]
    prov = "merged:" + "+".join(collected) if collected else "none"
    return {"provider": prov, "query": query, "results": merged,
            "errors": errors, "seconds": round(time.time() - t0, 2),
            "billing": "none-no-api-key", "lane": "local-fast-parallel"}

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query", nargs="+")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--providers", default="searxng,bing,ddg-lite,ddg-html")
    # pass-through subcommands so wrappers can point ENGINE here for everything
    f = sub.add_parser("fetch"); f.add_argument("url"); f.add_argument("--max-chars", type=int, default=12000)
    c = sub.add_parser("crawl"); c.add_argument("url")
    c.add_argument("--depth", type=int, default=1); c.add_argument("--max-pages", type=int, default=10)
    c.add_argument("--delay", type=float, default=1.0); c.add_argument("--any-domain", action="store_true")
    r = sub.add_parser("research"); r.add_argument("query", nargs="+")
    r.add_argument("--limit", type=int, default=5); r.add_argument("--crawl-depth", type=int, default=0)
    a = ap.parse_args()
    t0 = time.time()
    if a.cmd == "search":
        out = fast_search(" ".join(a.query), a.limit, tuple(a.providers.split(",")))
    elif a.cmd == "fetch":
        final, raw = H.fetch_raw(a.url); out = H.to_markdown(final, raw, a.max_chars)
    elif a.cmd == "crawl":
        out = H.crawl(a.url, a.depth, a.max_pages, a.delay, same_domain=not a.any_domain)
    else:
        out = fast_search(" ".join(a.query), a.limit)
        out["fetched"] = []
        for res in out["results"][:a.limit]:
            try:
                final, raw = H.fetch_raw(res["url"])
                page = H.to_markdown(final, raw, 6000)
                if a.crawl_depth > 0:
                    page["crawl"] = H.crawl(final, a.crawl_depth, 5, 1.0)
                out["fetched"].append(page)
            except Exception as e:
                out["fetched"].append({"url": res["url"], "error": type(e).__name__})
            time.sleep(0.5)
    out.setdefault("seconds", round(time.time() - t0, 2))
    out["billing"] = "none-no-api-key"
    print(json.dumps(out, indent=1)[:60000])
    sys.stdout.flush()
    os._exit(0)  # do not wait on stuck provider threads at interpreter exit

if __name__ == "__main__":
    main()
