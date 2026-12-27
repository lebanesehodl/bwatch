#!/usr/bin/env python3
"""Host test: the out-of-charge check through the real reset and wake paths,
run by build.sh.

Watchy 1.4.15's own Watchy::init() and Watchy::showWatchFace() are taken
from the pinned library source, and the sketch's drawWatchFace(),
drawFaceBody() (up to the end of the check), loadRest(), storeRest() and
restSleep() from BitcoinChronograph.ino, all unchanged, and compiled
together against stubs. showWatchFace() is not virtual, so the library's
init() calls the library's own one: the harness keeps that by renaming it
inside init(). deepSleep() does not return: here it throws, so nothing after
it can run. NVS is a fake with the IDF's return codes and failures that can
leave the old value or the new one.

For every reset reason, flash state, USB state, reading and COLD case on a
reset, and for the minute wake and the USB wake (two low wakes in a row
before a rest, rest_guard.h API 4), it counts what the run did:
library and sketch refreshes, buzzes, carrying on to the face (and so, after
a reset, the radio), NVS writes and sleeps. Then the cases around them: an
interrupted first paint, failed and half-failed writes.

  rest_boot_test.py <BitcoinChronograph.ino> <sketch dir> <Watchy/src> <work dir> [c++]

Exit status: the number of failed checks (at most 125).
"""
import pathlib
import subprocess
import sys

ino, sketch, watchy, work = (pathlib.Path(a) for a in sys.argv[1:5])
cxx = sys.argv[5] if len(sys.argv) > 5 else "c++"
src = ino.read_text()
lib = (watchy / "Watchy.cpp").read_text()


def method(text, sig, end="\n  }"):
    p = text.index(sig)
    q = text.index(end, p) + len(end)
    return text[p:q]


# the library: Watchy::init() and Watchy::showWatchFace(), unchanged
init = method(lib, "void Watchy::init(String datetime) {", "\n}")
show = method(lib, "void Watchy::showWatchFace(bool partialRefresh) {", "\n}")
assert init.count("showWatchFace(") >= 2 and "deepSleep();" in init
init = init.replace("void Watchy::init(String datetime) {", "void libInit(String datetime) {")
init = init.replace("showWatchFace(", "Watchy_showWatchFace(")
show = show.replace("void Watchy::showWatchFace(bool partialRefresh) {",
                    "void Watchy_showWatchFace(bool partialRefresh) {")

# the sketch: the draw, the check, flash and the rest's sleep, unchanged
draw = method(src, "  void drawWatchFace() override {").replace(" override", "")
body = src[src.index("  void drawFaceBody() {"):]
cut = body.index("    if (dispMode == M_JOE)")
body = body[:cut] + "    afterGuard();\n  }\n"
old = "  bool storeRest(uint8_t v) {" not in src   # ac716f6, to show it fail
if not old:
    sk = "\n".join(method(src, s) for s in [
        "  uint8_t loadRest() {", "  bool storeRest(uint8_t v) {", "  void restSleep() {"])
else:
    sk = "\n".join(method(src, s) for s in ["  uint8_t loadRest() {", "  void saveRest() {"])

