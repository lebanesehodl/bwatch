#!/usr/bin/env python3
"""Host test for the V3's battery on the watch, run by build.sh.

The sketch's own chargeState(), median5(), batteryVolts(), cellVolts(),
cellNow(), battLowNow(), lowEnds(), lowTick(), drawBattery(), restBattNow(),
the battery profile's profileNow(), fetchFloorMin(), walletEveryMin() and
staleAfter(), and JOE's battery word are extracted unchanged from
BitcoinChronograph.ino and run against stubs: the USB-detect pin (GPIO21), a
GPIO10 the firmware must never read (every read is counted), the ADC (on the
cable it reads the charger's rail, off it the cell, saturating at the V3's
top), the RTC clock, the panel's drawing calls and the fetch schedule's
fields.

What it holds (OP's choices, Dec 27; battery_gauge.h):
  - the glyph is the cable's bolt (GPIO21 only) or the cell's 0-3 raw bars,
    '!' at none, the outline alone with no reading; never both, and nothing
    on the cable is a reading of the cell;
  - one reading a minute, shared by every draw of that minute, taken from
    the cell only (a cable seen at any point refuses the sample);
  - LOW after 3 wakes below 3.40 V, over after 3 at 3.50 V or more, or at
    once on USB; a wake drawn twice counts once; a reset decides it again
    from its first reading;
  - LOW runs the watch as Saver (fetch floor 60 min, wallet 2 h, stale at
    65) without touching the saved profile, which is back after; LOW starts
    no fetch; when it ends on a recovered cell, the fetch Saver planned is
    kept, not pulled forward;
  - JOE says USB on the cable, LOW when LOW, nothing otherwise;
  - in the source: no GPIO10, no FULL, no percentage, no hours, no learned
    rate or calibration, the retired RTC slots written and never read, the
    dock by a held button only, and no charging card.

  charge_path_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++ [flags...]]

Exit status: the number of failed checks.
"""
import pathlib
import re
import subprocess
import sys

ino, sketch, work = (pathlib.Path(a) for a in sys.argv[1:4])
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
extra = sys.argv[5:]
src = ino.read_text()
fails = 0


def extract(sig):
    p = src.find(sig)
    if p < 0:
        return None
    line = src[p:src.index("\n", p)]
    if line.count("{") == line.count("}"):        # a one-line body
        return line
    q = src.index("\n  }\n", p) + len("\n  }")
    return src[p:q]


names = ["  int chargeState() {", "  static float median5(float *s) {", "  float batteryVolts() {",
         "  bool cellVolts(float &v) {", "  float cellNow(bool *fresh = nullptr) {",
         "  bool battLowNow() {", "  void lowEnds(const char *why) {",
         "  void lowTick(float v, bool fresh) {", "  void drawBattery(int x, int y, bool mark = true) {",
         "  int16_t restBattNow() {", "  void batteryAfterReset() {", "  uint8_t profileNow() {",
         "  uint8_t profileFor(uint8_t tail) {", "  bool lowFeeOk() {", "  bool lowTipOk() {", "  uint32_t fetchFloorMin() {",
         "  uint32_t walletEveryMin() {", "  long staleAfter() {"]
got = {n: extract(n) for n in names}
missing = [n.strip() for n, b in got.items() if b is None]
if missing:
    for m in missing:
        print("FAIL source: not found: " + m)
    sys.exit(len(missing))
methods = "\n".join(got[n] for n in names)
# JOE's battery word, the lines between its glyph and its walker, unchanged
_j = src.index("  void drawJoeFace() {")
_a = src.index("    drawBattery(16, 160", _j)
_b = src.index("    drawWalker(80, 156);", _a)
methods += "\n  // JOE's battery word, from drawJoeFace()\n  void joeBattery() {\n" + src[_a:_b] + "  }\n"
# the profile enum and the lowAfterReset member, as the sketch has them
methods = ("  enum { BATT_LIVE = 0, BATT_BALANCED = 1, BATT_SAVER = 2 };\n" +
           re.search(r"  enum \{ LT_FETCH = 1, LT_WALLET = 2, LT_FEE = 4, LT_TIP = 8 \};\n  static const uint8_t LT_SCHED = [^;]*;", src).group(0) + "\n" +
           "  bool lowAfterReset = false, tipHeardRun = false, feeHeardRun = false;\n" + methods)

