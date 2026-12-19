#!/usr/bin/env bash
# px_live_check.sh against a fake openssl, offline: what it must take and
# what it must refuse.
#   - both servers answer whole and close: pass;
#   - a whole-looking answer whose connection never closes (cut by the
#     timeout): FAIL, as the watch would time out (Lead, Dec 19);
#   - openssl exits non-zero after a whole-looking answer: FAIL;
#   - nothing at all: skipped, or FAIL when PX_LIVE_REQUIRED is set;
#   - a closed answer the watch refuses: FAIL.
#   PX_PROBE=<px_live_probe> firmware/ci/px_live_check_test.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
probe="${PX_PROBE:?build px_live_probe.cpp and point PX_PROBE at it}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
python3 - "$tmp" <<'EOF'
import sys
d = sys.argv[1]
codes = ["USD","EUR","CAD","JPY","GBP","CHF","AUD","CNY","HKD","SGD","INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"]
cb = '{"data":{"currency":"BTC","rates":{' + ",".join('"%s":"%d.5"' % (c, 1000 + i) for i, c in enumerate(codes)) + "}}}"
bp = '{"data":[{"code":"BTC","name":"Bitcoin","rate":1}' + "".join(',{"code":"%s","name":"x","rate":%d.25}' % (c, 2000 + i) for i, c in enumerate(codes)) + "]}"
def http(b): return "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(b), b)
open(d + "/api.coinbase.com", "w").write(http(cb))
open(d + "/bitpay.com", "w").write(http(bp))
open(d + "/bad", "w").write(http('{"data":{"currency":"USD","rates":{}}}'))
EOF
mkdir -p "$tmp/bin"
cat > "$tmp/bin/openssl" <<'EOF'
#!/usr/bin/env bash
# fake: FAKE_MODE close | hang | fail | none; answers the -connect host's file
if [ "${1:-}" = s_client ] && [ "${2:-}" = -help ]; then echo " -ignore_unexpected_eof"; exit 0; fi
host=""
while [ $# -gt 0 ]; do [ "$1" = -connect ] && host="${2%%:*}"; shift; done
cat > /dev/null
f="$FAKE_DIR/${FAKE_FILE:-$host}"
case "$FAKE_MODE" in
  close) cat "$f"; exit 0 ;;
  hang)  cat "$f"; sleep 30 ;;
  fail)  cat "$f"; exit 1 ;;
  none)  exit 1 ;;
esac
EOF
chmod +x "$tmp/bin/openssl"
checks=0; failed=0
expect() {   # expect <want rc> <label> <env...>
  local want="$1" label="$2"; shift 2
  local rc=0
  env PATH="$tmp/bin:$PATH" FAKE_DIR="$tmp" PX_PROBE="$probe" PX_TIMEOUT=2 "$@" \
    "$here/px_live_check.sh" > "$tmp/out" 2>&1 || rc=$?
  checks=$((checks + 1))
  if [ "$rc" -eq "$want" ]; then echo "PASS $label"; else
    echo "FAIL $label (exit $rc, wanted $want)"; sed 's/^/  | /' "$tmp/out"; failed=$((failed + 1)); fi
}
expect 0 "both answer whole and close: taken" FAKE_MODE=close
expect 1 "a whole-looking answer that never closes: refused, the watch would time out" FAKE_MODE=hang
expect 1 "openssl fails after a whole-looking answer: refused" FAKE_MODE=fail
expect 0 "nothing at all, not required: skipped" FAKE_MODE=none
expect 1 "nothing at all, required (CI): refused" FAKE_MODE=none PX_LIVE_REQUIRED=1
expect 1 "a closed answer the watch refuses: refused" FAKE_MODE=close FAKE_FILE=bad
echo "px_live_check_test: $checks checks, $failed failed"
[ "$failed" -eq 0 ]
