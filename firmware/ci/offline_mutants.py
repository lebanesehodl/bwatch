#!/usr/bin/env python3
"""Fail-before controls for OFFLINE (#61) and the V3 battery (#71): each
mutant must make its test fail.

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
charge = charge_path_test.py (#58's no-card controls, and the V3 battery's
bars, LOW, Saver and RTC migration on the sketch's own code),
gauge = battery_gauge_test.cpp, rest = rest_guard_test.cpp (CHARGE TO
RESUME), boot = rest_boot_test.py (the library's reset path; it needs the
pinned Watchy source, from $WATCHY_SRC or build.sh's own download under
firmware/ci/.build in the current checkout), diag = diag_path_test.py and
dunit = diag_record_test.cpp (the diagnostics record).
For the battery's mutants (their reason starts with "B ") a kill must also
be behavioural: a failed check that ran the code, not only a check of the
source text. A source-only kill is counted against the run.
"""
import os, re, shutil, subprocess, sys, tempfile
INO = "firmware/BitcoinChronograph/BitcoinChronograph.ino"
HDR = "firmware/BitcoinChronograph/offline_mode.h"
GAU = "firmware/BitcoinChronograph/battery_gauge.h"
RST = "firmware/BitcoinChronograph/rest_guard.h"
DGR = "firmware/BitcoinChronograph/diag_record.h"
WATCHY = os.environ.get("WATCHY_SRC", os.path.abspath("firmware/ci/.build/sketchbook/libraries/Watchy/src"))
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
 ("tag", INO, "      battLowTag(tag, sizeof(tag), e, staleAfter());\n    }\n    else if (offNow) {", "      battLowTag(tag, sizeof(tag), e, staleAfter());\n    }\n    else if (captivePortal) strcpy(tag, \"PRTL\");\n    else if (offNow) {", "OFF above PRTL"),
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
 ("path", INO, "    if (!battLow) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh\n    offCatchUp &= (uint8_t)~OFF_CU_FEE;", "    if (!battLow) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh", "the fee answer frees the fee alarm"),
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
 ("path", INO, "    const bool offInRow = chargeState() != 0 || battLowNow();", "    const bool offInRow = false;", "on the cable (or LOW) the summary keeps OFF"),
 ("charge", INO, "    drawBattery(16, 160, !battLowNow());", "    drawBattery(16, 160);", "B JOE: no '!' running into LOW"),
 # ---- the V3 battery (#71): "B " = the kill must be behavioural ----
 ("gauge", GAU, "#define BATT_BAR3_V    3.85f", "#define BATT_BAR3_V    3.86f", "B bars: 3 from 3.85 V"),
 ("gauge", GAU, "  if (raw >= BATT_BAR2_V) return 2;", "  if (raw > BATT_BAR2_V) return 2;", "B bars: 2 at exactly 3.60 V"),
 ("gauge", GAU, "  if (raw >= BATT_BAR1_V) return 1;", "  if (raw > BATT_BAR1_V) return 1;", "B bars: 1 at exactly 3.40 V"),
 ("gauge", GAU, "  if (!(raw > 0.5f)) return -1;", "  if (!(raw > 0.0f)) return -1;", "B bars: no reading is none, not 0 bars"),
 ("gauge", GAU, "    if (++down < BATT_LOW_WAKES) return false;", "    if (++down < BATT_LOW_WAKES - 1) return false;", "B LOW: not on the 2nd low wake"),
 ("gauge", GAU, "    if (++down < BATT_LOW_WAKES) return false;", "    if (++down < BATT_LOW_WAKES + 1) return false;", "B LOW: on the 3rd low wake"),
 ("gauge", GAU, "    if (raw >= BATT_LOW_V) { down = 0; return false; }", "    if (raw >= BATT_LOW_V) { return false; }", "B LOW: a wake at the line restarts the count"),
 ("gauge", GAU, "  if (++up < BATT_LOW_WAKES) return false;", "  if (++up < BATT_LOW_WAKES - 1) return false;", "B LOW: not over on the 2nd recovered wake"),
 ("gauge", GAU, "  if (raw < BATT_LOW_OK_V) { up = 0; return false; }", "  if (raw < BATT_LOW_OK_V) { return false; }", "B LOW: a dip restarts the recovery count"),
 ("gauge", GAU, "  if (raw < BATT_LOW_OK_V) { up = 0; return false; }", "  if (raw < BATT_LOW_V) { up = 0; return false; }", "B LOW: hysteresis (no exit between 3.40 and 3.50)"),
 ("gauge", GAU, "    if (afterReset && raw < BATT_LOW_OK_V) { low = true; down = 0; return true; }", "    if (false && afterReset && raw < BATT_LOW_OK_V) { low = true; down = 0; return true; }", "B LOW: a reset is no way out"),
 ("gauge", GAU, "  if (ageMin < 0 || ageMin < staleAfter) snprintf(out, n, \"LOW\");", "  if (ageMin < 0 || ageMin <= staleAfter) snprintf(out, n, \"LOW\");", "B LOW tag: the age from the stale line"),
 ("charge", INO, "    if (battLow || (lowTail & LT_SCHED)) lowEnds(\"usb\");", "    if (false && (battLow || (lowTail & LT_SCHED))) lowEnds(\"usb\");", "B LOW: USB ends it at once"),
 ("charge", INO, "    if (battLow || (lowTail & LT_SCHED)) lowEnds(\"usb\");", "    if (battLow) lowEnds(\"usb\");", "B USB ends LOW's tail too"),
 ("charge", INO, "    lowTail &= (uint8_t)~LT_SCHED;\n    Serial.printf(\"[batt] LOW over (%s)", "    lowTail = 0;\n    Serial.printf(\"[batt] LOW over (%s)", "B USB keeps the feeds unanswered"),
 ("charge", INO, "    if (m == battMin && battRaw > 0.5f) return battRaw;", "    if (false && m == battMin && battRaw > 0.5f) return battRaw;", "B one reading a minute, shared"),
 ("charge", INO, "    if (!fresh || !(v > 0.5f)) return;", "    if (!(v > 0.5f)) return;", "B LOW counts wakes, not draws"),
 ("charge", INO, "    bool after = lowAfterReset;", "    bool after = false;", "B LOW decided again after a reset"),
 ("path", INO, "      lowTail |= LT_SCHED;                             // Saver until each runs", "      lowTail |= 0;                             // Saver until each runs", "B no catch-up when LOW ends (the tail)"),
 ("charge", INO, "      lowTail = LT_FEE | LT_TIP;                       // LOW is Saver itself;", "      lowTail = 0;                       // LOW is Saver itself;", "B LOW marks the feeds unanswered"),
 ("path", INO, "    if (battLow) lowTail |= LT_FEE | LT_TIP;   // every LOW wake: the feeds judge", "    if (false) lowTail |= LT_FEE | LT_TIP;   // every LOW wake: the feeds judge", "B every LOW wake marks the feeds"),
 ("path", INO, "  bool lowFeeOk() { return feeHeardRun || (!battLowNow() && !(lowTail & LT_FEE)); }", "  bool lowFeeOk() { return feeHeardRun || !battLowNow(); }", "B after LOW the fee alarm waits for a fee"),
 ("path", INO, "  bool lowTipOk() { return tipHeardRun || (!battLowNow() && !(lowTail & LT_TIP)); }", "  bool lowTipOk() { return tipHeardRun || !battLowNow(); }", "B after LOW the tip's judgements wait for a tip"),
 ("path", INO, "    if (!battLow) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh", "    if (false) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh", "B a fee answer after LOW frees the fee"),
 ("path", INO, "    if (!battLow) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh", "    if (true) lowTail &= (uint8_t)~LT_FEE;   // after LOW: the fee is fresh", "B a fee heard in LOW frees nothing on the cable"),
 ("path", INO, "    if (!battLow) lowTail &= (uint8_t)~LT_TIP;   // after LOW: the tip is fresh", "    if (true) lowTail &= (uint8_t)~LT_TIP;   // after LOW: the tip is fresh", "B a tip heard in LOW frees nothing on the cable"),
 ("path", INO, "    if (!battLow) lowTail &= (uint8_t)~LT_TIP;   // after LOW: the tip is fresh", "    if (false) lowTail &= (uint8_t)~LT_TIP;   // after LOW: the tip is fresh", "B a tip answer after LOW frees the tip"),
 ("path", INO, "    if (!lowTipOk()) return false;     // LOW: no moment from a cached height", "    if (false) return false;     // LOW: no moment from a cached height", "B no moment from a cached height"),
 ("path", INO, "!travelActive && lowTipOk()) millionScreen();", "!travelActive) millionScreen();", "B no million from a cached height"),
 ("path", INO, "    return (lowTail & tail) ? (uint8_t)BATT_SAVER : profileNow();", "    return profileNow();", "B the tail keeps Saver's gaps"),
 ("path", INO, "    if (fetchTried) lowTail &= (uint8_t)~LT_FETCH;   // after its judgements", "    if (false && fetchTried) lowTail &= (uint8_t)~LT_FETCH;   // after its judgements", "B the fetch tail ends with its try"),
 ("path", INO, "    const bool feeOk = offlineFresh(offCatchUp, OFF_CU_FEE) && lowFeeOk();", "    const bool feeOk = offlineFresh(offCatchUp, OFF_CU_FEE) && true;", "B LOW: the fee alarm waits for a fee answer"),
 ("path", INO, "    const bool tipOk = offlineFresh(offCatchUp, OFF_CU_TIP) && lowTipOk();", "    const bool tipOk = offlineFresh(offCatchUp, OFF_CU_TIP) && true;", "B LOW: block and confirmation alarms wait for a tip answer"),
 ("path", INO, "    if (!lowTipOk()) return;           // LOW: nothing marked, shown when fresh", "    if (false) return;           // LOW: nothing marked, shown when fresh", "B LOW: the ages wait for a tip"),
 ("path", INO, "    tipHeardRun = true;                // this run heard the tip (LOW's alarms)\n", "", "B a valid tip answer is heard"),
 ("path", INO, "  void offlineFeeHeard() {\n    feeHeardRun = true;\n", "  void offlineFeeHeard() {\n", "B a fee answer is heard"),
 ("path", INO, "    lowTail &= (uint8_t)~LT_WALLET;   // the sweep LOW's tail waited for\n", "", "every sweep ends the wallet tail (source)"),
 ("charge", INO, "    return battLowNow() ? (uint8_t)BATT_SAVER : battProfile;", "    return battProfile;", "B LOW runs as Saver"),
 ("charge", INO, "    uint8_t b = profileFor(LT_FETCH);", "    uint8_t b = battProfile;", "B Saver's fetch floor while LOW"),
 ("charge", INO, "    uint8_t b = profileFor(LT_WALLET);", "    uint8_t b = battProfile;", "B Saver's wallet gap while LOW"),
 ("charge", INO, "    bool cable = (chargeState() == CS_USB);\n    int bars", "    bool cable = false;\n    int bars", "B the bolt is the cable"),
 ("charge", INO, "      for (int i = 0; i < bars; i++) display.fillRect", "      for (int i = 0; i <= bars; i++) display.fillRect", "B as many bars as the reading"),
 ("charge", INO, "    else if (battLowNow()) display.print(\"LOW\");", "", "B JOE says LOW"),
 ("charge", INO, "    return (int16_t)(b * 2 + (battLowNow() ? 1 : 0));", "    return (int16_t)(b * 2);", "B the rest face redraws for LOW"),
 ("charge", INO, "    battRaw = -1.0f; battMin = 0; battLow = false; lowTail = 0;\n    lowDownWakes", "    battRaw = -1.0f; battMin = 0; lowTail = 0;\n    lowDownWakes", "B migration: #70's chgLearned is not LOW"),
 ("charge", INO, "    battRaw = -1.0f; battMin = 0; battLow = false; lowTail = 0;\n    lowDownWakes", "    battMin = 0; battLow = false; lowTail = 0;\n    lowDownWakes", "B migration: #70's battFullV is not a reading"),
 ("charge", INO, "    battRaw = -1.0f; battMin = 0; battLow = false; lowTail = 0;\n    lowDownWakes", "    battRaw = -1.0f; battMin = 0; battLow = false;\n    lowDownWakes", "B migration: #70's chgFromPct is not a tail"),
 ("charge", INO, "    lowDownWakes = 0; lowUpWakes = 0; restLowWakes = 0; restBattShown = -2;", "    lowUpWakes = 0; restLowWakes = 0; restBattShown = -2;", "B migration: #70's runStartPct is not a count"),
 ("boot", INO, "        if (restRun != RUN_WAKE) batteryAfterReset();", "        if (false && restRun != RUN_WAKE) batteryAfterReset();", "B migration: every reset run starts the battery afresh"),
 ("boot", INO, "        if (restRun != RUN_WAKE) batteryAfterReset();", "        batteryAfterReset();", "B migration: a deep-sleep wake keeps its battery state"),
 ("tag", INO, "    else if (!travelActive && battLowNow()) {", "    else if (battLowNow()) {", "B LOW tag: a trip keeps TRVL"),
 ("tag", INO, "      if (!chainFace && dispMode != M_FMKT && dispMode != M_FBSK) {\n        long hA", "      if (true) {\n        long hA", "B LOW tag: no age claim on FEE, WAL, MKT, BSK"),
 ("rest", RST, "#define REST_EMPTY_V 3.30f", "#define REST_EMPTY_V 3.36f", "B CHARGE TO RESUME below 3.30 V raw"),
 ("rest", RST, "#define REST_LOW_WAKES 2 ", "#define REST_LOW_WAKES 1 ", "B CHARGE TO RESUME on the 2nd wake, not the 1st"),
 ("rest", RST, "      if (fresh && lowWakes < 255) lowWakes++;", "      if (lowWakes < 255) lowWakes++;", "B CHARGE TO RESUME counts wakes, not draws"),
 ("rest", RST, "    if (!(v > 0.5f)) return RG_GO;                // no reading: nothing to judge", "", "B no reading counts nothing"),
 ("rest", RST, "    if (r == RUN_WAKE) {                          // rule 5", "    if (true) {                          // rule 5", "B a reset's first low reading parks"),
 ("rest", RST, "  if (r != RUN_BROWNOUT) {\n    bool fresh", "  if (true) {\n    bool fresh", "B a brownout parks at once, unread"),
 ("rest", RST, "  store(enter);                                   // rule 3", "", "B flash before the paint"),
 ("rest", RST, "    if (!store(RESTING_NO)) return RG_HOLD;       // rule 2", "    store(RESTING_NO);       // rule 2", "B a failed USB clear holds"),
 ("rest", RST, "  if (resting != RESTING_NO) return RG_HOLD;      // rule 4", "  if (false && resting != RESTING_NO) return RG_HOLD;      // rule 4", "B a rest is held quietly (one paint)"),
 ("rest", RST, "  if (resting != RESTING_NO) return RG_HOLD;      // rule 4", "  if (resting != RESTING_NO) { bool f = false; if (readV(f) >= 3.5f) { resting = RESTING_NO; return RG_GO; } return RG_HOLD; }      // rule 4", "B USB only: no rebound exit"),
 # the diagnostics (diag_record.h; diag_path_test.py, diag_record_test.cpp)
 ("diag", DGR, "  if (d.open) return false;\n  diagEnter(d, DR_HELD", "  if (false) return false;\n  diagEnter(d, DR_HELD", "B a held rest never overwrites the entry on record"),
 ("diag", DGR, "  if (d.rstCount >= DIAG_RST_MAX) return false;", "  if (false && d.rstCount >= DIAG_RST_MAX) return false;", "B a reset loop's writes stop"),
 ("diag", DGR, "  if (d.rstCount >= DIAG_RST_MAX) return false;", "  if (d.rstCount >= DIAG_RST_MAX && d.rstWhy == why) return false;", "B one global stop, not one per reason"),
 ("diag", DGR, "#define DIAG_RST_MAX 15", "#define DIAG_RST_MAX 254", "B the reset loop's stop is 15, not 254"),
 ("diag", DGR, "  d.rstWhy = why;\n  d.rstCount++;", "  d.rstWhy = why;", "B every reset counted"),
 ("diag", INO, "                    : resetRun ? DR_RESET_LOW : DR_TWO_WAKES;", "                    : DR_TWO_WAKES;", "B a reset's low reading is RESET, not 2WAKE"),
 ("diag", INO, "      uint8_t route = resting == RESTING_BROWNOUT ? DR_BROWNOUT", "      uint8_t route = false ? DR_BROWNOUT", "B a brownout's rest is BRWN"),
 ("diag", INO, "                low0, restKept, v, fresh ? cellLo : 0, fresh ? cellHi : 0, rtcNow());\n      due = true;", "                low0, restKept, v, fresh ? cellLo : 0, fresh ? cellHi : 0, rtcNow());", "B a rest's entry is written"),
 ("diag", INO, "      if (diagCleared(diag)) due = true;", "      if (false && diagCleared(diag)) due = true;", "B USB's end of a rest is written"),
 ("diag", INO, "    if (dRest != RESTING_NO && resting == RESTING_NO) diagAfterClear();   // diagnostics", "    if (false && dRest != RESTING_NO && resting == RESTING_NO) diagAfterClear();   // diagnostics", "B USB on a press: the end is written"),
 ("diag", INO, "    const bool resetRun = run0 != RUN_WAKE;\n    bool due = false;", "    const bool resetRun = run0 != RUN_WAKE;\n    bool due = true;", "B no write on an ordinary wake"),
 ("diag", INO, "        if (restRun != RUN_WAKE) diagResetWhy = (uint8_t)why;   // diagnostics: noted, no I/O", "        if (restRun != RUN_WAKE) { diagResetWhy = (uint8_t)why; diagLoad(); }   // diagnostics: noted, no I/O", "B nothing read before the check's reading"),
 ("diag", INO, "    if (resetRun) { diagLoad(); due = diagNoteReset(diag, diagResetWhy, rtcNow()); }", "    if (false && resetRun) { diagLoad(); due = diagNoteReset(diag, diagResetWhy, rtcNow()); }", "B a reset run notes its reason"),
 ("diag", INO, "    cellLo = s[0]; cellHi = s[4];        // sorted by median5: diagnostics only", "    cellLo = s[1]; cellHi = s[3];        // sorted by median5: diagnostics only", "the sample's own extremes (source)"),
 ("diag", INO, "    diagSt = e == ESP_OK ? DS_OK : DS_FAILED;", "    diagSt = DS_OK;", "B a failed write says so"),
 ("dunit", DGR, "  if (!ok || n != sizeof(DiagRec) || d.ver != DIAG_VER) { d = diagFresh(); return DS_UNKNOWN; }", "  if (!ok || n != sizeof(DiagRec)) { d = diagFresh(); return DS_UNKNOWN; }", "B another version reads UNKNOWN"),
 ("dunit", DGR, "  if (st == DS_FAILED) { snprintf(out, n, \"DIAG WRITE FAILED\"); return; }", "", "B About says a failed write"),
 ("dunit", DGR, "  if (!(v > 0.5f) || v > 9.99f) return 0;", "  if (!(v > 0.5f)) return 0;", "B an absurd figure is none"),
 ("dunit", DGR, "  unsigned c = d.rstCount > DIAG_RST_MAX ? DIAG_RST_MAX : d.rstCount;", "  unsigned c = d.rstCount;", "B a stored count past the stop still reads x15+"),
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
    elif kind == "diag":
        c = ["python3", os.path.join(w, "ci/diag_path_test.py"), os.path.join(s, "BitcoinChronograph.ino"), s, t, "c++"]
    elif kind == "boot":
        c = ["python3", os.path.join(w, "ci/rest_boot_test.py"), os.path.join(s, "BitcoinChronograph.ino"), s, WATCHY, t, "c++"]
    elif kind in ("gauge", "rest", "dunit"):
        src = {"gauge": "battery_gauge_test.cpp", "rest": "rest_guard_test.cpp", "dunit": "diag_record_test.cpp"}[kind]
        exe = os.path.join(t, "u"); os.makedirs(t, exist_ok=True)
        r = subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", s,
                            os.path.join(w, "ci", src), "-o", exe], capture_output=True, text=True)
        if r.returncode: return "invalid:compile", r.stderr
        c = [exe] + ([os.path.join(s, "BitcoinChronograph.ino")] if kind == "rest" else [])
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
if not os.path.exists(os.path.join(WATCHY, "Watchy.cpp")):
    print("no Watchy source at", WATCHY, "(set WATCHY_SRC, or run build.sh once): nothing run"); sys.exit(3)
ctl = {k: run(k, pristine)[0] for k in ("path", "dock", "tag", "unit", "charge", "gauge", "rest", "boot", "diag", "dunit")}
print("unmutated:", ctl)
if any(v != "pass" for v in ctl.values()): print("an unmutated control does not pass: nothing run"); sys.exit(3)
killed, survived, invalid = 0, [], []
for i, (kind, f, a, b, why) in enumerate(M):
    root = os.path.join(tmp, "m%02d" % i)
    shutil.copytree(pristine, root, ignore=shutil.ignore_patterns("tmp-*"))
    p = os.path.join(root, f); s = open(p).read()
    open(p, "w").write(s.replace(a, b))
    r, out = run(kind, root)
    behavioural = any(l.startswith("FAIL ") and not l.startswith("FAIL source:") for l in out.splitlines())
    if r == "fail" and why.startswith("B ") and not behavioural:
        r = "fail:source-only"
    if r == "fail": killed += 1; verdict = "KILLED"
    elif r == "pass": survived.append(i); verdict = "SURVIVED"
    elif r == "fail:source-only": invalid.append(i); verdict = "NOT BEHAVIOURAL (only a source check failed)"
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