pre = r'''
#define ARDUINO_ESP32S3_DEV 1
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include "rest_guard.h"
typedef std::string String;
// ESP-IDF v4.4.7 values (esp_sleep.h, esp_system.h); NVS codes as symbols
enum esp_sleep_wakeup_cause_t { ESP_SLEEP_WAKEUP_UNDEFINED = 0, ESP_SLEEP_WAKEUP_ALL = 1,
  ESP_SLEEP_WAKEUP_EXT0 = 2, ESP_SLEEP_WAKEUP_EXT1 = 3, ESP_SLEEP_WAKEUP_TIMER = 4 };
enum esp_reset_reason_t { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW,
  ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP,
  ESP_RST_BROWNOUT, ESP_RST_SDIO, ESP_RST_N };
static const char *RN[] = { "UNKNOWN", "POWERON", "EXT", "SW", "PANIC", "INT_WDT",
  "TASK_WDT", "WDT", "DEEPSLEEP", "BROWNOUT", "SDIO" };
typedef int esp_err_t;
enum { ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NVS_NOT_FOUND = 0x1102,
       ESP_ERR_NVS_TYPE_MISMATCH = 0x1103, ESP_ERR_NVS_NOT_ENOUGH_SPACE = 0x1105,
       ESP_ERR_NVS_REMOVE_FAILED = 0x110a, ESP_ERR_NVS_INVALID_STATE = 0x110b };
typedef uint32_t nvs_handle_t;
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
const char *esp_err_to_name(esp_err_t) { return "err"; }
enum { WATCHFACE_STATE, MAIN_MENU_STATE, APP_STATE, TEMP_OK = 0, TEMP_HOT = 1, TEMP_COLD = 2,
       WATCHY_V3_SDA = 1, WATCHY_V3_SCL = 2, USB_DET_PIN = 21, INPUT = 0 };

// ---- the scenario, and what the run did ----
static int sReason, sCause, sUsb, sCold;
static float sVolts;
static bool sInterruptPaint;
struct Count { int libFull, libPartial, sketchFull, sketchPartial, paints, buzzes,
               carriesOn, writes, sleeps, powerOn; };
static Count n;
struct Sleep {};                   // deepSleep(): the run ends
struct Reset {};                   // the chip resets mid-paint

// ---- NVS, as the IDF returns it ----
struct Nvs { bool ns = true, key = false, wrongType = false; uint8_t v = 0;
             esp_err_t openErr = ESP_OK, getErr = ESP_OK, setErr = ESP_OK, commitErr = ESP_OK;
             bool landsOnFail = false; int pending = -1; };
static Nvs nv;
esp_err_t nvs_open(const char *name, nvs_open_mode_t m, nvs_handle_t *h) {
  if (strcmp(name, "btcchrono") != 0) return ESP_FAIL;
  *h = 1;
  if (nv.openErr != ESP_OK) return nv.openErr;
  if (!nv.ns) { if (m == NVS_READONLY) return ESP_ERR_NVS_NOT_FOUND; nv.ns = true; }
  return ESP_OK;
}
esp_err_t nvs_get_u8(nvs_handle_t, const char *k, uint8_t *out) {
  if (strcmp(k, REST_KEY) != 0) return ESP_FAIL;
  if (nv.getErr != ESP_OK) return nv.getErr;
  if (!nv.key) return ESP_ERR_NVS_NOT_FOUND;
  if (nv.wrongType) return ESP_ERR_NVS_TYPE_MISMATCH;
  *out = nv.v; return ESP_OK;
}
static void land(uint8_t v) { nv.key = true; nv.wrongType = false; nv.v = v; }
esp_err_t nvs_set_u8(nvs_handle_t, const char *k, uint8_t v) {
  if (strcmp(k, REST_KEY) != 0) return ESP_FAIL;
  n.writes++;
  if (nv.setErr != ESP_OK) { if (nv.landsOnFail) land(v); return nv.setErr; }
  nv.pending = v; return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t) {
  if (nv.commitErr != ESP_OK) { if (nv.landsOnFail && nv.pending >= 0) land(nv.pending); nv.pending = -1; return nv.commitErr; }
  if (nv.pending >= 0) land(nv.pending);
  nv.pending = -1; return ESP_OK;
}
void nvs_close(nvs_handle_t) { nv.pending = -1; }

esp_reset_reason_t esp_reset_reason() { return (esp_reset_reason_t)sReason; }
esp_sleep_wakeup_cause_t esp_sleep_get_wakeup_cause() { return (esp_sleep_wakeup_cause_t)sCause; }
void esp_sleep_disable_wakeup_source(int) {}
int digitalRead(int) { return sUsb; }
void pinMode(int, int) {}
struct WireT { void begin(int, int) {} } Wire;
struct SerialT { void printf(const char *, ...) {} void println(const char *) {} void flush() {} } Serial;
struct Tm { int Minute = 5; };
struct RTCT { void init() {} void read(Tm &) {} void config(String) {} void clearAlarm() {} };
struct Epd { void initWatchy() {} void asyncPowerOn() { n.powerOn++; } };
struct Disp { Epd epd2; void setFullWindow() {}
  void display(bool partial) { if (partial) n.libPartial++; else n.libFull++; } };
namespace EpdFull { template <class T> void diag(T &) {} }
struct Settings { bool vibrateOClock = false; long gmtOffset = 0; };

struct Watch {
  RTCT RTC; Disp display; Tm currentTime, bootTime; Settings settings;
  int guiState = WATCHFACE_STATE; bool alreadyInMenu = false, USB_PLUGGED_IN = false;
  long gmtOffset = 0;
  // RTC memory (a reset builds a new Watch: reloaded)
  uint8_t resting = RESTING_NO, restLowWakes = 0, tempMode = TEMP_OK;
  bool lowAfterReset = false;        // the run's (LOW, battery_gauge.h)
  int afterResets = 0; void batteryAfterReset() { afterResets++; restLowWakes = 0; lowAfterReset = true; }
  bool paintedDark = false;
  // the run
  bool restRunAsked = false;
  uint8_t restRun = RUN_WAKE, restKept = KEPT_NONE;
  bool justFull = false, paintedAtStart = false, ownShow = false, inDocked = false,
       inVigil = false, prePaint = false, fullArmed = false, menuOnGlass = false,
       callerFull = false, shipMode = false;
  int drawDepth = 0;
  void sanitizeState() {}
  bool usbPresent() { return sUsb; }
  void leaveShipMode(const char *) {} void bootGenesis() {} void firstStartWifi() {}
  void shipSleep() {}
  void updateTempMode() { tempMode = sCold ? TEMP_COLD : TEMP_OK; }
  int chargeState() { return sUsb; }
  // the wake's raw reading: each run is one wake, so its first is fresh
  float cellNow(bool *f = nullptr) { if (f) *f = !sUsb; return sUsb ? -1.0f : sVolts; }
  int lowTicks = 0; void lowTick(float, bool) { lowTicks++; }
  void restingScreen() { n.paints++; if (sInterruptPaint) throw Reset(); displayFull(); }
  void displayFull() { n.sketchFull++; justFull = true; }
  void partialSync() { n.sketchPartial++; }
  void vibMotor(int, int) { n.buzzes++; }
  void _bmaConfig() {}
  void handleButtonPress() {}
  void deepSleep() { n.sleeps++; throw Sleep(); }
  // the stack's own (#49, #25): the draw's wrapper clears these; JOE's steps
  bool dockAsked = false, plugInNow = false; void stepsTick() {}
  void afterGuard() { n.carriesOn++; }
  // the diagnostics (diag_record.h): their own test is diag_path_test.py
  uint8_t diagResetWhy = 0; void diagAfterCheck(int, uint8_t, uint8_t, uint8_t, float, bool) {}
'''

