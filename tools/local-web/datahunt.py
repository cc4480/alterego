#!/usr/bin/env python3
"""datahunt - beneficial crawl: scan a website / web app / search results
and extract the DATA NUMBERS an agent actually needs.

Crawls (parallel BFS, robots-respecting, same-domain by default) from a
seed URL or from top search results, then pulls out typed numbers with
context: currency, percents, counts-with-units, versions, years.
Every number carries its source URL so results are citable/verifiable.

Usage:
  datahunt.py URL [--depth D] [--max-pages N] [--types t1,t2]
  datahunt.py --search QUERY [--limit N] [--depth D] [--max-pages N]
              [--types ...] [--json] [--open N] [--browser X]
Types: currency, percent, count, version, year, plain, token, key, card, ssn, hash, pin
token/key hits are ALWAYS redacted (masked prefix/len only, never the value).
No API key, no billing. Instant lane: fastsearch provider race.
"""
import argparse, json, os, pathlib, re, subprocess, sys, time, urllib.parse, urllib.robotparser
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fastsearch  # noqa: E402
H = fastsearch.H

UNITS = (r"users|downloads|developers|requests|stars|pages|items|records|companies|"
         r"countries|employees|customers|projects|repositories|files|lines|bytes|"
         r"MB|GB|TB|KB|ms|s|min|hours|days|%|percent|million|billion|thousand|M|B|K")
PATTERNS = {
    "currency": re.compile(r"[$€£¥]\s?\d[\d,]*(?:\.\d+)?\s?(?:K|M|B|million|billion|thousand)?\b"),
    "percent": re.compile(r"\d[\d,]*(?:\.\d+)?\s?%"),
    "count": re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:K|M|B|million|billion|thousand)?\s+(?:" + UNITS + r")\b", re.I),
    "version": re.compile(r"\bv?\d+\.\d+\.\d+\b"),
    "year": re.compile(r"\b(?:19|20)\d\d\b"),
    "plain": re.compile(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{4,}\b"),
    "card": re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b|\b\d{13,19}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "hash": re.compile(r"\$argon2(?:i|id|d)\$[^\s'\"]+|\$2[aby]\$\d{2}\$[^\s'\"]{31,}|\$5\$[^\s'\"]+|\$6\$[^\s'\"]+|\*[0-9A-Fa-f]{40}\b|\b[0-9a-fA-F]{128}\b|\b[0-9a-fA-F]{64}\b|\b[0-9a-fA-F]{40}\b|\b[0-9a-fA-F]{32}\b"),
    "pin": re.compile(r"(?i)\b(?:pin|passcode|pass\s?code|otp|one[- ]?time (?:passcode|code)|access code)\b[^0-9]{0,24}?(\d{4,8})\b"),
    # token/key scanning is opt-in (--types token,key). Values are masked
    # before they ever reach output (see mask_value / extract()).
    "token": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"
                        r"|\b(?:sk|ghp|github_pat|xox[bpas]|AKIA)[-_A-Za-z0-9]{8,}\b"
                        r"|\b[A-Za-z0-9_\-]{32,}\b"),
    "key": re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|secret|password|passwd)\b\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.+/=]{8,})"),
}

def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9: n -= 9
        total += n; alt = not alt
    return total % 10 == 0

def _card_brand(digits):
    if digits.startswith("4"): return "Visa"
    if digits[:2] in {"34", "37"}: return "Amex"
    if digits[:2] in {"51","52","53","54","55"} or digits[:4] in {str(x) for x in range(2221, 2721)}: return "Mastercard"
    if digits.startswith("6"): return "Discover"
    return "Card"

def _valid_ssn(v):
    a, g, ser = v.split("-")
    return a not in ("000", "666") and int(a) < 900 and g != "00" and ser != "0000"

