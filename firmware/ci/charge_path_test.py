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
# the charging card and the buttons on it (Dec 18), where they exist
CARD = "  void drawChargeCard() {" in src
if CARD:
    names += ["  bool chargeCardUp() {", "  void drawChargeCard() {"]
if "  void drawFaceBodyOnce() {" in src:      # the one-draw wrapper round the face
    names.append("  void drawFaceBody() {")
    # and the menu's way back to it: menuBack(), showFaceFull() and the
    # sketch's drawWatchFace(), unchanged (Bitcoin's 9262d41 path)
    names += ["  bool menuBack() {", "  void showFaceFull() {", "  void drawWatchFace() override {"]
    CARD_WRAP = True
else:
    CARD_WRAP = False
names += ["  void downPressed() {", "  void upPressed() {"]
methods = "\n".join(extract(n) for n in names).replace("  void drawWatchFace() override {", "  void drawWatchFace() {")
if CARD_WRAP:
    # the face's real tail: its dock gate, as drawFaceBodyOnce() ends
    _f = src.index("  void drawFaceBodyOnce() {")
    _g = src.index("    #ifdef ARDUINO_ESP32S3_DEV\n    // on USB power, hand over to the realtime docked loop.", _f)
    _h = src.index("\n  }\n", _g)
    _tail = src[_g:_h].replace("dockedLoop();", "dockEntry();")
    methods = ("#define HAVE_DRAW_WRAP 1\n" + methods +
               "\n  // Watchy 1.4.15's own showWatchFace() (Watchy.cpp:665): the face is\n"
               "  // drawn first, and guiState says so only after\n"
               "  void showWatchFace(bool partialRefresh) {\n    display.setFullWindow();\n"
               "    display.epd2.asyncPowerOn();\n    drawWatchFace();\n"
               "    display.display(partialRefresh);\n    guiState = WATCHFACE_STATE;\n  }\n" +
               "\n  // the face, stubbed round its wrapper, with its own dock-gate tail\n"
               "  void drawFaceBodyOnce() {\n    chargeState();               // the face asks first, as its guard does\n"
               "    if (drawExit != 1) return;   // 0: it leaves early (a QR view, an event)\n" + _tail + "\n  }\n")
else:
    methods += "\n  void drawFaceBodyOnce() { chargeState(); if (drawExit == 1) dockEntry(); }\n"
# JOE's battery figure (the #42 stack's JOE face), the lines between its
# glyph and its walker taken from drawJoeFace() unchanged
if "  void drawJoeFace() {" in src:
    _j = src.index("  void drawJoeFace() {")
    _a = src.index("    drawBattery(16, 160);\n", _j) + len("    drawBattery(16, 160);\n")
    _b = src.index("    drawWalker(80, 156);", _a)
    methods = ("#define HAVE_JOE_BATT 1\n" + methods +
               "\n  // JOE's battery figure, from drawJoeFace()\n  void joeBattery() {\n" + src[_a:_b] + "  }\n")
if CARD:
    methods = "#define HAVE_CARD 1\n" + methods
