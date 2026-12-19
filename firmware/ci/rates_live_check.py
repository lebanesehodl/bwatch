#!/usr/bin/env python3
"""Required live Coinbase shape/size alarm, not an availability guarantee.

The 32 KiB firmware ceiling has a 28 KiB (7/8 ceiling) alarm. A response at
or above the alarm fails CI before it reaches the wrist's cap. Fetch/status,
size and schema failures are distinct. No network failure is silently skipped.
All responses remain untrusted. curl keeps certificate verification enabled,
does not follow redirects, limits the whole request to 20 seconds, and refuses
over-ceiling bodies before this process reads them. No response body is logged.

Run without arguments for the live check. --fixture is explicitly offline and
is for deterministic tests only; the workflow always runs the live default.
"""
import argparse
import decimal
import json
from pathlib import Path
import re
import subprocess
import tempfile

URL = "https://api.coinbase.com/v2/exchange-rates?currency=BTC"
CODES = "USD EUR CAD JPY GBP CHF AUD CNY HKD SGD INR KRW BRL MXN ARS TRY ZAR NGN AED LBP".split()


class Refused(Exception):
    pass


def assess(raw, cap):
    if len(raw) > cap:
        raise Refused(f"CAP_EXCEEDED: {len(raw)} bytes > {cap}")
    alarm = cap * 7 // 8
    if len(raw) >= alarm:
        raise Refused(f"HEADROOM_LOW: {len(raw)} bytes >= alarm {alarm} (cap {cap})")
    try:
        def unique(pairs):
            obj = {}
            for k, v in pairs:
                if k in obj:
                    raise ValueError("duplicate key")
                obj[k] = v
            return obj
        def no_constant(_):
            raise ValueError("non-JSON constant")
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_constant=no_constant)
        data = doc["data"]
        if data["currency"] != "BTC" or not isinstance(data["rates"], dict):
            raise ValueError("wrong denomination/rates type")
        rates = data["rates"]
        for code in CODES:
            text = rates[code]
            if not isinstance(text, str) or not re.fullmatch(
                    r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", text):
                raise ValueError("not a string number")
            value = decimal.Decimal(text)
            if not value.is_finite() or not 0 < value < decimal.Decimal("1e12"):
                raise ValueError("unusable required rate")
    except (ValueError, KeyError, TypeError, decimal.InvalidOperation):
        raise Refused("BODY_INVALID: expected a whole BTC-rates answer with all20 usable string rates") from None
    return f"OK: bytes={len(raw)} rates={len(rates)} required=20 alarm={alarm} cap={cap}"


def fetch(cap):
    with tempfile.TemporaryDirectory(prefix="bwatch-rates-") as d:
        body = Path(d) / "rates.json"
        command = ["curl", "--silent", "--show-error", "--proto", "=https",
                   "--connect-timeout", "5", "--max-time", "20",
                   "--max-filesize", str(cap), "--header", "Accept-Encoding: identity",
                   "--output", str(body), "--write-out", "%{http_code}", URL]
        try:
            r = subprocess.run(command, capture_output=True, timeout=22, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise Refused("FETCH_FAILED: curl unavailable or request deadline exceeded") from None
        if r.returncode == 63:
            raise Refused(f"CAP_EXCEEDED: curl refused a response larger than {cap} bytes")
        if r.returncode:
            raise Refused(f"FETCH_FAILED: curl exit {r.returncode} (DNS/connect/TLS/read)")
        status = r.stdout.decode("ascii", errors="replace").strip()
        if status != "200":
            raise Refused(f"HTTP_STATUS: expected 200, got {status}")
        with body.open("rb") as f:
            return f.read(cap + 1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fixture", type=Path, help="OFFLINE fixture; never a live check")
    args = p.parse_args()
    header = Path(__file__).parent.parent / "BitcoinChronograph" / "price_input.h"
    cap = int(re.search(r"^#define PX_RATES_MAX_BYTES\s+(\d+)", header.read_text(), re.M)[1])
    try:
        if args.fixture:
            with args.fixture.open("rb") as f:
                raw = f.read(cap + 1)
            prefix = "OFFLINE fixture: "
        else:
            raw = fetch(cap)
            prefix = "LIVE Coinbase: "
        print(prefix + assess(raw, cap))
        return 0
    except (Refused, OSError) as exc:
        print(f"rates_live_check: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