post = r'''
};

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; std::printf("FAIL %s\n", what); }
}
// one run: init() from the library, as the chip starts it
static bool run(Watch &w, int cause, int reason) {
  n = Count(); sCause = cause; sReason = reason;
  try { w.libInit(""); }
  catch (Sleep &) { return true; }
  catch (Reset &) { return false; }
  return true;
}
static bool is(const Count &c, int libFull, int buzzes, int paints, int carries, int writes) {
  return c.libFull == libFull && c.buzzes == buzzes && c.paints == paints &&
         c.carriesOn == carries && c.writes == writes && c.sleeps == 1 &&
         c.libPartial == 0 && c.sketchPartial == 0 && c.sketchFull == paints;
}
static void show(const char *what, const Count &c) {
  std::printf("  %-46s libFull %d sketchFull %d partial %d/%d buzz %d paint %d face %d writes %d sleeps %d\n",
              what, c.libFull, c.sketchFull, c.libPartial, c.sketchPartial, c.buzzes, c.paints,
              c.carriesOn, c.writes, c.sleeps);
}

struct FlashCase { const char *name; bool ns, key, wrongType; uint8_t v; esp_err_t openErr, getErr; bool rests; };
static const FlashCase FC[] = {
  { "key absent",           true,  false, false, 0,    ESP_OK, ESP_OK, false },
  { "key holds 0",          true,  true,  false, 0,    ESP_OK, ESP_OK, false },
  { "fresh store",          false, false, false, 0,    ESP_OK, ESP_OK, true },
  { "flat kept",            true,  true,  false, 1,    ESP_OK, ESP_OK, true },
  { "brownout kept",        true,  true,  false, 2,    ESP_OK, ESP_OK, true },
  { "odd byte",             true,  true,  false, 0x5a, ESP_OK, ESP_OK, true },
  { "other type",           true,  true,  true,  0,    ESP_OK, ESP_OK, true },
  { "read error",           true,  true,  false, 0,    ESP_OK, ESP_ERR_NVS_INVALID_STATE, true },
  { "open error",           true,  true,  false, 0,    ESP_ERR_NVS_INVALID_STATE, ESP_OK, true },
};
static void setFlash(const FlashCase &f) {
  nv = Nvs(); nv.ns = f.ns; nv.key = f.key; nv.wrongType = f.wrongType; nv.v = f.v;
  nv.openErr = f.openErr; nv.getErr = f.getErr;
}

static void resets() {
  char what[200];
  int cases = 0, bad = 0;
  for (int r = 0; r < ESP_RST_N; r++) {
    if (r == ESP_RST_DEEPSLEEP) continue;
    for (const FlashCase &f : FC)
      for (int usb = 0; usb <= 1; usb++)
        for (float v : { 3.29f, 3.90f })
          for (int cold = 0; cold <= 1; cold++) {
            setFlash(f); sUsb = usb; sVolts = v; sCold = cold; sInterruptPaint = false;
            Watch w;                                       // RTC just reloaded
            w.restLowWakes = 1;                            // or kept, from #70 (coldLowVolt)
            run(w, ESP_SLEEP_WAKEUP_UNDEFINED, r);
            bool low = v < REST_EMPTY_V;
            if (w.afterResets != 1) { bad++; std::printf("  reset %s: batteryAfterReset() ran %d times\n", RN[r], w.afterResets); }
            const char *want; bool ok;
            if (f.rests && !usb) {
              want = "held quietly";                       // no paint, buzz, face, write
              ok = is(n, 0, 0, 0, 0, 0);
            } else if (f.rests && usb && f.openErr != ESP_OK) {
              want = "held quietly: the clear cannot reach flash";
              ok = is(n, 0, 0, 0, 0, 0);
            } else if (f.rests && usb) {
              want = "cleared, then the ordinary boot";
              ok = is(n, 1, 1, 0, 1, 1) && nv.key && nv.v == 0;
            } else if (!usb && (low || r == ESP_RST_BROWNOUT)) {
              want = "a new rest: one write, one paint";   // no library full or buzz
              ok = is(n, 0, 0, 1, 0, 1) && nv.key && nv.v != 0;
            } else {
              want = "the ordinary boot";
              ok = is(n, 1, 1, 0, 1, 0);
            }
            cases++;
            if (!ok) {
              bad++;
              std::snprintf(what, sizeof what, "reset %s, %s, %s, %.2f V%s: want %s", RN[r],
                            f.name, usb ? "USB" : "cell", v, cold ? ", COLD" : "", want);
              if (bad <= 12) show(what, n);
            }
          }
  }
  std::snprintf(what, sizeof what, "every reset (%d cases): a kept rest sleeps quietly, a new one paints once", cases);
  check(bad == 0, what);
  // a table, one line per outcome, for the record
  for (int r : { ESP_RST_POWERON, ESP_RST_BROWNOUT, ESP_RST_TASK_WDT, ESP_RST_PANIC }) {
    char t[80];
    setFlash(FC[3]); sUsb = 0; sVolts = 3.9f; sCold = 0; { Watch w; run(w, 0, r); }
    std::snprintf(t, sizeof t, "%s reset, rest kept, cell 3.90 V", RN[r]); show(t, n);
    setFlash(FC[0]); sVolts = 3.29f; { Watch w; run(w, 0, r); }
    std::snprintf(t, sizeof t, "%s reset, nothing kept, cell 3.29 V", RN[r]); show(t, n);
    setFlash(FC[0]); sVolts = 3.9f; { Watch w; run(w, 0, r); }
    std::snprintf(t, sizeof t, "%s reset, nothing kept, cell 3.90 V", RN[r]); show(t, n);
    setFlash(FC[3]); sUsb = 1; { Watch w; run(w, 0, r); }
    std::snprintf(t, sizeof t, "%s reset, rest kept, USB", RN[r]); show(t, n);
  }
}

static void wakes() {
  char what[160];
  // the minute wake (TIMER) and the USB wake (EXT0): RTC memory carried over
  for (int cause : { ESP_SLEEP_WAKEUP_TIMER, ESP_SLEEP_WAKEUP_EXT0 }) {
    const char *cn = cause == ESP_SLEEP_WAKEUP_TIMER ? "minute wake" : "USB wake";
    for (uint8_t k : { RESTING_FLAT, RESTING_BROWNOUT }) {
      for (float v : { 3.29f, 3.90f }) {
        nv = Nvs(); nv.key = true; nv.v = k; sUsb = 0; sVolts = v; sCold = 0;
        Watch w; w.resting = k; run(w, cause, ESP_RST_DEEPSLEEP);
        check(w.afterResets == 0, "a deep-sleep wake keeps the battery's RTC state (no batteryAfterReset)");
        std::snprintf(what, sizeof what, "%s, resting, cell %.2f V: held quietly, no partial", cn, v);
        check(n.sleeps == 1 && n.libFull + n.libPartial + n.sketchFull + n.sketchPartial == 0 &&
              n.buzzes == 0 && n.paints == 0 && n.carriesOn == 0 && n.writes == 0, what);
      }
      nv = Nvs(); nv.key = true; nv.v = k; sUsb = 1; sVolts = 4.1f;
      Watch w; w.resting = k; run(w, cause, ESP_RST_DEEPSLEEP);
      std::snprintf(what, sizeof what, "%s, resting, on USB: cleared, the face as usual", cn);
      check(w.resting == RESTING_NO && nv.v == 0 && n.writes == 1 && n.carriesOn == 1 &&
            n.sketchPartial == 1 && n.sleeps == 1, what);
    }
    nv = Nvs(); sUsb = 0; sVolts = 3.29f; sCold = 0;
    { Watch w; run(w, cause, ESP_RST_DEEPSLEEP);
      std::snprintf(what, sizeof what, "%s, no rest, cell 3.29 V, the first low wake: the face, counted, no write", cn);
      check(n.paints == 0 && n.writes == 0 && n.carriesOn == 1 && w.restLowWakes == 1 &&
            w.lowTicks == 1, what);
      run(w, cause, ESP_RST_DEEPSLEEP);
      std::snprintf(what, sizeof what, "%s, no rest, cell 3.29 V, the second low wake: a new rest, one paint, no partial", cn);
      check(n.paints == 1 && n.sketchFull == 1 && n.sketchPartial == 0 && n.writes == 1 &&
            n.carriesOn == 0 && n.sleeps == 1 && n.buzzes == 0, what); }
    nv = Nvs(); sVolts = 3.29f;
    { Watch w; run(w, cause, ESP_RST_DEEPSLEEP);
      sVolts = 3.30f; run(w, cause, ESP_RST_DEEPSLEEP);
      sVolts = 3.29f; run(w, cause, ESP_RST_DEEPSLEEP);
      std::snprintf(what, sizeof what, "%s: low, at the line, low: no rest (the line clears the count)", cn);
      check(n.paints == 0 && n.carriesOn == 1 && w.restLowWakes == 1, what); }
    sVolts = 3.90f;
    { Watch w; run(w, cause, ESP_RST_DEEPSLEEP);
      std::snprintf(what, sizeof what, "control: %s, no rest, cell 3.90 V: the face as usual", cn);
      check(n.carriesOn == 1 && n.sketchPartial == 1 && n.writes == 0 && n.paints == 0, what); }
  }
  // COLD changes nothing now: the same two wakes (Dec 27)
  nv = Nvs(); sUsb = 0; sVolts = 3.29f; sCold = 1;
  { Watch w; w.tempMode = TEMP_COLD; run(w, ESP_SLEEP_WAKEUP_TIMER, ESP_RST_DEEPSLEEP);
    check(n.carriesOn == 1 && n.paints == 0 && w.restLowWakes == 1,
          "COLD, running watch, first low minute wake: carries on, counted");
    run(w, ESP_SLEEP_WAKEUP_TIMER, ESP_RST_DEEPSLEEP);
    check(n.paints == 1 && n.carriesOn == 0, "COLD, running watch, second low wake: rests"); }
  sCold = 0;
}

static void failures() {
  // a USB clear that fails, the old value staying: held, nothing else
  for (esp_err_t which : { 1, 2 }) {
    nv = Nvs(); nv.key = true; nv.v = RESTING_FLAT;
    if (which == 1) nv.setErr = ESP_ERR_NVS_NOT_ENOUGH_SPACE; else nv.commitErr = ESP_FAIL;
    sUsb = 1; sVolts = 4.1f; sCold = 0;
    { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
      check(is(n, 0, 0, 0, 0, 1) && nv.v == RESTING_FLAT,
            which == 1 ? "reset on USB, the clear's set fails: held quietly this run"
                       : "reset on USB, the clear's commit fails: held quietly this run"); }
    { Watch w; w.resting = RESTING_FLAT; run(w, ESP_SLEEP_WAKEUP_TIMER, ESP_RST_DEEPSLEEP);
      check(n.writes == 1 && n.carriesOn == 0 && n.sketchPartial == 0,
            "the next wake on USB tries once more and still holds"); }
  }
  // an entry write that fails: rests and paints anyway this run
  nv = Nvs(); nv.setErr = ESP_ERR_NVS_NOT_ENOUGH_SPACE; sUsb = 0; sVolts = 3.29f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    check(n.paints == 1 && n.writes == 1 && n.carriesOn == 0 && n.libFull == 0 && n.buzzes == 0 &&
          !nv.key, "a failed entry write: rests, paints once, nothing in flash"); }
  // half-failed writes (REMOVE_FAILED: reported failed, landed after all)
  nv = Nvs(); nv.commitErr = ESP_ERR_NVS_REMOVE_FAILED; nv.landsOnFail = true; sVolts = 3.29f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON); }
  nv.commitErr = ESP_OK; nv.landsOnFail = false; sVolts = 3.90f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    check(is(n, 0, 0, 0, 0, 0), "an entry reported failed but landed: the next reset holds quietly"); }
  nv = Nvs(); nv.key = true; nv.v = RESTING_FLAT; nv.commitErr = ESP_ERR_NVS_REMOVE_FAILED;
  nv.landsOnFail = true; sUsb = 1; sVolts = 4.1f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    check(n.carriesOn == 0 && nv.v == 0, "a clear reported failed but landed: held this run"); }
  nv.commitErr = ESP_OK; nv.landsOnFail = false; sUsb = 0; sVolts = 3.90f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    check(is(n, 1, 1, 0, 1, 0), "then a reset off USB at 3.9 V: the ordinary boot"); }
}

static void interrupted() {
  // the first paint is cut short by a reset: flash was written before it
  nv = Nvs(); sUsb = 0; sVolts = 3.29f; sCold = 0; sInterruptPaint = true;
  { Watch w; bool slept = run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    check(!slept && n.writes == 1 && nv.v == RESTING_FLAT,
          "interrupted first paint: flash already holds the rest"); }
  sInterruptPaint = false;
  int noisy = 0;
  for (int b = 0; b < 10; b++) {
    sVolts = 3.20f + 0.08f * b;
    Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, b % 2 ? ESP_RST_BROWNOUT : ESP_RST_POWERON);
    if (!is(n, 0, 0, 0, 0, 0)) noisy++;
  }
  check(noisy == 0, "interrupted first paint: 10 resets after it, no repaint, buzz, face or write");
  // the same with the reset during a minute wake's paint
  nv = Nvs(); sVolts = 3.29f;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_TIMER, ESP_RST_DEEPSLEEP);     // the first low wake counts
    sInterruptPaint = true; run(w, ESP_SLEEP_WAKEUP_TIMER, ESP_RST_DEEPSLEEP); }
  sInterruptPaint = false;
  { Watch w; run(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_BROWNOUT);
    check(is(n, 0, 0, 0, 0, 0), "a minute wake's paint cut short, then a brownout: held quietly"); }
}

int main() {
  resets();
  wakes();
  failures();
  interrupted();
  std::printf("rest_boot_test: %d checks, %d failed\n", checks, fails);
  return fails > 125 ? 125 : fails;
}
'''

