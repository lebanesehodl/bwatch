#!/usr/bin/env python3
"""Fail-before controls for OFFLINE (#61): each mutant must make its test fail.

Not run by build.sh (about ten minutes). Usage, from the repository root:

    python3 firmware/ci/offline_mutants.py [<commit>]   # default: HEAD

It tests the commit, never the working tree: `git archive <commit> firmware`
into a fresh directory (review of f4b146d: a runner pointed at a dirty
worktree mixed uncommitted edits into the result). Then, in order, it stops
at the first that does not hold:
  1. every mutant's text matches exactly once in that commit (exit 2);
  2. the five unmutated controls pass (exit 3);
  3. every mutant makes its suite fail: a completed run that reports a
     failed check. A compile error, a traceback (the extractor could not
     find its text), a timeout or an unexplained exit is INVALID, not a
     kill, and fails the run like a survivor (exit 1).
Kinds: path = offline_path_test.py, dock = offline_dock_test.py,
tag = price_dock_test.py, unit = offline_mode_test.cpp,
charge = charge_path_test.py (#58's no-card controls).
"""
import os, re, shutil, subprocess, sys, tempfile
INO = "firmware/BitcoinChronograph/BitcoinChronograph.ino"
HDR = "firmware/BitcoinChronograph/offline_mode.h"
M = [
 # the radio
 ("path", INO, "    if (!offlineRadioOk(offline(), offlineTry)) {\n      Serial.println(\"[off] radio refused: OFFLINE\");\n      return false;\n    }\n", "", "the gate in myConnectWiFi"),
 ("path", INO, "    if (offline() && !offlineTry) due = false;\n", "", "the due skip"),
 ("path", INO, "    if (offline()) return true;\n    return failCount > 0", "    return failCount > 0", "OFFLINE counts as backed off"),
 ("path", INO, "    } else if (!offline()) {  // OFFLINE: nothing stands watch", "    } else {  // OFFLINE: nothing stands watch", "the vigil gate"),
 ("path", INO, "      } else if (offline()) {\n        Serial.println(\"[off] nothing heard: still OFFLINE\");\n      } else {", "      } else {", "no backoff/probe after a failed try"),
 # Bitcoin's five
 ("path", INO, "    if (offline()) { forceFetch = false; fetchPending = false; return; }\n", "    if (offline()) { forceFetch = false; fetchPending = false; }\n", "B1: nothing judged while OFFLINE"),
 ("path", INO, "    curioSeen = blockHeight;           // markMoments starts after the tip\n", "", "B2: the gap's curiosities marked seen"),
 ("path", INO, "      if (supMsHeight(i) <= blockHeight && i > supMsDone) { supMsDone = i; save = true; }\n", "", "B2: the gap's milestone marked"),
 ("path", INO, "    checkAges(offGapNow || !offlineFresh(offCatchUp, OFF_CU_TIP));", "    checkAges(!offlineFresh(offCatchUp, OFF_CU_TIP));", "B2: block birthdays quiet as the gap closes"),
 ("path", INO, "    checkAges(offGapNow || !offlineFresh(offCatchUp, OFF_CU_TIP));", "    checkAges(offGapNow);", "B: birthdays quiet while no tip has come (price-only)"),
 ("path", INO, "    scanCancelled = -1;\n    bool ok = fetchWallet();", "    scanCancelled = -1;\n    bool ok = false;", "B3: the catch-up sweeps the wallet"),
 ("path", INO, "    if (ok) lastWalletMin = wakeMin;\n    scanCancelled = -1;                // a press", "    lastWalletMin = wakeMin;\n    scanCancelled = -1;                // a press", "B3: a failed sweep stays stale"),
 ("path", INO, "    if (offlineStale()) return blockHeight;\n", "", "B4: estHeight past the day"),
 ("path", INO, "    if (offlineStale()) return 0;      // same gate as estHeight\n", "", "B4: estBlocksAhead past the day"),
 ("path", INO, "      const uint32_t tipsBefore = tipAnswers;\n      bool fok = fetchAll();\n      const bool heard = offlineHeard(fok, tipAnswers != tipsBefore);", "      bool fok = fetchAll();\n      const bool heard = offlineHeard(fok, lastHeightWake == wakeMin && blockHeight > 0);", "B5: heard by the minute stamp (fooled)"),
 ("path", INO, "      const uint32_t tipsBefore = tipAnswers;\n      bool fok = fetchAll();\n      const bool heard = offlineHeard(fok, tipAnswers != tipsBefore);", "      const bool tipBefore = lastHeightWake == wakeMin;\n      bool fok = fetchAll();\n      const bool heard = offlineHeard(fok, !tipBefore && lastHeightWake == wakeMin && blockHeight > 0);", "B5: 520d2ec's guard (too strict)"),
 ("path", INO, "    tipAnswers++;                      // OFFLINE's try: a tip came\n", "", "B5: fetchAll counts its tips"),
 # A's docked path
 ("dock", INO, "      if (offline()) { dockOffExit = true; break; }\n", "", "A: the dock ends for OFFLINE"),
 ("dock", INO, "    if (!dockOffExit) cableGone();", "    cableGone();", "A: the OFFLINE exit keeps the cable"),
 # the rest of the rework
 ("path", INO, "      offCatchUp = OFF_CU_ALL;\n      lastNtpWake = 0;\n", "      lastNtpWake = 0;\n", "a join owes every feed"),
 ("path", INO, "      if (offline() && offlineTry) offCatchUp = OFF_CU_ALL;\n", "", "the try marks every cached feed stale before its fetch"),
 ("path", INO, "    } else if (back) leaveFace(f);\n", "    }\n", "the face from before comes back"),
 ("path", INO, "    offPrevFace = (dispMode >= 0 && dispMode < NUM_MODES) ? (int8_t)dispMode : -1;\n", "", "entry remembers the face"),
 ("path", INO, "    lastNtpWake = 0;\n    if (dispMode == M_JOE)", "    if (dispMode == M_JOE)", "the try re-anchors the clock"),
 ("path", INO, "    if (dispMode == M_JOE) leaveFace(M_HGHT);\n    Serial.println(\"[off] reconnect: one try\");", "    Serial.println(\"[off] reconnect: one try\");", "a try on JOE (long UP or MENU) runs on the summary"),
 ("path", INO, "    if (!inDocked && guiState == WATCHFACE_STATE && !offline()) {", "    if (!inDocked && guiState == WATCHFACE_STATE) {", "no dock while OFFLINE (on #58's own dock rule)"),
 ("charge", INO, "  bool dockOffExit = false;   // the dock ended for OFFLINE, the cable still in\n", "  bool dockOffExit = false;   // the dock ended for OFFLINE, the cable still in\n  bool dockAsked = false;\n", "#58: no charging card's dock ask comes back (its own control)"),
 ("path", INO, "  bool dockOffExit = false;   // the dock ended for OFFLINE, the cable still in\n", "  bool dockOffExit = false;   // the dock ended for OFFLINE, the cable still in\n  bool chargeCardUp() { return false; }\n", "no charging card code anywhere, OFFLINE or online"),
 ("path", INO, "    forceFetch = true;\n    fetchPending = true;\n    lastNtpWake = 0;", "    fetchPending = true;\n    lastNtpWake = 0;", "the menu try overrides COLD (forceFetch)"),
 # flash
 ("path", INO, "    if (!storeOffline(true)) return false;\n    offlineOn = true;", "    offlineOn = true;\n    if (!storeOffline(true)) return false;", "flash before entering"),
 ("path", INO, "  void offlineLeave(bool fetched) {\n    storeOffline(false);", "  void offlineLeave(bool fetched) {", "flash on leaving"),
 ("path", INO, "        offlineTry = false;\n        if (heard) offlineLeave(true);", "        if (heard) offlineLeave(true);", "the try is spent"),
 ("path", INO, "    offlineOn = loadOffline();\n  }", "  }", "loadPrefs reads flash"),
 ("path", INO, "    leaveFace(M_HGHT);\n    Serial.println(\"[off] OFFLINE: the radio", "    Serial.println(\"[off] OFFLINE: the radio", "entry lands on the summary"),
 ("path", INO, "    vigilPending = false;              // and nothing stands watch\n", "", "entry drops a pending vigil"),
 ("path", INO, "    captivePortal = false;             // nothing will be tried: no login page\n", "", "entry drops PRTL"),
 ("path", HDR, "  if (!opened) return true;", "  if (!opened) return false;", "fail closed: open"),
 ("path", HDR, "  if (!readOk) return true;", "  if (!readOk) return false;", "fail closed: read"),
 ("path", HDR, "  return priceOk || tipThisFetch;", "  return priceOk;", "a tip alone is heard"),
 # the tag and the header
 ("tag", INO, "    if (walletScanArmed) strcpy(tag, \"SCAN\");\n    else if (offNow) {", "    if (walletScanArmed) strcpy(tag, \"SCAN\");\n    else if (captivePortal) strcpy(tag, \"PRTL\");\n    else if (offNow) {", "OFF above PRTL"),
 ("tag", INO, "      if (chargeState() != 0) strcpy(tag, chargeTag(chargeState()));\n      else offlineTag(tag, sizeof(tag), offAge);", "      offlineTag(tag, sizeof(tag), offAge);", "on the cable, CHG/USB kept"),
 ("tag", INO, "      else if (dispMode == M_HGHT) offAge = hA > pA ? hA : pA;\n", "", "the summary's older age"),
 ("tag", INO, "    const bool offNow = !travelActive && offline();", "    const bool offNow = offline();", "a trip keeps TRVL"),
 ("tag", HDR, "  else if (age < 2880)  snprintf(out, n, \"OFF %ldH\", age / 60);", "  else if (age < 99999)  snprintf(out, n, \"OFF %ldH\", age / 60);", "days past two"),
 ("unit", HDR, "  return lastHeight > 0 && heightAgeMin >= 0 && heightAgeMin < OFFLINE_EST_MAX_MIN;", "  return lastHeight > 0 && heightAgeMin >= 0;", "the summary's 24 h stop"),
 ("unit", HDR, "  if (nsMissing) return false;", "  if (nsMissing) return true;", "a fresh store is online"),
 ("unit", HDR, "heightAgeMin < OFFLINE_EST_MAX_MIN;", "heightAgeMin <= OFFLINE_EST_MAX_MIN;", "the estimate stops AT the day (summary)"),
 ("path", INO, "heightStaleMinutes() >= OFFLINE_EST_MAX_MIN;", "heightStaleMinutes() > OFFLINE_EST_MAX_MIN;", "the estimate stops AT the day (estHeight)"),
 ("path", INO, "    const float usd = fxRate[0] > 0 ? fxRate[0] : (curIdx == 0 ? btcPrice : 0);", "    const float usd = btcPrice;", "the last price is USD"),
 ("path", INO, "    if (feeOk && feeAlarm > 0 && fastFee > 0) {", "    if ((feeOk || true) && feeAlarm > 0 && fastFee > 0) {", "B: price-only recovery judges no cached fee"),
 ("path", INO, "    if (tipOk && alarmHeight > 0 && blockHeight > 0", "    if (alarmHeight > 0 && blockHeight > 0", "B: price-only recovery judges no cached tip (block alarm)"),
 ("path", INO, "    if (tipOk && trackState == TRACK_ON", "    if (trackState == TRACK_ON", "B: price-only recovery judges no cached tip (confirmations)"),
 ("path", INO, "          if (doc[\"fastestFee\"].is<float>()) offlineFeeHeard();   // a fee came\n", "", "fetchAll: a fee answer frees the fee alarm"),
 ("path", INO, "    if (observed) offlineTipHeard();   // after OFFLINE: the gap, seen\n", "", "fetchAll: the tip closes the gap"),
 ("path", INO, "    if (observed) lastHeightWake = wakeMin;   // height-specific stamp", "    lastHeightWake = wakeMin;   // height-specific stamp", "Bitcoin e673bfc: a lower answer does not re-date the height held"),
 ("dock", INO, "          if (h >= 100000 && h >= blockHeight) {", "          if (h >= 100000 && h > blockHeight) {", "A 962077b: a same-height dock tip certifies the height"),
 ("dock", INO, "            } else if (offGapNow) checkAges(true);   // the gap's, quietly\n", "            }\n", "dock: the same-height gap's birthdays, quietly"),
 ("dock", INO, "            if (newBlock) {\n              if (buzzBlock) vibMotor(75, 4);", "            if (newBlock || true) {\n              if (buzzBlock) vibMotor(75, 4);", "dock: a same-height tip is no new block (no buzz, no moments)"),
 ("path", INO, "    const bool observed = h >= blockHeight;", "    const bool observed = true;", "Bitcoin 962077b: a lower tip certifies nothing"),
 ("path", INO, "    const bool observed = h >= blockHeight;", "    const bool observed = h > blockHeight;", "an equal tip certifies the height held"),
 ("dock", INO, "    if (feeOk && feeAlarm > 0 && fastFee > 0) {", "    if ((feeOk || true) && feeAlarm > 0 && fastFee > 0) {", "dock: no cached fee judged after a price-only reconnect"),
 ("dock", INO, "    if (tipOk && alarmHeight > 0 && blockHeight > 0", "    if (alarmHeight > 0 && blockHeight > 0", "dock: no cached tip judged (block alarm)"),
 ("path", INO, "    offCatchUp &= (uint8_t)~OFF_CU_TIP;\n", "", "the tip frees the block and confirmation alarms"),
 ("path", INO, "  void offlineFeeHeard() { offCatchUp &= (uint8_t)~OFF_CU_FEE; }", "  void offlineFeeHeard() { }", "the fee answer frees the fee alarm"),
 ("path", INO, "    if (offlineFresh(offCatchUp, OFF_CU_TIP) || blockHeight <= 0) return false;", "    if (blockHeight <= 0) return false;", "the gap closes once, not on every tip"),
 ("path", INO, "    halvEra = blockHeight / 210000L;         // and its halving\n", "", "B: the gap's halving taken as seen"),
 ("dock", INO, "            offlineTipHeard();                  // after OFFLINE: the gap, seen\n", "", "dock: its own tip closes the gap"),
 ("path", INO, "        if (offGapNow) { checkAges(true); offGapNow = false; }\n", "", "dock: the gap's birthdays quiet after its fetch"),
 ("dock", INO, "            checkAges(offGapNow);               // and a block birthday", "            checkAges();                        // and a block birthday", "dock: the gap's birthdays quiet"),
 ("path", INO, "      if (dispMode != M_HGHT) leaveFace(M_HGHT);\n      offPrevFace = M_JOE;\n", "", "Setup WiFi on JOE: its fetch runs (on HGT)"),
 ("path", INO, "        if (dispMode == M_HGHT && f < NUM_MODES && faceShown(f)) leaveFace(f);\n", "        if (false && dispMode == M_HGHT && f < NUM_MODES && faceShown(f)) leaveFace(f);\n", "Setup WiFi on JOE: JOE back after the fetch"),
 ("path", INO, "      offCatchUp = OFF_CU_ALL;\n      lastNtpWake = 0;\n", "      offCatchUp = OFF_CU_ALL;\n", "Setup WiFi: the clock re-anchors"),
 ("path", INO, "      forceFetch = true; fetchPending = true;\n    }\n    int f = offPrevFace;", "    }\n    int f = offPrevFace;", "Setup WiFi: the fetch now"),
 ("unit", HDR, "static inline bool offlineFresh(uint8_t owed, uint8_t feed) { return (owed & feed) == 0; }", "static inline bool offlineFresh(uint8_t owed, uint8_t feed) { return owed == 0 || feed == 0; }", "per-feed, not all-or-nothing"),
 ("path", INO, "      retEpoch = blockHeight / 2016L;        // next recap counts its days from\n", "", "B: a lagging retarget taken as seen"),
 ("path", INO, "      retStartT = 0;                         // a start the slow tier reads again\n", "", "B: the next recap's days not from the old start"),
 ("path", INO, "      } else if (chargeState() != 0) offlineTag(l, sizeof l, offAge);", "      }", "on the cable the summary keeps OFF"),
]