pre = r'''
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "charge_state.h"
#include "battery_gauge.h"
#define USB_DET_PIN 21
#define CHG_STAT_PIN 10
#define INPUT 0
#define INPUT_PULLUP 1
#define STALE_AFTER_MIN 20
#define WALLET_EVERY_MIN 30
// the world
static bool usbIn = false;           // the cable (GPIO21)
static bool statLow = false;         // GPIO10: anything at all; never to be read
static int statReads = 0;            // every read of GPIO10
static float cellV = 3.70f;          // what the cell reads off the cable, raw
static float railV = 3.92f;          // what the ADC reads on the cable, raw
static const float ADC_TOP = 3.92f;  // the V3's ADC saturates here (raw)
static int flipAt = -1, flipAt2 = -1, adcReads = 0, railReads = 0;
static int pinFlipAt = -1, pinFlipAt2 = -1, usbPinReads = 0;
static uint32_t nowS = 1797580800;   // the RTC, unix seconds
void delay(unsigned long) {}
void pinMode(int, int) {}
int digitalRead(int pin) {
  if (pin == USB_DET_PIN) {
    ++usbPinReads;
    if (usbPinReads == pinFlipAt || usbPinReads == pinFlipAt2) usbIn = !usbIn;
    return usbIn ? 1 : 0;
  }
  if (pin == CHG_STAT_PIN) { ++statReads; return statLow ? 0 : 1; }
  return 1;
}
struct SerialT { int printf(const char*, ...) { return 0; } void println(const char*) {} } Serial;
// the panel: JOE's text, and the glyph at (10, 3)
struct DisplayT {
  std::vector<std::string> printed;
  int bars = 0, boltLines = 0, bang = 0, outline = 0, other = 0;
  void glyphReset() { bars = 0; boltLines = 0; bang = 0; outline = 0; other = 0; }
  void setCursor(int, int) {}
  void print(const char *t) { printed.push_back(t); }
  void drawRect(int, int, int, int, int) { outline++; }
  void fillRect(int fx, int fy, int fw, int fh, int) {
    if (fy == 5 && fw == 3 && fh == 4 && (fx == 12 || fx == 16 || fx == 20)) bars++;
    else if (!(fx == 24 && fy == 5 && fw == 2 && fh == 4)) other++;   // not the nub
  }
  int joeBang = 0;                                     // the '!' beside JOE's glyph (16, 160)
  void drawFastVLine(int vx, int vy, int, int) { if (vy == 160) { if (vx == 35) joeBang++; return; }
    if (vx >= 15 && vx <= 19) boltLines++; else if (vx == 29) bang++; else other++; }
  void drawPixel(int px, int py, int) { if (py == 167) { if (px == 35) joeBang++; return; }
    if (px == 29) bang++; else if (px != 15) other++; }
} display;
// RTC memory
static bool battLow; static uint8_t lowDownWakes, lowUpWakes;
static float battRaw; static uint32_t battMin;
static uint8_t restLowWakes; static int16_t restBattShown; static uint8_t lowTail;
static float minVoltSeen; static uint32_t minVoltWake; static uint8_t minVoltFlags;
static uint32_t wakeMin, lastFetchMin, nextTryWake;
static bool travelActive, forceFetch, fetchPending;
static uint8_t battProfile;
struct W {
  bool inDocked = false;
  int fg() { return 1; }
  uint32_t rtcNow() { return nowS; }
  // the diagnostics (diag_record.h): their own test is diag_path_test.py
  float cellLo = 0, cellHi = 0;
  float rawVolts() {
    ++adcReads;
    float v = usbIn ? railV : (cellV > ADC_TOP ? ADC_TOP : cellV);   // the V3's ADC saturates
    if (usbIn) railReads++;
    if (adcReads == flipAt) { usbIn = !usbIn; flipAt = -1; }
    if (adcReads == flipAt2) { usbIn = !usbIn; flipAt2 = -1; }
    return v;
  }
'''

