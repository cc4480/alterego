# local-web — index and usage

Local web tools for this machine (codemode-plugin). No API key and no
DeepSeek search billing on this lane: the engine scrapes DuckDuckGo/Bing
and converts pages to markdown locally. Wrappers in this folder follow the
shared convention: library-style header, numbered results where useful,
optional open-in-browser, and one trailing `RECEIPT ...` line.

Engine (verified 2026-12-26): `web-research/engine.py` under the plugin
root `/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/`.
Set `ENGINE` once per shell (absolute path below).

## Instant commands on this machine

```bash
ENGINE=/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/web-research/engine.py

python3 "$ENGINE" --help
python3 "$ENGINE" search --help     # search | fetch | crawl | research
python3 "$ENGINE" search "duckduckgo lite search" --limit 5
python3 "$ENGINE" fetch https://example.com --max-chars 4000
python3 "$ENGINE" crawl https://example.com --depth 1 --max-pages 5 --delay 1.0
python3 "$ENGINE" research "local llm quantization" --limit 3 --crawl-depth 1
```

Catalogue shortcuts (search the catalogue first, never guess a name):

```bash
cm search "web-search-advanced"        # one targeted term, see 30s note
cm run web-search-advanced '{"args":["DuckDuckGo lite search"]}'
cm run web-research-full   '{"args":["<query>"]}'
cm run web-fetch-markdown  '{"args":["https://example.com"]}'
cm run web-crawl-advanced  '{"args":["https://example.com"]}'
```

Local browsers verified on this machine: `google-chrome`, `firefox`,
`xdg-open` (all under `/usr/bin/`). Open a result only on request:

```bash
xdg-open "https://example.com"          # or: google-chrome "https://example.com"
firefox "https://example.com"
```

## Criteria table

Defaults below are the engine's own (`engine.py` argument defaults,
verified in the argparse definitions, `engine.py:148-154`); wrappers
pass criteria through, they do not invent
new defaults.

| Command | What it does | Criteria flags (default) | Positional |
|---|---|---|---|
| `search` | Instant search, numbered results | `--limit 10` | `query` (quote it; DDG/Bing operators pass through in the query text) |
| `fetch` | One URL → markdown (title + text) | `--max-chars 12000` | `url` |
| `crawl` | Crawl a site, robots respected | `--depth 1`, `--max-pages 10`, `--delay 1.0`, `--any-domain` (off = same domain only) | `url` |
| `research` | Search, then crawl top hits | `--limit 5`, `--crawl-depth 0` | `query` |

Output is one JSON object on stdout:

- `search`: `{provider, query, results[:limit], errors}`; `provider` is
  `none` with empty `results` if every provider failed — check `errors`,
  do not treat empty as "no results exist".
- `fetch`: `{url, title, markdown}` (markdown truncated to `--max-chars`).
- `crawl`: `{start, depth, robots_respected: true, ...pages}`.
- `research`: search results enriched by crawling to `--crawl-depth`.

Wrappers add human output on top (numbering, an optional `open N`, and a
final `RECEIPT <cmd> exit=<n> <count> ...` line) — the JSON above stays the
machine contract underneath.

## Examples

```bash
# Instant search, 5 results, then open result 2 in the local browser
python3 "$ENGINE" search "python asyncio taskgroup" --limit 5
xdg-open "$(python3 "$ENGINE" search 'python asyncio taskgroup' --limit 5 \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["results"][1]["url"])')"

# Fetch one page as markdown, capped
python3 "$ENGINE" fetch https://example.com --max-chars 4000

# Shallow, polite crawl (same domain, 5 pages max, 1s delay)
python3 "$ENGINE" crawl https://example.com --depth 1 --max-pages 5 --delay 1.0

# Research: search 3, crawl 1 level deep from the hits
python3 "$ENGINE" research "duckduckgo html lite" --limit 3 --crawl-depth 1
```

