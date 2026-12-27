#!/usr/bin/env python3
"""Host test: a button wake through Watchy's own EXT1 dispatch, run by
build.sh (Lead's review of 1449063).

Watchy 1.4.15's Watchy::init() and Watchy::showWatchFace() come from the
pinned library; from the sketch, unchanged: handleButtonPress(),
restStopsPress(), openMenu(), dispatchMenu(), mySyncNTP(), its own
showWatchFace() and showFaceFull(), drawWatchFace(), drawFaceBody() up to the
end of the check, loadRest(), storeRest() and restSleep(). deepSleep()
throws: nothing runs after it. NVS is the same fake as rest_boot_test.py.

esp_sleep_get_wakeup_cause() is modelled as IDF v4.4.7 has it
(components/esp_hw_support/sleep_modes.c:1271-1275, the core 2.0.17's IDF):
anything but a deep-sleep wake reads UNDEFINED, so the library takes its
reset path. On that model, a run that began with a reset never reaches the
EXT1 branch; the chains below test what the reachable paths do. Then the
same chains are forced through EXT1 after a reset anyway, the case Lead
raised, so the handler must hold without relying on that IDF fact.

A chain: one run of init() per press, as the watch wakes for each; RTC
memory carries between them unless a reset reloads it. Counts menus opened,
radio starts (Sync NTP's Wi-Fi join, and UP's fetch), paints, library
refreshes, buzzes and NVS writes.

  rest_ext1_test.py <BitcoinChronograph.ino> <sketch dir> <Watchy/src> <work dir> [c++]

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


init = method(lib, "void Watchy::init(String datetime) {", "\n}")
show = method(lib, "void Watchy::showWatchFace(bool partialRefresh) {", "\n}")
init = init.replace("void Watchy::init(String datetime) {", "void libInit(String datetime) {")
init = init.replace("showWatchFace(", "Watchy_showWatchFace(")
show = show.replace("void Watchy::showWatchFace(bool partialRefresh) {",
                    "void Watchy_showWatchFace(bool partialRefresh) {")

body = src[src.index("  void drawFaceBody() {"):]
body = body[:body.index("    if (dispMode == M_JOE)")] + "    afterGuard();\n  }\n"
sigs = ["  void drawWatchFace() override {", "  void showWatchFace(bool partial) {",
        "  void showFaceFull() {", "  uint8_t loadRest() {", "  void openMenu() {",
        "  void dispatchMenu() {", "  void mySyncNTP() {", "  void handleButtonPress() override {"]
old = "  bool storeRest(uint8_t v) {" not in src        # ac716f6: no checked writes
if not old:
    sigs += ["  bool storeRest(uint8_t v) {", "  void restSleep() {"]
if "  bool restStopsPress() {" in src:
    sigs.append("  bool restStopsPress() {")
else:
    sigs.append("  void saveRest() {")
sk = "\n".join(method(src, s).replace(" override", "") for s in sigs)

pre = r'''
#define ARDUINO_ESP32S3_DEV 1
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include "rest_guard.h"
typedef std::string String;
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
       ESP_ERR_NVS_INVALID_STATE = 0x110b };
typedef uint32_t nvs_handle_t;
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
const char *esp_err_to_name(esp_err_t) { return "err"; }
enum { WATCHFACE_STATE, MAIN_MENU_STATE, APP_STATE, TEMP_OK = 0, TEMP_HOT = 1, TEMP_COLD = 2,
       WATCHY_V3_SDA = 41, WATCHY_V3_SCL = 42, USB_DET_PIN = 21,
       REST_NONE = 0, M_WALT = 7,
       MENU_BTN_PIN = 1, BACK_BTN_PIN = 2, UP_BTN_PIN = 3, DOWN_BTN_PIN = 4,
       MENU_BTN_MASK = 1, BACK_BTN_MASK = 2, UP_BTN_MASK = 4, DOWN_BTN_MASK = 8,
       ACC_INT_MASK = 16, BTN_PIN_MASK = 15, BTN_ACTIVE = 0, INPUT = 0, INPUT_PULLUP = 1,
       PRESS_GRACE_MIN = 5, OPT_HAPTICS = 0, OPT_BATTERY = 1, OPT_PRIVACY = 2,
       WAL_DWELL_MS = 3000, WIFI_OFF = 0, MAIN_LEN = 7, OFFLINE_POS = 5 };

static int sReason, sCause, sUsb, sCold;
static bool sForce;               // EXT1 after a reset: not what IDF v4.4.7 does
static float sVolts;
static uint64_t sMask = MENU_BTN_MASK;
struct Count { int libFull, libPartial, sketchFull, sketchPartial, paints, buzzes,
               carriesOn, writes, sleeps, menus, radio, faces; };
static Count n;
struct Sleep {};

struct Nvs { bool ns = true, key = false, wrongType = false; uint8_t v = 0;
             esp_err_t openErr = ESP_OK, getErr = ESP_OK, setErr = ESP_OK, commitErr = ESP_OK;
             int pending = -1; };
static Nvs nv;
#ifndef REST_KEY
#define REST_KEY "rest"
#endif
esp_err_t nvs_open(const char *name, nvs_open_mode_t m, nvs_handle_t *h) {
  if (strcmp(name, "btcchrono") != 0) return ESP_FAIL;
  *h = 1;
  if (nv.openErr != ESP_OK) return nv.openErr;
  if (!nv.ns) { if (m == NVS_READONLY) return ESP_ERR_NVS_NOT_FOUND; nv.ns = true; }
  return ESP_OK;
}
esp_err_t nvs_get_u8(nvs_handle_t, const char *, uint8_t *out) {
  if (nv.getErr != ESP_OK) return nv.getErr;
  if (!nv.key) return ESP_ERR_NVS_NOT_FOUND;
  if (nv.wrongType) return ESP_ERR_NVS_TYPE_MISMATCH;
  *out = nv.v; return ESP_OK;
}
esp_err_t nvs_set_u8(nvs_handle_t, const char *, uint8_t v) {
  n.writes++;
  if (nv.setErr != ESP_OK) return nv.setErr;
  nv.pending = v; return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t) {
  if (nv.commitErr != ESP_OK) { nv.pending = -1; return nv.commitErr; }
  if (nv.pending >= 0) { nv.key = true; nv.wrongType = false; nv.v = nv.pending; }
  nv.pending = -1; return ESP_OK;
}
void nvs_close(nvs_handle_t) { nv.pending = -1; }
struct Preferences {               // only for running ac716f6, to show it fail
  bool ok = false;
  bool begin(const char *, bool ro) { nvs_handle_t h;
    ok = nvs_open("btcchrono", ro ? NVS_READONLY : NVS_READWRITE, &h) == ESP_OK; return ok; }
  uint8_t getUChar(const char *, uint8_t d) { uint8_t v; nvs_handle_t h = 1;
    return ok && nvs_get_u8(h, REST_KEY, &v) == ESP_OK ? v : d; }
  size_t putUChar(const char *, uint8_t v) { nvs_handle_t h = 1;
    if (!ok || nvs_set_u8(h, REST_KEY, v) != ESP_OK) { return 0; }
    nvs_commit(h); return 1; }
  void end() {}
};

esp_reset_reason_t esp_reset_reason() { return (esp_reset_reason_t)sReason; }
// IDF v4.4.7: UNDEFINED unless the chip woke from deep sleep
esp_sleep_wakeup_cause_t esp_sleep_get_wakeup_cause() {
  if (sReason != ESP_RST_DEEPSLEEP && !sForce) return ESP_SLEEP_WAKEUP_UNDEFINED;
  return (esp_sleep_wakeup_cause_t)sCause;
}
uint64_t esp_sleep_get_ext1_wakeup_status() { return sMask; }
void esp_sleep_disable_wakeup_source(int) {}
static unsigned long timeMs;
unsigned long millis() { return timeMs += 1000; }
void delay(unsigned long d) { timeMs += d; }
int digitalRead(int pin) { return pin == USB_DET_PIN ? sUsb : 1; }   // buttons up
void pinMode(int, int) {}
void btStop() {}
struct WireT { void begin(int, int) {} } Wire;
struct SerialT { void printf(const char *, ...) {} void println(const char *) {} void flush() {} } Serial;
struct WiFiType { void mode(int) {} } WiFi;
static int FreeMonoBold9pt7b;
struct Tm { int Hour = 1, Minute = 5; };
struct RTCT { void init() {} void read(Tm &) {} void config(String) {} void clearAlarm() {} };
struct Epd { void initWatchy() {} void asyncPowerOn() {} };
struct Disp { Epd epd2; void setFullWindow() {}
  void display(bool partial) { if (partial) n.libPartial++; else n.libFull++; }
  void fillScreen(int) {} void setFont(int *) {} void setTextColor(int) {}
  void setCursor(int, int) {} void println(const char *) {} void print(const char *) {} };
namespace EpdFull { template <class T> void diag(T &) {} }
struct Settings { bool vibrateOClock = false; long gmtOffset = 0; };

struct Watch {
  RTCT RTC; Disp display; Tm currentTime, bootTime; Settings settings;
  bool alreadyInMenu = false, USB_PLUGGED_IN = false; long gmtOffset = 0;
  // RTC memory
  uint8_t resting = RESTING_NO, restLowWakes = 0, tempMode = TEMP_OK;
  bool lowAfterReset = false;        // the run's (LOW, battery_gauge.h)
  void batteryAfterReset() { restLowWakes = 0; lowAfterReset = true; }
  bool paintedDark = false, shipMode = false;
  int guiState = WATCHFACE_STATE, menuLevel = 0, menuIndex = 0, restState = REST_NONE;
  int evQueue = 0, evShown = 0, dispMode = 0, walletView = 0;
  bool fetchPending = false, restExitFull = false, cleanNext = false, haveWallet = false;
  unsigned wakeMin = 0, awakeTill = 0, stillRun = 0, lastWalletMin = 0, lastNtpWake = 0;
  // the run (a new run per wake: see wake())
  bool restRunAsked = false;
  uint8_t restRun = RUN_WAKE, restKept = KEPT_NONE;
  bool justFull = false, paintedAtStart = false, ownShow = false, inDocked = false,
       inVigil = false, prePaint = false, fullArmed = false, menuOnGlass = false,
       callerFull = false, buttonWake = false, pressRun = false, walletDwell = false;
  int drawDepth = 0;
  void newRun() {
    restRunAsked = false; restRun = RUN_WAKE; restKept = KEPT_NONE;
    justFull = paintedAtStart = ownShow = inDocked = inVigil = prePaint = false;
    fullArmed = menuOnGlass = callerFull = buttonWake = pressRun = walletDwell = false;
    drawDepth = 0;
  }
  void sanitizeState() {}
  bool usbPresent() { return sUsb; }
  void leaveShipMode(const char *) {} void bootGenesis() {} void firstStartWifi() {}
  void shipSleep() {}
  void updateTempMode() { tempMode = sCold ? TEMP_COLD : TEMP_OK; }
  int chargeState() { return sUsb; }
  // the wake's raw reading: each run is one wake, so its first is fresh
  float cellNow(bool *f = nullptr) { if (f) *f = !sUsb; return sUsb ? -1.0f : sVolts; }
  void lowTick(float, bool) {}
  void restingScreen() { n.paints++; displayFull(); }
  void displayFull() { n.sketchFull++; justFull = true; }
  void partialSync() { n.sketchPartial++; }
  void partialRefresh() { if (justFull) { justFull = false; return; } partialSync(); }
  void panelOff() {} void offIfFull() {} void epdLog(const char *) {}
  void vibMotor(int, int) { n.buzzes++; }
  void _bmaConfig() {}
  void deepSleep() { n.sleeps++; throw Sleep(); }
  // the stack's own (#49, #25, #37): the draw's wrapper clears these; JOE's
  // steps; the event cards' presses, no card up
  bool dockAsked = false, plugInNow = false; void stepsTick() {}
  bool eventPress(int) { return false; } int pressedNow() { return -1; }
  void afterGuard() { n.carriesOn++; n.faces++; }
  // the diagnostics (diag_record.h): their own test is diag_path_test.py
  uint8_t diagResetWhy = 0; void diagAfterCheck(int, uint8_t, uint8_t, uint8_t, float, bool) {}
  void diagAfterClear() {}
  // the handler's surroundings
  bool heldFor(int, unsigned long) { return false; }
  void waitAllRelease() {}
  int catchUpWakeClock() { return 0; }
  void shakeClear() {} void endRest(const char *) {}
  bool maybeDateCard() { return false; } bool qrOnGlass() { return false; }
  void dismissEvent() {}
  bool menuHoldClean() { return false; } void backPressed() {}
  void upPressed() { n.radio++; }           // a long UP fetches everything
  void downPressed() {}
  bool menuBack() { return false; } void menuStep(int) {} void waitRelease(int) {}
  bool radioBackedOff() { return false; } uint32_t walletEveryMin() { return 15; }
  void alarmsScreen() {} void timeTravel() {} void setupWallet() {}
  void myShowAbout() {} void facesScreen() {} void currencyScreen() {}
  void themeScreen() {} void hourWindowScreen(int) {} void optionsScreen(int) {}
  void birthdaysScreen() {} void setTime() {} void showTimezone() {}
  void mySetupWifi() {} void showNetworks() {} void startScreenScreen() {} void shipModeScreen() {}
  // OFFLINE (offline_mode.h): not offline here, so Go Offline is a screen
  bool offline() { return false; } void offlineScreen() {} void offlineAskTry() {}
  void myShowMenu(int, bool) { n.menus++; guiState = MAIN_MENU_STATE; }
  int levelPos() { return 4; } int bg() { return 0; } int fg() { return 1; }
  bool myConnectWiFi() { n.radio++; return false; }
  bool syncNTP() { return false; }
'''

post = r'''
};

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; std::printf("FAIL %s\n", what); }
}
static Count total;
static void add(const Count &c) {
  total.libFull += c.libFull; total.sketchFull += c.sketchFull; total.paints += c.paints;
  total.buzzes += c.buzzes; total.writes += c.writes; total.menus += c.menus;
  total.radio += c.radio; total.faces += c.faces; total.sleeps += c.sleeps;
  total.libPartial += c.libPartial; total.sketchPartial += c.sketchPartial;
}
// one wake: init() from the library, as the chip starts it
static void wake(Watch &w, int cause, int reason, uint64_t mask = MENU_BTN_MASK) {
  n = Count(); sCause = cause; sReason = reason; sMask = mask; w.newRun();
  try { w.libInit(""); } catch (Sleep &) {}
  add(n);
}
// MENU from the face, then Settings, then Sync NTP: three button wakes
static void menuChain(Watch &w, int firstReason) {
  w.menuIndex = 0;
  wake(w, ESP_SLEEP_WAKEUP_EXT1, firstReason);
  w.menuIndex = 4; wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP);
  w.menuIndex = 2; wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP);
  // and a long UP from the face
  w.guiState = WATCHFACE_STATE;
  wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP, UP_BTN_MASK);
}
static void show(const char *what) {
  std::printf("  %-58s menus %d radio %d paint %d libFull %d buzz %d faces %d writes %d\n",
              what, total.menus, total.radio, total.paints, total.libFull, total.buzzes,
              total.faces, total.writes);
}
struct FlashCase { const char *name; bool ns, key, wrongType; uint8_t v; esp_err_t getErr; bool rests; };
static const FlashCase FC[] = {
  { "flat kept",     true,  true,  false, 1, ESP_OK, true },
  { "brownout kept", true,  true,  false, 2, ESP_OK, true },
  { "read error",    true,  true,  false, 0, ESP_ERR_NVS_INVALID_STATE, true },
  { "other type",    true,  true,  true,  0, ESP_OK, true },
  { "fresh store",   false, false, false, 0, ESP_OK, true },
  { "nothing kept",  true,  false, false, 0, ESP_OK, false },
};
static void setFlash(const FlashCase &f) {
  nv = Nvs(); nv.ns = f.ns; nv.key = f.key; nv.wrongType = f.wrongType; nv.v = f.v; nv.getErr = f.getErr;
}

int main() {
  char what[200];
  const int reasons[] = { ESP_RST_POWERON, ESP_RST_BROWNOUT, ESP_RST_PANIC, ESP_RST_TASK_WDT,
                          ESP_RST_INT_WDT, ESP_RST_WDT, ESP_RST_SW, ESP_RST_EXT, ESP_RST_UNKNOWN };
  // 1. the reachable path: a reset runs Watchy's reset path (the IDF says
  //    UNDEFINED), the draw's check decides; the presses come after, on
  //    deep-sleep EXT1 wakes, with RTC memory carried over
  for (int r : reasons)
    for (const FlashCase &f : FC)
      for (float v : { 3.29f, 3.90f }) {
        setFlash(f); sUsb = 0; sVolts = v; sCold = 0; sForce = false; total = Count();
        Watch w;                                         // RTC just reloaded
        wake(w, ESP_SLEEP_WAKEUP_EXT1, r);               // the reset itself
        menuChain(w, ESP_RST_DEEPSLEEP);
        bool rests = f.rests || v < REST_EMPTY_V || r == ESP_RST_BROWNOUT;
        std::snprintf(what, sizeof what, "%s reset, %s, %.2f V, then MENU>Sync NTP and UP: %s",
                      RN[r], f.name, v, rests ? "held" : "work");
        bool ok = rests ? (total.menus == 0 && total.radio == 0 && total.faces == 0 &&
                           total.libFull == 0 && total.buzzes == 0)
                        : (total.menus >= 1 && total.radio >= 1);
        check(ok, what);
        if (!ok) show(what);
      }
  // 2. the same presses on USB: the first clears the rest (flash first)
  for (const FlashCase &f : FC) {
    if (!f.rests) continue;
    setFlash(f); sUsb = 0; sVolts = 3.9f; sCold = 0; sForce = false; total = Count();
    Watch w; wake(w, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    sUsb = 1; menuChain(w, ESP_RST_DEEPSLEEP);
    std::snprintf(what, sizeof what, "%s, rest held, then the presses on USB: cleared, they work", f.name);
    check(nv.key && nv.v == 0 && w.resting == RESTING_NO && total.menus >= 1 && total.radio >= 1, what);
    setFlash(f); sUsb = 0; total = Count();
    Watch w2; wake(w2, ESP_SLEEP_WAKEUP_UNDEFINED, ESP_RST_POWERON);
    nv.commitErr = ESP_FAIL; sUsb = 1; menuChain(w2, ESP_RST_DEEPSLEEP);
    std::snprintf(what, sizeof what, "%s, rest held, presses on USB but the clear fails: still held", f.name);
    check(w2.resting != RESTING_NO && total.menus == 0 && total.radio == 0, what);
    if (w2.resting == RESTING_NO || total.menus || total.radio) show(what);
  }
  // 3. Lead's case, forced: a press through EXT1 on a run that began with a
  //    reset (RTC reloaded, nothing drawn yet). IDF v4.4.7 does not produce
  //    it; the handler must hold anyway
  for (int r : reasons)
    for (const FlashCase &f : FC)
      for (float v : { 3.29f, 3.90f })
        for (int usb = 0; usb <= 1; usb++) {
          setFlash(f); sUsb = usb; sVolts = v; sCold = 0; total = Count();
          Watch w;                                       // RTC just reloaded
          sForce = true;  wake(w, ESP_SLEEP_WAKEUP_EXT1, r);
          sForce = false;
          int firstMenus = total.menus, firstRadio = total.radio;   // that press: the reset's path only
          w.menuIndex = 4; wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP);
          w.menuIndex = 2; wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP);
          w.guiState = WATCHFACE_STATE;
          wake(w, ESP_SLEEP_WAKEUP_EXT1, ESP_RST_DEEPSLEEP, UP_BTN_MASK);
          bool rests = !usb && (f.rests || v < REST_EMPTY_V || r == ESP_RST_BROWNOUT);
          std::snprintf(what, sizeof what, "forced EXT1 after a %s reset, %s, %.2f V%s: %s",
                        RN[r], f.name, v, usb ? ", USB" : "", rests ? "held" : "the face only, then presses work");
          bool ok = rests ? (total.menus == 0 && total.radio == 0 && total.faces == 0 &&
                             total.libFull == 0 && total.buzzes == 0)
                          : (total.faces >= 1 && total.menus >= 1 && total.radio >= 1 &&
                             firstMenus == 0 && firstRadio == 0 &&
                             (!f.rests || (nv.key && nv.v == 0)));
          check(ok, what);
          if (!ok) show(what);
        }
  std::printf("rest_ext1_test: %d checks, %d failed\n", checks, fails);
  return fails > 125 ? 125 : fails;
}
'''

if old:
    pre = pre.replace("uint8_t restRun = RUN_WAKE, restKept = KEPT_NONE;",
                      "uint8_t restRun = RUN_WAKE, restKept = RESTING_NO;")
    pre = pre.replace("restRun = RUN_WAKE; restKept = KEPT_NONE;", "restRun = RUN_WAKE; restKept = RESTING_NO;")
    pre = pre.replace('#include "rest_guard.h"', '#include "rest_guard.h"\n#define KEPT_NONE 0', 1)
    sk = sk.replace('"rest"', 'REST_KEY')

work.mkdir(parents=True, exist_ok=True)
cpp = work / "rest_ext1_test.cpp"
cpp.write_text(pre + init + "\n" + show + "\n" + body + "\n" + sk + post)
exe = work / "rest_ext1_test"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-unused-variable", "-Wno-unused-function", "-I", str(sketch), str(cpp),
                "-o", str(exe)], check=True)
sys.exit(min(subprocess.run([str(exe)]).returncode, 125))
