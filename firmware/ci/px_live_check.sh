#!/usr/bin/env bash
# The watch's two price requests, live: the exact bytes PxRadio sends
# (HTTP/1.0, identity, close), to each provider, answered and taken by the
# watch's own cap, framing and snapshot parser (px_live_probe check), all
# twenty currencies. The size alarms (Coinbase 28 KiB, BitPay 12 KiB) are
# rates_live_check.py's alone; this checks that the watch's own request is
# answered in a shape the watch takes.
# The watch takes an answer only when the server closes within its deadline
# (wxReadAll), so here too: openssl must end on its own, before PX_TIMEOUT
# (30 s). A connection that is cut by the timeout fails, however complete
# the bytes it left look. A server that closes without TLS close_notify is
# accepted, as the watch accepts it (-ignore_unexpected_eof, OpenSSL 3).
# Verified here against the system roots; the watch does not verify (see
# price_fetch.h). A host that gives nothing at all is skipped, unless
# PX_LIVE_REQUIRED is set (CI): then it is a failure, never a pass.
#
#   PX_PROBE=<px_live_probe> firmware/ci/px_live_check.sh
set -euo pipefail
probe="${PX_PROBE:?build px_live_probe.cpp and point PX_PROBE at it}"
wait_s="${PX_TIMEOUT:-30}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
eof=()
if openssl s_client -help 2>&1 | grep -q -- -ignore_unexpected_eof; then eof=(-ignore_unexpected_eof); fi
fail=0
for p in coinbase bitpay; do
  case "$p" in coinbase) host=api.coinbase.com ;; bitpay) host=bitpay.com ;; esac
  resp="$tmp/$p.resp"      # a file, not a variable: every byte, as sent
  st=0
  "$probe" request "$p" | timeout "$wait_s" openssl s_client -quiet "${eof[@]}" -connect "$host:443" \
    -servername "$host" -verify_hostname "$host" -verify_return_error > "$resp" 2>"$tmp/$p.err" || st=$?
  if [ ! -s "$resp" ] && [ "$st" -ne 124 ]; then
    if [ -n "${PX_LIVE_REQUIRED:-}" ]; then
      echo "px_live_check: FAIL, $host gave nothing (exit $st: unreachable, or refused the request)" >&2
      head -3 "$tmp/$p.err" >&2 || true
      fail=1; continue
    fi
    echo "px_live_check: SKIPPED $host, unreachable from here (exit $st)"
    continue
  fi
  if [ "$st" -eq 124 ]; then
    echo "px_live_check: FAIL, $host did not close within ${wait_s} s ($(wc -c < "$resp") bytes): the watch would time out" >&2
    fail=1; continue
  fi
  if [ "$st" -ne 0 ]; then
    echo "px_live_check: FAIL, $host: openssl exit $st after $(wc -c < "$resp") bytes" >&2
    head -3 "$tmp/$p.err" >&2 || true
    fail=1; continue
  fi
  if ! line="$("$probe" check "$p" < "$resp")"; then
    echo "$line" >&2
    echo "px_live_check: FAIL, the watch's $p request or its answer handling, live" >&2
    fail=1; continue
  fi
  echo "$line"
done
exit "$fail"