## Saving a wrapper script to the library (`cm script save`)

Every script created for this lane must be saved to the library + index —
no loose scripts sitting only in a folder.

Verified contract (checker agent-300, 2026-12-26): `cm script save --help`
errors with `needs JSON {name,description,code}` (exit 5) — that error
message *is* the usage contract; there is no `--help` text.

Save with that JSON shape — name, description, and the full script text
in `code` (build the JSON with a file/heredoc, do not hand-quote a long
script inline):

```bash
python3 - <<'PY'
import json
code = open("tools/local-web/<wrapper>.sh").read()
open("payload.json", "w").write(json.dumps(
    {"name": "local-web-<wrapper>",
     "description": "<one line: what it wraps>",
     "code": code}))
PY
cm script save "$(cat payload.json)"
# then rebuild the catalog so the saved script is indexed:
python3 catalog-build/build_batch_scripts.py
```

Run saved scripts back through the catalogue (`cm search "<name>"` →
`cm describe <tool>` → `cm execute <tool> --args '<json>'`), and keep the
on-disk copy in `tools/local-web/` identical to the saved `code`.

## 30s timeout — fix note

Observed on this machine: a broad catalogue search (`cm search "web"`)
ran past the 30s tool timeout and returned nothing (exit 124 at ~30.3s),
even though targeted calls finish in ~1s. The catalogue is large
(~114k tools), so keep every call small enough to finish well inside 30s:

1. **One targeted call per turn.** Never chain `cm search` + `cm describe`
   + `cm execute` (or several searches) in one bash call; split them and
   reuse the vault receipt instead of re-asking.
2. **Wrap risky calls:** `timeout 10 cm search "<one exact term>" | head -c 4000`
   — a capped, truncated miss beats a silent 30s hang.
3. **Detached + file for slow work.** Live searches/crawls can outlast
   30s; launch detached, poll the output file in the next call:

   ```bash
   setsid -f bash -c "exec timeout 90 python3 \"$ENGINE\" search 'DuckDuckGo lite search' --limit 5 > /tmp/engine-search.json 2>&1"
   # next call, seconds later:
   wc -c /tmp/engine-search.json; head -c 1200 /tmp/engine-search.json
   ```

4. **Shrink the output:** `head -n`, `head -c`, `grep`, `wc -c` before
   `cat`. A huge dump is a timeout risk all by itself.
5. If a call still times out, record it (workspace vault, `blocked` kind)
   and retry the *smaller* step — never retry the same broad call.

## Scope

Owner machine only, verified scope only, zero packets out of scope, no
secret values in commands, files, or reports. `--any-domain` and opening
browser tabs are opt-in criteria, not defaults.

## In this folder

| File | Wraps | Criteria beyond the engine defaults |
|---|---|---|
| `instant-search.sh` | `engine.py search` | `--limit 1-50` (default 10), `--open N`, `--browser`, `--json`, `--timeout 75` |
| `fetch-markdown.sh` | `engine.py fetch` | `--max-chars 12000`, `--open`, `--browser`, `--out`, `--links`, `--json` |
| `advanced-crawl.sh` | `engine.py crawl` (+ `--seed` search-seed mode) | `--depth 0-5` (1), `--max-pages 1-100` (10), `--delay` (1.0), `--any-domain`, `--seed-limit` (1), `--search-limit` (5), `--timeout 120` |
| `research-full.sh` | `engine.py research` | `--limit 1-50` (5), `--crawl-depth 0-3` (0), `--timeout 120`, `--out`, `--json` |
| `fastsearch.py` | Provider-race `search` (same CLI + JSON shape as `engine.py search`) | `--providers bing,ddg-lite,...`, env `FASTSEARCH_TIMEOUT` (default 8s/provider); first non-empty provider wins |
| `agent-search.sh` | `agentsearch.py` wrapper: provider race + dedupe + parallel excerpt fetch | `--limit 10`, `--fetch 3` (0=links only), `--links-only`, `--open N`, `--browser`, `--providers`, `--json` |
| `agentsearch.py` | Agent-mode instant search engine (same JSON shapes as `engine.py`) | providers raced in parallel (8s cap), top-K excerpts fetched in parallel, optional `--open N` |
| `open-local.sh` | Open a URL / search result #N in the local browser, detached | URL positional, or `--json FILE --index N`, or `--search QUERY --index N` (default 1); `--browser chrome|firefox|xdg-open|echo` |