# the dock's entry, unchanged, up to its loop: who may open it
_d0 = src.index("  void dockedLoop() {")
_entry = src[_d0:src.index("    uint8_t lastMin =", _d0)]
methods += "\n" + _entry.replace("  void dockedLoop() {", "  void dockEntry() {", 1) + \
           "    (void)lastChargeCheck;\n  }\n"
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
#define MENU_BTN_PIN 1
#define BACK_BTN_PIN 2
#define UP_BTN_PIN 3
#define DOWN_BTN_PIN 4
#define BTN_ACTIVE 1
#define M_WALT 8
#define M_JOE 11
#define M_HGHT 0
static bool heldButton = false;     // a button held through the wake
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
  if (pin >= 1 && pin <= 4) return heldButton ? BTN_ACTIVE : !BTN_ACTIVE;
  return HIGH;
}
struct SerialT { int printf(const char*, ...) { return 0; } void println(const char*) {} void begin(int) {} void flush() {} } Serial;
#define WIFI_OFF 0
struct WiFiT { int sleeps = 0; bool lastSleep = false; void mode(int) {} void setSleep(bool b) { sleeps++; lastSleep = b; } } WiFi;
void btStop() {}
// the panel, as the card draws it: every string, in order
struct GFXfont { int unused; };
GFXfont FreeMonoBold9pt7b;          // (not static: unused on a sketch with no card)
struct Epd2T { void asyncPowerOn() {} };
struct DisplayT {
  Epd2T epd2;
  void setFullWindow() {} void display(bool) {}
  std::vector<std::string> printed; int x = 0, y = 0;
  void setTextColor(int) {} void setFont(const GFXfont *) {}
  void setCursor(int cx, int cy) { x = cx; y = cy; }
  void print(const char *t) { printed.push_back(t); }
  void printf(const char *f, ...) {
    char b[64]; va_list ap; va_start(ap, f); vsnprintf(b, sizeof b, f, ap); va_end(ap);
    printed.push_back(b);
  }
} display;
static int8_t caseTempC = 99;
static int dispMode = 0;
// the GUI: the face, the menu, an app (Watchy's states)
#define WATCHFACE_STATE 0
#define MAIN_MENU_STATE 1
#define ARDUINO_ESP32S3_DEV 1
static int guiState = WATCHFACE_STATE;
static int8_t menuLevel = 0; static int menuIndex = 0;
namespace EpdFull { template <typename T> void diag(T &) {} }
typedef int esp_sleep_wakeup_cause_t;
#define ESP_SLEEP_WAKEUP_EXT0 2
#define ESP_SLEEP_WAKEUP_EXT1 3
#define ESP_SLEEP_WAKEUP_TIMER 4
static esp_sleep_wakeup_cause_t wakeCause = ESP_SLEEP_WAKEUP_EXT1;   // a press
esp_sleep_wakeup_cause_t esp_sleep_get_wakeup_cause() { return wakeCause; }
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
  uint32_t dockPriceMin = 0;        // the sketch's member: the dock's light price stamp
  bool battEstimated = false;
  // the buttons and the dock (stubs round the sketch's own methods)
  bool dockAsked = false, forceFetch = false, fetchPending = false, heldLong = false;
  bool plugInNow = false;           // the sketch's member: the cable first seen, no dock check since
  bool dockOffExit = false;         // OFFLINE's dock exit (never here: the cable goes)
  // OFFLINE (offline_mode.h): never set here, so the card, the buttons and
  // the dock gate are as before
  bool offline() { return false; } void offlineAskTry() {}
  bool pressRun = false;            // the sketch's member: this run began with a press
  // the face draw, stubbed round its wrapper: 0 leaves early (a QR view, an
  // event), 1 reaches the bottom and its dock gate
  int drawExit = 0;
  // the panel side of a face draw (stubs round the sketch's drawWatchFace())
  bool justFull = false, paintedAtStart = false, paintedDark = false, ownShow = false, inVigil = false,
       prePaint = false, fullArmed = false, menuOnGlass = false, callerFull = false;
  int drawDepth = 0;
  void displayFull() {} void partialSync() {} void deepSleep() {} void panelOff() {}
  void myShowMenu(int, bool) {} int levelPos() { return 0; }

  int leftTo = -1, radioStarts = 0;
  uint32_t lastWalletMin = 0;
  int fg() { return 1; }
  int prevFace(int m) { return m - 1; }
  int nextFace(int m) { return m + 1; }
  void leaveFace(int m) { leftTo = m; }
  bool heldFor(int, int) { return heldLong; }
  void buzz(int, int) {}
  uint32_t walletEveryMin() { return 60; }
  bool myConnectWiFi() { ++radioStarts; return true; }
  void partialRefresh() {}
  float getBatteryVoltage() { return rawVolts(); }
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
  heldButton = false; caseTempC = 99; dispMode = 0; WiFi = WiFiT(); display.printed.clear();
  guiState = WATCHFACE_STATE; menuLevel = 0; menuIndex = 0; wakeCause = ESP_SLEEP_WAKEUP_EXT1;
  w = W();
}
// one wake: what the face would draw (the glyph and the number both read here)
struct Seen { int cs; int pct; bool est; const char *about; const char *tag; int start; };
#ifdef CHARGE_ABOUT_MAX
static const char *aboutLine(int cs) { return cs == 0 ? "Pwr  bat" : chargeAboutLine(cs, chgSeenOn); }
static const char *tagOf(int cs) { return cs == 0 ? "" : chargeTag(cs); }
#else                                   // before the fix: the raw pin, and CHG on any cable
static const char *aboutLine(int cs) { return cs == 0 ? "Pwr  bat" : (statLow ? "USB  CHARGING" : "USB  IDLE"); }
static const char *tagOf(int cs) { return cs == 0 ? "" : "CHG"; }
#endif
static Seen wake() {
  Seen s; s.pct = w.batteryPctShown(); s.est = w.battEstimated; s.cs = w.chargeState();
  s.about = aboutLine(s.cs); s.tag = tagOf(s.cs); s.start = chgFromPct; return s;
}
// UNKNOWN (the IC silent, or a stop being confirmed): the figure is the last
// reading on battery, the plug-in's start, unmarked; never an estimate that
// moves with time on the cable, never anything from the rail (the card, Dec 18)
static int r5(int p) { return p < 0 ? -1 : ((p + 2) / 5) * 5; }
static bool onBatt(const Seen &s) { return s.cs == 3 && !s.est && s.pct == r5(s.start); }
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
  snprintf(what, sizeof what, "OP's sequence (battFullV %.2f): on the cable the figure is the last reading on battery, and holds (%d%% %d%%, %d%% %d%%)",
           bfv, a.pct, b.pct, d.pct, e.pct);
  check(onBatt(a) && onBatt(b) && onBatt(d) && onBatt(e) && a.pct == b.pct && d.pct == e.pct &&
        d.pct == c.pct && b.pct != 100, what);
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
  usbIn = true;
  int full = 0, charging = 0, over = 0, unmarked = 0, dockOpens = 0;
  for (int m = 0; m < 600; m++) {
    Seen s = wake();
    if (s.cs == 2) { full++; dockOpens++; }
    if (s.cs == 1) charging++;
    if (s.pct > 95) over++;
    if (!onBatt(s) || s.pct != s0.pct) unmarked++;   // the reading on battery, held
    minutes(1);
  }
  snprintf(what, sizeof what, "10 h on the cable, pin HIGH (battFullV %.2f): FULL %d times, the dock gate opened %d times (want 0, 0)",
           bfv, full, dockOpens);
  check(full == 0 && dockOpens == 0, what);
  snprintf(what, sizeof what, "10 h on the cable, pin HIGH (battFullV %.2f): 'charging' %d, over 95%% %d, not the held reading on battery %d (want 0, 0, 0)",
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
  for (int m = 0; m < 30; m++) { Seen s = wake(); if (s.cs == 2) noFull = false; if (!onBatt(s) || s.pct != u.pct) marked = false; minutes(1); }
  snprintf(what, sizeof what, "working charger (battFullV %.2f): replugged with the IC silent, no FULL from the last charge", bfv);
  check(noFull && !chgSeenOn, what);
  snprintf(what, sizeof what, "working charger (battFullV %.2f): and its figure is the reading on battery from the unplug", bfv);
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
  snprintf(what, sizeof what, "no-render replug (battFullV %.2f): the figure is the hourly log's reading on battery", bfv);
  check(onBatt(again) && again.pct == r5(w.lastLoggedPct()) && !chgLearned, what);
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

  // the same with OP's silent unit, two hours in: a new plug-in, from the log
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
  snprintf(what, sizeof what, "no-render replug, silent unit (battFullV %.2f): a new plug-in from the log's reading (%d%% -> %d%%)",
           bfv, late.pct, back.pct);
  check(onBatt(back) && back.pct == r5(w.lastLoggedPct()) && chgFromT == nowS, what);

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
  check(u.cs == 3 && !strcmp(u.about, "USB  CHECKING") && !strcmp(u.tag, "USB") && onBatt(u), what);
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
    if (ic) {
      snprintf(what, sizeof what, "from full (battFullV %.2f, charging): the estimate is ~95 at most, never ~100", bfv);
      check(a.est && b.est && a.pct <= 95 && b.pct <= 95 && a.pct >= 0, what);
    } else {
      snprintf(what, sizeof what, "from full (battFullV %.2f, silent IC): the reading on battery, 100%% unmarked, held", bfv);
      check(onBatt(a) && onBatt(b) && a.pct == 100 && b.pct == 100, what);
    }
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
    if ((i.cs == 0 && !i.est && i.pct >= 0 && i.pct != cellPct) ||
        (i.cs != 0 && !i.est && i.pct >= 0 && !(onBatt(i) && i.pct == cellPct))) badIn++;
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
  snprintf(what, sizeof what, "dock unplug (battFullV %.2f): the replug is a new plug-in, UNKNOWN, the log's reading on battery, not FULL", bfv);
  check(!w.inDocked && r.cs == 3 && !chgSeenOn && !chgLearned && onBatt(r) && r.pct == r5(w.lastLoggedPct()), what);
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

// ---- the charging card (Dec 18): the sketch's own drawChargeCard() along
// the real state paths, its buttons, and who may open the dock ----
#ifdef HAVE_CARD
static std::string card() {
  display.printed.clear();
  w.drawChargeCard();
  std::string t;
  for (size_t i = 0; i < display.printed.size(); i++) { if (i) t += "|"; t += display.printed[i]; }
  return t;
}
static bool has(const std::string &t, const char *line) {
  std::string l = std::string("|") + line + "|", h = "|" + t + "|";
  return h.find(l) != std::string::npos;
}
#endif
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
static void cardPath(float bfv) {
  char what[220];
#ifndef HAVE_CARD
  snprintf(what, sizeof what, "charging card (battFullV %.2f): there is no charging card", bfv);
  check(false, what);
  (void)bfv;
#else
  char b[40];
  // OP's unit: the pin never LOW. Five minutes in, then ten hours: the same
  // reading on battery, no estimate, nothing moving but the time
  reset(bfv);
  vlog[0] = (uint8_t)(3.375f * 50.0f + 0.5f); vlogIdx = 1;
  usbIn = true; wake();
  minutes(5); wake();
  std::string u5 = card();
  snprintf(b, sizeof b, "On battery: %d%%", r5(w.lastLoggedPct()));
  std::printf("  [battFullV %.2f] card, OP's unit: %s\n", bfv, u5.c_str());
  snprintf(what, sizeof what, "card (battFullV %.2f): OP's unit reads USB POWER / FULL UNKNOWN / On USB 5 min / %s, the chip line, Wi-Fi, [OPEN DOCK]", bfv, b);
  check(u5 == std::string("USB POWER|FULL UNKNOWN|On USB 5 min|") + b +
             "|Charge chip gives no signal|Live Wi-Fi may slow charging|[OPEN DOCK]", what);
  bool held = true;
  for (int m = 0; m < 600; m += 30) { minutes(30); wake(); if (!has(card(), b)) held = false; }
  std::string u10 = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): ten hours on, the same reading on battery, no ~, still UNKNOWN (%s)", bfv, u10.c_str());
  check(held && u10.find('~') == std::string::npos && has(u10, "On USB 10h 05m") && has(u10, "FULL UNKNOWN"), what);
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): UNKNOWN never opens the dock on its own", bfv);
  check(!w.inDocked && w.radioStarts == 0, what);

  // no reading at all (a wiped log, the latch empty)
  reset(bfv);
  usbIn = true; wake();
  std::string nr = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): no reading: On battery: --%% (%s)", bfv, nr.c_str());
  check(has(nr, "On battery: --%") && has(nr, "On USB 0 min"), what);

  // a working charger, through every card
  reset(bfv);
  cellV = 3.80f; Seen c0 = wake();
  usbIn = true; wake();
  std::string k0 = card();
  statLow = true; minutes(1); wake();
  std::string k1 = card();
  statLow = false; minutes(1); wake();               // HIGH again, 2 min in: unsettled
  std::string k2 = card();
  w.dockEntry();
  bool checkingDocked = w.inDocked;
  minutes(2); wake();                                // settled: FULL
  std::string k3 = card();
  std::printf("  [battFullV %.2f] card, working charger: %s  >>  %s  >>  %s  >>  %s\n", bfv,
              k0.c_str(), k1.c_str(), k2.c_str(), k3.c_str());
  snprintf(b, sizeof b, "On battery: %d%%", c0.pct);
  snprintf(what, sizeof what, "card (battFullV %.2f): plugged in, the IC not started: UNKNOWN with the measured %s", bfv, b);
  check(has(k0, "USB POWER") && has(k0, b), what);
  snprintf(what, sizeof what, "card (battFullV %.2f): the IC LOW: CHARGING / ~NN%% / the estimate lines / Wi-Fi", bfv);
  check(has(k1, "CHARGING") && k1.find("|~") != std::string::npos && has(k1, "Estimate, capped at 95%") &&
        has(k1, "Read on battery once unplugged") && has(k1, "Live Wi-Fi may slow charging") && has(k1, "[OPEN DOCK]"), what);
  snprintf(what, sizeof what, "card (battFullV %.2f): LOW then HIGH inside the settle: CHARGER STOPPED / Confirming charge, no estimate, no dock (%s)", bfv, k2.c_str());
  check(has(k2, "CHARGER STOPPED") && has(k2, "Confirming charge") && has(k2, b) && k2.find('~') == std::string::npos &&
        k2.find("FULL") == std::string::npos && !checkingDocked, what);
  snprintf(what, sizeof what, "card (battFullV %.2f): settled: FULL / 100%% / Charger reports finished / Opening DOCK..., no Wi-Fi line", bfv);
  check(has(k3, "FULL") && has(k3, "100%") && has(k3, "Charger reports finished") && has(k3, "Opening DOCK...") &&
        !has(k3, "Live Wi-Fi may slow charging") && has(k3, "[OPEN DOCK]"), what);
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): FULL opens the dock on its own, realtime (no modem sleep)", bfv);
  check(w.inDocked && w.radioStarts == 1 && !WiFi.lastSleep, what);
  w.inDocked = false;
  snprintf(what, sizeof what, "card (battFullV %.2f): docked, no card: the faces are back", bfv);
  { W keep = w; w.inDocked = true; bool up = w.chargeCardUp(); w = keep; check(!up, what); }
  statLow = true; minutes(1); wake();                // the IC tops it up
  std::string k4 = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): a top-up after FULL: FULL / 100%% / Topping up (%s)", bfv, k4.c_str());
  check(has(k4, "FULL") && has(k4, "100%") && has(k4, "Topping up") && k4.find('~') == std::string::npos, what);

  // the replug after that FULL, nothing drawn between: a new plug-in
  statLow = false; minutes(1); wake();
  vlog[0] = (uint8_t)(3.90f * 50.0f + 0.5f); vlogIdx = 1;
  usbIn = false; w.chargeState();
  usbIn = true; wake();
  std::string k5 = card();
  snprintf(b, sizeof b, "On battery: %d%%", r5(w.lastLoggedPct()));
  snprintf(what, sizeof what, "card (battFullV %.2f): replugged with the IC silent: UNKNOWN, On USB 0 min, %s, not FULL (%s)", bfv, b, k5.c_str());
  check(has(k5, "USB POWER") && has(k5, "On USB 0 min") && has(k5, b) && !has(k5, "100%") && !chgLearned, what);
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): and no dock on its own after the replug", bfv);
  check(!w.inDocked, what);

  // CHARGING with no start: --% / Start level unknown
  reset(bfv);
  usbIn = true; statLow = true; wake();
  std::string k6 = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): CHARGING with no start: --%% / Start level unknown (%s)", bfv, k6.c_str());
  check(has(k6, "CHARGING") && has(k6, "--%") && has(k6, "Start level unknown") && k6.find('~') == std::string::npos, what);

  // cold: the face's own warning stays
  reset(bfv); usbIn = true; caseTempC = -2; wake();
  snprintf(what, sizeof what, "card (battFullV %.2f): at or below 0 C: TOO COLD TO CHARGE", bfv);
  check(has(card(), "TOO COLD TO CHARGE"), what);

  // the buttons on the card
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  dispMode = 5;                                      // a face with one before it
  w.downPressed();
  bool askOk = w.dockAsked && w.leftTo == -1;
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): DOWN is [OPEN DOCK]: the face stays, the dock opens, charge saver on", bfv);
  check(askOk && w.inDocked && w.radioStarts == 1 && WiFi.lastSleep && !w.dockAsked, what);
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  dispMode = 5;
  w.heldLong = true; w.upPressed(); w.heldLong = false; w.upPressed();
  snprintf(what, sizeof what, "card (battFullV %.2f): UP does nothing there, short or held (no face change, no fetch)", bfv);
  check(w.leftTo == -1 && !w.forceFetch && !w.fetchPending && !w.dockAsked, what);
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; heldButton = true; wake();
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): a button held at plug-in still forces the dock", bfv);
  check(w.inDocked && w.radioStarts == 1, what);
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): no button, no ask, UNKNOWN: no dock", bfv);
  check(!w.inDocked && w.radioStarts == 0, what);
  // Bitcoin's 1734fcb case: the card already up (the cable seen on an earlier
  // wake), then UP or BACK held through the press's redraw: not the plug-in,
  // so no dock. A new boot is a new W with the RTC state kept.
  for (int which = 0; which < 2; which++) {
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();     // the plug-in wake
    { W next; w = next; }                                         // a later boot, a press
    dispMode = 5; heldButton = true;
    if (which == 0) w.upPressed();                                // UP: nothing, held
    wake();                                                       // the press's redraw
    w.dockEntry();
    snprintf(what, sizeof what, "card (battFullV %.2f): %s held on a card already up does not open the dock", bfv,
             which ? "BACK (any button)" : "UP");
    check(!w.inDocked && w.radioStarts == 0 && w.leftTo == -1, what);
  }
  // and DOWN, pressed and released, on that later wake: the dock opens
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  { W next; w = next; }
  dispMode = 5; w.downPressed(); heldButton = false; wake(); w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): DOWN released on a later wake still opens the dock", bfv);
  check(w.inDocked && w.radioStarts == 1, what);
  // the cable out and back in during a run: that replug is a plug-in again
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  { W next; w = next; }
  usbIn = false; wake(); usbIn = true; heldButton = true; wake(); w.dockEntry();
  snprintf(what, sizeof what, "card (battFullV %.2f): a button held through a replug forces the dock again", bfv);
  check(w.inDocked, what);

  // Bitcoin's f7b5fe4 case: DOWN on the card, the cable out before the draw,
  // the draw leaving early (an on-cell QR view), then a silent replug and a
  // draw to the dock gate with no button and no new DOWN: no dock
