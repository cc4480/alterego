#!/usr/bin/env bash
# name: local-web-mega-research
# description: Mega research batch: run the whole research genre (2,004 scripts) at once in parallel with timeouts and one summary receipt.
# steps: delegate to local-web-mega-batch with genre research, forwarding all args
# args: --limit N (0=all safe-selected), --timeout S, --parallel P, --target T, --live, --out-dir DIR
# output: results.jsonl + summary.json + RECEIPT mega-batch
# failure: nonzero only if genre unresolved or zero ran
# tier: network-read
# category: research
# usage: mega-research.sh --limit 25 --timeout 10
# instructions: Safe tiers only by default; --live for mutating tiers.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for c in "$HERE/mega-batch.sh" "$HERE/local-web-mega-batch.sh" "/home/celos/alterego/tools/local-web/merges/mega-batch.sh" "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library/local-web-mega-batch.sh"; do
  [ -f "$c" ] && { exec bash "$c" research "$@"; }
done
echo "RECEIPT mega-research verdict=FAIL reason=mega-batch-not-found"; exit 3