post = r'''
};
static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++; if (!ok) { fails++; std::printf("FAIL %s\n", what); }
}
static W w;
static void reset() {
  battLow = false; lowDownWakes = 0; lowUpWakes = 0; battRaw = -1; battMin = 0; lowTail = 0;
  minVoltSeen = 9.9f; minVoltWake = 0; minVoltFlags = 0;
  wakeMin = 1000; lastFetchMin = 1000; nextTryWake = 0;
  travelActive = false; forceFetch = false; fetchPending = false; battProfile = 0;
  usbIn = false; statLow = false; cellV = 3.70f; flipAt = flipAt2 = -1; adcReads = 0; railReads = 0;
  pinFlipAt = pinFlipAt2 = -1; usbPinReads = 0;
  w = W();
}
// one wake: its first draw (the rest check's reading, then LOW), as drawFaceBody does
static void wakeTick() { bool f = false; float v = w.cellNow(&f); w.lowTick(v, f); }
static void nextMinute(int m = 1) { nowS += 60 * m; wakeMin += m; }
struct Glyph { int bars, bolt, bang, outline, other; };
static Glyph glyph() {
  display.glyphReset(); w.drawBattery(10, 3);
  return { display.bars, display.boltLines, display.bang, display.outline, display.other };
}

static void bars() {
  char what[160];
  struct { float v; int want; } B[] = { { 4.20f, 3 }, { 3.92f, 3 }, { 3.85f, 3 }, { 3.849f, 2 },
                                        { 3.60f, 2 }, { 3.599f, 1 }, { 3.40f, 1 }, { 3.399f, 0 },
                                        { 3.10f, 0 } };
  for (auto &b : B) {
    reset(); nextMinute(); cellV = b.v;
    Glyph g = glyph();
    snprintf(what, sizeof what, "glyph: the cell at %.3f V raw: %d bars (got %d), no bolt, '!' only at none",
             b.v, b.want, g.bars);
    check(g.bars == b.want && g.bolt == 0 && (g.bang > 0) == (b.want == 0) && g.outline == 1 && g.other == 0, what);
  }
  // the cable: the bolt, whatever the cell or GPIO10, and no bars
  for (float v : { 3.10f, 3.92f })
    for (int s = 0; s <= 1; s++) {
      reset(); nextMinute(); cellV = v; usbIn = true; statLow = s;
      Glyph g = glyph();
      snprintf(what, sizeof what, "glyph: on the cable (cell %.2f V, GPIO10 %s): the bolt, no bars, no '!'",
               v, s ? "LOW" : "HIGH");
      check(g.bolt > 0 && g.bars == 0 && g.bang == 0, what);
    }
  // off the cable with GPIO10 LOW: still bars, never the bolt
  reset(); nextMinute(); statLow = true; cellV = 3.70f;
  { Glyph g = glyph(); check(g.bolt == 0 && g.bars == 2, "glyph: off the cable, GPIO10 LOW: bars, no bolt"); }
  // in and out: it follows the cable wake by wake
  reset(); nextMinute(); cellV = 3.70f;
  Glyph a = glyph(); usbIn = true; Glyph b = glyph(); usbIn = false; nextMinute(); Glyph c = glyph();
  check(a.bars == 2 && a.bolt == 0 && b.bolt > 0 && b.bars == 0 && c.bars == 2 && c.bolt == 0,
        "glyph: the cable in and out: bars, bolt, bars");
  // no reading at all this time (the cable pulsed through both tries): the outline only
  reset(); nextMinute(); cellV = 3.70f;
  usbPinReads = 0; pinFlipAt = 3; pinFlipAt2 = 4;           // in and out during the first try
  { float v = w.cellNow(); (void)v; }
  pinFlipAt = pinFlipAt2 = -1;
  check(statReads == 0, "GPIO10 never read by the glyph");
}

static void oneReading() {
  reset(); nextMinute(); cellV = 3.70f;
  bool f1 = false, f2 = true, f3 = true;
  adcReads = 0;
  float v1 = w.cellNow(&f1);
  cellV = 3.30f;                                   // the cell moves within the minute
  float v2 = w.cellNow(&f2);
  glyph(); glyph();
  float v3 = w.cellNow(&f3);
  check(f1 && !f2 && !f3 && v1 == 3.70f && v2 == 3.70f && v3 == 3.70f && adcReads == 5,
        "one reading a minute: the first draw takes it (5 reads), every later draw that minute shares it");
  nextMinute();
  bool f4 = false; float v4 = w.cellNow(&f4);
  check(f4 && v4 == 3.30f, "the next minute: a fresh reading");
  // on the cable: none, and no ADC read at all
  usbIn = true; nextMinute(); adcReads = 0; railReads = 0;
  bool f5 = true; float v5 = w.cellNow(&f5);
  check(v5 < 0 && !f5 && adcReads == 0, "on the cable: no reading of the cell, no ADC read");
  // the cable moving during the sample: never a rail figure
  int bad = 0, blanks = 0;
  for (int k = 1; k <= 10; k++)
    for (int dir = 0; dir < 2; dir++) {
      reset(); nextMinute(); cellV = 3.62f; usbIn = dir == 1;
      adcReads = 0; railReads = 0; flipAt = k;
      float v = w.cellNow();
      flipAt = -1;
      if (v > 0 && (v != 3.62f || railReads > 0)) bad++;
      if (v < 0) blanks++;
    }
  char what[120];
  snprintf(what, sizeof what, "the cable moving mid-sample: never a rail figure (%d wrong, %d blank of 20)", bad, blanks);
  check(bad == 0, what);
  // a pulse on the detect pin inside the sample: refused, then retried
  int pulseBad = 0;
  for (int a = 1; a <= 12; a++) {
    reset(); nextMinute(); cellV = 3.62f;
    usbPinReads = 0; pinFlipAt = a; pinFlipAt2 = a + 1; railReads = 0;
    float v = w.cellNow();
    pinFlipAt = pinFlipAt2 = -1; usbIn = false;
    if (v > 0 && (v != 3.62f || railReads > 0)) pulseBad++;
  }
  snprintf(what, sizeof what, "a cable pulse during the sample: the cell's figure or none (%d wrong)", pulseBad);
  check(pulseBad == 0, what);
  // the lowest reading is kept for the record, raw
  reset(); nextMinute(); cellV = 3.50f; w.cellNow(); nextMinute(); cellV = 3.40f; w.cellNow();
  nextMinute(); cellV = 3.80f; w.cellNow();
  check(minVoltSeen == 3.40f, "minVoltSeen: the lowest raw reading");
}

static void low() {
  char what[160];
  // entry: three wakes below 3.40, not one or two; LOW starts no fetch
  reset(); cellV = 3.39f;
  bool s[3];
  for (int i = 0; i < 3; i++) { nextMinute(); wakeTick(); s[i] = battLow; }
  check(!s[0] && !s[1] && s[2], "LOW: after the 3rd wake below 3.40 V, not the 1st or 2nd");
  check(!forceFetch && !fetchPending && nextTryWake == 0, "LOW: starting it asks for no fetch");
  // a wake drawn many times counts once
  reset(); cellV = 3.39f;
  for (int i = 0; i < 2; i++) { nextMinute(); for (int d = 0; d < 4; d++) wakeTick(); }
  check(!battLow && lowDownWakes == 2, "LOW: two wakes drawn four times each are two wakes, not eight");
  // the line itself and a wake at it
  reset(); cellV = 3.40f;
  for (int i = 0; i < 5; i++) { nextMinute(); wakeTick(); }
  check(!battLow, "LOW: 3.40 V is not below 3.40 V");
  reset();
  float seq[] = { 3.39f, 3.39f, 3.41f, 3.39f, 3.39f };
  for (float v : seq) { cellV = v; nextMinute(); wakeTick(); }
  check(!battLow, "LOW: a wake at or above 3.40 restarts the count");
  // exit: three wakes at 3.50 or more
  reset(); battLow = true; cellV = 3.50f;
  for (int i = 0; i < 3; i++) { nextMinute(); wakeTick(); s[i] = battLow; }
  check(s[0] && s[1] && !s[2], "LOW: over on the 3rd wake at 3.50 V, not the 1st or 2nd");
  reset(); battLow = true;
  float up[] = { 3.55f, 3.55f, 3.49f, 3.55f, 3.55f };
  for (float v : up) { cellV = v; nextMinute(); wakeTick(); }
  check(battLow, "LOW: a wake below 3.50 restarts the recovery count");
  reset(); battLow = true; cellV = 3.45f;
  for (int i = 0; i < 10; i++) { nextMinute(); wakeTick(); }
  check(battLow, "LOW: between 3.40 and 3.50 it holds (hysteresis)");
  // USB ends it at once, counts and all, and the cable's rules follow
  reset(); battLow = true; lowUpWakes = 2; cellV = 3.30f; usbIn = true;
  bool onCable = w.battLowNow();
  check(!battLow && !onCable && lowUpWakes == 0 && lowDownWakes == 0,
        "LOW: USB ends it at once (chargeState), counts cleared");
  usbIn = false; nextMinute(); wakeTick();
  check(!battLow && lowDownWakes == 1, "LOW: unplugged at 3.30 V it needs its three wakes again");
  // a reset: the first reading decides, below the exit line at once
  for (float v : { 3.45f, 3.49f }) {
    reset(); w.lowAfterReset = true; cellV = v; nextMinute(); wakeTick();
    snprintf(what, sizeof what, "LOW after a reset at %.2f V: at once (a reset is no way out of LOW)", v);
    check(battLow && !w.lowAfterReset, what);
  }
  reset(); w.lowAfterReset = true; cellV = 3.50f; nextMinute(); wakeTick();
  check(!battLow && !w.lowAfterReset, "after a reset at 3.50 V: no LOW, and the rule is used up");
  // a reset on the cable: nothing decided until the first reading of the cell
  reset(); w.lowAfterReset = true; usbIn = true; nextMinute(); wakeTick();
  check(!battLow && w.lowAfterReset, "after a reset on the cable: decided at the first reading of the cell");
  usbIn = false; cellV = 3.45f; nextMinute(); wakeTick();
  check(battLow, "and then from that reading");
  // no reading this wake: nothing counted
  reset(); cellV = 3.39f; nextMinute(); wakeTick(); nextMinute();
  w.lowTick(-1, true); w.lowTick(3.30f, false);
  check(lowDownWakes == 1, "LOW: a wake with no reading, or not its first, counts nothing");
  check(statReads == 0, "GPIO10 never read by LOW");
}

static const uint8_t Watch_LT_FETCH = W::LT_FETCH, Watch_LT_WALLET = W::LT_WALLET,
                     Watch_LT_FEE = W::LT_FEE, Watch_LT_TIP = W::LT_TIP;
static const uint8_t Watch_LT_FEEDS = Watch_LT_FEE | Watch_LT_TIP;
static void saver() {
  char what[160];
  for (uint8_t p : { 0, 1, 2 }) {
    reset(); battProfile = p; cellV = 3.39f;
    uint32_t f0 = w.fetchFloorMin(), w0 = w.walletEveryMin(); long s0 = w.staleAfter();
    for (int i = 0; i < 3; i++) { nextMinute(); wakeTick(); }
    uint32_t f1 = w.fetchFloorMin(), w1 = w.walletEveryMin(); long s1 = w.staleAfter();
    snprintf(what, sizeof what, "profile %u, LOW: Saver's floor 60, wallet 120, stale 65 (got %u, %u, %ld)",
             p, f1, w1, s1);
    check(battLow && f1 == 60 && w1 == 120 && s1 == 65 && w.profileNow() == 2, what);
    snprintf(what, sizeof what, "profile %u, LOW: the saved choice untouched (%u)", p, battProfile);
    check(battProfile == p, what);
    // recovered: each scheduler on Saver until it next runs, the saved profile after
    cellV = 3.60f;
    for (int i = 0; i < 3; i++) { nextMinute(); wakeTick(); }
    uint32_t f2 = w.fetchFloorMin(), w2 = w.walletEveryMin(); long s2 = w.staleAfter();
    snprintf(what, sizeof what, "profile %u, LOW over: Saver's 60 / 120 / 65 until each runs (got %u, %u, %ld)",
             p, f2, w2, s2);
    check(!battLow && lowTail == (Watch_LT_FETCH | Watch_LT_WALLET | Watch_LT_FEEDS) && f2 == 60 && w2 == 120 &&
          s2 == 65 && w.profileNow() == p && !w.lowFeeOk() && !w.lowTipOk(), what);
    check(nextTryWake == 0 && !forceFetch && !fetchPending, "LOW over: nothing held back, nothing asked for");
    lowTail &= (uint8_t)~Watch_LT_FETCH;            // the fetch ran (maybeFetch)
    snprintf(what, sizeof what, "profile %u, the tail's fetch: its own floor %u and stale %ld again, the wallet still 120",
             p, w.fetchFloorMin(), w.staleAfter());
    check(w.fetchFloorMin() == f0 && w.staleAfter() == s0 && w.walletEveryMin() == 120 && !w.lowFeeOk(), what);
    lowTail &= (uint8_t)~Watch_LT_WALLET;           // the sweep ran (fetchWallet)
    check(w.walletEveryMin() == w0, "the tail's sweep: its own wallet gap again");
  }
  // LOW starting during a tail: LOW is Saver itself, the tail is dropped
  reset(); lowTail = 3; cellV = 3.30f;
  for (int i = 0; i < 3; i++) { nextMinute(); wakeTick(); }
  check(battLow && lowTail == Watch_LT_FEEDS, "LOW during a tail: the tail dropped (LOW is Saver), the feeds unanswered");
  // in LOW only this run's answer counts; after it, one since
  w.feeHeardRun = true;
  bool inLow = w.lowFeeOk() && !w.lowTipOk();
  w.feeHeardRun = false;
  check(inLow && !w.lowFeeOk(), "LOW: a fee judges only on this run's answer, the tip apart");
  // on the cable: LOW and its tail over, the dock's pace and the saved profile
  reset(); battProfile = 0; battLow = true; lowTail = 3 | Watch_LT_FEEDS; usbIn = true;
  check(w.profileNow() == 0 && w.fetchFloorMin() == 0 && w.walletEveryMin() == WALLET_EVERY_MIN &&
        lowTail == Watch_LT_FEEDS && !w.lowFeeOk() && !w.lowTipOk(),
        "on the cable LOW and its tail are over: the saved profile; the feeds wait for their answers");
  // the tail alone (LOW already over), then the cable: the tail ends too
  reset(); battProfile = 0; battLow = false; lowTail = 3; usbIn = false;
  bool tailOnCell = w.fetchFloorMin() == 60 && w.lowFeeOk();
  usbIn = true;
  check(tailOnCell && w.chargeState() == CS_USB && lowTail == 0 && w.fetchFloorMin() == 0 && w.lowFeeOk(),
        "LOW's tail, then the cable: the tail over at once (the cable's own rules)");
  w.inDocked = true;
  check(w.fetchFloorMin() == 0 && w.walletEveryMin() == WALLET_EVERY_MIN, "docked: the dock's own pace");
}

static void joe() {
  auto line = [](void) { display.printed.clear(); w.joeBattery();
                         std::string o; for (auto &x : display.printed) o += x; return o; };
  reset(); nextMinute(); cellV = 3.70f;
  std::string cell = line();
  usbIn = true; std::string usb = line();
  statLow = true; std::string usbLow = line();
  usbIn = false; statLow = false; battLow = true; nextMinute(); cellV = 3.35f;
  std::string lowW = line();
  check(cell.empty(), "JOE on the cell: no word, the bars are the level (no percentage)");
  check(usb == "USB" && usbLow == "USB", "JOE on the cable: USB, whatever GPIO10 says");
  check(lowW == "LOW", "JOE while LOW: LOW");
  // the '!' beside the glyph: not when LOW is printed there (the word says it)
  reset(); nextMinute(); cellV = 3.35f; battLow = true;
  display.joeBang = 0; line();
  int withLow = display.joeBang;
  reset(); nextMinute(); cellV = 3.35f; battLow = false;
  display.joeBang = 0; std::string quiet = line();
  check(withLow == 0, "JOE while LOW at 0 bars: LOW beside the glyph, no '!' to run into it");
  check(display.joeBang > 0 && quiet.empty(), "JOE at 0 bars, not LOW yet: the '!' (no word there)");
}

static void restFace() {
  reset(); nextMinute(); cellV = 3.70f;
  int16_t a = w.restBattNow();
  nextMinute(); cellV = 3.65f; int16_t b = w.restBattNow();
  nextMinute(); cellV = 3.55f; int16_t c = w.restBattNow();
  battLow = true; int16_t d = w.restBattNow();
  usbIn = true; int16_t e = w.restBattNow();
  check(a == b && b != c && c != d && d != e && e == 18,
        "rest face: redraws when the bars, LOW or the cable change, not for a reading within a bar");
}

// An update from #70 with RTC RAM kept and the magic still 0161 (the layout
// guard's own premise: RTC survives a reflash): the reused slots hold #70's
// values under their old meanings. The first run is a reset run, and
// batteryAfterReset() starts the battery's state again before anything reads
// it. Seeded with what a #70 watch can hold.
static void migration() {
  char what[200];
  struct Legacy { const char *name; float bfv; uint32_t chgFromT; bool chgLearned; uint8_t runStartPct, runProf;
                  int16_t restHrs; uint8_t coldLow, chgFromPct; };
  const Legacy L[] = {
    { "calibrated, on the cable, learned",  3.92f, 1797580800u - 600, true,  87, 2, 40, 1, 40 },
    { "uncalibrated, off the cable",        4.20f, 0,                  false, 255, 0, -2, 0, 255 },  // the -1s
    { "the minute key colliding",           3.92f, 1797580800u / 60,   true,  2,  2, 12, 1, 3 },   // chgFromT == a minute
  };
  for (const Legacy &g : L)
    for (float v : { 3.70f, 3.45f, 3.20f }) {
      reset(); nextMinute();
      battRaw = g.bfv; battMin = g.chgFromT == 1797580800u / 60 ? nowS / 60 : g.chgFromT;
      battLow = g.chgLearned; lowDownWakes = g.runStartPct; lowUpWakes = g.runProf;
      restBattShown = g.restHrs; restLowWakes = g.coldLow; lowTail = g.chgFromPct;
      cellV = v;
      w.batteryAfterReset();
      bool clean = battRaw < 0 && battMin == 0 && !battLow && lowDownWakes == 0 && lowUpWakes == 0 && lowTail == 0 &&
                   restLowWakes == 0 && restBattShown == -2 && w.lowAfterReset;
      wakeTick();                                       // the reset run's first draw
      Glyph gl = glyph();
      bool wantLow = v < BATT_LOW_OK_V;
      int wantBars = battBars(v);
      snprintf(what, sizeof what, "update from #70 (%s), first draw at %.2f V: state afresh, the reading taken (%.2f), "
               "LOW %s, %d bars", g.name, v, battRaw, wantLow ? "at once" : "off", wantBars);
      check(clean && battRaw == v && battLow == wantLow && gl.bars == wantBars && !w.lowAfterReset, what);
    }
  // the hazard it closes: without it, #70's chgLearned shows LOW at 3.70 V
  reset(); nextMinute(); battLow = true; cellV = 3.70f; wakeTick();
  check(battLow, "control: a legacy chgLearned left in place would show LOW at 3.70 V (why it is cleared)");
}

int main() {
  bars(); oneReading(); low(); saver(); joe(); restFace(); migration();
  check(statReads == 0, "GPIO10 is never read, in any scenario");
  std::printf("charge_path_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
'''

