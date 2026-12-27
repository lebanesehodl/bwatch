#!/usr/bin/env python3
"""OFFLINE entered while docked, on the host: the sketch's own dockedLoop().

Taken out of BitcoinChronograph.ino unchanged: dockedLoop() (entry, loop and
teardown), myConnectWiFi(), loadOffline(), storeOffline(), offline(),
offlineEnter(), offlineAskTry() and upPressed(). Everything else the dock
touches is a stub: the HTTP clients count every request they begin, the
Wi-Fi join counts every radio start, the pins and the clock follow a script,
and the dock's own menu (dockMenuSession) does what MENU > Go Offline does
there, offlineEnter().

What it holds (A's review of #60, Dec 20):
  - docked and polling, MENU > Go Offline from the dock's menu ends the dock
    at its next step: no request begins after it, the radio is off, the flag
    is in flash, and nothing about the cable is touched;
  - a long UP the wearer had queued behind it never reaches the dock: the
    watchdog cannot rejoin on the try and resume the polls while OFFLINE
    (520d2ec could);
  - with the cable pulled, the dock still ends as it always has (the V3
    keeps no plug-in history, so there is nothing else to end: no cableGone());
  - after a price-only reconnect (the tip and fee still owed), the dock's own
    tip 970969 -> 970972 closes the gap before the real markMoments: no card
    for 970970, birthdays quiet; the real checkAlarms judges the block alarm
    on that tip and not the fee alarm on the cached fee; reconciled, the next
    curiosity is a card again. Control: online, the same dock shows 970970
    and judges the cached fee. A lower dock tip certifies nothing;
  - after a price-only reconnect, a same-height dock tip (no full fetch due)
    certifies the height: the tip freed, block and confirmation alarms
    judged, no buzz, no moment scan, the gap's birthdays quiet;
  - OFFLINE when the dock is asked anyway: its own join refuses, nothing
    polls; back online (offlineLeave), the same dock opens and polls again;
  - OFFLINE before the dock is asked: dockedLoop() is never entered (the
    face's gate), so nothing here runs.

usage: offline_dock_test.py <sketch.ino> <sketch dir> <work dir> [c++]
"""
import os
import re
import subprocess
import sys

ino, sketch, work = sys.argv[1:4]
cxx = sys.argv[4] if len(sys.argv) > 4 else os.environ.get("CXX", "c++")
src = open(ino).read()
code = "\n".join(re.sub(r"//.*$", "", l) for l in src.split("\n"))
fails = []


