#!/usr/bin/env bash
# The watch's two price requests, live: the exact bytes PxRadio sends
# (HTTP/1.0, identity, close), to each provider, answered and taken by the
# watch's own cap, framing and snapshot parser (px_live_probe check), all
# twenty currencies. The size alarms (Coinbase 28 KiB, BitPay 12 KiB) are
# rates_live_check.py's alone; this checks that the watch's own request is
# answered in a shape the watch takes.
# Verified here against the system roots; the watch does not verify (see
# price_fetch.h). A host that can't be reached is skipped, unless
# PX_LIVE_REQUIRED is set (CI): then it is a failure, never a pass.
#
#   PX_PROBE=<px_live_probe> firmware/ci/px_live_check.sh
set -euo pipefail
probe="${PX_PROBE:?build px_live_probe.cpp and point PX_PROBE at it}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fail=0
for p in coinbase bitpay; do
  case "$p" in coinbase) host=api.coinbase.com ;; bitpay) host=bitpay.com ;; esac
  resp="$tmp/$p.resp"      # a file, not a variable: every byte, as sent
  "$probe" request "$p" | timeout 30 openssl s_client -quiet -connect "$host:443" \
    -servername "$host" -verify_hostname "$host" -verify_return_error > "$resp" 2>/dev/null || true
  if [ ! -s "$resp" ]; then
    if [ -n "${PX_LIVE_REQUIRED:-}" ]; then
      echo "px_live_check: FAIL, $host gave nothing (unreachable, or refused the request)" >&2
      fail=1; continue
    fi
    echo "px_live_check: SKIPPED $host, unreachable from here"
    continue
  fi
  if ! line="$("$probe" check "$p" < "$resp")"; then
    echo "$line" >&2
    echo "px_live_check: FAIL, the watch's $p request or its answer handling, live" >&2
    fail=1; continue
  fi
  echo "$line"
done
exit "$fail"