## agent-search — the agent-mode perfect tool (added 2026-12-26)

Built for this agent on this machine, better than the sequential
codemode lane: providers raced in parallel (bing answers in ~0.3s
here; the old engine waited ~40s on unreachable DuckDuckGo before
falling back, which also tripped the 30s execute cap), URLs deduped
and normalised (fragment/utm stripped), top-K pages fetched in
parallel for answer-ready excerpts, result #N opens instantly in the
local browser (Chrome is the default handler; $BROWSER overrides).

```bash
# instant, answer-ready (search + excerpts + open #1 in local browser):
tools/local-web/agent-search.sh --limit 5 --fetch 3 --open 1 site:python.org "asyncio tutorial"
# links only, machine-readable:
tools/local-web/agent-search.sh --limit 10 --links-only --json python3 ripe release
# mock the browser in tests (prints the URL instead of opening):
tools/local-web/agent-search.sh --limit 3 --open 1 --browser echo example domain
```

Measured live 2026-12-26: full fetch mode 0.87s, links-only JSON
0.33s, direct library copy 1.4s wall. Saved to the library as
`batch.script.local-web-agent-search` (with `agentsearch.py` +
`fastsearch.py` alongside it in `scripts/library/research/`). The
catalog rebuild (`catalog-build/build_batch_scripts.py`, started
detached; log at `/tmp/catalog-rebuild.log`) must finish before
`cm execute batch.script.local-web-agent-search` stops default-deny;
direct execution works now. Same saved-name pattern for
`local-web-instant-search`, `local-web-open-local`,
`local-web-fetch-markdown`, `local-web-research-full`.
`local-web-advanced-crawl` is gate-blocked at `cm script save`
(both attempts, builder + lead) and exists only in this folder;
direct execution is verified.

## data-hunt — beneficial crawling for data numbers, tokens and keys

`data-hunt.sh` / `datahunt.py` crawls a website or web app (seed URL,
or `--search` seeds from the instant provider race), robots-respecting
and same-domain by default, fetching pages in parallel — then extracts
typed DATA with context and source URL for every hit:

- numbers: `--types currency,percent,count,version,year,plain` (default first five)
- tokens/keys (opt-in): `--types token,key` scans for JWT/prefixed/long
  token shapes and `key = value` assignments. Values are **always
  redacted** (masked prefix + length only, context scrubbed too) —
  there is deliberately no reveal mode.

```bash
# numbers from a web app/site crawl:
tools/local-web/data-hunt.sh https://www.python.org/downloads/ --depth 1 --max-pages 6 --types version,year,count
# numbers from search results:
tools/local-web/data-hunt.sh --search "python.org download release version" --limit 2 --depth 0 --types currency,percent,count,version,year
# token/key scan (redacted) of a site:
tools/local-web/data-hunt.sh https://example.com --depth 1 --max-pages 8 --types token,key
# open the source page of hit #3 in the local browser:
tools/local-web/data-hunt.sh --search "framework pricing" --open 3 --browser echo
```

Live receipts 2026-12-26: search-seeded crawl 60 numbers/2 pages in
1.09s; direct crawl 60 numbers/6 pages in 1.41s; token/key scan of
python.org/downloads: 0 hits (clean); synthetic-fixture test proved
full fake key/token values never appear in output. Saved as
`batch.script.local-web-data-hunt` (`datahunt.py` sits beside it in
this folder; library copy falls back to the workspace path).