work.mkdir(parents=True, exist_ok=True)
cpp = work / "charge_path_test.cpp"
cpp.write_text(pre + methods + post)
exe = work / "charge_path_test"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-unused-function", "-Wno-format-truncation", *extra, "-I", str(sketch), str(cpp), "-o", str(exe)], check=True)
fails = subprocess.run([str(exe)]).returncode

# Source: the V3's battery (charge_state.h, battery_gauge.h), in the sketch's
# own text, comments stripped
code = "\n".join(re.sub(r"//.*$", "", l) for l in src.split("\n"))
dock = extract("  void dockedLoop() {") or ""
about = extract("  void myShowAbout() {") or ""
checks = []
force = dock.find("bool force = (digitalRead(MENU_BTN_PIN) == BTN_ACTIVE ||")
gate = dock.find("if (!force) {")
checks.append((force >= 0 and gate > force and "CS_FULL" not in code,
               "dock: only a button held as it checks opens it; no FULL anywhere"))
checks.append(("const bool chargeSaver = true;" in dock and "lastChargeCheck" not in dock,
               "dock: modem sleep and the slow polls always (the V3 never learns full)"))
checks.append(("CHG_STAT_PIN" not in code and "CS_CHARGING" not in code and "CS_UNKNOWN" not in code,
               "GPIO10: never read; no charging or unknown state left"))