def identify_hash(v):
    """Classify a hash-shaped string by format/length (identification only).
    Returns (algo_label, shown) where shown never contains the value."""
    if v.startswith("$argon2"):
        return "argon2id-slow", f"argon2(len={len(v)})"
    if v[:4] in ("$2a$", "$2b$", "$2y$"):
        return "bcrypt-slow", f"bcrypt(cost={v[4:6]})(len={len(v)})"
    if v.startswith("$5$"): return "sha256crypt-slow", f"sha256crypt(len={len(v)})"
    if v.startswith("$6$"): return "sha512crypt-slow", f"sha512crypt(len={len(v)})"
    if v.startswith("*"): return "mysql-sha1-fast", f"mysql-sha1(len={len(v)})"
    n = len(v)
    return {
        32: ("md5-or-ntlm-fast", f"md5-or-ntlm-fast(len={n})"),
        40: ("sha1-fast", f"sha1-fast(len={n})"),
        64: ("sha256-or-sha3-fast", f"sha256-or-sha3-fast(len={n})"),
        128: ("sha512-fast", f"sha512-fast(len={n})"),
    }.get(n, ("hex", f"hex(len={n})"))

def mask_value(v):
    v = v.strip()
    for pfx in ("github_pat_", "sk-", "ghp_", "xoxb-", "xoxp-", "xoxa-", "xoxs-", "AKIA", "eyJ"):
        if v.startswith(pfx):
            return f"{pfx}...{v[-2:]} (len={len(v)})"
    return f"{v[:2]}...{v[-2:]} (len={len(v)})" if len(v) > 6 else "***"

def scrub_line(ln):
    """Redact EVERY sensitive-shaped substring in a context line, not just
    the matched one (a valid card earlier on the line must not leak an
    invalid-looking card later on the same line, and vice versa)."""
    def _card_repl(m):
        digits = re.sub(r"\D", "", m.group(0))
        return f"{_card_brand(digits)} ****{digits[-4:]}" if _luhn(digits) else "CARD-REDACTED"
    ln = re.sub(r"\b(?:\d[ -]?){13,19}\b", lambda m: "DATE-RANGE-REDACTED" if re.search(r"\d{4}-\d{2}-\d{2}", m.group(0)) else _card_repl(m), ln)
    ln = PATTERNS["card"].sub(_card_repl, ln)
    ln = PATTERNS["ssn"].sub(lambda m: "***-**-" + m.group(0)[-4:], ln)
    def _key_repl(m):
        return m.group(0).split(m.group(1))[0] + mask_value(m.group(1))
    ln = PATTERNS["key"].sub(_key_repl, ln)
    ln = PATTERNS["hash"].sub(lambda m: identify_hash(m.group(0))[1], ln)
    ln = PATTERNS["pin"].sub(lambda m: m.group(0)[:m.start(1) - m.start(0)] + "PIN-REDACTED", ln)
    ln = PATTERNS["token"].sub(lambda m: mask_value(m.group(0)), ln)
    return ln

def robots_allows(start):
    rp = urllib.robotparser.RobotFileParser()
    try:
        rp.set_url(urllib.parse.urljoin(start, "/robots.txt")); rp.read()
        return rp
    except Exception:
        return None

def fetch_page(url):
    final, raw = H.fetch_raw(url)
    return H.to_markdown(final, raw, 12000)

