# Advanced Data Matrix — product strategy (measured 2026-12-26)

Product: agent-mode instant search + beneficial crawl that turns the
live web into a **data matrix** — entities (rows) x attributes
(columns) x sources (provenance) x time (snapshots). Every cell is
{value, source_url, fetched_at, extractor, confidence}; no value
without a source.

## Measured landscape from THIS host (evidence, not opinion)

| Lane | Latency | Quality here |
|---|---|---|
| Bing HTML via urllib (current winner) | 0.3-0.9s | Fast, but conceptual multi-term queries rank dictionary/homepage junk first |
| DuckDuckGo lite/html | blocked (URLError, curl timeout, Chrome timeout) | unreachable from this host |
| Chrome headless Bing SERP | 7.4s | same Bing results as urllib — strictly worse for SERP |
| Brave HTML | 0.6s, HTTP 429 | rate-limited for unauthenticated scrape |
| Mojeek / Yahoo | timeout / HTTP 500 | unusable today |
| webcrawl gateway (cm execute) | 32ms, HTTP 401 | needs authorization not configured in this session |

Lesson: first-provider-wins trades relevance for latency. The old
sequential engine took 40.5s (DDG timeouts x2, then Bing); the race
fixed latency but inherited Bing's ranking weaknesses.

## Best strategies (recommendations, in build order)

1. **Merge + rerank, never first-wins.** Race all providers, dedupe by
   canonical URL, score by query-term overlap across title/snippet/
   excerpt, bonus for source diversity, penalty for dictionary/
   homepage/generic pages. Fuse multiple query variants with RRF
   (reciprocal rank fusion).
2. **Query fan-out.** Run short keyword, quoted-phrase, and site:
   variants in parallel; conceptual queries need reformulation, not
   longer queries (measured: long queries degrade Bing badly).
3. **Local relevance pass.** Fetch top-10 excerpts (already in
   agent-search --fetch) and rerank by excerpt term density before
   answering. Cheap, local, provider-independent.
4. **Structured data first, regex second.** Extract JSON-LD/microdata
   and HTML tables before regex number hunting (data-hunt today is
   regex-first); regex stays as the fallback net.
5. **Provenance-first matrix cells.** {value, source, fetched_at,
   extractor, confidence} everywhere; conflicts (same entity, two
   numbers) are surfaced side-by-side, never silently resolved.
6. **Entity resolution.** Canonical URL normalisation (done), then
   entity clustering by normalised name/title; one matrix row per
   entity, many source rows underneath.
7. **Time snapshots + diff.** Every crawl stamps fetched_at; re-crawl
   diffs cells (price/version/stat changed) — the matrix becomes a
   time series, which is where the product value compounds.
8. **Provider health matrix.** Track per-provider latency, zero-result
   and blocked rates per host; auto-demote dead lanes (DDG here,
   Brave 429s), circuit-break, and promote the gateway lane the
   moment it is authorized (its structured categories — CVE, shopping,
   news, flights — are where APIs beat scraping).
9. **Local browser only where it wins.** Headless Chrome for JS-heavy
   web apps (rendered data), NOT for SERP scraping (measured 10x
   slower, same results). GUI open stays xdg-open/Chrome.
10. **Golden-query benchmark.** Fixed query set with expected domains;
    measure relevance@5 + latency per provider weekly. Strategy
    changes ship only if the benchmark moves.

## Next builds (ranked)

1. fastsearch merge+rerank (kill first-wins) + query fan-out/RRF
2. datahunt JSON-LD/table extraction layer above regex
3. matrix builder: entities x attributes -> JSON + markdown table
   with provenance cells, snapshot diff on re-run
4. provider health stats (append-only JSONL, demotion rules)
5. benchmark script over golden queries

## What we already have that fits

agent-search (race + dedupe + parallel excerpts + local-browser open),
data-hunt (typed numbers + redacted token/key scan, source-cited),
research-full/fetch/crawl wrappers, RECEIPT contract everywhere.
The matrix is the composition layer on top of these, not a rewrite.

## Crawler landscape check (2026-12-26, all lanes)

Searched with every lane: arsenal catalog (no scrapy/firecrawl/
crawl4ai registered), SearXNG merged agent-search (best sources),
Chrome browser lane, gateway webcrawl.web_search (now authorized,
proxy dispatch, but dictionary-grade results for conceptual
queries), and deep-fetch of Firecrawl's 2026 roundup + SparkProxy's
output-contract comparison.

Verdict: better crawlers exist per category, none replaces the
matrix layer. Firecrawl = hosted API (fetch+render+convert owned by
them, 1 credit/page, AGPL self-host is a reduced product).
Crawl4AI = self-hosted Python library (Playwright stack, ~54 deps,
Apache-2.0, markdown+schema extraction). Scrapy = framework
(scheduler/dupfilter/middleware, no browser, cheapest per page at
scale, you own all structure). None of them do typed masked
extraction (Luhn cards, SSN, hash classification, PIN context) or
snapshot diffing — that stays ours.

Plan: keep ours as default instant lane; add Crawl4AI as the
JS-render fetch lane for web apps; Firecrawl hosted only for
anti-bot/proxy scale; Scrapy only for dedicated bulk jobs.
None installed locally today (verified import check).