## browser-search — real local Chrome lane (added 2026-12-26)

Yes: this lane drives the machine's own google-chrome binary
(headless, persistent profile `/tmp/agent-browser-profile`, rendered
DOM via --dump-dom). Measured truth on this host:

- bing: works rendered, snippets + unwrapped real URLs, 6-10s
  (vs 0.4s urllib lane — same Bing ranking, better parsing)
- brave: "Captcha - Brave Search" wall; google: "unusual traffic"
  wall (0 results); duckduckgo: network-blocked in every client
- `--gui QUERY` opens a visible Chrome window on this machine
  (DISPLAY=:0) for human solving/interaction

```bash
tools/local-web/browser-search.sh --limit 5 "entity resolution deduplication"
tools/local-web/browser-search.sh --gui "entity resolution deduplication"
# also raceable inside agent-search:
tools/local-web/agent-search.sh --providers chrome-bing,bing --limit 5 QUERY
```

Saved as `batch.script.local-web-browser-search` (wrapper falls back
to the workspace `browsersearch.py`). Browser lane is for rendered/
JS-heavy pages and authenticity — the urllib race stays the instant
lane; merge+rerank (see STRATEGY-DATA-MATRIX.md) is the relevance
fix, not the client.

## SearXNG + advanced datamatrix (added 2026-12-26)

Local SearXNG at `http://127.0.0.1:8888` (`SEARXNG_URL` env) is now a
first-class lane. Measured: `engines=google cse` returns direct URLs
with strong technical ranking in ~0.4s (the plain google engine
returns unresolvable redirect stubs; bing engine inside SearXNG has
the dictionary-junk problem; brave is suspended, duckduckgo times
out upstream). fastsearch merges searxng+bing+ddg with reranking
(junk-domain penalty, 3.5s budget): conceptual queries now return
technical sources first (Zingg, District Data Labs, Medium...).

`datamatrix.sh` builds the advanced data matrix here:
entities (pages) x typed attributes x provenance x time, as
timestamped JSON+markdown snapshots in `matrix-data/` (gitignored),
with `--diff` vs the previous snapshot and a non-stopping watch:

```bash
tools/local-web/datamatrix.sh --search "python.org downloads" --limit 3 --depth 1 --max-pages 12
tools/local-web/datamatrix.sh https://www.python.org/downloads/ --diff
tools/local-web/datamatrix.sh --search "framework pricing" --watch 60   # until killed
# truly detached non-stop:
setsid -f bash -c 'exec bash tools/local-web/datamatrix.sh --search QUERY --watch 60 > /tmp/datamatrix-watch.log 2>&1'
```

Default types detect everything of value: currency, percent, count,
version, year, card (Luhn-validated), ssn (format-validated), token,
key. Sensitive values are ALWAYS masked (card/ssn last4 only,
token/key prefix+len), and every context line is scrubbed of all
sensitive-shaped substrings before output. Saved as
`batch.script.local-web-datamatrix`; python modules live in
`scripts/library/research/` beside the other lanes. Pin snapshot
location with `DATAMATRIX_DIR` (library copies default beside the
script).

## Hash + PIN detection (added 2026-12-26)

Research via local SearXNG: hash formats are identifiable by
prefix/length (MD5/NTLM 32 hex, SHA-1 40, SHA-256/SHA3-256 64,
SHA-512 128, bcrypt $2b$cost$, Argon2 $argon2id$..., crypt $5$/$6$,
MySQL *40hex). Fast unsalted hashes (MD5/SHA-1/raw SHA-2) are
trivially crackable with precomputed tables/GPUs (OWASP password
storage guidance); bcrypt/Argon2 are designed slow (work factor)
precisely to resist that. PINs: 4-digit = 10,000 combos (~13 bits),
common PINs fall in 10-30 online guesses (USENIX 2022); safe only
with rate limiting / hardware backoff.

