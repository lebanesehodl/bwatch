#!/usr/bin/env python3
"""Required live Coinbase shape/size alarm, not an availability guarantee.

Coinbase's 48 KiB ceiling has an explicit 40 KiB alarm; BitPay's separate
16 KiB ceiling retains its 12 KiB alarm. A response at or above its alarm fails CI before
it reaches the wrist's cap. Fetch/status,
size and schema failures are distinct. No network failure is silently skipped.
All responses remain untrusted. curl keeps certificate verification enabled,
does not follow redirects, limits the whole request to 20 seconds, and refuses
over-ceiling bodies before this process reads them. No response body is logged.

Run without arguments for the live check. --fixture is explicitly offline and
is for deterministic tests only; the workflow always runs the live default.
"""
import argparse
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import tempfile

URLS = {
    "coinbase": "https://api.coinbase.com/v2/exchange-rates?currency=BTC",
    "bitpay": "https://bitpay.com/rates/BTC",
}
CODES = "USD EUR CAD JPY GBP CHF AUD CNY HKD SGD INR KRW BRL MXN ARS TRY ZAR NGN AED LBP".split()
COINBASE_ALARM_BYTES = 40960  # intentionally NOT 7/8 of the 48 KiB ceiling
COINBASE_RATE_MAX_CHARS = 64


class Refused(Exception):
    pass


def firmware_number(token, max_chars=31):
    """Same grammar/conversion, with 64 only for Coinbase decoded rate strings."""
    if max_chars not in (31, COINBASE_RATE_MAX_CHARS):
        raise ValueError("unsupported numeric limit")
    if not 1 <= len(token) <= max_chars or not re.fullmatch(
            r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", token):
        raise ValueError("not a bounded JSON number")
    value = float(token)
    if not math.isfinite(value) or abs(value) > 1e300:
        raise ValueError("not a finite firmware number")
    return value


class JsonNumber:
    """Keep the original numeric lexeme; JSON strings remain plain str.

    pxJsonStrict applies pxJsonNumber to raw numeric tokens throughout the
    document. Unknown Coinbase *strings* are not converted or length-limited.
    Required fiat bounds are separate and do not constrain unrelated assets.
    """
    def __init__(self, token):
        self.token = token
        self.value = firmware_number(token)


def assess(raw, cap, provider="coinbase"):
    if len(raw) > cap:
        raise Refused(f"CAP_EXCEEDED: {len(raw)} bytes > {cap}")
    alarm = COINBASE_ALARM_BYTES if provider == "coinbase" else cap * 3 // 4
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
                         parse_constant=no_constant, parse_float=JsonNumber,
                         parse_int=JsonNumber)
        data = doc["data"]
        if provider == "coinbase":
            if data["currency"] != "BTC" or not isinstance(data["rates"], dict):
                raise ValueError("wrong denomination/rates type")
            rates = data["rates"]
        else:
            if not isinstance(data, list):
                raise ValueError("not a rates array")
            rates = {}
            for entry in data:
                code = entry["code"]
                if not isinstance(code, str):
                    raise ValueError("not a code")
                if code not in CODES and code != "BTC":
                    continue
                if code in rates:
                    raise ValueError("duplicate required code")
                rates[code] = entry["rate"]
            if not isinstance(rates["BTC"], JsonNumber) or rates["BTC"].value != 1:
                raise ValueError("not numeric BTC=1")
        for code in CODES:
            rate = rates[code]
            if provider == "coinbase":
                if not isinstance(rate, str):
                    raise ValueError("not a string number")
                value = firmware_number(rate, COINBASE_RATE_MAX_CHARS)
            else:
                if not isinstance(rate, JsonNumber):
                    raise ValueError("not a JSON number")
                value = rate.value
            if not 0 < value < 1e12:
                raise ValueError("unusable required rate")
            # pxSnapRate rechecks after narrowing to the watch's float. A
            # positive binary64 rate that underflows there is still missing.
            narrowed = struct.unpack("f", struct.pack("f", value))[0]
            if not 0 < narrowed < 1e12:
                raise ValueError("unusable narrowed rate")
    except (ValueError, KeyError, TypeError, OverflowError):
        raise Refused(f"BODY_INVALID: expected a whole {provider} BTC-rates answer with all20 usable rates") from None
    return f"OK: bytes={len(raw)} rates={len(rates)} required=20 alarm={alarm} cap={cap}"


def fetch(cap, provider="coinbase"):
    with tempfile.TemporaryDirectory(prefix="bwatch-rates-") as d:
        body = Path(d) / "rates.json"
        command = ["curl", "--silent", "--show-error", "--proto", "=https",
                   "--connect-timeout", "5", "--max-time", "20",
                   "--max-filesize", str(cap), "--header", "Accept-Encoding: identity",
                   "--output", str(body), "--write-out", "%{http_code}", URLS[provider]]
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
    p.add_argument("--provider", choices=tuple(URLS), default="coinbase")
    args = p.parse_args()
    name, macro = (("price_input.h", "PX_RATES_MAX_BYTES") if args.provider == "coinbase"
                   else ("price_snapshot.h", "PX_BITPAY_MAX_BYTES"))
    header = Path(__file__).parent.parent / "BitcoinChronograph" / name
    cap = int(re.search(r"^#define " + macro + r"\s+(\d+)", header.read_text(), re.M)[1])
    try:
        if args.fixture:
            with args.fixture.open("rb") as f:
                raw = f.read(cap + 1)
            prefix = "OFFLINE fixture: "
        else:
            raw = fetch(cap, args.provider)
            prefix = "LIVE " + args.provider + ": "
        print(prefix + assess(raw, cap, args.provider))
        return 0
    except (Refused, OSError) as exc:
        print(f"rates_live_check: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