def crawl(seeds, depth, max_pages):
    pages, frontier, seen = [], [], set()
    host = urllib.parse.urlparse(seeds[0]).netloc if seeds else ""
    rp = robots_allows(seeds[0]) if seeds else None
    for s in seeds:
        if s.split("#")[0] not in seen:
            seen.add(s.split("#")[0]); frontier.append((s, 0))
    while frontier and len(pages) < max_pages:
        level = [u for u, d in frontier if d == frontier[0][1]][: max_pages - len(pages)]
        todo = []
        for u in level:
            if rp is not None and not rp.can_fetch(H.UA, u):
                pages.append({"url": u, "skipped": "robots"}); continue
            todo.append(u)
        nxt = []
        if todo:
            with ThreadPoolExecutor(max_workers=min(len(todo), 5)) as ex:
                futs = {ex.submit(fetch_page, u): u for u in todo}
                for fut in as_completed(futs):
                    u = futs[fut]
                    try:
                        page = fut.result(); pages.append(page)
                        d = dict(frontier)[u] if u in dict(frontier) else 0
                        if d < depth:
                            for link in page.get("links", []):
                                lu = link["url"].split("#")[0]
                                if urllib.parse.urlparse(lu).netloc != host: continue
                                if lu not in seen:
                                    seen.add(lu); nxt.append((lu, d + 1))
                    except Exception as e:
                        pages.append({"url": u, "error": type(e).__name__})
        frontier = [(u, d) for u, d in frontier if u not in level] + nxt
    return pages

def extract(pages, types, cap):
    # cap is PER TYPE: a page full of versions must not starve currency/ssn/etc.
    out, seen = [], set()
    per_type = {}
    for page in pages:
        text = page.get("markdown") or ""
        if not text: continue
        url = page.get("url", "")
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.split("\n")]
        for t in types:
            pat = PATTERNS.get(t)
            if not pat: continue
            if per_type.get(t, 0) >= cap: continue
            for ln in lines:
                for m in pat.finditer(ln):
                    raw = m.group(1) if (t == "key" and m.groups()) else m.group(0)
                    val = raw.strip()
                    if t == "card":
                        digits = re.sub(r"\D", "", val)
                        if not (13 <= len(digits) <= 19 and _luhn(digits)): continue
                        shown = f"{_card_brand(digits)} ****{digits[-4:]}"
                        ctx = scrub_line(ln)[:170]
                        key = (t, shown, url)
                        if key in seen: continue
                        seen.add(key)
                        out.append({"type": t, "value": shown, "context": ctx, "url": url})
                        per_type[t] = per_type.get(t, 0) + 1
                        if per_type[t] >= cap and t == types[-1]: return out
                        continue
                    if t == "ssn":
                        if not _valid_ssn(val): continue
                        shown = "***-**-" + val[-4:]
                        ctx = scrub_line(ln)[:170]
                        key = (t, shown, url)
                        if key in seen: continue
                        seen.add(key)
                        out.append({"type": t, "value": shown, "context": ctx, "url": url})
                        per_type[t] = per_type.get(t, 0) + 1
                        if per_type[t] >= cap and t == types[-1]: return out
                        continue
                    if t == "hash":
                        shown = identify_hash(val)[1]
                        ctx = scrub_line(ln)[:170]
                        key = (t, shown, url)
                        if key in seen: continue
                        seen.add(key)
                        out.append({"type": t, "value": shown, "context": ctx, "url": url})
                        per_type[t] = per_type.get(t, 0) + 1
                        if per_type[t] >= cap and t == types[-1]: return out
                        continue
                    if t == "pin":
                        digits = m.group(1) if m.groups() else val
                        shown = f"PIN(len={len(digits)})#{per_type.get(t, 0) + 1}"
                        ctx = scrub_line(ln)[:170]
                        key = (t, shown, url)
                        if key in seen: continue
                        seen.add(key)
                        out.append({"type": t, "value": shown, "context": ctx, "url": url})
                        per_type[t] = per_type.get(t, 0) + 1
                        if per_type[t] >= cap and t == types[-1]: return out
                        continue
                    if t in ("token", "key"):
                        shown = mask_value(val)
                        ctx = scrub_line(ln)[:170]
                        key = (t, shown, url)
                        if key in seen: continue
                        seen.add(key)
                        out.append({"type": t, "value": shown, "context": ctx, "url": url})
                        per_type[t] = per_type.get(t, 0) + 1
                        if per_type[t] >= cap and t == types[-1]: return out
                        continue
                    key = (t, re.sub(r"[^0-9.]", "", val), url)
                    if key in seen: continue
                    seen.add(key)
                    ctx = scrub_line(ln)[:170]
                    out.append({"type": t, "value": val, "context": ctx, "url": url})
                    per_type[t] = per_type.get(t, 0) + 1
                    if per_type[t] >= cap and t == types[-1]: return out
    return out

