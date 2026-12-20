#!/usr/bin/env python3
"""OFFLINE on the host: the sketch's own radio gate, scheduler and gestures.

Taken out of BitcoinChronograph.ino unchanged: loadOffline(), storeOffline(),
offline(), offlineEnter(), offlineLeave(), offlineAskTry(), myConnectWiFi(),
backOffRadio(), radioBackedOff(), maybeFetch(), syncEnd(), upPressed() and
walletToggleView(). Compiled against stubs: NVS as a map whose calls can
fail, the Wi-Fi join (which counts every radio start), and fetchAll(), which
starts as the real one does (myConnectWiFi() first) and then answers as each
scenario says. loadPrefs() is a stand-in; the source checks below hold the
real one to the same two lines.

What it holds:
  - OFFLINE, a week of minute wakes starts the radio zero times, whatever
    asks (a forced fetch, no data after a reset, the fiat faces, a direct
    join), and changes no backoff state;
  - a reset (RTC memory reloaded) keeps OFFLINE from flash; a failed read
    holds it; a store nobody wrote is online;
  - a long UP is one try: heard (a price, or a tip in this fetch) ends
    OFFLINE in flash first; nothing heard, a joined network with nothing
    behind it, or a tip stamped earlier the same minute, leaves it, with no
    backoff and no login-page probe;
  - a short UP is still the next face; a QR arms no vigil while OFFLINE;
  - flash failures: entering changes nothing; leaving is online for this run
    only, and the next reset reads OFFLINE again;
  - online, nothing changed: a failure backs off and probes for a login page.

usage: offline_path_test.py <sketch.ino> <sketch dir> <work dir> [c++]
Exit status: non-zero on any failure.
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
    """A member function, from its signature to its matching brace."""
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


def fn_of(pos):
    """The member function a position in the sketch falls in."""
    head = code[:pos]
    m = list(re.finditer(r"\n  (?:[\w:<>\*&]+\s+)+\*?(\w+)\s*\([^;{]*\)\s*(?:override\s*)?\{", head))
    return m[-1].group(1) if m else "?"


# ---- from the source ----
cb = body("  bool myConnectWiFi() {", code)
first = cb[cb.index("{") + 1:].strip()
static(first.startswith("if (!offlineRadioOk(offline(), offlineTry))"),
       "source: myConnectWiFi()'s first test is OFFLINE's")
begins = [fn_of(m.start()) for m in re.finditer(r"WiFi\.begin\(", code)]
static(begins and set(begins) == {"myConnectWiFi"}, "source: WiFi.begin() only in myConnectWiFi() (%s)" % begins)
lib = [fn_of(m.start()) for m in re.finditer(r"Watchy::connectWiFi\(\)", code)]
static(set(lib) == {"myConnectWiFi"}, "source: the library's join only in myConnectWiFi() (%s)" % lib)
multi = [fn_of(m.start()) for m in re.finditer(r"\bWiFiMulti\b(?!\.h)", code)]
static(set(multi) == {"myConnectWiFi"}, "source: WiFiMulti only in myConnectWiFi() (%s)" % multi)
portal = [fn_of(m.start()) for m in re.finditer(r"startConfigPortal\(", code)]
static(set(portal) == {"runPortal"}, "source: the setup portal opens only in runPortal()")
rp = sorted(set(fn_of(m.start()) for m in re.finditer(r"(?<!bool )\brunPortal\(", code)))
static(rp == ["firstStartWifi", "mySetupWifi", "setupWallet"],
       "source: runPortal() only from the wearer's own setup screens (%s)" % rp)
fa = body("  bool fetchAll() {", code)
static(fa[fa.index("{") + 1:].strip().startswith("if (!myConnectWiFi())"),
       "source: fetchAll() joins through myConnectWiFi() first")
lp = body("  void loadPrefs() {", code)
static(lp[lp.index("{") + 1:].strip().startswith("if (prefsLoaded) return;\n    prefsLoaded = true;"),
       "source: loadPrefs() reads once per RTC lifetime (prefsLoaded)")
static(lp.rstrip()[:-1].rstrip().endswith("offlineOn = loadOffline();"),
       "source: loadPrefs() ends by reading OFFLINE from flash")
static(re.search(r"RTC_DATA_ATTR\s+bool\s+prefsLoaded\b", code) is not None and
       re.search(r"RTC_DATA_ATTR\s+bool\s+offlineOn\b", code) is not None,
       "source: offlineOn is cached in RTC memory beside prefsLoaded")
ss = body("  void sanitizeState() {", code)
static("offlineOn = false;" in ss and ss.index("offlineOn = false;") < ss.index("prefsLoaded = false;"),
       "source: a layout reset drops the cache, and loadPrefs() reads flash again")
dock = [m.start() for m in re.finditer(r"dockedLoop\(\);", code)]
static(len(dock) == 1 and "!offline()" in code[code.rindex("if (", 0, dock[0]) - 60:dock[0]],
       "source: the dock opens only when not OFFLINE")
jw = body("  void joeWeather() {", code)
static(jw[jw.index("{") + 1:].strip().startswith("if (offline()) return;"),
       "source: JOE's weather asks OFFLINE first")
er = body("  void endRest(const char *why) {", code)
static(re.search(r"if \(failCount == 0 && !offline\(\) &&", er) is not None,
       "source: a rest's end fetches nothing while OFFLINE")
static(re.search(r"if \(\(!haveData \|\| forceFetch\) && !offline\(\)\) syncBegin\(\);", code) is not None,
       "source: a boot puts up no sync screen while OFFLINE")
static(re.search(r"if \(wasIdle && failCount == 0 && !offline\(\)\)", code) is not None,
       "source: a pick-up asks for no fetch while OFFLINE")
static(re.search(r"walletScanArmed && \(!walletScanAsked \|\| offline\(\)\) &&\s*radioBackedOff\(\)", code) is not None,
       "source: OFFLINE disarms even an asked-for sweep after the fetch")
static(re.search(r"\(forceFetch \|\| \(\(timerWake \|\| inDocked \|\| walletDwell\) && !radioBackedOff\(\)", code) is not None,
       "source: the timer, dock and dwell sweeps wait on radioBackedOff()")
ntp = body("  void mySyncNTP() {", code)
static("if (offline()) {" in ntp and ntp.index("if (offline()) {") < ntp.index("myConnectWiFi()"),
       "source: Sync NTP refuses while OFFLINE, before any join")
sw = body("  void mySetupWifi() {", code)
static(sw.index("offlineTry = true;") < sw.index("myConnectWiFi()") and
       sw.count("offlineTry = false;") == 1 and sw.index("offlineTry = false;") > sw.rindex("runPortal("),
       "source: Setup WiFi is the one try, and ends it")
static(sw.count("offlineLeave()") == 1, "source: a network joined in Setup WiFi ends OFFLINE")
fs = body("  void firstStartWifi() {", code)
static("if (offline()) offlineLeave();" in fs, "source: a network joined on first start ends OFFLINE")
fw = body("  void factoryWipe() {", code)
static("p.remove(OFFLINE_KEY);" in fw, "source: Ship Mode's wipe leaves the watch online")
dm = body("  void dispatchMenu() {", code)
static(re.search(r"case OFFLINE_POS:\s*if \(!offline\(\)\) \{ offlineScreen\(\); break; \}\s*offlineAskTry\(\);", dm)
       is not None, "source: MENU > Go Offline, or Reconnect (the one try) while OFFLINE")
off_scr = body("  void offlineScreen() {", code)
static(re.search(r"p == MENU_BTN_PIN && heldFor\(MENU_BTN_PIN, 800\)\) \{\s*if \(!offlineEnter\(\)\)", off_scr)
       is not None, "source: entering takes a MENU hold, and a failed save enters nothing")
static("rtcMagic" not in body("  bool offlineEnter() {", code), "source: entering touches no RTC layout")
static(re.search(r"#define RTC_LAYOUT_MAGIC 0xB17C0161\b", code) is not None, "source: rtcMagic 0161 for offlineOn")

methods = "\n".join(body(s) for s in [
    "  bool loadOffline() {", "  bool storeOffline(bool on) {", "  bool offline() {",
    "  bool offlineEnter() {", "  void offlineLeave() {", "  void offlineAskTry() {",
    "  bool myConnectWiFi() {", "  void backOffRadio() {", "  bool radioBackedOff() {",
    "  void maybeFetch() {", "  void syncEnd(bool ok, bool reconnect = false) {",
    "  void upPressed() {", "  void walletToggleView() {"])

cpp = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include "offline_mode.h"
typedef int esp_err_t; typedef uint32_t nvs_handle_t;
enum { ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NVS_NOT_FOUND = 0x1102, ESP_ERR_NVS_INVALID_HANDLE = 0x1107 };
enum { NVS_READONLY, NVS_READWRITE };
// NVS: one namespace, a map, and calls that can be told to fail
static std::map<std::string, uint8_t> nvs;
static bool nsExists = true;
static esp_err_t openErr = ESP_OK, getErr = ESP_OK, setErr = ESP_OK, commitErr = ESP_OK;
static int nvsWrites = 0;
esp_err_t nvs_open(const char *, int mode, nvs_handle_t *h) {
  *h = 1;
  if (openErr) return openErr;
  if (!nsExists && mode == NVS_READONLY) return ESP_ERR_NVS_NOT_FOUND;
  if (mode == NVS_READWRITE) nsExists = true;
  return ESP_OK;
}
esp_err_t nvs_get_u8(nvs_handle_t, const char *k, uint8_t *v) {
  if (getErr) return getErr;
  auto it = nvs.find(k); if (it == nvs.end()) return ESP_ERR_NVS_NOT_FOUND;
  *v = it->second; return ESP_OK;
}
static std::map<std::string, uint8_t> pending;
esp_err_t nvs_set_u8(nvs_handle_t, const char *k, uint8_t v) {
  if (setErr) return setErr;
  pending[k] = v; return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t) {
  ++nvsWrites;
  if (commitErr) { pending.clear(); return commitErr; }
  for (auto &p : pending) nvs[p.first] = p.second;
  pending.clear(); return ESP_OK;
}
void nvs_close(nvs_handle_t) { pending.clear(); }
const char *esp_err_to_name(esp_err_t) { return "ERR"; }

enum { WL_IDLE = 0, WL_CONNECTED = 3, WIFI_OFF = 0, WIFI_STA = 1 };
enum { M_HGHT, M_MEMP, M_PRICE, M_SATS, M_MCAP, M_FEES, M_SUPL, M_HALV,
       M_WALT, M_FMKT, M_FBSK, M_JOE, NUM_MODES };
enum { TEMP_OK = 0, TEMP_HOT = 1, TEMP_COLD = 2 };
enum { UP_BTN_PIN = 0, INPUT = 0 };
#define FETCH_IDLE_MIN 30
#define ALARM_NEAR_BLOCKS 2
#define ALARM_NEAR_EVERY 5
struct SerialT { void println(const char *) {} void printf(const char *, ...) {} } Serial;
// the radio: every start is counted
static int radioStarts = 0, joins = 0;
static bool netThere = false;          // a saved network answers the join
static int wifiStatus = WL_IDLE;
struct WiFiT {
  int status() { return wifiStatus; }
  void mode(int m) { if (m == WIFI_STA) ++radioStarts; else wifiStatus = WL_IDLE; }
  void begin(const char *, const char *, int, const uint8_t *) { ++radioStarts; }
  void disconnect() {}
  const uint8_t *BSSID() { static uint8_t b[6]; return b; }
  int channel() { return 6; }
  std::string SSID() { return "home"; } std::string psk() { return "pw"; }
} WiFi;
struct WiFiMulti {
  void addAP(const char *, const char *) {}
  int run(int) { ++joins; if (netThere) wifiStatus = WL_CONNECTED; return wifiStatus; }
};
struct WiFiClient {};
struct Watchy { static bool connectWiFi() { ++radioStarts; return false; } };
void btStop() {}
void delay(unsigned long) {}
static unsigned long ms = 0;
unsigned long millis() { return ms += 4000; }
void pinMode(int, int) {}
static const char *ended = "";
struct Display { void display(bool) {} } display;

struct Watch {
  // RTC memory, as a deep-sleep wake keeps it
  bool prefsLoaded = false, offlineOn = false;
  uint32_t wakeMin = 1000, lastFetchMin = 990, lastHeightWake = 990, failCount = 0, nextTryWake = 0;
  uint32_t travelWake = 0, lastWalletMin = 0;
  bool inDocked = false, travelActive = false, haveData = true, forceFetch = false, fiatAsk = false,
       pressRun = false, captivePortal = false, fetchPending = false, sawMillion = false,
       vigilPending = false, walletPeek = false, inVigil = false;
  long blockHeight = 930145, alarmHeight = 0;
  float btcPrice = 92840, btcMcapB = 0;
  int tempMode = TEMP_OK, dispMode = M_PRICE, walletView = 0;
  char wifiSsid[3][33] = {"home", "", ""}, wifiPass[3][65] = {"pw", "", ""};
  char fastSsid[33] = ""; uint8_t fastBssid[6] = {}; uint8_t fastChan = 0;
  // the run
  bool syncOn = false, restExitFull = false, offlineTry = false;
  int fetches = 0, probes = 0, faceSteps = 0, buzzes = 0;
  bool longUp = false;
  // what the network gives a fetch that got through
  bool answersPrice = false, answersTip = false;

  void loadPrefs() { if (prefsLoaded) return; prefsLoaded = true; offlineOn = loadOffline(); }
  bool fetchAll() {                       // the real one starts the same way
    ++fetches;
    if (!myConnectWiFi()) return false;
    if (answersTip) { blockHeight += 3; lastHeightWake = wakeMin; }
    if (answersPrice) haveData = true;
    return answersPrice;
  }
  bool watchIsIdle() { return false; }
  uint32_t fetchEveryMin() { return 15; } uint32_t fetchFloorMin() { return 0; }
  bool faceShown(int) { return true; }
  void noteOpened() {}
  bool portalCheck(WiFiClient &) { ++probes; return false; }
  double supplyBTC(long) { return 19.9e6; }
  bool checkAlarms() { return false; } bool markMoments() { return false; } void checkAges() {}
  void millionScreen() {}
  void saveNetwork(std::string, std::string) {} void rememberAp() {}
  void bootCenter(const char *s, int, int) { ended = s; }
  bool heldFor(int, unsigned long) { return longUp; }
  void buzz(int, int) { ++buzzes; }
  void leaveFace(int to) { dispMode = to; ++faceSteps; }
  int nextFace(int f) { return (f + 1) % NUM_MODES; }
  uint32_t walletEveryMin() { return 30; }
  bool lnConfigured() { return false; }
'''

post = r'''
};

static int checks = 0, failed = 0;
static void check(bool ok, const char *what) {
  ++checks;
  if (!ok) { ++failed; std::printf("FAIL %s\n", what); }
}
// a minute wake: the clock, then the draw's fetch
static void wake(Watch &w) { ++w.wakeMin; w.pressRun = false; w.maybeFetch(); }
// a reset: RTC memory back to its initial values, flash kept
static void reset(Watch &w) { Watch n; n.wakeMin = 0; n.lastFetchMin = 0; n.lastHeightWake = 0;
  n.haveData = false; n.blockHeight = 0; w = n; }
static void longUp(Watch &w) { w.pressRun = true; w.longUp = true; w.upPressed(); w.longUp = false; w.maybeFetch(); }

int main() {
  char l[160];
  // ---- online: nothing changed ----
  { nvs.clear(); nsExists = true; Watch w; netThere = false; wifiStatus = WL_IDLE;
    w.lastFetchMin = 980; wake(w);
    check(w.fetches == 1 && w.failCount == 1 && w.nextTryWake == w.wakeMin + 5,
          "online, no network: a fetch, then the 5 min backoff");
    check(!w.offline() && w.radioBackedOff(), "online: radioBackedOff() is the backoff's");
  }
  // ---- entering ----
  { nvs.clear(); nsExists = false; Watch w; w.dispMode = M_WALT; radioStarts = 0;
    w.vigilPending = w.forceFetch = w.fetchPending = w.captivePortal = true;   // all pending
    check(!w.offline(), "a store nobody wrote: online");
    check(w.offlineEnter(), "MENU > Go Offline, held: entered");
    check(w.offlineOn && nvs[OFFLINE_KEY] == OFFLINE_YES, "flash says OFFLINE before anything else");
    check(w.dispMode == M_HGHT, "it lands on HGT, the summary");
    check(radioStarts == 0 && !w.forceFetch && !w.fetchPending && !w.vigilPending && !w.captivePortal,
          "entering starts nothing and drops a pending fetch, vigil or login-page tag");
    check(w.radioBackedOff(), "OFFLINE: radioBackedOff() says so, with no end");
  }
  // ---- a week, whatever asks ----
  { nvs.clear(); nsExists = true; nvs[OFFLINE_KEY] = OFFLINE_YES;
    Watch w; netThere = true; wifiStatus = WL_IDLE; radioStarts = 0; joins = 0;
    w.answersPrice = w.answersTip = true;
    uint32_t f0 = w.failCount, n0 = w.nextTryWake;
    for (int m = 0; m < 7 * 1440; m++) {
      if (m % 97 == 0) w.forceFetch = true;            // a ship-mode exit, a pick-up
      if (m % 131 == 0) w.fiatAsk = true;              // the fiat faces' slow clocks
      if (m % 1440 == 600) w.haveData = false;          // nothing to show
      if (m % 211 == 0) w.myConnectWiFi();             // anyone joining directly
      wake(w);
      if (m == 3000) { reset(w); w.answersPrice = w.answersTip = true; }   // a reset mid-week
    }
    std::snprintf(l, sizeof l, "OFFLINE a week (a reset on day 3): radio starts %d, joins %d, fetches %d",
                  radioStarts, joins, w.fetches);
    check(radioStarts == 0 && joins == 0 && w.fetches == 0, l);
    check(w.failCount == f0 && w.nextTryWake == n0 && w.probes == 0, "OFFLINE a week: no backoff, no probe");
    check(w.offline(), "OFFLINE a week: still OFFLINE (flash kept it through the reset)");
  }
  // ---- flash after a reset ----
  { struct R { bool ns; esp_err_t open, get; int stored; bool want; const char *what; } rs[] = {
      {false, ESP_OK, ESP_OK, -1, false, "no namespace: online"},
      {true, ESP_OK, ESP_OK, -1, false, "no key: online"},
      {true, ESP_OK, ESP_OK, 0, false, "stored 0: online"},
      {true, ESP_OK, ESP_OK, 1, true, "stored 1: OFFLINE"},
      {true, ESP_OK, ESP_OK, 7, true, "stored 7: held OFFLINE"},
      {true, ESP_FAIL, ESP_OK, 0, true, "open fails: held OFFLINE"},
      {true, ESP_ERR_NVS_INVALID_HANDLE, ESP_OK, 0, true, "open says invalid: held OFFLINE"},
      {true, ESP_OK, ESP_FAIL, 0, true, "read fails: held OFFLINE"},
    };
    for (const R &r : rs) {
      nvs.clear(); nsExists = r.ns; openErr = r.open; getErr = r.get;
      if (r.stored >= 0) nvs[OFFLINE_KEY] = (uint8_t)r.stored;
      Watch w; radioStarts = 0; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
      bool off = w.offline();
      wake(w); w.lastFetchMin = 0; wake(w);
      std::snprintf(l, sizeof l, "after a reset, %s (radio %d)", r.what, radioStarts);
      check(off == r.want && (r.want ? radioStarts == 0 : radioStarts > 0), l);
      openErr = getErr = ESP_OK;
    }
  }
  // ---- the one try ----
  struct Try { const char *what; bool net, price, tip, joinedOnly; bool online; };
  Try tries[] = {
    {"a price and a tip", true, true, true, false, true},
    {"a price, no tip", true, true, false, false, true},
    {"a tip, no price", true, false, true, false, true},
    {"no network at all", false, false, false, false, false},
    {"joined, nothing behind it (a login page)", true, false, false, true, false},
  };
  for (const Try &t : tries) {
    nvs.clear(); nsExists = true; nvs[OFFLINE_KEY] = OFFLINE_YES;
    Watch w; radioStarts = 0; joins = 0; netThere = t.net; wifiStatus = WL_IDLE;
    w.answersPrice = t.price; w.answersTip = t.tip;
    w.failCount = 2; w.nextTryWake = 400;             // left from before OFFLINE
    w.dispMode = M_HGHT; w.syncOn = true;
    longUp(w);
    std::snprintf(l, sizeof l, "long UP, %s: one fetch, one radio start (%d, %d)", t.what, w.fetches, radioStarts);
    check(w.fetches == 1 && radioStarts == 1 && w.buzzes == 1, l);
    std::snprintf(l, sizeof l, "long UP, %s: %s, in flash too", t.what, t.online ? "back online" : "still OFFLINE");
    check(w.offline() == !t.online && nvs[OFFLINE_KEY] == (t.online ? OFFLINE_NO : OFFLINE_YES), l);
    std::snprintf(l, sizeof l, "long UP, %s: the sync screen ends \"%s\"", t.what, ended);
    check(!std::strcmp(ended, t.online ? "BACK ONLINE" : "STILL OFFLINE. HOLD UP TO RETRY"), l);
    check(w.restExitFull && !w.forceFetch && !w.fetchPending && w.faceSteps == 0,
          "long UP: the face after it goes full; the long press moves no face");
    if (t.online) {
      std::snprintf(l, sizeof l, "back online after %s: failCount %u", t.what, w.failCount);
      check(t.price ? (w.failCount == 0 && w.lastFetchMin == w.wakeMin) : w.failCount == 1, l);
    } else {
      std::snprintf(l, sizeof l, "still OFFLINE after %s: no backoff, no login-page probe", t.what);
      check(w.failCount == 2 && w.nextTryWake == 400 && w.probes == 0 && !w.captivePortal, l);
      int before = radioStarts + joins;
      netThere = true; w.answersPrice = true;
      for (int m = 0; m < 1440; m++) wake(w);
      check(radioStarts + joins == before && w.fetches == 1, "still OFFLINE: the next day starts no radio");
    }
  }
  // a fetch stamped the tip this minute, then Go Offline, then a try with no network
  { nvs.clear(); nsExists = true; Watch w; radioStarts = 0; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = w.answersTip = true; w.lastFetchMin = 900; wake(w);
    check(w.lastHeightWake == w.wakeMin, "same minute: the fetch stamped the tip");
    check(w.offlineEnter(), "same minute: entered");
    netThere = false; wifiStatus = WL_IDLE; w.answersPrice = w.answersTip = false;
    longUp(w);
    check(w.offline(), "same minute: a try that heard nothing stays OFFLINE (the earlier stamp proves nothing)");
  }
  // a short UP is the next face, OFFLINE or not; nothing goes out
  { nvs.clear(); nsExists = true; nvs[OFFLINE_KEY] = OFFLINE_YES; Watch w; radioStarts = 0;
    w.dispMode = M_HGHT; w.pressRun = true; w.upPressed(); w.maybeFetch();
    check(w.dispMode == M_MEMP && w.fetches == 0 && radioStarts == 0 && !w.offlineTry,
          "short UP: the next face, no try");
  }
  // a direct join: refused OFFLINE, allowed inside the try
  { nvs.clear(); nsExists = true; nvs[OFFLINE_KEY] = OFFLINE_YES; Watch w; radioStarts = 0; joins = 0;
    netThere = true; wifiStatus = WL_IDLE;
    check(!w.myConnectWiFi() && radioStarts == 0 && joins == 0, "OFFLINE: myConnectWiFi() refuses, no radio");
    wifiStatus = WL_CONNECTED;
    check(!w.myConnectWiFi(), "OFFLINE: refused even if the radio were somehow up");
    wifiStatus = WL_IDLE; w.offlineTry = true;
    check(w.myConnectWiFi() && joins == 1, "inside the try: it joins");
    w.offlineTry = false; wifiStatus = WL_IDLE;
  }
  // the QR: no vigil while OFFLINE
  { nvs.clear(); nsExists = true; Watch w; w.dispMode = M_WALT; w.walletView = 0;
    w.walletToggleView(); check(w.vigilPending, "online: the QR arms the vigil");
    nvs[OFFLINE_KEY] = OFFLINE_YES; Watch o; o.dispMode = M_WALT; o.walletView = 0;
    o.walletToggleView(); check(o.walletView == 1 && !o.vigilPending, "OFFLINE: the QR shows, no vigil");
  }
  // flash failures
  { nvs.clear(); nsExists = true; Watch w; setErr = ESP_FAIL;
    check(!w.offlineEnter() && !w.offline() && nvs.count(OFFLINE_KEY) == 0 && w.dispMode == M_PRICE,
          "entering, the write fails: nothing changed");
    setErr = ESP_OK; commitErr = ESP_FAIL;
    check(!w.offlineEnter() && !w.offline(), "entering, the commit fails: nothing changed");
    commitErr = ESP_OK;
    check(w.offlineEnter(), "entered");
    commitErr = ESP_FAIL; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    longUp(w);
    check(!w.offline(), "a heard try whose clear fails: online for this run (the wearer asked)");
    commitErr = ESP_OK; reset(w);
    check(w.offline(), "...and the next reset reads OFFLINE again, which the face says");
  }

  std::printf("offline_path_test: %d checks, %d failed\n", checks, failed);
  return failed ? 1 : 0;
}
'''

cpp = cpp + methods + post
os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "offline_path_test.cpp")
exe = os.path.join(work, "offline_path_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-format-truncation", "-I", sketch, cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("offline_path_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