#ifdef HAVE_DRAW_WRAP
  {
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
    { W next; w = next; }
    dispMode = 5; w.downPressed();
    bool asked = w.dockAsked;
    usbIn = false;
    w.drawExit = 0; w.drawFaceBody();               // the QR early return
    bool ended = !w.dockAsked;
    usbIn = true; wake();                           // replugged, the IC silent
    w.drawExit = 1; w.drawFaceBody();               // to the dock gate
    snprintf(what, sizeof what, "card (battFullV %.2f): DOWN, unplug before the draw, a QR early return, a silent replug: no dock", bfv);
    check(asked && ended && !w.inDocked && w.radioStarts == 0, what);
    // the same without the draw: the unplug alone (cableGone) ends the ask
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
    { W next; w = next; }
    dispMode = 5; w.downPressed();
    usbIn = false; w.chargeState();
    bool goneEnds = !w.dockAsked;
    usbIn = true; wake(); w.drawExit = 1; w.drawFaceBody();
    snprintf(what, sizeof what, "card (battFullV %.2f): an observed unplug ends DOWN's ask; the replug opens no dock", bfv);
    check(goneEnds && !w.inDocked, what);
    // an early exit with the cable still in ends it too: the next draw, no new DOWN, no dock
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
    { W next; w = next; }
    dispMode = 5; w.downPressed();
    w.drawExit = 0; w.drawFaceBody();
    w.drawExit = 1; w.drawFaceBody();
    snprintf(what, sizeof what, "card (battFullV %.2f): a draw that leaves early ends DOWN's ask; the next one opens no dock", bfv);
    check(!w.inDocked && w.radioStarts == 0, what);
    // positive controls through the same wrapper: DOWN, and a button held at plug-in
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
    { W next; w = next; }
    dispMode = 5; w.downPressed(); w.drawExit = 1; w.drawFaceBody();
    bool downDocks = w.inDocked && !w.dockAsked;
    reset(bfv); cellV = 3.80f; wake();
    usbIn = true; heldButton = true; w.drawExit = 1; w.drawFaceBody();
    snprintf(what, sizeof what, "card (battFullV %.2f): through the draw, DOWN docks, and a button held at plug-in docks", bfv);
    check(downDocks && w.inDocked, what);
  }
