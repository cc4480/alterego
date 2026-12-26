#!/usr/bin/env python3
"""browser-search - search with THIS machine's real Chrome browser.

Launches local google-chrome (headless, persistent profile in
/tmp/agent-browser-profile) and parses the RENDERED search page.
Honest measured behaviour on this host (2026-12-26):
  bing   - works, rendered b_algo snippets, ck/a redirects unwrapped
  brave  - captcha wall ("Captcha - Brave Search")
  google - "unusual traffic" wall, 0 results
  duckduckgo - network-blocked from this host (all clients)
So bing is the working browser lane; others are attempted and
reported as blocked, never faked. --gui opens a visible Chrome
window on this machine for human interaction (e.g. captcha solving).

Usage: browsersearch.py QUERY... [--engine bing|brave|google|auto]
       [--limit N] [--gui] [--json]
Same JSON shape as fastsearch/engine search, plus lane/engine fields.
"""
import argparse, base64, html, json, os, re, subprocess, sys, time, urllib.parse

PROFILE = os.environ.get("AGENT_BROWSER_PROFILE", "/tmp/agent-browser-profile")
CHROME = os.environ.get("AGENT_CHROME", "google-chrome")

def unwrap_bing(href):
    href = html.unescape(href)
    m = re.search(r"[?&]u=a1([^&]+)", href)
    if m:
        try:
            pad = "=" * (-len(m.group(1)) % 4)
            dec = base64.urlsafe_b64decode(m.group(1) + pad).decode("utf-8", "replace")
            if dec.startswith("http"): return dec
        except Exception:
            pass
    return href

def parse_bing_dom(raw):
    out = []
    for blk in re.findall(r'<li class="b_algo".*?</li>', raw, re.S):
        a = re.search(r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not a: continue
        title = html.unescape(re.sub(r"<[^>]+>", "", a.group(2))).strip()
        sn = re.search(r'<p[^>]*>(.*?)</p>', blk, re.S)
        snippet = html.unescape(re.sub(r"<[^>]+>", "", sn.group(1))).strip() if sn else ""
        url = unwrap_bing(a.group(1))
        if title and url.startswith("http"):
            out.append({"title": title, "url": url, "snippet": snippet})
    return out

def parse_generic(raw):
    out, seen = [], set()
    for href, t in re.findall(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', raw, re.S):
        t = html.unescape(re.sub(r"<[^>]+>", " ", t)).strip()
        t = re.sub(r"\s+", " ", t)
        if len(t) > 30 and href not in seen and "google" not in href[:30] and "brave.com" not in href:
            seen.add(href); out.append({"title": t[:140], "url": html.unescape(href), "snippet": ""})
    return out

def blocked_reason(raw):
    low = raw.lower()
    if "captcha" in low[:8000] or "unusual traffic" in low: return "captcha-wall"
    if "too many" in low[:8000]: return "rate-limited"
    return ""

ENGINES = {
    "bing": ("https://www.bing.com/search?q={q}", parse_bing_dom),
    "brave": ("https://search.brave.com/search?q={q}", parse_generic),
    "google": ("https://www.google.com/search?q={q}&hl=en", parse_generic),
}

def chrome_dump(url, timeout=25):
    cmd = [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu",
           "--disable-dev-shm-usage", "--mute-audio", f"--user-data-dir={PROFILE}",
           "--virtual-time-budget=10000", "--dump-dom", url]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return r.stdout or ""

def search_chrome_bing(query, limit):
    url = ENGINES["bing"][0].format(q=urllib.parse.quote_plus(query))
    raw = chrome_dump(url)
    return parse_bing_dom(raw)[:limit]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="+")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--engine", default="auto", choices=["auto", "bing", "brave", "google"])
    ap.add_argument("--gui", action="store_true", help="open visible Chrome window with the search (human lane)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    query = " ".join(a.query)
    if a.gui:
        url = ENGINES["bing"][0].format(q=urllib.parse.quote_plus(query))
        subprocess.Popen([CHROME, f"--user-data-dir={PROFILE}", url],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, start_new_session=True)
        print(f"OPENED-GUI url={url}")
        print(f"RECEIPT browser-search verdict=DONE lane=local-chrome-gui engine=bing seconds={round(time.time()-t0,2)} results=0 gui=true")
        sys.stdout.flush(); os._exit(0)
    order = ["bing", "brave", "google"] if a.engine == "auto" else [a.engine]
    blocked, winner, results = [], None, []
    for eng in order:
        tmpl, parser = ENGINES[eng]
        try:
            raw = chrome_dump(tmpl.format(q=urllib.parse.quote_plus(query)))
        except Exception as e:
            blocked.append(f"{eng}:{type(e).__name__}"); continue
        why = blocked_reason(raw)
        res = parser(raw)[:a.limit]
        if res:
            winner, results = eng, res; break
        blocked.append(f"{eng}:{why or '0-results'}")
    secs = round(time.time() - t0, 2)
    if a.json:
        print(json.dumps({"provider": f"chrome-{winner}" if winner else "none", "lane": "local-chrome",
                         "query": query, "results": results, "errors": blocked,
                         "seconds": secs, "billing": "none-no-api-key"}, indent=1)[:60000])
    else:
        print(f"query: {query}  engine={winner or 'none'} lane=local-chrome seconds={secs} blocked={','.join(blocked) or 'none'}")
        for i, r in enumerate(results, 1):
            print(f"{i}. {r['title']}")
            print(f"   {r['url']}")
            if r.get("snippet"): print(f"   {r['snippet'][:220]}")
        if not results: print("(no results - see blocked)")
        print(f"RECEIPT browser-search verdict=DONE lane=local-chrome engine={winner or 'none'} results={len(results)} seconds={secs} blocked={','.join(blocked) or 'none'} billing=none")
    sys.stdout.flush(); os._exit(0)

if __name__ == "__main__":
    main()
