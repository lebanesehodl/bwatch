#!/usr/bin/env python3
"""Host test for the watch's charge state and battery figure, run by build.sh.

The sketch's own chargeState(), batteryVolts(), battVoltsTrue(), curvePct(),
lastLoggedPct(), chgRate(), endRun(), timeSane(), batteryPct() and
batteryPctShown() are extracted unchanged from BitcoinChronograph.ino and
run against stubs: the USB-detect and CHG_STAT pins, the ADC (on the cable
it reads the charger's rail, off it the cell), millis(), the RTC clock,
Preferences and the hourly log in flash. The checks are what an honest
figure is, so a sketch that claims full from the rail fails them: run
against #42 (9524d7a) or main (f5dbed1) it reproduces OP's Dec 18 sequence,
~10% -> 100% after 5 min with the pin HIGH -> 40% unplugged -> ~45%.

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


def extract(sig):
    p = src.index(sig)
    q = src.index("\n  }\n", p) + len("\n  }")
    return src[p:q]


names = ["  int chargeState() {", "  float batteryVolts() {", "  float battVoltsTrue() {",
         "  float curvePct(float v) {", "  int lastLoggedPct() {", "  float chgRate() {",
         "  void endRun(int endPct) {", "  bool timeSane(uint32_t t) {",
         "  float batteryPct() {", "  int batteryPctShown() {"]
if "  void cableOut() {" in src:          # the fix's one place that ends a plug-in
    names.append("  void cableOut() {")
if "  bool cellVolts(float &v) {" in src:   # a sample of the cell, or none
    names.append("  bool cellVolts(float &v) {")
for n in ("  static float median5(float *s) {", "  float trueVolts(float raw) {"):
    if n in src:
        names.append(n)
if "  void cableGone() {" in src:            # every observed disconnect
    names.append("  void cableGone() {")
methods = "\n".join(extract(n) for n in names)
# JOE's battery figure (the #42 stack's JOE face), the lines between its
# glyph and its walker taken from drawJoeFace() unchanged
if "  void drawJoeFace() {" in src:
    _j = src.index("  void drawJoeFace() {")
    _a = src.index("    drawBattery(16, 160);\n", _j) + len("    drawBattery(16, 160);\n")
    _b = src.index("    drawWalker(80, 156);", _a)
    methods = ("#define HAVE_JOE_BATT 1\n" + methods +
               "\n  // JOE's battery figure, from drawJoeFace()\n  void joeBattery() {\n" + src[_a:_b] + "  }\n")
# the dock's teardown, after its own debounced pin reads saw the cable go
# (from its exit line to its end, unchanged)
_d = src.index("  void dockedLoop() {")
_t = src.index('    Serial.println(dockOffExit ? "[dock] exit (OFFLINE)" : "[dock] exit (usb removed)");', _d)
_e = src.index("\n  }\n", _t) + len("\n  }")
methods += "\n  void dockTeardown() {\n" + src[_t:_e] + "\n"
if "  bool cellVolts(float &v) {" in src:
    methods = "#define HAVE_CELLVOLTS 1\n" + methods

pre = r'''
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <string>
#include <vector>
#if __has_include("battery_latch.h")
#include "battery_latch.h"
#define HAVE_LATCH 1
#endif
#if __has_include("charge_state.h")
#include "charge_state.h"
#endif
#define USB_DET_PIN 21
#define CHG_STAT_PIN 10
#define M_JOE 11
#define INPUT 0
#define INPUT_PULLUP 1
#define LOW 0
#define HIGH 1
#define VLOG_N 72
#define VLOG_CHG 0xFF
#define CHG_RATE_DEFAULT 3.00f
#define CHG_RATE_MAX 5.00f
#define USB_SETTLE_MIN 3
#define CHG_EST_CAP 95
// the world
static bool usbIn = false;           // the cable
static bool statLow = false;         // the charge IC's status pin
static float cellV = 3.70f;          // what the cell reads off the cable, raw
static float railV = 3.92f;          // what the ADC reads on the cable, raw
// the cable moving during a reading: after ADC read number flipAt (counted
// from when flipAt is set), the cable goes in or out (Bitcoin's 15ac37e case)
static int flipAt = -1, flipAt2 = -1, adcReads = 0;
static int flipBeforeAt = -1, railReads = 0;   // a flip just before read N; reads taken on the rail
static unsigned long nowMs = 0;      // millis() since this boot
static uint32_t nowS = 1797580800;   // the RTC, unix seconds
unsigned long millis() { return nowMs; }
void delay(unsigned long) {}
void delayMicroseconds(unsigned) {}
void pinMode(int, int) {}
static int pinFlipAt = -1, pinFlipAt2 = -1, pinFlipAt3 = -1, pinFlipAt4 = -1, usbPinReads = 0;
int digitalRead(int pin) {
  if (pin == USB_DET_PIN) {
    ++usbPinReads;
    if (usbPinReads == pinFlipAt || usbPinReads == pinFlipAt2 ||
        usbPinReads == pinFlipAt3 || usbPinReads == pinFlipAt4) usbIn = !usbIn;
    return usbIn ? 1 : 0;
  }
  if (pin == CHG_STAT_PIN) return statLow ? LOW : HIGH;
  return HIGH;
}
struct SerialT { int printf(const char*, ...) { return 0; } void println(const char*) {} } Serial;
#define WIFI_OFF 0
struct WiFiT { void mode(int) {} } WiFi;
void btStop() {}
// the panel's text, as JOE's battery figure prints it: every string, in order
struct DisplayT {
  std::vector<std::string> printed; int x = 0, y = 0;
  void setCursor(int cx, int cy) { x = cx; y = cy; }
  void print(const char *t) { printed.push_back(t); }
  void printf(const char *f, ...) {
    char b[64]; va_list ap; va_start(ap, f); vsnprintf(b, sizeof b, f, ap); va_end(ap);
    printed.push_back(b);
  }
} display;
static int dispMode = 0;
static float learnedRate = -1;
struct Preferences {
  bool begin(const char*, bool) { return true; } void end() {}
  float getFloat(const char*, float d) { return d; }
  void putFloat(const char *k, float v) { if (!strcmp(k, "chgRate")) learnedRate = v; }
};
// RTC state: a power-on (reset() puts it back)
static uint8_t vlog[VLOG_N]; static uint8_t vlogIdx;
static bool chgSeenOn; static uint32_t usbSeenWake;
static float minVoltSeen; static uint32_t minVoltWake; static uint8_t minVoltFlags;
static uint32_t runStartT; static int8_t runStartPct; static uint8_t runProf;
static int8_t chgFromPct; static uint32_t chgFromT; static bool chgLearned;
static int8_t shownBattPct;
#ifdef HAVE_LATCH
static BattWin battWin;
#endif
static float runH[3] = {42, 48, 54}; static uint8_t battProfile = 0;
static float battFullV = 3.92f;
static uint32_t wakeMin;
static bool travelActive = false;
struct W {
  bool inDocked = false;
  bool dockOffExit = false;        // OFFLINE's dock exit (offline_dock_test): never here, the cable goes
  uint32_t dockPriceMin = 0;        // the sketch's member: the dock's light price stamp
  bool battEstimated = false;
  float chgRateCache = -1.0f;
  uint32_t rtcNow() { return nowS; }
  float rawVolts() {
    ++adcReads;
    if (adcReads == flipBeforeAt) { usbIn = !usbIn; flipBeforeAt = -1; }   // this read is the new state's
    float v = usbIn ? railV : cellV;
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
static void reset(float bfv) {
  memset(vlog, 0, sizeof vlog); vlogIdx = 0;
  chgSeenOn = false; usbSeenWake = 0;
  minVoltSeen = 9.9f; minVoltWake = 0; minVoltFlags = 0;
  runStartT = 0; runStartPct = -1; runProf = 0;
  chgFromPct = -1; chgFromT = 0; chgLearned = false; shownBattPct = -1;
#ifdef HAVE_LATCH
  memset(&battWin, 0, sizeof battWin);
#endif
  battFullV = bfv; wakeMin = 0; nowMs = 0; learnedRate = -1;
  usbIn = false; statLow = false; flipAt = -1; flipAt2 = -1; adcReads = 0;
  flipBeforeAt = -1; railReads = 0;
  pinFlipAt = -1; pinFlipAt2 = -1; pinFlipAt3 = -1; pinFlipAt4 = -1; usbPinReads = 0;
  w = W();
}
// one wake: what the face would draw (the glyph and the number both read here)
struct Seen { int cs; int pct; bool est; const char *about; const char *tag; };
#ifdef CHARGE_ABOUT_MAX
static const char *aboutLine(int cs) { return cs == 0 ? "Pwr  bat" : chargeAboutLine(cs, chgSeenOn); }
static const char *tagOf(int cs) { return cs == 0 ? "" : chargeTag(cs); }
#else                                   // before the fix: the raw pin, and CHG on any cable
static const char *aboutLine(int cs) { return cs == 0 ? "Pwr  bat" : (statLow ? "USB  CHARGING" : "USB  IDLE"); }
static const char *tagOf(int cs) { return cs == 0 ? "" : "CHG"; }
#endif
static Seen wake() {
  Seen s; s.pct = w.batteryPctShown(); s.est = w.battEstimated; s.cs = w.chargeState();
  s.about = aboutLine(s.cs); s.tag = tagOf(s.cs); return s;
}
static void minutes(int m) { for (int i = 0; i < m; i++) { nowMs += 60000; nowS += 60; wakeMin++; } }
static const char *nm(int cs) { return cs == 0 ? "cell" : cs == 1 ? "charging" : cs == 2 ? "FULL" : "unknown"; }

// Dec 18 on OP's watch: the pin never goes LOW
static void opSequence(float bfv) {
  char what[160];
  reset(bfv);
  vlog[0] = (uint8_t)(3.375f * 50.0f + 0.5f); vlogIdx = 1;   // the boot loop's last sample
  usbIn = true;
  Seen a = wake();
  minutes(5);
  Seen b = wake();
  cellV = 3.75f; usbIn = false; minutes(0);
  Seen c = wake();
  usbIn = true;
  Seen d = wake();
  minutes(2);
  Seen e = wake();
  std::printf("  [battFullV %.2f] plug-in %s %s%d%% | 5 min %s %s%d%% | unplugged %d%% | 2 min back %s %s%d%%\n",
              bfv, nm(a.cs), a.est ? "~" : "", a.pct, nm(b.cs), b.est ? "~" : "", b.pct, c.pct,
              nm(e.cs), e.est ? "~" : "", e.pct);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): 5 min on the cable with the pin HIGH is not 100%%", bfv);
  check(!(b.pct == 100 && !b.est), what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): never FULL without the IC seen charging", bfv);
  check(a.cs != 2 && b.cs != 2 && d.cs != 2 && e.cs != 2, what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): never 'charging' either: the pin never said so", bfv);
  check(a.cs != 1 && b.cs != 1 && d.cs != 1 && e.cs != 1, what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): every figure on the cable is a marked estimate, at most 95", bfv);
  check(a.est && b.est && d.est && e.est && b.pct <= 95 && e.pct <= 95, what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): unplugged, the cell is measured, not carried over", bfv);
  check(c.cs == 0 && !c.est && c.pct >= 0, what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): About says USB  FULL UNKNOWN throughout (%s / %s)", bfv, b.about, e.about);
  check(!strcmp(a.about, "USB  FULL UNKNOWN") && !strcmp(b.about, "USB  FULL UNKNOWN") &&
        !strcmp(e.about, "USB  FULL UNKNOWN"), what);
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): the corner tag is USB, never CHG (%s)", bfv, b.tag);
  check(!strcmp(a.tag, "USB") && !strcmp(b.tag, "USB") && !strcmp(e.tag, "USB"), what);
}

// the same unit left on the cable for ten hours
static void longCharge(float bfv) {
  char what[160];
  reset(bfv);
  cellV = 3.70f;
  Seen s0 = wake();                       // on the cell first: a measured start
  (void)s0;
  usbIn = true;
  int full = 0, charging = 0, over = 0, unmarked = 0, dockOpens = 0;
  for (int m = 0; m < 600; m++) {
    Seen s = wake();
    if (s.cs == 2) { full++; dockOpens++; }
    if (s.cs == 1) charging++;
    if (s.pct > 95) over++;
    if (!s.est) unmarked++;
    minutes(1);
  }
  snprintf(what, sizeof what, "10 h on the cable, pin HIGH (battFullV %.2f): FULL %d times, the dock gate opened %d times (want 0, 0)",
           bfv, full, dockOpens);
  check(full == 0 && dockOpens == 0, what);
  snprintf(what, sizeof what, "10 h on the cable, pin HIGH (battFullV %.2f): 'charging' %d, over 95%% %d, unmarked %d (want 0, 0, 0)",
           bfv, charging, over, unmarked);
  check(charging == 0 && over == 0 && unmarked == 0, what);
  check(learnedRate < 0, "10 h, pin HIGH: no charge rate learned from a charge never seen");
}

// a working charger: LOW while it charges, then it terminates
static void genuine(float bfv) {
  char what[160];
  reset(bfv);
  cellV = 3.80f;
  Seen s0 = wake();                       // measured on the cell
  usbIn = true; statLow = false;
  Seen p = wake();                        // the plug-in wake, before the IC starts
  statLow = true; minutes(1);
  Seen c1 = wake();
  bool estOk = true, chg = true;
  for (int m = 0; m < 40; m++) {
    minutes(1); Seen s = wake();
    if (s.cs != 1) chg = false;
    if (!s.est || s.pct > 95) estOk = false;
  }
  statLow = false; minutes(1);
  Seen f = wake();
  std::printf("  [battFullV %.2f] working charger: from %d%%, plug-in %s, LOW %s ~%d%%, after 40 min %s %d%%%s, rate %.2f %%/min\n",
              bfv, s0.pct, nm(p.cs), nm(c1.cs), c1.pct, nm(f.cs), f.pct, f.est ? " (est)" : "", learnedRate);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): the plug-in wake before the IC starts claims nothing", bfv);
  check(p.cs != 2 && p.cs != 1, what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): CHARGING while the pin is LOW, a marked estimate up to 95", bfv);
  check(c1.cs == 1 && chg && estOk, what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): LOW then HIGH is FULL and 100%%, measured by the IC", bfv);
  check(f.cs == 2 && f.pct == 100 && !f.est, what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): About goes FULL UNKNOWN, CHARGING, FULL; the tag USB, CHG, USB", bfv);
  check(!strcmp(p.about, "USB  FULL UNKNOWN") && !strcmp(c1.about, "USB  CHARGING") && !strcmp(f.about, "USB  FULL") &&
        !strcmp(p.tag, "USB") && !strcmp(c1.tag, "CHG") && !strcmp(f.tag, "USB"), what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): the charge rate is learned from it", bfv);
  check(learnedRate > 0.2f && learnedRate <= 5.0f, what);
  // after full, the IC tops the cell up: still full (chgLearned)
  statLow = true; minutes(1);
  Seen t = wake();
  snprintf(what, sizeof what, "working charger (battFullV %.2f): a top-up after full stays 100 (chgLearned)", bfv);
  check(t.cs == 1 && t.pct == 100 && chgLearned, what);
  statLow = false; minutes(1);
  // unplugged after full: the cell is measured afresh
  cellV = 3.90f; usbIn = false;
  Seen u = wake();
  snprintf(what, sizeof what, "working charger (battFullV %.2f): unplugged after full, the cell is measured", bfv);
  check(u.cs == 0 && !u.est, what);
  // replugged at the top: the IC stays silent (above its recharge threshold)
  usbIn = true; statLow = false;
  bool noFull = true, marked = true;
  for (int m = 0; m < 30; m++) { Seen s = wake(); if (s.cs == 2) noFull = false; if (!s.est) marked = false; minutes(1); }
  snprintf(what, sizeof what, "working charger (battFullV %.2f): replugged with the IC silent, no FULL from the last charge", bfv);
  check(noFull && !chgSeenOn, what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): and its figure is a marked estimate", bfv);
  check(marked, what);
}

// A's review of 3268c8d: the cable comes out and goes back in with nothing
// drawn between, only a chargeState() call seeing it out. The plug-in must
// end anyway.
static void noRenderReplug(float bfv) {
  char what[160];
  reset(bfv);
  cellV = 3.80f;
  vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;   // the hourly log's last sample on the cell
  wake();
  usbIn = true; statLow = true;
  wake();
  minutes(12); wake();
  statLow = false; minutes(1);
  Seen full = wake();
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): setup, a real FULL learned", bfv);
  check(full.cs == 2 && full.pct == 100 && chgLearned, what);
  usbIn = false;
  int off = w.chargeState();             // seen out, nothing drawn
  usbIn = true; statLow = false;         // back in before any draw, the IC silent
  Seen again = wake();
  std::printf("  [battFullV %.2f] no-render replug (A): off cs=%d, replug %s %s%d%%, learned=%d\n",
              bfv, off, nm(again.cs), again.est ? "~" : "", again.pct, chgLearned);
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): the silent IC does not inherit 100%%", bfv);
  check(!(again.pct == 100 && !again.est), what);
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): the figure stays a marked estimate, at most 95", bfv);
  check(again.est && again.pct <= 95 && !chgLearned, what);
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): a new plug-in, timed from the replug", bfv);
  check(chgFromT == nowS, what);
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): its start is the last reading on the cell, the hourly log's", bfv);
  check(chgFromPct == w.lastLoggedPct(), what);

  // and with nothing on the cell to go on (an empty log): unknown, --%
  reset(bfv);
  cellV = 3.80f; wake();
  usbIn = true; statLow = true; wake(); minutes(12); wake();
  statLow = false; minutes(1); wake();
  usbIn = false; w.chargeState();
  usbIn = true;
  Seen none = wake();
  snprintf(what, sizeof what, "no-render replug, empty log (battFullV %.2f): --%%, not the last plug-in's 100%% (%d%%)", bfv, none.pct);
  check(none.pct == -1 && none.cs == 3, what);

  // the same with OP's silent unit, two hours in: the estimate restarts
  reset(bfv);
  cellV = 3.70f;
  vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;
  wake();
  usbIn = true;
  wake(); minutes(120);
  Seen late = wake();
  usbIn = false; w.chargeState();        // out, nothing drawn
  usbIn = true;
  Seen back = wake();
  snprintf(what, sizeof what, "no-render replug, silent unit (battFullV %.2f): the estimate restarts (%d%% -> %d%%)",
           bfv, late.pct, back.pct);
  check(back.est && back.pct <= late.pct && chgFromT == nowS, what);

  // out with nothing drawn, then the first draw on the cell: measured afresh
  reset(bfv);
  cellV = 3.70f; wake();
  usbIn = true; wake(); minutes(60);
  Seen onUsb = wake();
  usbIn = false; w.chargeState();        // seen out
  cellV = 3.75f; minutes(1);
  Seen cell = wake();
  snprintf(what, sizeof what, "no-render unplug (battFullV %.2f): the first figure on the cell is measured (%d%%, was ~%d%%)",
           bfv, cell.pct, onUsb.pct);
  check(cell.cs == 0 && !cell.est && runStartT != 0 && runStartPct == cell.pct, what);
}

// LOW at the plug-in, HIGH a minute later: a stop not yet confirmed
static void unsettledStop(float bfv) {
  char what[160];
  reset(bfv);
  cellV = 3.95f; wake();
  usbIn = true; statLow = true;
  Seen c = wake();
  statLow = false; minutes(1);
  Seen u = wake();
  minutes(3);
  Seen f = wake();
  std::printf("  [battFullV %.2f] unsettled stop: %s -> %s -> %s\n", bfv, c.about, u.about, f.about);
  snprintf(what, sizeof what, "unsettled stop (battFullV %.2f): CHECKING, tag USB, not FULL, not charging", bfv);
  check(u.cs == 3 && !strcmp(u.about, "USB  CHECKING") && !strcmp(u.tag, "USB") && u.est, what);
  snprintf(what, sizeof what, "unsettled stop (battFullV %.2f): then FULL once the cable has settled", bfv);
  check(f.cs == 2 && !strcmp(f.about, "USB  FULL") && f.pct == 100, what);
}

// Plugged in at 100%: the estimate is still capped (Bitcoin's 15ac37e case,
// where the start raised it back past the cap)
static void fromFull(float bfv) {
  char what[160];
  for (int ic = 0; ic < 2; ic++) {
    reset(bfv);
    cellV = bfv + 0.02f;                        // a full cell, measured
    Seen c = wake();
    usbIn = true; statLow = ic == 1;
    Seen a = wake();
    minutes(30);
    Seen b = wake();
    std::printf("  [battFullV %.2f] from %d%% on the cell, %s: %s%d%% then %s%d%%\n", bfv, c.pct,
                ic ? "charging" : "silent IC", a.est ? "~" : "", a.pct, b.est ? "~" : "", b.pct);
    snprintf(what, sizeof what, "from full (battFullV %.2f, %s): measured 100%% on the cell", bfv, ic ? "charging" : "silent IC");
    check(c.cs == 0 && c.pct == 100 && !c.est, what);
    snprintf(what, sizeof what, "from full (battFullV %.2f, %s): on the cable it is ~95 at most, never ~100", bfv, ic ? "charging" : "silent IC");
    check(a.est && b.est && a.pct <= 95 && b.pct <= 95 && a.pct >= 0, what);
  }
}

// The cable going out, or in, at every point of a reading: a rail sample is
// never published as the cell's figure
static void cableMidReading(float bfv) {
  char what[200];
  reset(bfv); cellV = 3.62f;                    // the cell, measured clean
  int cellPct = wake().pct;
  int badOut = 0, badIn = 0, blanks = 0, firstBad = -1;
  for (int k = 1; k <= 24; k++) {
    // out: a silent IC for an hour, then the cable leaves after read k
    reset(bfv); cellV = 3.62f;
    vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;
    wake();
    usbIn = true; minutes(60); wake();
    adcReads = 0; flipAt = k;
    Seen o = wake();
    if (o.cs == 0 && !o.est && o.pct >= 0 && o.pct != cellPct) { badOut++; if (firstBad < 0) firstBad = k; }
    if (o.pct < 0) blanks++;
    // in: on the cell, then the cable arrives after read k
    reset(bfv); cellV = 3.62f;
    wake();
    adcReads = 0; flipAt = k;
    Seen i = wake();
    if ((i.cs == 0 && !i.est && i.pct >= 0 && i.pct != cellPct) || (i.cs != 0 && !i.est && i.pct >= 0)) badIn++;
  }
  std::printf("  [battFullV %.2f] cable moving mid-reading, 24 points each way: cell %d%%, %d out / %d in wrong, %d blank\n",
              bfv, cellPct, badOut, badIn, blanks);
  snprintf(what, sizeof what, "cable out mid-reading (battFullV %.2f): never the rail as the cell's figure (%d wrong, first at read %d)",
           bfv, badOut, firstBad);
  check(badOut == 0, what);
  snprintf(what, sizeof what, "cable in mid-reading (battFullV %.2f): never a plain rail figure (%d wrong)", bfv, badIn);
  check(badIn == 0, what);
  snprintf(what, sizeof what, "cable moving once mid-reading (battFullV %.2f): the retry still gives a figure (%d blank)", bfv, blanks);
  check(blanks == 0, what);
  // the cable out at the Nth read of the detect pin, from an hour on a silent
  // IC (Bitcoin's 15ac37e model, indexed by pin reads): a plain figure is the
  // cell's, and the wake after is the cell's measured figure
  { int bad = 0, staleNext = 0;
    for (int k = 1; k <= 16; k++) {
      reset(bfv); cellV = 3.62f;
      vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;
      wake(); usbIn = true; minutes(60); wake();
      usbPinReads = 0; pinFlipAt = k;
      Seen o = wake();
      pinFlipAt = -1; usbIn = false;             // out by now, whichever read saw it
      Seen n = wake();
      if (o.pct >= 0 && !o.est && o.pct != cellPct) bad++;
      if (!(n.cs == 0 && !n.est && n.pct == cellPct)) staleNext++;
    }
    snprintf(what, sizeof what, "cable out at each pin read (battFullV %.2f): no rail figure (%d), the next wake measured (%d not)",
             bfv, bad, staleNext);
    check(bad == 0 && staleNext == 0, what); }
  // a pulse during the first try and another during the retry, the cable out
  // at the end: no figure this time, then the cell's own once it holds still
  // (pin reads: 1 the state, 2-7 the first try's checks; pulses at 2-3, 4-5)
  reset(bfv); cellV = 3.62f;
  vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;   // an estimate would have a start
  wake();
  usbPinReads = 0; pinFlipAt = 2; pinFlipAt2 = 3; pinFlipAt3 = 4; pinFlipAt4 = 5;
  Seen t = wake();
  pinFlipAt = pinFlipAt2 = pinFlipAt3 = pinFlipAt4 = -1;
  Seen n = wake();
  std::printf("  [battFullV %.2f] a pulse in each try: %s%d%%, then %s%d%%\n", bfv,
              t.est ? "~" : "", t.pct, n.est ? "~" : "", n.pct);
  snprintf(what, sizeof what, "pulse in each try (battFullV %.2f): no figure this time (%d%%), then the cell's measured", bfv, t.pct);
  check(t.pct == -1 && !t.est && n.cs == 0 && !n.est && n.pct == cellPct, what);
  // CELL -> USB -> CELL inside one reading, both ends on the cell (Bitcoin's
  // review of 3a2a53c): every pair of ADC reads, and every pair of reads of
  // the detect pin. Never a plain figure but the cell's.
  int pulseWrong = 0, pulseFirstA = -1, pulseFirstB = -1, pulses = 0;
  for (int mode = 0; mode < 2; mode++)
    for (int a = 1; a <= 16; a++)
      for (int b = a + 1; b <= 17; b++) {
        reset(bfv); cellV = 3.62f;
        wake();
        if (mode == 0) { adcReads = 0; flipAt = a; flipAt2 = b; }
        else           { usbPinReads = 0; pinFlipAt = a; pinFlipAt2 = b; }
        Seen q = wake();
        flipAt = flipAt2 = pinFlipAt = pinFlipAt2 = -1; usbIn = false;
        pulses++;
        if (q.pct >= 0 && !q.est && q.pct != cellPct) {
          pulseWrong++; if (pulseFirstA < 0) { pulseFirstA = a; pulseFirstB = b; }
        }
      }
  std::printf("  [battFullV %.2f] cable in and out inside one reading: %d pulses, %d wrong\n", bfv, pulses, pulseWrong);
  snprintf(what, sizeof what, "pulse mid-reading (battFullV %.2f): never a rail figure as the cell's (%d wrong, first %d-%d)",
           bfv, pulseWrong, pulseFirstA, pulseFirstB);
  check(pulseWrong == 0, what);
  // a cable in and out at each point: the cell's figure or none, never more
  // than two tries (the pin is read a bounded number of times)
  { int ok = 0, maxReads = 0;
    for (int a = 1; a <= 40; a += 2) {
      reset(bfv); cellV = 3.62f; wake();
      usbPinReads = 0; pinFlipAt = a; pinFlipAt2 = a + 1;
      w.batteryPctShown();
      int reads = usbPinReads;
      Seen q = wake();
      pinFlipAt = pinFlipAt2 = -1; usbIn = false;
      if (reads > maxReads) maxReads = reads;
      if (q.pct == -1 || q.pct == cellPct) ok++;
    }
    snprintf(what, sizeof what, "pulse mid-reading (battFullV %.2f): the cell's figure or none at every point, %d pin reads at most",
             bfv, maxReads);
    check(ok == 20 && maxReads <= 14, what); }
#ifdef HAVE_CELLVOLTS
  // cellVolts() itself under every pulse: the cell's median, or none
  { int bad = 0;
    for (int mode = 0; mode < 3; mode++)
      for (int a = 1; a <= 7; a++)
        for (int b = a + 1; b <= 8; b++) {
          reset(bfv); cellV = 3.62f;
          if (mode == 0)      { adcReads = 0; flipAt = a; flipAt2 = b; }
          else if (mode == 1) { usbPinReads = 0; pinFlipAt = a; pinFlipAt2 = b; }
          else                { adcReads = 0; flipBeforeAt = a; flipAt = b > a ? b : a; }
          railReads = 0;
          float v = 0; bool okv = w.cellVolts(v);
          flipAt = flipAt2 = pinFlipAt = pinFlipAt2 = flipBeforeAt = -1; usbIn = false;
          // the cell's median, and no read of the rail anywhere inside it
          if (okv && (v != cellV || railReads > 0)) bad++;
        }
    snprintf(what, sizeof what, "pulse (battFullV %.2f): cellVolts() never returns a rail median (%d wrong)", bfv, bad);
    check(bad == 0, what); }
#endif
#ifdef HAVE_CELLVOLTS
  // the hourly log's sample: the cell's, or none
  int wrong = 0;
  for (int k = 1; k <= 6; k++)
    for (int dir = 0; dir < 2; dir++) {
      reset(bfv); cellV = 3.62f; usbIn = dir == 1;
      adcReads = 0; flipAt = k;
      float v = 0; bool ok = w.cellVolts(v);
      if (ok && v != cellV) wrong++;
      if (dir == 1 && ok) wrong++;              // it started on the cable
    }
  snprintf(what, sizeof what, "hourly log (battFullV %.2f): cellVolts() is the cell's, or none (%d wrong)", bfv, wrong);
  check(wrong == 0, what);
#else
  snprintf(what, sizeof what, "hourly log (battFullV %.2f): no cellVolts(): the state is read before the sample only", bfv);
  check(false, what);
#endif
}

// The dock leaves on its own debounced pin reads, with no chargeState() call
// between; a silent replug must not inherit the last plug-in's FULL
static void dockUnplug(float bfv) {
  char what[200];
  reset(bfv);
  cellV = 3.80f * bfv / 4.20f;
  vlog[0] = (uint8_t)(cellV * 50.0f + 0.5f); vlogIdx = 1;   // the hourly log's last
  wake();
  usbIn = true; statLow = true; wake(); minutes(12); wake();
  statLow = false; minutes(1);
  Seen f = wake();
  snprintf(what, sizeof what, "dock unplug (battFullV %.2f): a genuine FULL first", bfv);
  check(f.cs == 2 && chgLearned, what);
  w.inDocked = true;
  usbIn = false;                                // the dock's six low reads saw it
  w.dockTeardown();
  usbIn = true; statLow = false;                // replugged, the IC silent
  Seen r = wake();
  std::printf("  [battFullV %.2f] dock exit then silent replug: %s %s%d%%, seen LOW %d, learned %d\n", bfv,
              nm(r.cs), r.est ? "~" : "", r.pct, chgSeenOn, chgLearned);
  snprintf(what, sizeof what, "dock unplug (battFullV %.2f): the replug is a new plug-in, UNKNOWN, ~95 at most, not FULL", bfv);
  check(!w.inDocked && r.cs == 3 && !chgSeenOn && !chgLearned && r.est && r.pct <= 95, what);
  minutes(USB_SETTLE_MIN + 1);
  Seen s2 = wake();
  snprintf(what, sizeof what, "dock unplug (battFullV %.2f): and still not FULL once settled, the IC silent", bfv);
  check(s2.cs == 3, what);
  // the settle clock restarts too: after the dock's exit, a replug whose IC
  // charges and stops within a minute is still being confirmed, not FULL
  w.inDocked = true; usbIn = false; w.dockTeardown();
  usbIn = true; statLow = true; wake();
  statLow = false; minutes(1);
  Seen q = wake();
  snprintf(what, sizeof what, "dock unplug (battFullV %.2f): a quick LOW then HIGH after the replug is CHECKING, not FULL (%s)", bfv, nm(q.cs));
  check(q.cs == 3 && chgSeenOn, what);
}

// The figure on the cell after an unplug, on the stack with #30's latch
// (battery_latch.h): #47's cableOut() ends the plug-in and empties the
// latch, the first reading on the cell is the run's start level, and from
// there the latch takes the best of its first minutes, one figure a minute
static void latchAfterUnplug(float bfv) {
#ifdef HAVE_LATCH
  char what[220];
  reset(bfv); cellV = 3.80f; wake();
  usbIn = true; wake(); minutes(30); wake();         // half an hour on the cable
  usbIn = false; cellV = 3.60f; minutes(1);
  Seen a = wake();                                   // the first on the cell, low after the radio
  int start = runStartPct; bool runFromNow = runStartT == nowS;
  nowS += 10; cellV = 3.66f; Seen a2 = wake();       // later in the same minute: the same figure
  minutes(1); cellV = 3.80f; Seen b = wake();        // a minute on, the cell's real level
  minutes(1); Seen c = wake();
  std::printf("  [battFullV %.2f] after the unplug: %d, same minute %d, then %d, %d; run start %d\n",
              bfv, a.pct, a2.pct, b.pct, c.pct, start);
  snprintf(what, sizeof what, "latch (battFullV %.2f): the first figure on the cell is a reading, and the run's start (%d, %d)", bfv, a.pct, start);
  check(a.cs == 0 && a.pct >= 0 && !a.est && start == a.pct && runFromNow, what);
  snprintf(what, sizeof what, "latch (battFullV %.2f): one figure a minute (%d, %d)", bfv, a.pct, a2.pct);
  check(a2.pct == a.pct, what);
  snprintf(what, sizeof what, "latch (battFullV %.2f): a low first reading does not stick, the start window lets it rise (%d -> %d)", bfv, a.pct, b.pct);
  check(b.pct > a.pct && c.pct == b.pct, what);
  snprintf(what, sizeof what, "latch (battFullV %.2f): the run's start stays the first reading (%d)", bfv, runStartPct);
  check(runStartPct == start, what);
#else
  (void)bfv;
#endif
}
// JOE keeps its own screen on the cable (no card), so its battery figure
// says only what it knows: the live reading on the cell, the ~ estimate
// charging, 100 at FULL, and USB, not a figure, when the IC says nothing
// (UNKNOWN, CHECKING): the held reading on battery has no label there
static void joeBatt(float bfv) {
  char what[200];
#ifndef HAVE_JOE_BATT
  (void)bfv; (void)what;
#else
  auto line = [](void) { display.printed.clear(); w.joeBattery();
                         std::string o; for (auto &x : display.printed) o += x; return o; };
  auto digit = [](const std::string &t) { return t.find_first_of("0123456789") != std::string::npos; };
  // OP's unit: the IC never says anything
  reset(bfv); cellV = 3.80f; dispMode = M_JOE; wake();
  std::string onCell = line();
  usbIn = true; minutes(1); wake();
  std::string unk = line();
  minutes(5); std::string unk5 = line();
  // a working charger: charging, then HIGH again before it settles
  // (CHECKING), then settled (FULL), as the card's own sequence
  reset(bfv); cellV = 3.80f; dispMode = M_JOE; wake();
  usbIn = true; wake();
  statLow = true; minutes(1); wake();
  std::string chg = line();
  statLow = false; minutes(1); wake();               // HIGH again, unsettled: CHECKING
  std::string chk = line(); int chkCs = w.chargeState();
  minutes(10); wake();                               // settled HIGH after LOW: FULL
  std::string full = line(); int fullCs = w.chargeState();
  reset(bfv); dispMode = M_JOE; usbIn = true; wake();   // no reading at all
  std::string none = line();
  std::printf("  [battFullV %.2f] JOE battery: cell '%s', unknown '%s', charging '%s', checking '%s', none '%s'\n",
              bfv, onCell.c_str(), unk.c_str(), chg.c_str(), chk.c_str(), none.c_str());
  snprintf(what, sizeof what, "JOE (battFullV %.2f): on the cell, the live figure, no ~ ('%s')", bfv, onCell.c_str());
  check(digit(onCell) && onCell.find('~') == std::string::npos && onCell.find('%') != std::string::npos, what);
  snprintf(what, sizeof what, "JOE (battFullV %.2f): UNKNOWN says USB, no figure, then or later ('%s', '%s')", bfv, unk.c_str(), unk5.c_str());
  check(unk == "USB" && unk5 == "USB", what);
  snprintf(what, sizeof what, "JOE (battFullV %.2f): CHARGING shows the ~ estimate ('%s')", bfv, chg.c_str());
  check(!chg.empty() && chg[0] == '~' && digit(chg), what);
  snprintf(what, sizeof what, "JOE (battFullV %.2f): CHECKING says USB ('%s'), and with no reading at all too ('%s')", bfv, chk.c_str(), none.c_str());
  check(chkCs == 3 && chk == "USB" && none == "USB", what);
  snprintf(what, sizeof what, "JOE (battFullV %.2f): FULL from the IC shows 100%% ('%s', state %d)", bfv, full.c_str(), fullCs);
  check(fullCs == 2 && full == "100%", what);
#endif
}
int main() {
  for (float bfv : { 3.92f, 4.20f }) { joeBatt(bfv); latchAfterUnplug(bfv); }
  for (float bfv : { 3.92f, 4.20f }) { dockUnplug(bfv); }
  for (float bfv : { 3.92f, 4.20f }) { opSequence(bfv); longCharge(bfv); genuine(bfv); noRenderReplug(bfv); unsettledStop(bfv);
                                       fromFull(bfv); cableMidReading(bfv); }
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

# The dock: it opens on its own only on CS_FULL, and by hand with a button
# held while plugging in. Checked in the sketch's own dockedLoop().
dock = extract("  void dockedLoop() {")
checks = []
force = dock.find("bool force = (digitalRead(MENU_BTN_PIN) == BTN_ACTIVE ||")
gate = dock.find("if (!force && chargeState() != CS_FULL) {")
checks.append((force >= 0 and gate > force, "dock: a held button forces it; otherwise it waits for CS_FULL"))
checks.append(("chargeState() != 2" not in dock and "chargeState() == 2" not in dock,
               "dock: no bare state numbers left in the dock's decisions"))
# The bolt on the glyph means charging: only CS_CHARGING draws it
glyph = extract("  void drawBattery(int x, int y) {")
checks.append(("bool charging = (cs == CS_CHARGING);" in glyph and "CS_UNKNOWN" not in glyph,
               "glyph: the bolt only for CS_CHARGING, never for UNKNOWN"))
# About's line and the corner tag say what the IC says (charge_state.h)
about = extract("  void myShowAbout() {")
checks.append(("chargeAboutLine(cs, chgSeenOn)" in about and "USB  IDLE" not in src and
               "digitalRead(CHG_STAT_PIN) == LOW ?" not in about,
               "About: the line comes from chargeAboutLine(), the raw pin and IDLE are gone"))
checks.append(("strlen(u) + strlen(tc) <= CHARGE_ABOUT_MAX" in about,
               "About: the temperature only where the line still fits"))
checks.append(('strcpy(tag, "CHG")' not in src and "strcpy(tag, chargeTag(chargeState()));" in src,
               "tag: CHG only via chargeTag(), never on any cable"))
# Every observed disconnect ends the plug-in in one place
checks.append(("      cableGone();\n" in extract("  int chargeState() {") and
               re.search(r"    (?:if \(!dockOffExit\) )?cableGone\(\);", dock[dock.index('[dock] exit (usb removed)'):]),
               "unplug: chargeState() and the dock's exit both end the plug-in through cableGone()"))
# The hourly log samples the cell through cellVolts(), never after a check
# made only before the sample
checks.append(("(wakeMin - vlogWake >= 60 || vlogWake == 0) && cellVolts(v)) {" in src and
               "vlogWake == 0) && chargeState() == 0) {" not in src,
               "hourly log: the sample is the cell's, the state read on both sides"))
# Back to the face as it was before the charging card (OP, Dec 20): on the
# cable the face body and the wallet's QR views draw as on the cell, the
# buttons are the face's, and the dock opens by hand only with a button held
# as it checks (no DOWN ask, no plug-in window)
face = extract("  void drawFaceBody() {")
checks.append(("drawChargeCard" not in src and "chargeCardUp" not in src and "DRAWN_CARD" not in src,
               "card: nothing draws a charging card or asks whether one is up"))
checks.append(("    if (dispMode == M_WALT && walletView > 0) {" in face and "drawFaceBodyOnce" not in src,
               "face: the face body and the wallet's QR views draw on the cable as on the cell"))
checks.append((extract("  void downPressed() {") == "  void downPressed() {\n    leaveFace(prevFace(dispMode));\n  }",
               "buttons: DOWN is the previous face, on the cable too"))
checks.append((extract("  void upPressed() {").startswith(
                   "  void upPressed() {\n    pinMode(UP_BTN_PIN, INPUT);\n    if (heldFor(UP_BTN_PIN, 600)) {"),
               "buttons: UP is the face's (held: fetch everything), on the cable too"))
checks.append((extract("  bool backPressed() {").startswith(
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
