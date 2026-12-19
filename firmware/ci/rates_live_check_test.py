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

cap = 32768
check(live.assess(padded(22000), cap).startswith("OK:"), "real-size accepted")
check(live.assess(padded(28671), cap).startswith("OK:"), "one byte under alarm")
for size in (28672, 30000, 32768):
    refuse(lambda: live.assess(padded(size), cap), "HEADROOM_LOW:")
refuse(lambda: live.assess(padded(32769), cap), "CAP_EXCEEDED:")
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
print(f"rates_live_check_test: {checks} checks passed (offline)")