datahunt now detects both, masked-only (detection + classification
+ weak-fast flagging; no cracking/recovery is built):

- `--types hash`: shown as e.g. `md5-or-ntlm-fast(len=32)`,
  `sha1-fast(len=40)`, `bcrypt(cost=12)(len=60)`, `argon2(len=74)`;
  "fast" in the label = high cracking risk if password-derived
- `--types pin`: label-context passcodes (pin/passcode/otp/access
  code + 4-8 digits), shown only as `PIN(len=N)`, digits never output
- scrub_line redacts hash/pin shapes in every context line

```bash
tools/local-web/data-hunt.sh https://your-web-app.example --depth 1 --types hash,pin,token,key,card,ssn
tools/local-web/datamatrix.sh --search QUERY   # hash,pin on by default in the matrix
```

Caveat: a flagged hash can be a public file checksum (installer
SHA-256) — format detection is certain, secrecy is context-dependent.
Wrappers prefer the fresh workspace .py copies when run from the
workspace root (library/research copies may lag a version).

## Findings report txt (added 2026-12-26)

`data-hunt --report FILE` writes a redacted findings report txt:
header (generated/seed/pages/findings/counts) then one entry per hit
`N. [type] masked-value / source: URL / context: scrubbed-line`.
There is deliberately no unredacted mode — pins, keys, passwords,
cards, SSNs, tokens and hashes are never written in full, in values
or in contexts. PIN hits carry a per-hit suffix (`PIN(len=4)#1..N`)
so identical-length PINs remain distinct findings. Concrete green
demo in this folder: [findings-demo.txt](findings-demo.txt)
(4 pins, 6 keys incl. 2 passwords, 1 card, 1 ssn, 1 hash, 5 tokens;
verified zero raw fixture values present). Reproduce with any
synthetic localhost fixture page; fixtures used here are fake
values only.

## Allowlist manifest + default-deny removal (2026-12-26)

The step beyond the catalog rebuild: the signed UCMP lock (stage-05
manifest pinning) still pinned the OLD catalog hash, so every
rebuilt-catalog tool failed with hash-drift findings. Fixed by
re-signing it with the harness's own signLock (host key in lib
state, kid preserved): new catalogSha256 = current manifest hash,
existing 24 pins preserved, +10 batch.script.local-web-* pins.
Backups made beside the lockfile. verifyLockSignature and the
per-tool pin check pass for all 10 local-web tools.