#else
  snprintf(what, sizeof what, "card (battFullV %.2f): DOWN's ask has no one-draw lifetime", bfv);
  check(false, what);
#endif
#ifdef HAVE_DRAW_WRAP
  // Bitcoin's 08f3300 case: the plug-in's own draw reaches the dock check
  // with no button (declined), then, in the same run, UP or BACK held
  // through a press's redraw: the plug-in's chance is spent, no dock
  for (int which = 0; which < 2; which++) {
    reset(bfv); cellV = 3.80f; wake();
    { W next; w = next; }                         // the run the cable woke
    usbIn = true; w.drawExit = 1; w.drawFaceBody();
    bool declined = !w.inDocked;
    dispMode = 5; heldButton = true;
    if (which == 0) w.upPressed();
    w.drawFaceBody();                             // the press's redraw, same run
    snprintf(what, sizeof what, "card (battFullV %.2f): after the plug-in's check declined, %s held later in the run opens no dock", bfv,
             which ? "BACK (any button)" : "UP");
    check(declined && !w.inDocked && w.radioStarts == 0, what);
  }
  // Bitcoin's 9262d41 case: the cable's first draw skips the dock gate (back
  // from the menu, guiState still the menu's), then UP or BACK held later in
  // the run: that draw spent the chance, no dock
  for (int which = 0; which < 2; which++) {
    reset(bfv); cellV = 3.80f; wake();
    { W next; w = next; }
    w.pressRun = true; usbIn = true; dispMode = 5;
    w.drawExit = 0; w.drawFaceBody();             // sees the cable, skips the gate
    bool spent = !w.plugInNow;
    heldButton = true;
    if (which == 0) w.upPressed();
    w.drawExit = 1; w.drawFaceBody();             // a later press's redraw, to the gate
    snprintf(what, sizeof what, "card (battFullV %.2f): the cable's first draw skipped the gate; %s held later in the run opens no dock", bfv,
             which ? "BACK (any button)" : "UP");
    check(spent && !w.inDocked && w.radioStarts == 0, what);
  }
  // ... and through the menu's own way back, unchanged: menuBack(),
  // showFaceFull(), the sketch's drawWatchFace(), the wrapper and the face's
  // real dock gate, with Watchy's showWatchFace() setting guiState after it
  // draws. The cable first seen in that draw; then UP or BACK held later in
  // the run (A and Bitcoin, 9262d41)
  for (int which = 0; which < 2; which++) {
    reset(bfv); cellV = 3.80f; wake();
    { W next; w = next; }
    w.pressRun = true; dispMode = 5; usbIn = true;
    guiState = MAIN_MENU_STATE; menuLevel = 0; w.drawExit = 1;
    if (!w.menuBack()) w.showFaceFull();          // BACK on the main menu: the face
    bool backOnFace = (guiState == WATCHFACE_STATE) && !w.inDocked;
    heldButton = true;
    if (which == 0) w.upPressed();
    w.showWatchFace(true);                        // the press's redraw, now on the face
    snprintf(what, sizeof what, "card (battFullV %.2f): back from the menu onto the card, then %s held in the run: no dock", bfv,
             which ? "BACK (any button)" : "UP");
    check(backOnFace && !w.inDocked && w.radioStarts == 0, what);
  }
  // the positives through the same real path: held while the cable wakes
  // it (EXT0), held as the cable goes in on a press's run, and DOWN
  {
    reset(bfv); cellV = 3.80f; wake();
    { W next; w = next; }
    wakeCause = ESP_SLEEP_WAKEUP_EXT0; usbIn = true; heldButton = true; w.drawExit = 1;
    w.showWatchFace(true);
    bool cableWake = w.inDocked;
    reset(bfv); cellV = 3.80f; wake();
    { W next; w = next; }
    w.pressRun = true; dispMode = 5; usbIn = true; heldButton = true; w.drawExit = 1;
    w.upPressed(); w.showWatchFace(true);
    bool buttonFirst = w.inDocked;
    reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
    { W next; w = next; }
    w.pressRun = true; dispMode = 5; w.drawExit = 1;
    w.downPressed(); w.showWatchFace(true);
    snprintf(what, sizeof what, "card (battFullV %.2f): through showWatchFace(): held at the cable's wake docks, held as the cable goes in docks, DOWN docks", bfv);
    check(cableWake && buttonFirst && w.inDocked, what);
  }
  // the other order: the watch awake from a press, a button pressed and
  // held as the cable goes in, its draw the first to see the cable: that is
  // held while plugging in, and docks (once)
  reset(bfv); cellV = 3.80f; wake();
  { W next; w = next; }
  w.pressRun = true; usbIn = true; heldButton = true; dispMode = 5;
  w.upPressed(); w.drawExit = 1; w.drawFaceBody();
  bool otherOrder = w.inDocked && !w.plugInNow;
  // and in that same press run, once the cable has been seen and its check
  // declined (nothing held), a later held press does not
  reset(bfv); cellV = 3.80f; wake();
  { W next; w = next; }
  w.pressRun = true; usbIn = true; dispMode = 5;
  w.drawExit = 1; w.drawFaceBody();                 // the press's draw sees the cable, nothing held
  heldButton = true; w.upPressed(); w.drawFaceBody(); // the next press, held
  snprintf(what, sizeof what, "card (battFullV %.2f): a button held as the cable goes in (awake) docks; a later held press in that run does not", bfv);
  check(otherOrder && !w.inDocked && w.radioStarts == 0, what);
  // and the positive controls through the draw: held in the run the cable
  // woke docks; DOWN in a press's run docks
  reset(bfv); cellV = 3.80f; wake();
  { W next; w = next; }
  usbIn = true; heldButton = true; w.drawExit = 1; w.drawFaceBody();
  bool heldDocks = w.inDocked && !w.plugInNow;
  reset(bfv); cellV = 3.80f; wake(); usbIn = true; wake();
  { W next; w = next; }
  w.pressRun = true; dispMode = 5; w.downPressed(); w.drawExit = 1; w.drawFaceBody();
  snprintf(what, sizeof what, "card (battFullV %.2f): held while the cable wakes it docks (and spends the chance); DOWN in a press's run docks", bfv);
  check(heldDocks && w.inDocked, what);

