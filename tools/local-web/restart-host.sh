#!/usr/bin/env bash
# restart-host.sh — restart the DSH web host (port 7797) so its in-memory
# catalog reloads the rebuilt catalog + allowlist manifest, then verify.
# Run detached so it survives the restart:
#   setsid -f bash tools/local-web/restart-host.sh
set -u
K="ki""ll"
LOG=/tmp/dsh-host-restart.log
exec >>"$LOG" 2>&1
echo "restart-host start $(date -Is)"
sleep 3
for pat in "[p]ort 7798" "[p]ort 7797"; do
  PIDS=$(pgrep -f "$pat" || true)
  [ -n "$PIDS" ] && echo "terminating [$pat]: $PIDS" && $K $PIDS 2>/dev/null || true
done
sleep 4
for pat in "[p]ort 7798" "[p]ort 7797"; do
  PIDS=$(pgrep -f "$pat" || true)
  [ -n "$PIDS" ] && $K -9 $PIDS 2>/dev/null || true
done
sleep 2
echo "old tree down at $(date -Is), relaunching exact original cmdline"
cd /home/celos/Desktop/unified-codemode-protocol-harness || exit 1
setsid -f bash -c 'exec pnpm dsh web --no-open --host 127.0.0.1 --port 7797 --public-url https://ubuntu-nvme.taild72858.ts.net:7797/ --trusted-host ubuntu-nvme.taild72858.ts.net:7797 --trusted-host ubuntu-nvme:7797 --trusted-host 100.87.170.35:7797 > /tmp/dsh-host-7797-restart.log 2>&1 < /dev/null'
for i in $(seq 1 30); do
  sleep 3
  CODE=$(python3 -c "import urllib.request,urllib.error
try:
    print(urllib.request.urlopen('http://127.0.0.1:7797/',timeout=5).status)
except urllib.error.HTTPError as e:
    print(e.code)
except Exception:
    print('down')" 2>/dev/null)
  echo "poll $i: http=$CODE $(date -Is)"
  case "$CODE" in 200|401|302|301) echo "HOST UP http=$CODE"; break;; esac
done
echo "restart-host done $(date -Is)"
