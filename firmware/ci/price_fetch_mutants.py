#!/usr/bin/env python3
"""Deliberate defects in the price fallback, each of which a test must catch.

Each mutant changes one thing in a copy of the sketch folder, then runs
price_fetch_test.cpp, price_path_test.py, price_dock_test.py and
price_radio_test.py (with the pinned core's WiFiClientSecure sources)
against the copy. A mutant counts as killed only if a test that COMPILED fails;
a mutant that does not compile is reported and not counted.

usage: price_fetch_mutants.py <sketch dir> <ArduinoJson/src> <ci dir> <work dir> <WiFiClientSecure/src>
"""
import os
import shutil
import subprocess
import sys

sketch, aj, ci, work, core = sys.argv[1:6]
cxx = os.environ.get("CXX", "c++")
H, INO = "price_fetch.h", "BitcoinChronograph.ino"
MUTANTS = [
    ("BitPay asked even when Coinbase answered", H,
     "    memcpy(out, fresh, (size_t)count * sizeof *out);\n    return PXP_COINBASE;\n",
     "    memcpy(out, fresh, (size_t)count * sizeof *out);\n"),
    ("no fallback at all", H,
     "  if (pxTry(net, PXP_BITPAY, codes, count, fresh, &a[1])) {",
     "  if (false && pxTry(net, PXP_BITPAY, codes, count, fresh, &a[1])) {"),
    ("Coinbase given BitPay's 16 KiB cap (the Dec 19 bug)", H,
     "(p == PXP_COINBASE ? PX_RATES_MAX_BYTES : PX_BITPAY_MAX_BYTES)",
     "(p == PXP_COINBASE ? PX_BITPAY_MAX_BYTES : PX_BITPAY_MAX_BYTES)"),
    ("no header room", H, "#define PX_HEADER_ROOM  4096", "#define PX_HEADER_ROOM  0"),
    ("Coinbase's transport cap still 32 KiB (the ceiling raised only in the parser)", H,
     "(p == PXP_COINBASE ? PX_RATES_MAX_BYTES : PX_BITPAY_MAX_BYTES)",
     "(p == PXP_COINBASE ? 32768 : PX_BITPAY_MAX_BYTES)"),
    ("the read takes one byte past the cap", "weather.h",
     "      if (n >= cap) return WXR_TOO_BIG;", "      if (n > cap) return WXR_TOO_BIG;"),
    ("Coinbase's buffer held until BitPay's attempt is over", H,
     "  net.release(buf);\n  return ok;",
     "  static void *held = nullptr;\n"
     "  if (p == PXP_COINBASE && !ok) { held = buf; return ok; }\n"
     "  net.release(buf);\n  if (held) { net.release(held); held = nullptr; }\n  return ok;"),
    ("no buffer for Coinbase ends the fetch (no fallback)", H,
     "  net.starting(PXP_BITPAY);", "  if (a[0].phase == PXF_ALLOC) return PXP_NONE;\n  net.starting(PXP_BITPAY);"),
    ("the radio started without a buffer", H,
     "  if (!buf) { a->phase = PXF_ALLOC; return false; }",
     "  if (!buf) { a->phase = PXF_ALLOC; size_t z = 0; char none[1]; net.get(p, none, 0, &z, a); return false; }"),
    ("budget split: TCP gets everything", H, "  uint32_t tcp = leftMs / 2;", "  uint32_t tcp = leftMs;"),
    ("budget split: handshake rounded up", H,
     "  unsigned long hs = (leftMs - tcp) / 1000;", "  unsigned long hs = (leftMs - tcp + 999) / 1000;"),
    ("framing skipped: the raw answer parsed", H,
     "    if (!wxHttpBody(buf, len, &body)) {", "    body = strstr(buf, \"\\r\\n\\r\\n\") ? strstr(buf, \"\\r\\n\\r\\n\") + 4 : buf;\n    if (false) {"),
    ("a refused BitPay answer still copied out", H,
     "  if (pxTry(net, PXP_BITPAY, codes, count, fresh, &a[1])) {\n    memcpy(out, fresh, (size_t)count * sizeof *out);",
     "  memcpy(out, fresh, (size_t)count * sizeof *out);\n  if (pxTry(net, PXP_BITPAY, codes, count, fresh, &a[1])) {"),
    ("the buffer not given back", H, "  net.release(buf);\n  return ok;", "  return ok;"),
    ("BitPay's 24H pair from Coinbase's closes", INO, "    if (sameSource)\n      pair = px24Pair(", "    if (sameSource || true)\n      pair = px24Pair("),
    ("fetchPrice keeps only USD", INO,
     "    for (int i = 0; i < NUM_CUR; i++) fxRate[i] = fresh[i];\n    *usdNow = fresh[0];\n    return prov;",
     "    fxRate[0] = fresh[0];\n    *usdNow = fresh[0];\n    return prov;"),
    ("the dock's light price is not a price (no haveData)", INO, "    haveData = true;\n    dockPriceMin = wakeMin;", "    dockPriceMin = wakeMin;"),
    ("the dock's light price stamps lastFetchMin", INO,
     "    haveData = true;\n    dockPriceMin = wakeMin;", "    haveData = true;\n    dockPriceMin = wakeMin;\n    lastFetchMin = wakeMin;"),
    ("the dock's light price observed twice", INO,
     "    applyCurrency();                               // observation",
     "    applyCurrency(); priceObserved(usdNow, prov == PXP_COINBASE);"),
    ("staleMinutes ignores the dock's stamp", INO,
     "    if (inDocked && dockPriceMin > at) at = dockPriceMin;", ""),
    ("staleMinutes keeps the dock's stamp after the unplug", INO,
     "    if (inDocked && dockPriceMin > at) at = dockPriceMin;", "    if (dockPriceMin > at) at = dockPriceMin;"),
    ("the exit keeps dockPriceMin", INO,
     "    inDocked = false;\n    dockPriceMin = 0;               // the price's age", "    inDocked = false;\n    //                              the price's age"),
    ("height faces say NO PRICE too", INO,
     "    else if (!haveData && !heightFace)", "    else if (!haveData)"),
    ("FEE and WAL back on the price's age", INO,
     "    else if (chainFace) tag[0] = 0;", "    else if (chainFace && false) tag[0] = 0;"),
    ("WAL blank but FEE on an age", INO,
     "    const bool chainFace = dispMode == M_FEES || dispMode == M_WALT;",
     "    const bool chainFace = dispMode == M_WALT;"),
    ("FEE/WAL blank even over DOCK", INO,
     "    else if (inDocked) strcpy(tag, dockNetDown ? \"DK-\" : \"DOCK\");",
     "    else if (chainFace) tag[0] = 0;\n    else if (inDocked) strcpy(tag, dockNetDown ? \"DK-\" : \"DOCK\");"),
    ("the request write unbounded again (a5d1a86)", INO,
     "          else if ((c.writeWithin(PX_ATTEMPT_MS - used), c.print(req)) != (size_t)rn)",
     "          else if (c.print(req) != (size_t)rn)"),
    ("NO PRICE outranks MKT and BSK's own tag", INO,
     "    else if (dispMode == M_FMKT || dispMode == M_FBSK) fiatTag(tag, sizeof(tag));\n    else if (chainFace)",
     "    else if (!haveData && (dispMode == M_FMKT || dispMode == M_FBSK)) strcpy(tag, \"NO PRICE\");\n    else if (dispMode == M_FMKT || dispMode == M_FBSK) fiatTag(tag, sizeof(tag));\n    else if (chainFace)"),
    ("SUP and HLV on the price's age", INO,
     "    const bool heightFace = dispMode == M_HGHT || dispMode == M_MEMP ||\n                            dispMode == M_SUPL || dispMode == M_HALV;",
     "    const bool heightFace = dispMode == M_HGHT || dispMode == M_MEMP;"),
    ("a height face with no height reads its age", INO,
     "    else if ((heightFace || capFace) && blockHeight <= 0) strcpy(tag, \"NO DATA\");",
     "    else if (capFace && blockHeight <= 0) strcpy(tag, \"NO DATA\");"),
    ("NO PRICE even with no chain data", INO, "blockHeight > 0 ? \"NO PRICE\" : \"NO DATA\"", "\"NO PRICE\""),
    ("NO PRICE outranks DOCK", INO,
     "    else if (inDocked) strcpy(tag, dockNetDown ? \"DK-\" : \"DOCK\");",
     "    else if (inDocked && haveData) strcpy(tag, dockNetDown ? \"DK-\" : \"DOCK\");"),
    ("BITPAY announced before Coinbase has failed", H,
     "  net.starting(PXP_COINBASE);\n", "  net.starting(PXP_COINBASE);\n  net.starting(PXP_BITPAY);\n"),
    ("the sync row clipped instead of the name alone", H,
     "  if (k < 0 || k > PX_SYNC_COLS || (size_t)k >= n) snprintf", "  if (k < 0) snprintf"),
    ("the sync row measured after truncation", H,
     "  if (k < 0 || k > PX_SYNC_COLS || (size_t)k >= n) snprintf", "  if (k < 0 || strlen(out) > PX_SYNC_COLS) snprintf"),
    ("CAP with neither input wrongly says NO PRICE", INO,
     "    else if (!haveData && !heightFace)",
     "    else if (capFace && !haveData) strcpy(tag, \"NO PRICE\");\n    else if (!haveData && !heightFace)"),
    ("CAP ignores the height's age", INO,
     "      if (capFace && heightStaleMinutes() > e) e = heightStaleMinutes();\n", ""),
    ("CAP accepts only an estimated height", INO,
     "    else if ((heightFace || capFace) && blockHeight <= 0) strcpy(tag, \"NO DATA\");",
     "    else if ((heightFace && blockHeight <= 0) || (capFace && estHeight() <= 0)) strcpy(tag, \"NO DATA\");"),
    ("CAP LIVE with no fetched height", INO,
     "    else if ((heightFace || capFace) && blockHeight <= 0) strcpy(tag, \"NO DATA\");",
     "    else if ((heightFace || (capFace && false)) && blockHeight <= 0) strcpy(tag, \"NO DATA\");"),
    ("PRC prints 0 again", INO, "        if (btcPrice <= 0) { strcpy(big, \"----\"); break; }\n", ""),
]


