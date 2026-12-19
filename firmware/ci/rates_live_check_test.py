#!/usr/bin/env python3
"""Offline tests of the live alarm; never substitutes for the network CI step."""
import json
from pathlib import Path
import subprocess
from unittest.mock import patch
import rates_live_check as live

checks = 0

def check(ok, label):
    global checks
    checks += 1
    if not ok:
        raise AssertionError(label)


def refuse(call, prefix):
    try:
        call()
    except live.Refused as exc:
        check(str(exc).startswith(prefix), f"expected {prefix}, got {exc}")
        return
    raise AssertionError("accepted: " + prefix)


def padded(size):
    doc = {"data": {"currency": "BTC", "rates": {c: "100000.00" for c in live.CODES}}}
    body = json.dumps(doc).encode()
    return body + b" " * (size - len(body))

cap = 49152
check(live.COINBASE_ALARM_BYTES == 40960, "Coinbase alarm is explicit 40 KiB, not 7/8 of cap")
check(live.assess(padded(22000), cap).startswith("OK:"), "earlier real-size accepted")
check(live.assess(padded(28242), cap).startswith("OK:"), "current real-size below alarm")
check(live.assess(padded(40959), cap).startswith("OK:"), "one byte under 40 KiB alarm")
for size in (40960, 43008, 49152):
    refuse(lambda: live.assess(padded(size), cap), "HEADROOM_LOW:")
refuse(lambda: live.assess(padded(49153), cap), "CAP_EXCEEDED:")
observed = (Path(__file__).parent / "fixtures" / "coinbase-required-high-precision.json").read_bytes()
observed_rates = json.loads(observed)["data"]["rates"]
check(sum(len(v) > 31 for v in observed_rates.values()) == 12, "fixture keeps 12 observed long rates")
check(live.assess(observed, cap).startswith("OK:"), "observed high-precision required rates")
# Constructed, not captured: observed required strings plus unrelated assets.
for size in (27547, 28242, 40959, 40960):
    doc = json.loads(observed)
    i = 0
    while True:
        raw = json.dumps(doc, separators=(",", ":")).encode()
        if len(raw) + 32 > size:
            break
        doc["data"]["rates"][f"H{i:04d}"] = "1234567.123456789012"
        i += 1
    check(len(raw) <= size, "constructed high-precision fixture fits target")
    raw += b" " * (size - len(raw))
    if size < 40960:
        check(live.assess(raw, cap).startswith("OK:"), "constructed full-size long rates accepted")
    else:
        refuse(lambda: live.assess(raw, cap), "HEADROOM_LOW:")
for body in (b"", b"{}", b"[]", b"null", b"{", padded(1000) + b"{}",
             padded(1000).replace(b'"BTC"', b'"USD"'),
             padded(1000).replace(b'"USD": "100000.00"', b'"USD": 100000'),
             padded(1000).replace(b'"USD": "100000.00"', b'"USD": "NaN"'),
             padded(1000).replace(b'"USD": "100000.00"', b'"USD": "1e12"'),
             padded(1000).replace(b'"USD": "100000.00"', b'"USD": "0"'),
             padded(1000).replace(b'"USD": "100000.00"', b'"USD": "1", "USD": "2"')):
    refuse(lambda: live.assess(body, cap), "BODY_INVALID:")
for code, prefix in ((6,"FETCH_FAILED:"), (28,"FETCH_FAILED:"), (63,"CAP_EXCEEDED:")):
    with patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],code,b"000",b"")):
        refuse(lambda: live.fetch(cap), prefix)
for status in (b"301", b"429", b"503"):
    with patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],0,status,b"")):
        refuse(lambda: live.fetch(cap), "HTTP_STATUS:")
with patch.object(subprocess,"run",side_effect=subprocess.TimeoutExpired([],22)):
    refuse(lambda: live.fetch(cap), "FETCH_FAILED:")

def returned(command, **kwargs):
    check("--max-time" in command and command[command.index("--max-time")+1]=="20", "total timeout")
    check("--max-filesize" in command and command[command.index("--max-filesize")+1]==str(cap), "cap before read")
    check("-L" not in command and "--location" not in command and "-k" not in command and "--insecure" not in command,
          "no redirects or weakened certificate checks")
    Path(command[command.index("--output")+1]).write_bytes(padded(22000))
    return subprocess.CompletedProcess(command,0,b"200",b"")
with patch.object(subprocess,"run",side_effect=returned):
    check(live.assess(live.fetch(cap),cap).startswith("OK:"), "fetch and assess success")
def bitpay(size=11000):
    entries=[{"code":"BTC","rate":1}]+[{"code":c,"rate":100000.0} for c in live.CODES]
    # Unrelated large-denomination numbers are not subject to fiat bounds.
    entries.append({"code":"OOKI","rate":2600000000000000})
    raw=json.dumps({"data":entries}).encode()
    return raw+b" "*(size-len(raw))

check(live.assess(bitpay(),16384,"bitpay").startswith("OK:"),"BitPay measured-size response")
check(live.assess(bitpay(12287),16384,"bitpay").startswith("OK:"),"BitPay under 12 KiB alarm")
for size in (12288,16384):
    refuse(lambda:live.assess(bitpay(size),16384,"bitpay"),"HEADROOM_LOW:")
