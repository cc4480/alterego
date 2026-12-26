#!/usr/bin/env python3
"""engines - unified crawl/fetch lanes for the datamatrix.

Lanes (same page shape as datahunt.crawl: {url,title,markdown,chars,links[{label,url}]}):
  html        harness engine.py urllib fetch (default, instant, no JS)
  crawl4ai    real Chromium via Crawl4AI (JS-heavy pages/apps; venv subprocess)
  jina        https://r.jina.ai reader endpoint (no install, markdown)
  trafilatura main-content extraction (venv subprocess, readability fallback)
  firecrawl   hosted/self-hosted Firecrawl API (env-gated, credits/host)
  scrapy      bulk CrawlSpider run (venv subprocess, depth via spider rules)

Sensitive-value masking is NOT done here - extraction/masking lives in
datahunt.extract/scrub_line and applies to every lane's markdown.
"""
import json, os, re, subprocess, sys, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import datahunt  # noqa: E402
H = datahunt.H

class EngineUnavailable(RuntimeError):
    pass

def venv_python():
    cands = []
    env = os.environ.get("CRAWLER_VENV", "")
    if env: cands.append(os.path.join(env, "bin", "python"))
    cands += [os.path.join(HERE, ".venv-crawler", "bin", "python"),
              "/home/celos/alterego/tools/local-web/.venv-crawler/bin/python"]
    for c in cands:
        if os.path.exists(c): return c
    return ""

_probe_cache = {}
def available(engine):
    if engine in ("html", "jina"): return True
    if engine == "firecrawl":
        return bool(os.environ.get("FIRECRAWL_API_KEY") or os.environ.get("FIRECRAWL_URL"))
    if engine in _probe_cache: return _probe_cache[engine]
    vp = venv_python()
    ok = False
    if vp:
        mod = {"crawl4ai": "crawl4ai", "scrapy": "scrapy", "trafilatura": "trafilatura"}[engine]
        try:
            r = subprocess.run([vp, "-c", f"import importlib.util;print(importlib.util.find_spec('{mod}') is not None)"],
                               capture_output=True, text=True, timeout=30)
            ok = r.stdout.strip().endswith("True")
            if engine == "crawl4ai" and ok:
                b = subprocess.run([vp, "-c", "from playwright.sync_api import sync_playwright;p=sync_playwright().start();b=p.chromium.launch();b.close();p.stop();print('launch-ok')"],
                                   capture_output=True, text=True, timeout=60)
                ok = "launch-ok" in b.stdout
        except Exception:
            ok = False
    _probe_cache[engine] = ok
    return ok