retired = ["batteryPctShown", "batteryPct", "hoursLeft", "blocksLeft(h", "fmtHours", "curvePct",
           "trueVolts", "battVoltsTrue", "endRun", "lastLoggedPct", "battEstimated", "battOnCell",
           "chgRate", "CHG_RATE_DEFAULT", "CHG_EST_CAP", "V3_FULL_RAW", "battFullV", "chgLearned",
           "coldLowVolt", "restHrsShown", "cableGone", "cableOut", "RUN_H_", "battery_latch.h"]
left = [r for r in retired if re.search(r"\b" + re.escape(r), code)]
checks.append((not left, "the percentage, hours, learned rate and calibration are gone (left: %s)" % ", ".join(left)))
checks.append(('"bfv"' not in code and '"chgRate"' not in code and '"runH' not in code and
               "heldFor(UP_BTN_PIN, 900)" not in about,
               "flash: no bfv, chgRate or runH key read or written, no hold-UP gesture in About"))
# the tombstones: declared (the RTC layout stays 0161), only ever assigned
for t in ("chgSeenOn", "usbSeenWake", "runH", "runStartT", "shownBattPct", "battWin"):
    uses = [m.start() for m in re.finditer(r"\b" + t + r"\b", code)]
    reads = []
    for u in uses:
        line = code[code.rfind("\n", 0, u) + 1:code.find("\n", u)]
        if line.strip().startswith("RTC_DATA_ATTR"):
            continue
        if re.match(t + r"(\[[^\]]*\])?\s*=(?!=)", code[u:]):
            continue
        reads.append(line.strip())
    checks.append((len(uses) >= 2 and not reads,
                   "tombstone " + t + ": declared and written, never read" + (" (" + reads[0] + ")" if reads else "")))