refuse(lambda:live.assess(bitpay(16385),16384,"bitpay"),"CAP_EXCEEDED:")
for source,target in ((b'"BTC", "rate": 1',b'"BTC", "rate": 2'),
                      (b'"BTC", "rate": 1',b'"BTC", "rate": "1"'),
                      (b'"BTC", "rate": 1',b'"BTC", "rate": true'),
                      (b'"USD", "rate": 100000.0',b'"USD", "rate": "100000.0"'),
                      (b'"USD", "rate": 100000.0',b'"USD", "rate": 0'),
                      (b'"USD", "rate": 100000.0',b'"USD", "rate": 1000000000000'),
                      (b'"USD"',b'"ZZZ"'),(b'"EUR"',b'"USD"')):
    body=bitpay();check(source in body,"BitPay mutation hook")
    refuse(lambda:live.assess(body.replace(source,target),16384,"bitpay"),"BODY_INVALID:")
refuse(lambda:live.assess(padded(1000),16384,"bitpay"),"BODY_INVALID:")
with patch.object(subprocess,"run",return_value=subprocess.CompletedProcess([],63,b"200",b"")):
    refuse(lambda:live.fetch(16384,"bitpay"),"CAP_EXCEEDED:")
# The alarm must preserve the lexical limit used by pxJsonNumber(), not
# normalize long JSON numbers through Decimal/int before checking it.
rate31="100000."+"0"*24
rate32=rate31+"0"
self31="1."+"0"*29
self32=self31+"0"
check(len(rate31)==31 and len(rate32)==32 and len(self31)==31 and len(self32)==32,
      "exact numeric token boundary fixtures")
for provider,ceiling in (("coinbase",49152),("bitpay",16384)):
    def body_with(token):
        if provider=="coinbase":
            return padded(1000).replace(b'"USD": "100000.00"',
                                       ('"USD": '+json.dumps(token)).encode())
        return bitpay().replace(b'"USD", "rate": 100000.0',
                                ('"USD", "rate": '+token).encode())
    check(live.assess(body_with(rate31),ceiling,provider).startswith("OK:"),
          provider+" accepts exactly 31 numeric characters")
    if provider == "coinbase":
        rate64 = "100000." + "0" * 57
        check(len(rate64) == 64, "64 decoded-character fixture")
        check(live.assess(body_with(rate32),ceiling,provider).startswith("OK:"), "Coinbase 32 now supported")
        check(live.assess(body_with(rate64),ceiling,provider).startswith("OK:"), "Coinbase exactly 64 accepted")
        refuse(lambda:live.assess(body_with(rate64+"0"),ceiling,provider),"BODY_INVALID:")
        for suffix in ("oops", "e8", "e400", "\u0000", "+1"):
            refuse(lambda:live.assess(body_with(rate31+suffix),ceiling,provider),"BODY_INVALID:")
    else:
        refuse(lambda:live.assess(body_with(rate32),ceiling,provider),"BODY_INVALID:")
    refuse(lambda:live.assess(body_with("1e-100"),ceiling,provider),"BODY_INVALID:")
    # strtod rounds this to the excluded 1e12 boundary, despite an exact
    # decimal comparison saying it is smaller. Firmware judges binary64.
    refuse(lambda:live.assess(body_with("999999999999.999999999"),ceiling,provider),"BODY_INVALID:")
    check(live.assess(body_with("999999999999"),ceiling,provider).startswith("OK:"),
          provider+" keeps valid value just under bound")
for token,ok in ((self31,True),(self32,False)):
    body=bitpay().replace(b'"BTC", "rate": 1}',('"BTC", "rate": '+token+'}').encode())
    if ok:
        check(live.assess(body,16384,"bitpay").startswith("OK:"),"31-character BTC self-rate accepted")
    else:
        refuse(lambda:live.assess(body,16384,"bitpay"),"BODY_INVALID:")
# Required-entry limits must not reject long unrelated Coinbase strings.
unknown=padded(1000).replace(b'"USD": "100000.00"',
                          b'"USD": "100000.00", "OOKI": "2600000000000000.123456789012345678"')
check(live.assess(unknown,49152).startswith("OK:"),"unrelated long Coinbase string preserved")
# json.loads decodes escapes before Coinbase's string-number length check,
# matching the firmware rather than imposing a raw JSON-string length cap.
escaped=padded(1000).replace(b'"USD": "100000.00"',
                          b'"USD": "1\\u0030\\u0030\\u0030\\u0030\\u0030"')
check(live.assess(escaped,49152).startswith("OK:"),"decoded Coinbase string length")
escaped64=padded(1000).replace(b'"USD": "100000.00"',
                           b'"USD": "100000.' + b'\\u0030'*57 + b'"')
check(live.assess(escaped64,49152).startswith("OK:"), "Coinbase 64 decoded characters with escapes")
# Raw JSON tokens (even unrelated ones) keep pxJsonStrict's 31-character
# grammar bound, rather than inheriting the Coinbase string specialization.
raw31=padded(1000).replace(b'"USD": "100000.00"', b'"USD": "100000.00", "raw": '+rate31.encode())
raw32=padded(1000).replace(b'"USD": "100000.00"', b'"USD": "100000.00", "raw": '+rate32.encode())
check(live.assess(raw31,49152).startswith("OK:"), "31-character raw token remains accepted")
refuse(lambda:live.assess(raw32,49152),"BODY_INVALID:")
with patch.object(live, "COINBASE_RATE_MAX_CHARS", 31):
    refuse(lambda:live.assess(observed,49152),"BODY_INVALID:")
print(f"rates_live_check_test: {checks} checks passed (offline)")