def static(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def body(sig, text=src):
    a = text.index(sig)
    depth, i, started = 0, a, False
    while True:
        c = text[i]
        if c == "{":
            depth += 1; started = True
        elif c == "}":
            depth -= 1
            if started and depth == 0:
                return text[a:i + 1]
        elif c == "/" and text[i + 1] == "/":
            i = text.index("\n", i) - 1
        elif c == '"':
            i += 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "'":
            i += 1
            while text[i] != "'":
                i += 2 if text[i] == "\\" else 1
        i += 1


tail = src[src.index("    #ifdef ARDUINO_ESP32S3_DEV\n    // on USB power, hand over"):]
tail = tail[:tail.index("dockedLoop();") + 20]
static("!inDocked && guiState == WATCHFACE_STATE && !offline()" in tail,
       "source: the face's tail opens no dock while OFFLINE")

methods = "\n".join(body(s) for s in [
    "  bool loadOffline() {", "  bool storeOffline(bool on) {", "  bool offline() {",
    "  bool offlineEnter() {", "  void offlineLeave(bool fetched) {", "  void offlineAskTry() {", "  bool myConnectWiFi() {",
    "  bool offlineTipHeard() {", "  void upPressed() {", "  void dockedLoop() {",
    "  bool markMoments() {", "  const char *curiosity(long h) {", "  bool checkAlarms() {"])
methods = re.search(r"  static const int N_SUPMS = \d+;", src).group(0) + "\n" + methods   # the sketch's own

cpp = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <functional>
#include "offline_mode.h"
#include "charge_state.h"
#include "event_queue.h"
typedef int esp_err_t; typedef uint32_t nvs_handle_t;
enum { ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = 0x1102 };
enum { NVS_READONLY, NVS_READWRITE };
static std::map<std::string, uint8_t> nvs;
esp_err_t nvs_open(const char *, int, nvs_handle_t *h) { *h = 1; return ESP_OK; }
esp_err_t nvs_get_u8(nvs_handle_t, const char *k, uint8_t *v) {
  auto it = nvs.find(k); if (it == nvs.end()) return ESP_ERR_NVS_NOT_FOUND; *v = it->second; return ESP_OK; }
esp_err_t nvs_set_u8(nvs_handle_t, const char *k, uint8_t v) { nvs[k] = v; return ESP_OK; }
esp_err_t nvs_commit(nvs_handle_t) { return ESP_OK; }
void nvs_close(nvs_handle_t) {}
const char *esp_err_to_name(esp_err_t) { return "ERR"; }

enum { WL_IDLE = 0, WL_CONNECTED = 3, WIFI_OFF = 0, WIFI_STA = 1 };
enum { M_HGHT, M_MEMP, M_PRICE, M_SATS, M_MCAP, M_FEES, M_SUPL, M_HALV,
       M_WALT, M_FMKT, M_FBSK, M_JOE, NUM_MODES };
enum { MENU_BTN_PIN = 7, BACK_BTN_PIN = 6, UP_BTN_PIN = 0, DOWN_BTN_PIN = 8, USB_DET_PIN = 21,
       CHG_STAT_PIN = 10, BTN_ACTIVE = 0, INPUT = 0, INPUT_PULLUP = 2 };
#define FETCH_EVERY_MIN 15
#define PARTIALS_BEFORE_FULL 30
#define DRAWN_CARD 100
#define LN_REQUEST_SATS 0
#define TIP_URL "https://mempool.space/api/blocks/tip/height"
#define ESPLORA_BASE "https://mempool.space/api/address/"
struct SerialT { void begin(int) {} void println(const char *) {} void printf(const char *, ...) {} } Serial;
// the script: time, the cable and the buttons
static unsigned long ms = 0;
static int step = 0;                         // dock steps seen (each reads the cable)
enum { TRACK_NONE = 0, TRACK_RESOLVE = 1, TRACK_ON = 2 };   // the sketch's
static long tipNow = 930200;                 // what the dock's tip poll answers
static int pullAt = 1 << 30;                 // the step at which the cable goes
static std::map<int, int> pressAt;           // step -> pin held for that step
static int requests = 0, requestsAtEntry = -1, radioStarts = 0;
static bool netThere = true;
static int wifiStatus = WL_IDLE;
unsigned long millis() { return ms += 1000; }
void delay(unsigned long n) { ms += n; }
void pinMode(int, int) {}
int digitalRead(int pin) {
  if (pin == USB_DET_PIN) { ++step; return step >= pullAt ? 0 : 1; }
  auto it = pressAt.find(step);
  if (it != pressAt.end() && it->second == pin) return BTN_ACTIVE;
  return 1;
}
void btStop() {}
struct String {
  std::string s; String(const char *c = "") : s(c) {} String(const std::string &x) : s(x) {}
  String operator+(const String &o) const { return String(s + o.s); }
  int toInt() const { return (int)tipNow; } size_t length() const { return s.size(); }
  const char *c_str() const { return s.c_str(); }
};
String operator+(const char *a, const String &b) { return String(std::string(a) + b.s); }
struct WiFiT {
  int status() { return wifiStatus; }
  void mode(int m) { if (m == WIFI_STA) ++radioStarts; else wifiStatus = WL_IDLE; }
  void begin(const char *, const char *, int, const uint8_t *) { ++radioStarts; }
  void disconnect() {}
  void setSleep(bool) {}
  const uint8_t *BSSID() { static uint8_t b[6]; return b; }
  int channel() { return 6; }
  String SSID() { return String("home"); } String psk() { return String("pw"); }
} WiFi;
struct WiFiMulti {
  void addAP(const char *, const char *) {}
  int run(int) { if (netThere) wifiStatus = WL_CONNECTED; return wifiStatus; }
};
struct Watchy { static bool connectWiFi() { ++radioStarts; return false; } };
struct WiFiClientSecure { void setInsecure() {} };
struct Stream {};
struct HTTPClient {
  void setConnectTimeout(int) {}
  bool begin(WiFiClientSecure &, const String &) { ++requests; return true; }
  bool begin(WiFiClientSecure &, const char *) { ++requests; return true; }
  int GET() { return 200; }
  String getString() { return String("930200"); }
  Stream &getStream() { static Stream st; return st; }
  void end() {}
};
struct JsonVar { template <class T> T operator|(T d) const { return d; }
  JsonVar operator[](const char *) const { return JsonVar(); } };
struct JsonDocument { JsonVar operator[](const char *) const { return JsonVar(); } };
int deserializeJson(JsonDocument &, const String &) { return 0; }
struct ESPT { unsigned getFreeHeap() { return 100000; } } ESP;
struct Time { int Hour = 1, Minute = 0; };
struct RTCT { void read(Time &t) { t.Minute = (int)((ms / 60000) % 60); } } RTC;

struct Watch {
  bool prefsLoaded = false, offlineOn = false, offGapNow = false; uint8_t offCatchUp = 0;
  long curioSeen = 930145, retEpoch = 930145 / 2016, halvEra = 4, lastCurio = 930145, evCurioH = 0; uint32_t retStartT = 0;
  bool travelActive = false, eventOnGlass = false; std::map<int, int> cards;
  long alarmHeight = 0, evBlockH = 0, trackHeight = 0, evConfBlock = 0; long long trackSats = 0, evConfSats = 0;
  float fastFee = 0, evFee = 0; uint16_t feeAlarm = 0, evFeeAt = 0; bool feeArmed = false;
  uint8_t trackState = 0, trackShown = 0, evConfN = 0; char trackTxid[65] = "", lastDoneTx[9] = "";
  int supMsAt(long) { return -1; }
  void supplyScreen(int) {} void curiosityScreen(long, const char *) {} void halvingScreen() {} void retargetScreen() {}
  bool retPending = false, halvPending = false, sawMillion = false, agesQuiet = false; int supMsDone = 0, agesCalls = 0;
  long supMsHeight(int) { return 999999999L; }
  int8_t offPrevFace = -1;
  bool offlineTry = false, inDocked = false, dockNetDown = false,
       dockOffExit = false, forceFetch = false, fetchPending = false, captivePortal = false,
       vigilPending = false, buzzBlock = false, buttonWake = false, justFull = false, longUp = false;
  uint32_t wakeMin = 1000, lastFetchMin = 990, lastHeightWake = 990, failCount = 0, nextTryWake = 0,
           lastNtpWake = 990, dockPriceMin = 0;
  long blockHeight = 930145;
  uint32_t lastWalletMin = 0; float mempoolBlocks = 0; long long lastTxSats = 0; uint64_t walletSats = 0;
  bool haveWallet = false;
  int dispMode = M_PRICE, drawnMode = 0, facePartials = 0, walletView = 0, recvIndex = 0, charge = CS_USB;
  ev_t evQueue = 0, evShown = 0;
  long long evPaySats = 0; bool evPayLn = false;
  char lnVerify[8] = "", lnInvoice[8] = "";
  char wifiSsid[3][33] = {"home", "", ""}, wifiPass[3][65] = {"pw", "", ""};
  char fastSsid[33] = ""; uint8_t fastBssid[6] = {}; uint8_t fastChan = 0;
  Time currentTime;
  int cableGones = 0, menus = 0, faces = 0, enteredAt = -1;
  std::function<void(Watch &)> onMenu;

  void loadPrefs() { if (prefsLoaded) return; prefsLoaded = true; offlineOn = loadOffline(); }
  int chargeState() { return charge; }
  // LOW (battery_gauge.h): over on the cable, which the dock always is
  bool tipHeardRun = false, feeHeardRun = false, battLow = false; uint8_t lowTail = 0;
  enum { LT_FEE = 4, LT_TIP = 8 };
  bool lowFeeOk() { return true; } bool lowTipOk() { return true; }   // after LOW's answers: charge_path, offline_path
  float batteryVolts() { return 4.1f; } float getBatteryVoltage() { return 4.1f; } float batteryPct() { return 0.9f; }
  void partialRefresh() {} void displayFull() {} void offIfFull() {}
  void saveNetwork(String, String) {} void rememberAp() {}
  void checkAges(bool quiet = false) { ++agesCalls; agesQuiet = quiet; }
  bool dockPricePoll() { ++requests; return true; }
  long storeExtras(Stream &) { return blockHeight; }
  bool syncNTP() { ++requests; return true; }
  int fulls = 0, buzzes = 0;
  bool fetchAll() { ++requests; ++fulls; if (!myConnectWiFi()) return false; return true; }
  bool qrOnGlass() { return false; } bool isDemoWallet() { return true; } bool lnSettled() { return false; }
  void drawLnPaid(long) {} void fireEvent(ev_t e, bool = false) { ++cards[e]; evQueue |= e; } void armTracking(const char *) {}
  String walletAddr(int) { return String(""); } void savePrefs() {}
  int pressedNow() { return -1; } bool eventPress(int) { return false; }
  void drawWatchFace() { ++faces; }
  bool backPressed() { return false; } void downPressed() {}
  void waitRelease(int) {}
  bool menuHoldClean() { return false; }
  void dockMenuSession() { ++menus; if (onMenu) onMenu(*this); }
  void cableGone() { ++cableGones; }
  void vibMotor(int, int) { ++buzzes; }
  bool heldFor(int, unsigned long) { return longUp; }
  void buzz(int, int) {}
  void leaveFace(int to) { dispMode = to; }
  int nextFace(int f) { return (f + 1) % NUM_MODES; }
  uint32_t walletEveryMin() { return 30; }
  bool faceShown(int) { return true; }
'''

post = r'''
};

static int checks = 0, failed = 0;
static void check(bool ok, const char *what) {
  ++checks;
  if (!ok) { ++failed; std::printf("FAIL %s\n", what); }
}
static void fresh() { nvs.clear(); ms = 0; step = 0; pullAt = 1 << 30; pressAt.clear();
  pressAt[0] = MENU_BTN_PIN;   // a button held as the dock checks: the V3's only way in
  requests = 0;
                      requestsAtEntry = -1; radioStarts = 0; netThere = true; wifiStatus = WL_IDLE; }

int main() {
  char l[200];
  // ---- docked and polling, then MENU > Go Offline from the dock's menu ----
  { fresh(); Watch w;
    pressAt[40] = MENU_BTN_PIN;                    // the dock's menu, at step 40
    for (int k = 41; k < 400; k += 7) pressAt[k] = UP_BTN_PIN;   // then long UPs, queued
    w.onMenu = [](Watch &x) { requestsAtEntry = requests; x.enteredAt = step; x.offlineEnter(); x.longUp = true; };
    pullAt = 600;                                 // the cable stays in past all of it
    w.dockedLoop();
    std::snprintf(l, sizeof l, "docked: polls ran before Go Offline (%d requests by step 40)", requestsAtEntry);
    check(requestsAtEntry > 0 && w.menus == 1, l);
    std::snprintf(l, sizeof l, "Go Offline in the dock: no request after it (%d -> %d), ended at step %d",
                  requestsAtEntry, requests, step);
    check(requests == requestsAtEntry && step <= w.enteredAt + 1, l);
    check(!w.inDocked && wifiStatus != WL_CONNECTED && !w.dockOffExit,
          "Go Offline in the dock: the dock is over, the radio off");
    check(nvs[OFFLINE_KEY] == OFFLINE_YES && w.offline() && !w.offlineTry,
          "Go Offline in the dock: OFFLINE in flash, and no try was taken from a queued long UP");
    check(w.cableGones == 0, "Go Offline in the dock: nothing about the cable is touched");
  }
  // ---- OFFLINE before the dock is asked: its own join refuses, nothing polls ----
  { fresh(); Watch w; nvs[OFFLINE_KEY] = OFFLINE_YES; pullAt = 600;
    w.dockedLoop();
    check(!w.inDocked && requests == 0 && radioStarts == 0 && w.cableGones == 0,
          "OFFLINE, dock asked anyway: no join, no request, the cable's state kept");
    // ---- back online: the ordinary dock again ----
    w.offlineLeave(true); fresh(); nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 120; step = 0;
    w.dockedLoop();
    std::snprintf(l, sizeof l, "reconnected: the dock opens and polls as before (%d requests), the cable pulled ends it",
                  requests);
    check(requests > 0 && !w.inDocked && w.cableGones == 0 && !w.offline(), l);
  }
  // ---- Bitcoin (c1f66e6): a price-only reconnect, then the dock, 970969 -> 970972, the real markMoments ----
  { fresh(); Watch w; nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 120; tipNow = 970972;
    w.blockHeight = 970969; w.curioSeen = 970969; w.lastCurio = 970969;
    w.offCatchUp = OFF_CU_TIP | OFF_CU_FEE;              // what a price-only try leaves owed
    w.feeAlarm = 2; w.feeArmed = true; w.fastFee = 1;     // a cached fee under its alarm
    w.alarmHeight = 970971;                              // a block alarm the fresh tip passes
    w.dockedLoop();
    std::snprintf(l, sizeof l, "price-only reconnect, then the dock (tip %ld): no curiosity card for 970970 (%d), "
                  "the tip no longer owed, birthdays quiet", w.blockHeight, w.cards[EV_CURIO]);
    check(w.blockHeight == 970972 && w.cards[EV_CURIO] == 0 && w.curioSeen == 970972 &&
          offlineFresh(w.offCatchUp, OFF_CU_TIP) && w.agesCalls >= 1 && w.agesQuiet, l);
    std::snprintf(l, sizeof l, "...the dock's alarms: the fresh tip judges the block alarm (%d), the cached fee "
                  "does not judge the fee alarm (%d, still owed)", w.cards[EV_BLOCK], w.cards[EV_FEE]);
    check(w.cards[EV_BLOCK] == 1 && w.cards[EV_FEE] == 0 && !offlineFresh(w.offCatchUp, OFF_CU_FEE), l);
    // reconciled: the dock again, a new curiosity above the tip is a card as ever
    long next = 970973; while (!w.curiosity(next)) next++;
    fresh(); nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 120; tipNow = next; w.evQueue = 0;
    w.dockedLoop();
    std::snprintf(l, sizeof l, "...the dock after that, tip %ld: its curiosity is a card again (%d, %ld)",
                  next, w.cards[EV_CURIO], w.evCurioH);
    check(w.cards[EV_CURIO] == 1 && w.evCurioH == next, l);
  }
  // ---- control: online, nothing owed, the same dock reports 970970 ----
  { fresh(); Watch w; nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 120; tipNow = 970972;
    w.blockHeight = 970969; w.curioSeen = 970969; w.lastCurio = 970969;
    w.feeAlarm = 2; w.feeArmed = true; w.fastFee = 1;
    w.dockedLoop();
    std::snprintf(l, sizeof l, "control, online: the dock shows the crossed curiosity 970970 (%d, %ld) and the "
                  "fee alarm judges the cached fee as on ee9058e (%d)", w.cards[EV_CURIO], w.evCurioH, w.cards[EV_FEE]);
    check(w.cards[EV_CURIO] == 1 && w.evCurioH == 970970 && w.cards[EV_FEE] == 1, l);
  }
  // ---- A (962077b): after a price-only reconnect, the same height from the dock's poll certifies it ----
  { fresh(); Watch w; nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 40; tipNow = 930200;
    w.blockHeight = 930200; w.curioSeen = 930200; w.lastCurio = 930200; w.buzzBlock = true;
    w.lastFetchMin = w.wakeMin;                          // the try just fetched: no full fetch due
    w.offCatchUp = OFF_CU_TIP | OFF_CU_FEE; w.alarmHeight = 930190;
    w.trackState = TRACK_ON; w.trackHeight = 930198; w.trackShown = 1;   // 3 conf at 930200
    w.dockedLoop();
    std::snprintf(l, sizeof l, "same-height dock tip after a price-only reconnect, no full fetch (%d): the tip "
                  "no longer owed, block and confirmation alarms judged (%d/%d), the fee still owed",
                  w.fulls, w.cards[EV_BLOCK], w.cards[EV_CONF]);
    check(w.fulls == 0 && offlineFresh(w.offCatchUp, OFF_CU_TIP) && !offlineFresh(w.offCatchUp, OFF_CU_FEE) &&
          w.cards[EV_BLOCK] == 1 && w.cards[EV_CONF] == 1, l);
    std::snprintf(l, sizeof l, "...and it is no new block: height %ld, no buzz (%d), no moment scan, the gap's "
                  "birthdays quiet (%d calls)", w.blockHeight, w.buzzes, w.agesCalls);
    check(w.blockHeight == 930200 && w.buzzes == 0 && w.cards[EV_CURIO] == 0 && w.agesCalls == 1 &&
          w.agesQuiet && !w.offGapNow, l);
  }
  // ---- after OFFLINE, a lower dock tip neither moves the height nor certifies it ----
  { fresh(); Watch w; nvs[OFFLINE_KEY] = OFFLINE_NO; pullAt = 120; tipNow = 930135;
    w.offCatchUp = OFF_CU_TIP | OFF_CU_FEE; w.alarmHeight = 930140;
    w.dockedLoop();
    check(w.blockHeight == 930145 && !offlineFresh(w.offCatchUp, OFF_CU_TIP) && w.cards[EV_BLOCK] == 0,
          "after OFFLINE, a lower dock tip (930135 < 930145): the height held, still owed, no block alarm");
  }
  tipNow = 930200;
  // ---- the cable pulled: the dock ends as it always has ----
  { fresh(); Watch w; pullAt = 30; w.dockedLoop();
    check(!w.inDocked && w.cableGones == 0 && !w.offline(), "online, cable pulled: the dock ends, nothing else to end");
  }
  std::printf("offline_dock_test: %d checks, %d failed\n", checks, failed);
  return failed ? 1 : 0;
}
'''

cpp = cpp + methods.replace("  void dockedLoop() {", "  void dockedLoop() {", 1) + post
os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "offline_dock_test.cpp")
exe = os.path.join(work, "offline_dock_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-unused-variable", "-Wno-format-truncation", "-I", sketch, cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("offline_dock_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