glyph = extract("  void drawBattery(int x, int y, bool mark = true) {") or ""
checks.append(("bool cable = (chargeState() == CS_USB);" in glyph and "battBars(cellNow())" in glyph and
               "if (cable) {" in glyph and "if (mark && !cable && bars == 0) {" in glyph,
               "glyph: the bolt from the cable, the bars from the wake's reading, the '!' unless a word follows"))
checks.append(("chargeAboutLine(cs)" in about and "strlen(u) + strlen(tc) <= CHARGE_ABOUT_MAX" in about and
               "battBars(cellNow())" in about and "Pwr  raw %.2fV%s" in about,
               "About: the bars and LOW, the raw reading as the diagnostic, the cable line"))
checks.append(('strcpy(tag, "CHG")' not in src and "strcpy(tag, chargeTag(chargeState()));" in src,
               "tag: USB via chargeTag(), never CHG"))
checks.append(("battLowTag(tag, sizeof(tag), e, staleAfter());" in code,
               "tag: LOW in the corner on the cell, with the face's age once stale"))
checks.append(("(wakeMin - vlogWake >= 60 || vlogWake == 0) && cellVolts(v)) {" in src,
               "hourly log: the sample is the cell's, the state read on both sides"))
body = extract("  void drawFaceBody() {") or ""
checks.append(("lowTick(wakeV, wakeFresh);" in body and body.find("lowTick(wakeV, wakeFresh);") >
               body.find("if (g != RG_GO) { restSleep(); return; }") and
               "if (restRun != RUN_WAKE) batteryAfterReset();" in body and
               body.find("if (restRun != RUN_WAKE) batteryAfterReset();") < body.find("int g = restGuard("),
               "drawFaceBody: LOW steps from the rest check's own reading, after it; a reset run starts the battery's RTC state afresh, before the check"))
