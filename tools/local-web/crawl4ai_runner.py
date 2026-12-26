#!/usr/bin/env python3
"""crawl4ai runner: stdin {urls:[...]} -> stdout [{url,title,markdown,chars,links}|{url,error}]
Run with the crawler venv python (has crawl4ai+playwright installed)."""
import asyncio, json, sys

async def main():
    urls = json.load(sys.stdin).get("urls", [])
    from crawl4ai import AsyncWebCrawler
    out = []
    async with AsyncWebCrawler() as crawler:
        for u in urls:
            try:
                r = await crawler.arun(url=u)
                md = getattr(r, "markdown", "") or ""
                if isinstance(md, dict):
                    md = md.get("raw_markdown") or md.get("fit_markdown") or ""
                elif not isinstance(md, str):
                    md = getattr(md, "raw_markdown", None) or getattr(md, "fit_markdown", None) or str(md)
                title = ""
                meta = getattr(r, "metadata", {}) or {}
                if isinstance(meta, dict):
                    title = meta.get("title", "") or ""
                links = []
                lr = getattr(r, "links", {}) or {}
                if isinstance(lr, dict):
                    for it in (lr.get("internal") or []):
                        if isinstance(it, dict) and it.get("href"):
                            links.append({"label": (it.get("text") or "")[:80], "url": it["href"]})
                out.append({"url": getattr(r, "url", None) or u, "title": title,
                            "markdown": md[:12000], "chars": len(md), "links": links[:100]})
            except Exception as e:
                out.append({"url": u, "error": type(e).__name__})
    print(json.dumps(out))

if __name__ == "__main__":
    asyncio.run(main())