def open_in_browser(url, spec):
    import shutil
    if spec == "echo":
        print(f"OPEN-ECHO {url}"); return f"echo:{url}"
    b = os.environ.get("BROWSER") or (shutil.which("google-chrome") if spec == "chrome"
        else shutil.which("firefox") if spec == "firefox"
        else shutil.which("xdg-open") or shutil.which("google-chrome") or shutil.which("firefox"))
    if not b: return "no-local-browser"
    subprocess.Popen([b, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    return f"{os.path.basename(b)}:{url}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="?")
    ap.add_argument("--search", nargs="+", help="search-seeded mode: query words")
    ap.add_argument("--limit", type=int, default=5, help="search results used as seeds")
    ap.add_argument("--depth", type=int, default=1)
    ap.add_argument("--max-pages", type=int, default=12)
    ap.add_argument("--types", default="currency,percent,count,version,year")
    ap.add_argument("--max-numbers", type=int, default=60)
    ap.add_argument("--open", type=int, default=0, help="open source page of number #N")
    ap.add_argument("--browser", default="xdg-open")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report", default="", help="write redacted findings txt report to FILE")
    a = ap.parse_args()
    t0 = time.time()
    if a.search:
        q = " ".join(a.search)
        s = fastsearch.fast_search(q, a.limit)
        seeds = [r["url"] for r in s.get("results", [])]
        seed_desc = f"search:{q}"
    elif a.url:
        seeds = [a.url]; seed_desc = a.url
    else:
        ap.error("give URL positional or --search QUERY")
    types = [t.strip() for t in a.types.split(",") if t.strip() in PATTERNS]
    pages = crawl(seeds, a.depth, a.max_pages) if seeds else []
    nums = extract(pages, types, a.max_numbers)
    opened = "none"
    if a.open and 1 <= a.open <= len(nums):
        opened = open_in_browser(nums[a.open - 1]["url"], a.browser)
    secs = round(time.time() - t0, 2)
    if a.report:
        from collections import Counter
        from datetime import datetime, timezone
        cnt = Counter(n["type"] for n in nums)
        rp = pathlib.Path(a.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        lines = ["DATA-HUNT FINDINGS REPORT (all sensitive values redacted)",
                 f"generated: {datetime.now(timezone.utc).isoformat()}",
                 f"seed: {seed_desc}", f"pages: {len(pages)}  findings: {len(nums)}",
                 "counts: " + ", ".join(f"{k}={v}" for k, v in sorted(cnt.items())), ""]
        for i, n in enumerate(nums, 1):
            lines.append(f"{i}. [{n['type']}] {n['value']}")
            lines.append(f"   source: {n['url']}")
            lines.append(f"   context: {n['context']}")
        rp.write_text("\n".join(lines) + "\n")
    if a.json:
        print(json.dumps({"seed": seed_desc, "pages": [p.get("url") for p in pages],
                          "numbers": nums, "seconds": secs, "billing": "none-no-api-key"}, indent=1)[:60000])
    else:
        print(f"DATA-HUNT seed={seed_desc} depth={a.depth} pages={len(pages)} numbers={len(nums)} seconds={secs}")
        for i, n in enumerate(nums, 1):
            print(f"{i}. [{n['type'].upper()}] {n['value']}")
            print(f"   {n['context']}")
            print(f"   src: {n['url']}")
        if not nums: print("(no numbers found)")
        print(f"RECEIPT data-hunt verdict=DONE pages={len(pages)} numbers={len(nums)} seconds={secs} types={','.join(types)} open={opened} billing=none")
    sys.stdout.flush()
    os._exit(0)

if __name__ == "__main__":
    main()