checks.append(("uint8_t b = profileFor(LT_FETCH);" in (extract("  uint32_t fetchFloorMin() {") or "") and
               "uint8_t b = profileFor(LT_WALLET);" in (extract("  uint32_t walletEveryMin() {") or "") and
               sorted(l.strip() for l in code.split("\n")
                      if re.search(r"\bbattProfile\s*=(?!=)", l) and "RTC_DATA_ATTR" not in l) ==
               sorted(['battProfile = p.getUChar("batt", 0);', 'if (battProfile > 2) battProfile = 0;',
                       'battProfile = (uint8_t)val[0];']),
               "profile: the schedule reads the profile in effect; only loadPrefs and the menu set the saved one"))
# Back to the face as it was before the charging card (OP, Dec 20)
face = extract("  void drawFaceBody() {") or ""
checks.append(("drawChargeCard" not in src and "chargeCardUp" not in src and "DRAWN_CARD" not in src,
               "card: nothing draws a charging card or asks whether one is up"))
checks.append(("    if (dispMode == M_WALT && walletView > 0) {" in face and "drawFaceBodyOnce" not in src,
               "face: the face body and the wallet's QR views draw on the cable as on the cell"))
checks.append(((extract("  void downPressed() {") or "") == "  void downPressed() {\n    leaveFace(prevFace(dispMode));\n  }",
               "buttons: DOWN is the previous face, on the cable too"))