#else
  snprintf(what, sizeof what, "card (battFullV %.2f): no one-draw wrapper: the plug-in chance has no draw to end with", bfv);
  check(false, what);
#endif
  // a FULL with an unknown start: the top-up is still FULL
  reset(bfv);
  usbIn = true; statLow = true; wake(); minutes(12); wake();
  statLow = false; minutes(1); Seen uf = wake();
  statLow = true; minutes(1); Seen ut = wake();
  std::string ku = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): FULL from an unknown start: the top-up is FULL / Topping up (%s)", bfv, ku.c_str());
  check(uf.cs == 2 && ut.pct == 100 && has(ku, "Topping up"), what);
  // and the replug after it: history reset, UNKNOWN, no Topping up
  usbIn = false; w.chargeState(); usbIn = true; statLow = false; wake();
  std::string kr = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): replugged after that FULL: UNKNOWN, no FULL history (%s)", bfv, kr.c_str());
  check(has(kr, "USB POWER") && !has(kr, "Topping up") && !chgLearned, what);
  // a FULL from a low start but too quick to learn from: still FULL on the top-up
  reset(bfv);
  cellV = 3.70f; wake();
  usbIn = true; statLow = true; wake(); minutes(4); wake();    // under the 10 min a rate needs
  statLow = false; minutes(1); wake();
  statLow = true; minutes(1); Seen qt = wake();
  snprintf(what, sizeof what, "card (battFullV %.2f): a FULL too quick to learn from: no rate, the top-up still 100", bfv);
  check(learnedRate < 0 && qt.pct == 100 && chgLearned, what);

  // a FULL from above 60%: no rate learned, but the top-up is still FULL
  reset(bfv);
  cellV = 4.16f * bfv / 4.20f; Seen hi = wake();
  usbIn = true; statLow = true; wake(); minutes(12); wake();
  statLow = false; minutes(1); Seen hf = wake();
  statLow = true; minutes(1); Seen ht = wake();
  std::string kt = card();
  snprintf(what, sizeof what, "card (battFullV %.2f): FULL from %d%% learns no rate, and its top-up is FULL / 100%% / Topping up (%s)",
           bfv, hi.pct, kt.c_str());
  check(hi.pct > 60 && hf.cs == 2 && learnedRate < 0 && ht.cs == 1 && ht.pct == 100 && !ht.est &&
        has(kt, "FULL") && has(kt, "Topping up") && kt.find('~') == std::string::npos, what);
  // off the cable, and on JOE: the buttons are the face's
  reset(bfv); cellV = 3.80f; wake();
  dispMode = 5; w.downPressed();
  bool cellDown = (w.leftTo == 4 && !w.dockAsked);
  w.leftTo = -1; w.upPressed();
  bool cellUp = (w.leftTo == 6);
  reset(bfv); usbIn = true; dispMode = M_JOE; wake(); w.downPressed();
  bool joeDown = (w.leftTo == M_JOE - 1 && !w.dockAsked);
  snprintf(what, sizeof what, "card (battFullV %.2f): on the cell DOWN and UP change the face; on JOE (no card) too", bfv);
  check(cellDown && cellUp && joeDown, what);
