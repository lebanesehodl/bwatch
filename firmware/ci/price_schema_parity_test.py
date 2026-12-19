#!/usr/bin/env python3
"""The same bounded fixtures through the real C++ probe and live schema alarm.

Offline only. --probe is the compiled px_live_probe. This does not substitute
for either live endpoint check or for hardware resource evidence.
"""
import argparse
import json
from pathlib import Path
import subprocess
import rates_live_check as live

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--probe", required=True)
a = p.parse_args()
checks = failed = 0


def cb(token="100000", raw_extra=None, unrelated=None):
    rates = {c: "100000" for c in live.CODES}
    rates["USD"] = token
    if unrelated is not None:
        rates["OOKI"] = unrelated
    body = json.dumps({"data": {"currency": "BTC", "rates": rates}}, separators=(",", ":"))
    if raw_extra is not None:
        body = body[:-3] + ',"raw":' + raw_extra + "}}}"
    return body.encode()


def bp(token="100000", self_rate="1"):
    rows = [{"code": "BTC", "rate": "SELF"}]
    rows += [{"code": c, "rate": "RATE" if c == "USD" else 100000} for c in live.CODES]
    # Required-entry bounds do not constrain unrelated markets.
    rows.append({"code": "OOKI", "rate": 2600000000000000})
    return json.dumps({"data": rows}, separators=(",", ":")).replace('"SELF"', self_rate).replace('"RATE"', token).encode()


def check(label, provider, body, expected, alarm_expected=None):
    global checks, failed
    cap = 49152 if provider == "coinbase" else 16384
    wire = b"HTTP/1.0 200 OK\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    r = subprocess.run([a.probe, "check", provider], input=wire, capture_output=True, timeout=10)
    runtime = r.returncode == 0
    try:
        live.assess(body, cap, provider)
        alarm = True
    except live.Refused:
        alarm = False
    if alarm_expected is None:
        alarm_expected = expected
    ok = r.returncode in (0, 1) and runtime == expected and alarm == alarm_expected
    checks += 1
    if not ok:
        failed += 1
    print(f"{'PASS' if ok else 'FAIL'} {label}: runtime={runtime} (exit {r.returncode}), checker={alarm}")


rate31 = "100000." + "0" * 24
rate32 = rate31 + "0"
rate64 = "100000." + "0" * 57
check("Coinbase 31", "coinbase", cb(rate31), True)
check("Coinbase 32 now supported", "coinbase", cb(rate32), True)
check("Coinbase 64", "coinbase", cb(rate64), True)
check("Coinbase 65 refused", "coinbase", cb(rate64 + "0"), False)
for suffix in ("oops", "e8", "e400", "\u0000", "+1"):
    check("Coinbase suffix beyond31 " + repr(suffix), "coinbase", cb(rate31 + suffix), False)
check("Coinbase float32 underflow", "coinbase", cb("1e-100"), False)
check("Coinbase binary64 ceiling rounding", "coinbase", cb("999999999999.999999999"), False)
check("Coinbase just under ceiling", "coinbase", cb("999999999999"), True)
check("Coinbase unrelated long string", "coinbase", cb(unrelated="2" * 100), True)
check("general raw token 31", "coinbase", cb(raw_extra=rate31), True)
check("general raw token 32 remains refused", "coinbase", cb(raw_extra=rate32), False)
check("BitPay 31", "bitpay", bp(rate31), True)
check("BitPay 32 remains refused", "bitpay", bp(rate32), False)
check("BitPay quoted numeric rate refused", "bitpay", bp('"100000"'), False)
check("BitPay self31", "bitpay", bp(self_rate="1." + "0" * 29), True)
check("BitPay self32 remains refused", "bitpay", bp(self_rate="1." + "0" * 30), False)
observed = (Path(__file__).parent / "fixtures" / "coinbase-required-high-precision.json").read_bytes()
check("observed high-precision required strings", "coinbase", observed, True)
for size in (27547, 28242, 40959, 40960, 49152, 49153):
    # This is an explicit whitespace-padded boundary fixture, not a capture.
    body = observed + b" " * (size - len(observed))
    check(f"Coinbase body/alarm boundary {size}", "coinbase", body,
          size <= 49152, size < 40960)
check("BitPay own body boundary", "bitpay", bp() + b" " * (16385 - len(bp())), False)
print(f"price_schema_parity_test: {checks} checks, {failed} failed (offline)")
raise SystemExit(1 if failed else 0)
