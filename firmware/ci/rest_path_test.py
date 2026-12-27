#!/usr/bin/env python3
"""Host test for the rest's hold on the button path, run by build.sh.

The sketch's own handleButtonPress(), restStopsPress(), openMenu(),
dispatchMenu() and mySyncNTP() are extracted from BitcoinChronograph.ino
unchanged and compiled
against stubs for I/O, drawing, the clock and the Wi-Fi join (which counts
its calls). RTC state is kept as a deep-sleep button wake keeps it, and the
rest's copy in flash as storeRest() keeps it, with writes that can fail. The harness follows Bitcoin's
review of PR #45 at bfa32f0 (button_bypass.py): there, MENU -> Settings ->
Sync NTP started the radio during a brownout rest. At a861396 it still did
during a flat-cell rest (Dec 19); that case is here too.

  rest_path_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++]

Exit status: the number of failed checks.
"""
import pathlib
import subprocess
import sys

ino, sketch, work = (pathlib.Path(a) for a in sys.argv[1:4])
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
src = ino.read_text()


def extract(sig):
    p = src.index(sig)
    q = src.index("\n  }", p) + len("\n  }")
    return src[p:q].replace(" override", "")


methods = "\n".join(extract(s) for s in [
    "  bool restStopsPress() {", "  void openMenu() {", "  void dispatchMenu() {", "  void mySyncNTP() {",
    "  void handleButtonPress() override {"])

pre = r'''
#include <cstdint>
#include <cstdio>
#include "rest_guard.h"
enum { WATCHFACE_STATE, MAIN_MENU_STATE, APP_STATE, REST_NONE=0, M_WALT=7,
       MENU_BTN_PIN=1,BACK_BTN_PIN=2,UP_BTN_PIN=3,DOWN_BTN_PIN=4,
       MENU_BTN_MASK=1,BACK_BTN_MASK=2,UP_BTN_MASK=4,DOWN_BTN_MASK=8,
       ACC_INT_MASK=16,BTN_PIN_MASK=15,BTN_ACTIVE=0,INPUT=0,INPUT_PULLUP=1,
       PRESS_GRACE_MIN=5,OPT_HAPTICS=0,OPT_BATTERY=1,OPT_PRIVACY=2,
       WAL_DWELL_MS=3000,WIFI_OFF=0,MAIN_LEN=7,OFFLINE_POS=5 };
static unsigned long timeMs;
unsigned long millis() { return timeMs += 1000; }
void delay(unsigned long n) { timeMs += n; }
int digitalRead(int) { return 1; }
void pinMode(int, int) {}
void btStop() {}
static uint64_t wakeMask = MENU_BTN_MASK;
uint64_t esp_sleep_get_ext1_wakeup_status() { return wakeMask; }
struct Time { int Hour = 1, Minute = 0; };
struct RTCType { void read(Time&) {} } RTC;
struct Display { void setFullWindow(){} void fillScreen(int){} void setFont(int*){}
  void setTextColor(int){} void setCursor(int,int){} void display(bool){}
  void println(const char*){} void print(const char*){} } display;
struct WiFiType { void mode(int){} } WiFi;
struct SerialType { void println(const char*){} } Serial;
static int FreeMonoBold9pt7b;
enum { ESP_RST_DEEPSLEEP = 8 };            // a button wake is a deep-sleep wake
static int resetReason = ESP_RST_DEEPSLEEP;
int esp_reset_reason() { return resetReason; }
struct Watch {
  uint8_t resting = RESTING_NO, coldLowVolt = 0;
  uint8_t flash = RESTING_NO; int flashWrites = 0; bool flashFails = false;
  bool storeRest(uint8_t v) { ++flashWrites; if (flashFails) return false; flash = v; return true; }
  // the diagnostics (diag_record.h): their own test is diag_path_test.py
  void diagAfterClear() {}
  int guiState = WATCHFACE_STATE, menuLevel = 0, menuIndex = 0, restState = REST_NONE;
  int evQueue = 0, evShown = 0, dispMode = 0, walletView = 0;
  bool shipMode = false, buttonWake = false, pressRun = false, fetchPending = false,
       restExitFull = false, cleanNext = false, haveWallet = false, walletDwell = false;
  unsigned wakeMin = 0, awakeTill = 0, stillRun = 0, lastWalletMin = 0, lastNtpWake = 0;
  int menus = 0, radioStarts = 0, faces = 0, charger = 0;
  Time currentTime;
  int chargeState() { return charger; }
  void sanitizeState() {}
  bool heldFor(int, unsigned long) { return false; }
  void shipSleep(){} void leaveShipMode(const char*){} void waitAllRelease(){}
  void bootGenesis(){} void firstStartWifi(){} void showFaceFull(){ ++faces; }
  int catchUpWakeClock(){ return 0; }
  void shakeClear(){} void endRest(const char*){}
  bool maybeDateCard(){ return false; } bool qrOnGlass(){ return false; }
  void showWatchFace(bool){ ++faces; } void dismissEvent(){}
  bool menuHoldClean(){ return false; } void backPressed(){} void upPressed(){} void downPressed(){}
  bool menuBack(){ return false; } void menuStep(int){} void waitRelease(int){}
  bool radioBackedOff(){ return false; } uint32_t walletEveryMin(){ return 15; }
  void alarmsScreen(){} void timeTravel(){} void setupWallet(){}
  void myShowAbout(){} void facesScreen(){} void currencyScreen(){}
  void themeScreen(){} void hourWindowScreen(int){} void optionsScreen(int){}
  void birthdaysScreen(){} void setTime(){} void showTimezone(){}
  void mySetupWifi(){} void showNetworks(){} void startScreenScreen(){} void shipModeScreen(){}
  // OFFLINE (offline_mode.h): not offline here, so Go Offline is a screen
  bool offline(){ return false; } void offlineScreen(){} void offlineAskTry(){}
  void myShowMenu(int, bool){ ++menus; guiState = MAIN_MENU_STATE; }
  int levelPos(){ return 4; } int bg(){ return 0; } int fg(){ return 1; }
  bool myConnectWiFi(){ ++radioStarts; return false; }
  bool syncNTP(){ return false; }
  // the event cards' presses (#37), on the stack that has them: no card up
  bool eventPress(int){ return false; } int pressedNow(){ return -1; }
'''