def run(cmd):
    # A test that hangs fails CI too; it must not hang the harness.
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
    return r.returncode, r.stdout


killed = notcompiled = 0
survivors = []
for i, (label, f, a, b) in enumerate(MUTANTS):
    d = os.path.join(work, "m%02d" % i)
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(sketch, os.path.join(d, "sk"))
    p = os.path.join(d, "sk", f)
    s = open(p).read()
    if s.count(a) != 1:
        print("BAD  %s: the text to change is not there once" % label)
        sys.exit(2)
    open(p, "w").write(s.replace(a, b))
    sk = os.path.join(d, "sk")
    ino = os.path.join(sk, INO)
    exe = os.path.join(d, "pft")
    rc1, out1 = run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", sk, "-I", aj,
                     os.path.join(ci, "price_fetch_test.cpp"), "-o", exe])
    results = []
    compiled = []
    if rc1 == 0:
        rc, _ = run([exe]); results.append(rc != 0); compiled.append(True)
    else:
        compiled.append(False)
    rc2, out2 = run([sys.executable, os.path.join(ci, "price_path_test.py"), ino, aj, sk, os.path.join(d, "ppt")])
    rc3, out3 = run([sys.executable, os.path.join(ci, "price_dock_test.py"), ino, sk, os.path.join(d, "pdt")])
    rc4, out4 = run([sys.executable, os.path.join(ci, "price_radio_test.py"), ino, sk, aj, core, os.path.join(d, "prt")])
    for rc, out in ((rc2, out2), (rc3, out3), (rc4, out4)):
        if "CalledProcessError" in out and "FAIL source" not in out:
            compiled.append(False)
        else:
            compiled.append(True); results.append(rc != 0)
    if any(results):
        killed += 1
        print("KILLED %s" % label)
    elif not all(compiled[1:]):                    # an .ino test did not build: proves nothing
        notcompiled += 1
        print("NO-COMPILE %s" % label)
    elif not any(compiled):
        notcompiled += 1
        print("NO-COMPILE %s" % label)
    else:
        survivors.append(label)
        print("SURVIVED %s" % label)
print("price_fetch_mutants: %d of %d killed, %d did not compile, %d survived"
      % (killed, len(MUTANTS), notcompiled, len(survivors)))
sys.exit(1 if survivors or notcompiled else 0)