if old:
    # ac716f6 kept the rest through Preferences, whose reads fall back to the
    # default on any error (as the core's do), and had no KEPT_* values
    pre = pre.replace("uint8_t restRun = RUN_WAKE, restKept = KEPT_NONE;",
                      "uint8_t restRun = RUN_WAKE, restKept = RESTING_NO;")
    pre = pre.replace("struct Watch {", r'''struct Preferences {
  bool rw = false, ok = false;
  bool begin(const char *, bool ro) { nvs_handle_t h; rw = !ro;
    ok = nvs_open("btcchrono", ro ? NVS_READONLY : NVS_READWRITE, &h) == ESP_OK; return ok; }
  uint8_t getUChar(const char *, uint8_t d) { uint8_t v; nvs_handle_t h = 1;
    return ok && nvs_get_u8(h, REST_KEY, &v) == ESP_OK ? v : d; }
  size_t putUChar(const char *, uint8_t v) { nvs_handle_t h = 1;
    if (!ok || nvs_set_u8(h, REST_KEY, v) != ESP_OK) { return 0; }
    nvs_commit(h); return 1; }
  void end() {}
};
#ifndef REST_KEY
#define REST_KEY "rest"
#endif
struct Watch {''', 1)
    pre = pre.replace('#include "rest_guard.h"', '#include "rest_guard.h"\n#define KEPT_NONE 0\n#ifndef REST_KEY\n#define REST_KEY "rest"\n#endif', 1)
    sk = sk.replace('"rest"', 'REST_KEY')

work.mkdir(parents=True, exist_ok=True)
cpp = work / "rest_boot_test.cpp"
cpp.write_text(pre + init + "\n" + show + "\n" + draw + "\n" + body + "\n" + sk + post)
exe = work / "rest_boot_test"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-unused-variable", "-I", str(sketch), str(cpp), "-o", str(exe)], check=True)
sys.exit(min(subprocess.run([str(exe)]).returncode, 125))