post = r'''
};
static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; std::printf("FAIL %s\n", what); }
}
// MENU from the face, then Settings, then Sync NTP: three button wakes
static void syncNtpByMenu(Watch &w) {
  w.handleButtonPress();
  w.menuIndex = 4; w.handleButtonPress();
  w.menuIndex = 2; w.handleButtonPress();
}
int main() {
  const uint8_t K[] = { RESTING_FLAT, RESTING_BROWNOUT };
  char what[120];
  for (uint8_t k : K) {
    const char *kn = k == RESTING_FLAT ? "flat" : "brownout";
    {
      Watch w; w.resting = k; w.flash = k;
      syncNtpByMenu(w);
      std::printf("  %s rest, no charger: menus %d, radio %d, rest %u\n",
                  kn, w.menus, w.radioStarts, w.resting);
      std::snprintf(what, sizeof what, "%s rest, no charger: MENU opens nothing", kn);
      check(w.menus == 0 && w.guiState == WATCHFACE_STATE, what);
      std::snprintf(what, sizeof what, "%s rest, no charger: Settings > Sync NTP starts no radio", kn);
      check(w.radioStarts == 0, what);
      std::snprintf(what, sizeof what, "%s rest, no charger: nothing is drawn over the resting screen", kn);
      check(w.faces == 0, what);
      std::snprintf(what, sizeof what, "%s rest, no charger: the rest holds, flash untouched", kn);
      check(w.resting == k && w.flash == k && w.flashWrites == 0, what);
      std::snprintf(what, sizeof what, "%s rest, no charger: the press changes no wake state", kn);
      check(!w.buttonWake && !w.pressRun && w.awakeTill == 0, what);
      wakeMask = ACC_INT_MASK;                       // a shake, not a button
      w.handleButtonPress();
      std::snprintf(what, sizeof what, "%s rest, no charger: a shake does nothing either", kn);
      check(w.faces == 0 && w.menus == 0, what);
      wakeMask = MENU_BTN_MASK;
    }
    {
      Watch w; w.resting = k; w.flash = k; w.charger = 1;
      syncNtpByMenu(w);
      std::printf("  %s rest, on the charger: menus %d, radio %d, rest %u\n",
                  kn, w.menus, w.radioStarts, w.resting);
      std::snprintf(what, sizeof what, "%s rest, on the charger: MENU opens the menu", kn);
      check(w.menus >= 1 && w.guiState != WATCHFACE_STATE, what);
      std::snprintf(what, sizeof what, "%s rest, on the charger: Sync NTP starts the radio", kn);
      check(w.radioStarts == 1, what);
      std::snprintf(what, sizeof what, "%s rest, on the charger: the press ends the rest, in flash too", kn);
      check(w.resting == RESTING_NO && w.flash == RESTING_NO && w.flashWrites == 1, what);
    }
    {
      // Bitcoin's recovery sequence (1aa6344): MENU on the charger, then
      // unplugged before any face draw, then the menu path again
      Watch w; w.resting = k; w.flash = k; w.charger = 1;
      w.handleButtonPress();
      int m1 = w.menus;
      w.charger = 0;                                 // unplugged, no draw between
      w.guiState = WATCHFACE_STATE; w.menuLevel = 0;
      syncNtpByMenu(w);
      std::printf("  %s rest, charger press, then unplugged: menus %d, radio %d, rest %u\n",
                  kn, w.menus, w.radioStarts, w.resting);
      std::snprintf(what, sizeof what, "%s recovery: the press on the charger opens the menu", kn);
      check(m1 >= 1, what);
      std::snprintf(what, sizeof what, "%s recovery: unplugged afterwards, no stale hold", kn);
      check(w.resting == RESTING_NO && w.flash == RESTING_NO, what);
      std::snprintf(what, sizeof what, "%s recovery: the next MENU opens the menu", kn);
      check(w.menus > m1, what);
      std::snprintf(what, sizeof what, "%s recovery: and Settings > Sync NTP works", kn);
      check(w.radioStarts == 1, what);
    }
  }
  for (uint8_t k : K) {
    // on the charger, but the clear does not reach flash: still held
    const char *kn = k == RESTING_FLAT ? "flat" : "brownout";
    Watch w; w.resting = k; w.flash = k; w.charger = 1; w.flashFails = true;
    syncNtpByMenu(w);
    std::snprintf(what, sizeof what, "%s rest, on the charger, the clear fails: nothing opens, no radio", kn);
    check(w.menus == 0 && w.radioStarts == 0 && w.faces == 0, what);
    std::snprintf(what, sizeof what, "%s rest, on the charger, the clear fails: still resting", kn);
    check(w.resting == k && w.flash == k, what);
  }
  for (uint8_t k : K) {
    // OP's unit on USB (any non-zero chargeState(): the cable is in).
    // A cable is a cable: the rest ends there too, or it never would
    const char *kn = k == RESTING_FLAT ? "flat" : "brownout";
    Watch w; w.resting = k; w.flash = k; w.charger = 3;
    syncNtpByMenu(w);
    std::snprintf(what, sizeof what,
                  "%s rest, on USB with no charge signal: the press ends the rest (flash too), MENU and Sync NTP work", kn);
    check(w.menus >= 1 && w.radioStarts == 1 && w.resting == RESTING_NO && w.flash == RESTING_NO, what);
  }
  {
    Watch w;
    syncNtpByMenu(w);
    check(w.menus >= 1 && w.radioStarts == 1 && w.flashWrites == 0,
          "no rest: MENU > Settings > Sync NTP as before, no flash write");
  }
  {
    Watch w; w.charger = 1;
    syncNtpByMenu(w);
    check(w.menus >= 1 && w.radioStarts == 1 && w.flashWrites == 0,
          "no rest, on the charger: as before, no flash write");
  }
  std::printf("rest_path_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
'''

work.mkdir(parents=True, exist_ok=True)
cpp = work / "rest_path_test.cpp"
cpp.write_text(pre + methods + post)
exe = work / "rest_path_test"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-I", str(sketch), str(cpp), "-o", str(exe)], check=True)
sys.exit(min(subprocess.run([str(exe)]).returncode, 125))