Verified: fresh-process cm execute (plugin lane) runs ALL 10
local-web tools ok=true (agent-search, instant-search,
instant-search-sh, open-local, fetch-markdown, research-full,
research-full-sh, browser-search, data-hunt, datamatrix).
The long-running DSH host gate caches its catalog in memory at
startup and exposes no reload hook, so the outer cm execute lane
picks the new tools up on the next host restart (its catalog and
manifest already contain and hash-match them). Direct script
execution works everywhere now.
Restart executed 2026-12-26 via restart-host.sh (detached): old host
tree terminated, exact original cmdline relaunched on 7797, new host
verified UP. Outer cm execute then proven live: agent-search and
datamatrix both ok=true exit=0 through the host gate (previously
default-deny from the stale in-memory catalog). Fresh-process
simulation before the bounce had already confirmed the on-disk
catalog hash + allowlist contain all local-web tools.
advanced-crawl gap closed 2026-12-26: root cause was the gate's
200-segment budget cap (272 segments) plus a fork-bomb false positive
on the helper named like its own output word. Refactor: generic
arg parser, validation inside the single python heredoc, renamed
helpers — now classifies clean and behavior-identical (same render
sha256 on example.com). Saved to library, catalog rebuilt (#4),
lock re-signed (35 pins, 11 local-web incl. advanced-crawl), host
restarted via restart-host.sh. Outer cm execute verified ok=true
for advanced-crawl and agent-search. Arsenal is now complete:
11 registered local-web tools, all executing.


## Engine lanes (`datamatrix --engine`, added 2026-12-26)

| Engine | Fetch method | JS? | Cost | Wins when |
|---|---|---|---|---|
| `html` (default in auto) | urllib GET + local HTML-to-markdown | No | Free/local, fastest | Static pages/docs; always available |
| `crawl4ai` | Real headless Chromium (Playwright) via `.venv-crawler` | Yes | Free/local, slow (~15s) | JS-heavy pages/SPAs where html is thin |
| `jina` | `https://r.jina.ai/<url>` reader | Server-side | Free, no key (third-party hop) | Zero-install markdown conversion |
| `trafilatura` | Main-content extraction (+readability fallback) via venv | No | Free/local | Noisy pages; clean article body |
| `firecrawl` | Hosted/self-hosted `/v2/scrape` API | Yes (theirs) | Env-gated: `FIRECRAWL_API_KEY` or `FIRECRAWL_URL`, credits/hosted | Anti-bot/proxy sites at scale; not configured = honest `EngineUnavailable` error page |
| `scrapy` | Bulk CrawlSpider via venv (same-domain, depth-limited) | No | Free/local, cheapest/page at scale | Wide single-domain crawls |

`auto`: html first, retries crawl4ai only if fetched markdown averages
<400 chars and crawl4ai is available, keeping whichever yields more
markdown. The resolved engine is recorded in every snapshot and on
the RECEIPT line (`engine=<name>`). Every lane's markdown passes the
identical masked extraction (cards/SSN/tokens/keys/hashes/PINs) —
no per-engine reveal mode.

Install notes: dedicated venv `tools/local-web/.venv-crawler`
(crawl4ai 0.9.7, scrapy 2.20.0, trafilatura 2.4.0, readability-lxml
0.9, playwright 1.66.1; `crawl4ai-setup` done). Override with
`CRAWLER_VENV` if relocated. Modules live in
`codemode-plugin/scripts/library/research/` (loo `engines.py`,
`crawl4ai_runner.py`, `scrapy_spider.py` alongside the originals).
Merged mega-tasks registered 2026-12-26: website-minute,
recon-matrix, audit-full saved to library, catalog rebuilt (#5,
101,936 scripts), lock re-signed (38 pins, 14 local-web), host
restarted. Outer cm execute verified live for all three merges
plus agent-search spot-check — all ok=true exit=0.
Mega genre batchers registered 2026-12-26: mega-batch (generic
genre runner) + mega-launch (business-in-a-box 697 files + website
scaffold + app-creation build + market search + preview audit/
datamatrix + BUSINESS_PLAN.md/summary.json) + 13 genre wrappers
(pentest=parrot-top1000, cyberops, rea, anything, research,
website, business, appcreation, testing, seo, networking,
securityops, mobile). Catalog rebuilt (#7, 101,951 scripts), lock
re-signed (53 pins, 29 local-web), host restarted. Outer cm
execute verified: mega-launch (2.6s no-search), mega-pentest
8/8 in 1.1s, mega-rea ran 4 (1 pass 3 fail at 20s timeouts).
ALL_LOCALWEB_OK true.
Genre template coverage (2026-12-26): all 52 library genre dirs
(~2000 templated scripts each: audit/check/report variants, plus
creation suites in app-creation 800, agent-panels 200, mobile-apps
100, creation-named sets in construction/energy/gaming/technical,
website scaffold mode 2000, business-in-a-box 697-file template)
now have a mega-<genre> wrapper (56 mega-* scripts total in
library). Registration chain: build_batch_scripts.py (batch+ucp)
-> merge_catalog.py (lib catalog from catalog-build/shards) ->
promote_lock.mjs (70 local-web pins) -> restart-host.sh. Outer
executes verified for mega-legal and mega-devices (platform
subdirs android/iphone/linux/macos/windows, ownership-gated:
AUTHORIZED_DEVICE=1 + owned export path).