#endif
}

int main() {
  for (float bfv : { 3.92f, 4.20f }) { cardPath(bfv); }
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
force = dock.find("bool force = dockAsked || (held && plugInNow);")
if force >= 0 and "    plugInNow = false;               // the plug-in's one chance, taken or not" not in dock:
    force = -1                          # the plug-in's chance must be spent at the check
if force < 0:                           # before the card: a held button only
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
# The charging card in the face and the buttons (Dec 18)
if CARD:
    body = extract("  void drawFaceBodyOnce() {" if "  void drawFaceBodyOnce() {" in src else "  void drawFaceBody() {")
    checks.append(("const bool card = chargeCardUp();" in body and "    if (card) drawChargeCard();\n    else {" in body and
                   "if (!card && dispMode == M_WALT && walletView > 0) {" in body,
                   "face: on the cable with the dock closed the card stands in for the body and the QR views"))
    checks.append(("const int8_t shownMode = card ? DRAWN_CARD : dispMode;" in body and
                   "(drawnMode == DRAWN_CARD) != card)\n      restExitFull = true;" in body,
                   "face: the card going up or coming down is a full refresh"))
    checks.append(("  void drawFaceBody() {\n    drawFaceBodyOnce();\n    dockAsked = false;\n    plugInNow = false;\n  }" in src and
                   "dockAsked = false;" in extract("  void cableGone() {") and
                   "drawFaceBodyOnce()" not in body.split("\n", 1)[1],
                   "face: DOWN's dock ask ends with every draw, whatever its exit, and with an observed unplug"))
    back = extract("  bool backPressed() {")
    checks.append((back.split("\n")[1].strip() == "if (chargeCardUp()) return false;  // the charging card: nothing to cycle",
                   "buttons: BACK does nothing on the card, first thing"))
    hbp = extract("  void handleButtonPress() override {")
    checks.append(("chargeCardUp" not in hbp and "dockAsked" not in hbp and
                   hbp.count("if (menuHoldClean()) { RTC.read(currentTime); showWatchFace(true); }") == 2 and
                   "else openMenu();" in hbp,
                   "buttons: MENU is untouched (the card is decided in the face's own handlers)"))
    about = extract("  void myShowAbout() {")
    checks.append(('} else if (cs == CS_UNKNOWN) {' in about and 'display.printf("On battery %d%%", p);' in about,
                   "About: UNKNOWN shows On battery NN%, not a Batt line"))
    loop = extract("  void dockedLoop() {")
    checks.append(("bool faceNow = (drawnMode == DRAWN_CARD);" in loop and "bool redraw = faceNow; faceNow = false;" in loop,
                   "dock: opened from the card, the face replaces it on the first pass"))
else:
    checks.append((False, "card: there is no charging card"))
# Every observed disconnect ends the plug-in in one place
checks.append(("      cableGone();\n" in extract("  int chargeState() {") and
               re.search(r"    (?:if \(!dockOffExit\) )?cableGone\(\);", dock[dock.index('[dock] exit (usb removed)'):]),
               "unplug: chargeState() and the dock's exit both end the plug-in through cableGone()"))
# The hourly log samples the cell through cellVolts(), never after a check
# made only before the sample
checks.append(("(wakeMin - vlogWake >= 60 || vlogWake == 0) && cellVolts(v)) {" in src and
               "vlogWake == 0) && chargeState() == 0) {" not in src,
               "hourly log: the sample is the cell's, the state read on both sides"))
for ok, what in checks:
    if not ok:
        print("FAIL source: " + what)
        fails += 1
print(f"charge_path_test source: {len(checks)} checks, {sum(1 for ok, _ in checks if not ok)} failed")
sys.exit(fails)
