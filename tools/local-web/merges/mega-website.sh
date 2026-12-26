#!/usr/bin/env bash
# name: local-web-mega-website
# description: Mega website batch: run the whole website genre (2,000 template scripts scaffold|scaffold-check variants) at once in parallel with timeouts and one summary receipt. Defaults target to a small temp dir so checks stay fast.
# steps: delegate to local-web-mega-batch with genre website, target default /tmp, forwarding args
# args: --limit N (0=all safe-selected), --timeout S (default 20), --parallel P, --target DIR (default /tmp), --live, --out-dir DIR
# output: results.jsonl + summary.json + RECEIPT mega-batch
# failure: nonzero only if genre unresolved or zero ran
# tier: mutating
# category: website
# usage: mega-website.sh --limit 50
# instructions: Check mode is the scripts' default; scaffold-capable scripts are skipped unless --live.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
HAS_T=0; for a in "$@"; do case "$a" in --target*) HAS_T=1;; esac; done
ARGS=(); [ "$HAS_T" = 0 ] && ARGS+=(--target /tmp --timeout 20)
for c in "$HERE/mega-batch.sh" "$HERE/local-web-mega-batch.sh" "/home/celos/alterego/tools/local-web/merges/mega-batch.sh" "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library/local-web-mega-batch.sh"; do
  [ -f "$c" ] && { exec bash "$c" website "${ARGS[@]}" "$@"; }
done
echo "RECEIPT mega-website verdict=FAIL reason=mega-batch-not-found"; exit 3