checks.append(((extract("  void upPressed() {") or "").startswith(
                   "  void upPressed() {\n    pinMode(UP_BTN_PIN, INPUT);\n    if (heldFor(UP_BTN_PIN, 600)) {"),
               "buttons: UP is the face's (held: fetch everything), on the cable too"))
checks.append(((extract("  bool backPressed() {") or "").startswith(
                   "  bool backPressed() {\n    if (travelActive && heldFor(BACK_BTN_PIN, 600)) {"),
               "buttons: BACK is the face's, on the cable too"))
_f = dock.find("    bool force = ")
checks.append(("dockAsked" not in src and "plugInNow" not in src and _f >= 0 and
               dock[_f:dock.index(";", _f) + 1] ==
               "    bool force = (digitalRead(MENU_BTN_PIN) == BTN_ACTIVE ||\n"
               "                  digitalRead(BACK_BTN_PIN) == BTN_ACTIVE ||\n"
               "                  digitalRead(UP_BTN_PIN)   == BTN_ACTIVE ||\n"
               "                  digitalRead(DOWN_BTN_PIN) == BTN_ACTIVE);" and
               len(re.findall(r"\bforce\s*[|&]?=(?!=)", dock)) == 1,
               "dock: a button held at its check forces it, and nothing else does"))
for ok, what in checks:
    if not ok:
        print("FAIL source: " + what)
        fails += 1
print(f"charge_path_test source: {len(checks)} checks, {sum(1 for ok, _ in checks if not ok)} failed")
sys.exit(fails)
