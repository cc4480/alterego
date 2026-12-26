#!/usr/bin/env bash
# name: local-web-mega-securityops
# description: Mega security operations batch: run the whole security-operations library genre at once in parallel via local-web-mega-batch (safe tiers by default, per-script timeouts, one summary receipt).
# steps: delegate to local-web-mega-batch with genre security-operations, forwarding all args
# args: --limit N (0=all safe-selected), --timeout S, --parallel P, --target T, --live, --out-dir DIR
# output: results.jsonl + summary.json + RECEIPT mega-batch
# failure: nonzero only if genre unresolved or zero ran
# tier: read-only
# category: security-operations
# usage: mega-securityops.sh --limit 25 --timeout 10
# instructions: Safe tiers only by default; --live + explicit --target for authorized active runs.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
for c in "$HERE/mega-batch.sh" "$HERE/local-web-mega-batch.sh" "/home/celos/alterego/tools/local-web/merges/mega-batch.sh" "/home/celos/Desktop/unified-codemode-protocol-harness/codemode-plugin/scripts/library/local-web-mega-batch.sh"; do
  [ -f "$c" ] && { exec bash "$c" security-operations "$@"; }
done
echo "RECEIPT mega-securityops verdict=FAIL reason=mega-batch-not-found"; exit 3