def _md_links(md):
    out, seen = [], set()
    for label, href in re.findall(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", md or ""):
        href = href.strip()
        if href not in seen:
            seen.add(href); out.append({"label": label[:80], "url": href})
    return out[:100]

def fetch_jina(url):
    req = urllib.request.Request("https://r.jina.ai/" + url, headers={
        "User-Agent": H.UA, "Accept": "text/markdown", "X-Timeout": "30"})
    with urllib.request.urlopen(req, timeout=35) as r:
        text = r.read(2_000_000).decode("utf-8", "replace")
    title = ""
    m = re.search(r"^Title:\s*(.+)$", text, re.M)
    if m: title = m.group(1).strip()
    body = text.split("Markdown Content:", 1)[-1].strip() if "Markdown Content:" in text else text
    if not title:
        h = re.search(r"^#\s+(.+)$", body, re.M)
        if h: title = h.group(1).strip()
    return {"url": url, "title": title, "markdown": body[:12000], "chars": len(body), "links": _md_links(body)}

def _venv_lane(lane, url):
    vp = venv_python()
    if not vp: raise EngineUnavailable(f"{lane} venv not found (set CRAWLER_VENV)")
    r = subprocess.run([vp, os.path.join(HERE, "engines.py"), "--lane-helper", lane],
                       input=url, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise EngineUnavailable(f"{lane} helper failed rc={r.returncode}: {(r.stderr or '')[:200]}")
    return json.loads(r.stdout)

def fetch_firecrawl(url):
    base = (os.environ.get("FIRECRAWL_URL") or "https://api.firecrawl.dev").rstrip("/")
    key = os.environ.get("FIRECRAWL_API_KEY", "")
    if not key and not os.environ.get("FIRECRAWL_URL"):
        raise EngineUnavailable("firecrawl not configured: set FIRECRAWL_API_KEY (hosted) or FIRECRAWL_URL (self-hosted)")
    body = json.dumps({"url": url, "formats": ["markdown"]}).encode()
    req = urllib.request.Request(base + "/v2/scrape", data=body, headers={
        "Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.loads(r.read().decode("utf-8", "replace"))
    data = d.get("data") or {}
    md = data.get("markdown") or ""
    meta = data.get("metadata") or {}
    return {"url": meta.get("sourceURL") or url, "title": meta.get("title", "") or "",
            "markdown": md[:12000], "chars": len(md), "links": _md_links(md)}

def fetch_page(url, engine="html"):
    if engine == "html": return datahunt.fetch_page(url)
    if engine == "jina": return fetch_jina(url)
    if engine == "trafilatura": return _venv_lane("trafilatura", url)
    if engine == "crawl4ai": return crawl4ai_pages([url])[0]
    if engine == "firecrawl": return fetch_firecrawl(url)
    if engine == "scrapy": raise EngineUnavailable("scrapy lane is bulk-only: use crawl_bfs(seeds, ..., 'scrapy') / datamatrix seed mode")
    raise EngineUnavailable(f"unknown engine: {engine}")

def crawl4ai_pages(urls):
    vp = venv_python()
    if not vp: raise EngineUnavailable("crawl4ai venv not found (set CRAWLER_VENV)")
    runner = os.path.join(HERE, "crawl4ai_runner.py")
    r = subprocess.run([vp, runner], input=json.dumps({"urls": urls}), capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise EngineUnavailable(f"crawl4ai runner failed rc={r.returncode}: {(r.stderr or '')[:300]}")
    return json.loads(r.stdout)

def _scrapy_pages(seeds, depth, max_pages):
    vp = venv_python()
    if not vp: raise EngineUnavailable("scrapy venv not found (set CRAWLER_VENV)")
    import tempfile
    host = urllib.parse.urlparse(seeds[0]).netloc
    env = {**os.environ, "START_URLS": ",".join(seeds), "ALLOW_DOMAINS": host, "DM_DEPTH": str(depth)}
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "items.jsonl")
        cmd = [vp, "-m", "scrapy", "runspider", os.path.join(HERE, "scrapy_spider.py"),
               "-o", out, "-s", f"CLOSESPIDER_PAGECOUNT={max_pages}", "-s", "LOG_LEVEL=ERROR"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env, cwd=td)
        if r.returncode != 0 and not os.path.exists(out):
            raise EngineUnavailable(f"scrapy failed rc={r.returncode}: {(r.stderr or '')[:300]}")
        pages = []
        if os.path.exists(out):
            for ln in open(out):
                try: it = json.loads(ln)
                except Exception: continue
                text = it.get("text", "")
                pages.append({"url": it.get("url", ""), "title": it.get("title", ""),
                              "markdown": text[:12000], "chars": len(text), "links": []})
        if not pages:
            return [{"url": seeds[0], "error": "ScrapyNoItems"}]
        return pages[:max_pages]

def crawl_bfs(seeds, depth, max_pages, engine="html", same_domain=True):
    if engine == "scrapy":
        return _scrapy_pages(seeds, depth, max_pages)
    host = urllib.parse.urlparse(seeds[0]).netloc if seeds else ""
    rp = datahunt.robots_allows(seeds[0]) if seeds else None
    pages, frontier, seen = [], [], set()
    for s in seeds:
        n = s.split("#")[0]
        if n not in seen: seen.add(n); frontier.append((s, 0))
    while frontier and len(pages) < max_pages:
        cur_depth = frontier[0][1]
        level = [u for u, d in frontier if d == cur_depth][: max_pages - len(pages)]
        todo = []
        for u in level:
            if rp is not None and not rp.can_fetch(H.UA, u):
                pages.append({"url": u, "skipped": "robots"}); continue
            todo.append(u)
        nxt = []
        fetched = {}
        if todo:
            if engine == "crawl4ai":
                for pg in crawl4ai_pages(todo): fetched[pg.get("url", "")] = pg
            else:
                with ThreadPoolExecutor(max_workers=min(len(todo), 5)) as ex:
                    futs = {ex.submit(fetch_page, u, engine): u for u in todo}
                    for fut in as_completed(futs):
                        u = futs[fut]
                        try: fetched[u] = fut.result()
                        except Exception as e: fetched[u] = {"url": u, "error": type(e).__name__}
        dmap = dict(frontier)
        for u in level:
            if u not in fetched: continue
            page = fetched[u]; pages.append(page)
            if "markdown" in page and dmap.get(u, 0) < depth:
                for link in page.get("links", []):
                    lu = (link.get("url") if isinstance(link, dict) else str(link)).split("#")[0]
                    if same_domain and urllib.parse.urlparse(lu).netloc != host: continue
                    if lu not in seen: seen.add(lu); nxt.append((lu, dmap.get(u, 0) + 1))
        frontier = [(u, d) for u, d in frontier if u not in level] + nxt
    return pages

def _lane_helper():
    lane, url = sys.argv[2], sys.stdin.read().strip()
    req = urllib.request.Request(url, headers={"User-Agent": H.UA, "Accept": "text/html,*/*"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    title, md = "", ""
    if lane == "trafilatura":
        import trafilatura
        meta = trafilatura.extract_metadata(raw, default_url=url)
        if meta and meta.title: title = meta.title
        md = trafilatura.extract(raw, url=url, output_format="markdown", include_links=True) or ""
        if not md:
            from readability import Document
            doc = Document(raw)
            title = title or (doc.short_title() or "")
            md = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", doc.summary())).strip()
    print(json.dumps({"url": url, "title": title, "markdown": md[:12000], "chars": len(md), "links": _md_links(md)}))

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--lane-helper":
        _lane_helper()
    else:
        print(json.dumps({e: available(e) for e in ["html", "jina", "trafilatura", "crawl4ai", "firecrawl", "scrapy"]}, indent=1))