FAILED = re.compile(r"(\d+) checks, ([1-9]\d*) failed|(\d+) source checks failed|^FAIL ", re.M)

def run(kind, root):
    """pass: the suite completed, no failure. fail: it completed and reported a
    failed check (a source check or a runtime one). Anything else is INVALID:
    a compile error, a Python traceback (the extractor could not find what it
    extracts), a timeout, or a non-zero exit with no failed check reported.
    An INVALID mutant proves nothing and fails the run (Bitcoin, 962077b)."""
    w = os.path.join(root, "firmware"); s = os.path.join(w, "BitcoinChronograph")
    t = os.path.join(root, "tmp-" + kind)
    if kind in ("path", "dock"):
        c = ["python3", os.path.join(w, "ci/offline_%s_test.py" % kind), os.path.join(s, "BitcoinChronograph.ino"), s, t, "c++"]
    elif kind == "tag":
        c = ["python3", os.path.join(w, "ci/price_dock_test.py"), os.path.join(s, "BitcoinChronograph.ino"), s, t]
    elif kind == "charge":
        c = ["python3", os.path.join(w, "ci/charge_path_test.py"), os.path.join(s, "BitcoinChronograph.ino"), s, t, "c++"]
    else:
        exe = os.path.join(t, "u"); os.makedirs(t, exist_ok=True)
        r = subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", s,
                            os.path.join(w, "ci/offline_mode_test.cpp"), "-o", exe], capture_output=True, text=True)
        if r.returncode: return "invalid:compile", r.stderr
        c = [exe]
    try:
        r = subprocess.run(c, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return "invalid:timeout", ""
    out = r.stdout + r.stderr
    if "Traceback (most recent call last)" in out:
        return ("invalid:compile" if "CalledProcessError" in out else "invalid:traceback"), out
    if re.search(r"error:", r.stderr) and not FAILED.search(r.stdout):
        return "invalid:compile", out
    if r.returncode == 0: return "pass", out
    if FAILED.search(r.stdout): return "fail", out
    return "invalid:exit%d" % r.returncode, out

def extract(commit, into):
    os.makedirs(into)
    a = subprocess.run(["git", "archive", commit, "firmware"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", into], input=a, check=True)

commit = subprocess.run(["git", "rev-parse", (sys.argv[1] if len(sys.argv) > 1 else "HEAD") + "^{commit}"],
                        capture_output=True, text=True, check=True).stdout.strip()
tmp = tempfile.mkdtemp(prefix="offline-mutants-")
pristine = os.path.join(tmp, "pristine")
extract(commit, pristine)
print("commit", commit)
bad = [(i, why, open(os.path.join(pristine, f)).read().count(a)) for i, (k, f, a, b, why) in enumerate(M)
       if open(os.path.join(pristine, f)).read().count(a) != 1]
for i, why, n in bad: print(f"{i:2} PATTERN MATCHES {n} TIMES: {why}")
if bad: print(f"{len(bad)} patterns do not match {commit[:7]}: nothing run"); sys.exit(2)
ctl = {k: run(k, pristine)[0] for k in ("path", "dock", "tag", "unit", "charge")}
print("unmutated:", ctl)
if any(v != "pass" for v in ctl.values()): print("an unmutated control does not pass: nothing run"); sys.exit(3)
killed, survived, invalid = 0, [], []
for i, (kind, f, a, b, why) in enumerate(M):
    root = os.path.join(tmp, "m%02d" % i)
    shutil.copytree(pristine, root, ignore=shutil.ignore_patterns("tmp-*"))
    p = os.path.join(root, f); s = open(p).read()
    open(p, "w").write(s.replace(a, b))
    r, out = run(kind, root)
    if r == "fail": killed += 1; verdict = "KILLED"
    elif r == "pass": survived.append(i); verdict = "SURVIVED"
    else:
        invalid.append(i); verdict = "INVALID"
        last = [l for l in out.splitlines() if "error" in l.lower() or "Error" in l][-1:]
        if last: verdict += "  (" + last[0].strip()[:120] + ")"
    print(f"{i:2} {kind:4} {r:16} {verdict}  {why}", flush=True)
    shutil.rmtree(root, ignore_errors=True)
shutil.rmtree(tmp, ignore_errors=True)
print(f"{killed} killed by a completed failing test, {len(survived)} survived, {len(invalid)} invalid, "
      f"of {len(M)} at {commit[:7]}")
sys.exit(0 if killed == len(M) else 1)
