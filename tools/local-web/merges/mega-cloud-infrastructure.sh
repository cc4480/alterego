#!/usr/bin/env bash
# name: local-web-mega-cloud-infrastructure
# description: Mega cloud-infrastructure batch: run the whole cloud-infrastructure library genre at once in parallel via local-web-mega-batch (safe tiers by default, per-script timeouts, one summary receipt).
# steps: delegate to local-web-mega-batch with genre cloud-infrastructure, forwarding all args
# args: --limit N (default 100 tasks, 0=all safe-selected), --timeout S, --parallel P, --target T, --live, --out-dir DIR
# output: results.jsonl + summary.json + RECEIPT mega-batch
# failure: nonzero only if genre unresolved or zero ran
# tier: read-only
# category: cloud-infrastructure
# usage: mega-cloud-infrastructure.sh --limit 25 --timeout 10
# instructions: Safe tiers only by default; --live + explicit --target for authorized active runs.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for c in "$HERE/mega-batch.sh" "$HERE/local-web-mega-batch.sh" "/home/celos/alterego/tools/local-web/merges/mega-batch.sh" "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library/local-web-mega-batch.sh"; do
  [ -f "$c" ] && { exec bash "$c" cloud-infrastructure "$@"; }
done
echo "RECEIPT mega-cloud-infrastructure verdict=FAIL reason=mega-batch-not-found"; exit 3
