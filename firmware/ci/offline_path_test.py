#!/usr/bin/env python3
"""OFFLINE on the host: the sketch's own radio gate, scheduler, catch-up and gestures.

Taken out of BitcoinChronograph.ino unchanged: loadOffline(), storeOffline(),
offline(), offlineEnter(), offlineLeave(), offlineAskTry(), offlineCatchUp(),
offlineStale(), offlineStaleSec(), myConnectWiFi(), backOffRadio(),
radioBackedOff(), maybeFetch(), syncEnd(), upPressed(), walletToggleView(),
checkAlarms(), markMoments(), checkAges(), estHeight(),
estBlocksAhead(), blocksForward(), heightStaleMinutes() and the supply
milestones (supMsLeft/Height/At, supplyBTC, supplyCapBTC). Compiled against
stubs: NVS as a map whose calls can fail, the Wi-Fi join (which counts every
radio start), fetchAll() (which starts as the real one does, myConnectWiFi()
first, then answers as each scenario says, counting tips the way the real one
does), fetchWallet() (answers or fails), curiosity() (a scripted set) and the
cards (each counted by kind). loadPrefs() is a stand-in; the source checks
hold the real one to the same two lines.

What it holds (A's scope and rulings, Bitcoin's five reproductions, Dec 20):
  - OFFLINE, a week of minute wakes starts the radio zero times, whatever
    asks, changes no backoff state, and fires no alarm from cached values
    (a fee alarm under a cached fee, a block alarm under a cached height);
  - the flag is in flash: a reset keeps it, a failed read holds it, a store
    nobody wrote is online; entering and leaving write it first;
  - entry from every face lands on the summary and remembers the face; a long
    UP on every face (JOE's via the summary) and MENU > Reconnect (COLD too,
    a passing control) make one try;
  - the try: heard (a price, or a tip this fetch took, even in a minute an
    earlier fetch stamped) ends OFFLINE, re-anchors the clock, sweeps the
    wallet whatever the face, marks the gap's moments seen (curiosities, a
    supply milestone, retarget and halving recaps, block birthdays) with no
    card, lets the alarms judge the fresh data, and brings the face back;
    nothing heard leaves OFFLINE, with no backoff, no probe and no sweep;
  - a failed catch-up sweep leaves the wallet stale; Setup WiFi's leave
    catches up at the next fetch that hears the network;
  - past the estimate's day OFFLINE: the height is the block seen (SUP's
    issuance included) and projections are dated at it; online, an outage
    keeps the held +24 h estimate and the 5-10-20-40-60 min backoff;
  - on the cable (this base is #58: no charging card at all, online or
    OFFLINE): OFFLINE keeps the faces with no dock, and a long UP still
    reconnects; online the long UP is the ordinary fetch-everything and the
    dock opens on #58's own rule, nothing more.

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

# Order and slice checks that fail (False), never raise, when a mutant has
# removed the text they look for: a missing needle is a failed source check.
def seq(t, *ns):
    ix = [t.find(n) for n in ns]
    return all(i >= 0 for i in ix) and ix == sorted(ix)
def between(t, a, b):
    i, j = t.find(a), t.find(b)
    return t[i:j] if 0 <= i <= j else None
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
static(seq(ss, "offlineOn = false;", "prefsLoaded = false;"),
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
static(seq(ntp, "if (offline()) {", "myConnectWiFi()"),
       "source: Sync NTP refuses while OFFLINE, before any join")
sw = body("  void mySetupWifi() {", code)
static(seq(sw, "offlineTry = true;", "myConnectWiFi()") and sw.rfind("runPortal(") >= 0 and
       sw.count("offlineTry = false;") == 1 and sw.find("offlineTry = false;") > sw.rfind("runPortal("),
       "source: Setup WiFi is the one try, and ends it")
static(sw.count("offlineLeave(false)") == 1, "source: a network joined in Setup WiFi ends OFFLINE")
fs = body("  void firstStartWifi() {", code)
static("if (offline()) offlineLeave(false);" in fs, "source: a network joined on first start ends OFFLINE")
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
rc = body("  void retargetCheck(HTTPClient &mp, WiFiClientSecure &client) {", code)
static("if (retEpoch == 0) { retEpoch = ep; return; }" in rc and "if (ep <= retEpoch) return;" in rc and
       "if (era <= halvEra) return;" in body("  void halvingCheck(HTTPClient &mp, WiFiClientSecure &client) {", code),
       "source: the retarget and halving checks gate on retEpoch/halvEra (the harness models that gate)")
static("const float usd = fxRate[0] > 0 ? fxRate[0] : (curIdx == 0 ? btcPrice : 0);" in code and
       '"LAST USD PRICE SEEN: %s"' in code and "CUR_CODES[curIdx < NUM_CUR ? curIdx : 0], g" not in body("  void drawOfflineFace(const char *tag, long offAge) {", code),
       "source: the summary's last price is USD, whatever the face currency")
fa = body("  bool fetchAll() {", code)
tipz = between(fa, "const char *tips[2]", "retargetCheck(mp, client);")
static(seq(fa, 'fastFee = doc["fastestFee"]', 'if (doc["fastestFee"].is<float>()) offlineFeeHeard();', "const char *tips[2]")
       and seq(fa, "if (h >= 100000) {", "tipAnswered(h);", "retargetCheck(mp, client);", "halvingCheck(mp, client);")
       and tipz is not None and "blockHeight = h" not in tipz and "tipAnswers++" not in tipz,
       "source: fetchAll refreshes the fee after its answer and closes the gap with the tip, before the epoch and era checks")
dl = body("  void dockedLoop() {", code)
static(seq(dl, "blockHeight = h; lastHeightWake = wakeMin;", "offlineTipHeard();", "if (markMoments()) redraw = true;")
       and "checkAges(offGapNow);" in dl and re.search(r"Serial\.println\(\"\[dock\] fetch FAIL, backing off\"\);\s*\}\s*if \(offGapNow\) \{ checkAges\(true\); offGapNow = false; \}", dl) is not None,
       "source: the dock's own tip closes the gap before its markMoments; its birthdays go quietly then")
static(code.count("offlineLeave(false)") == 2 and code.count("offlineLeave(true)") == 1 and "offlineLeave();" not in code,
       "source: the joins (Setup WiFi, the first start) leave with everything owed; the try after its fetch")
of = body("  void drawOfflineFace(const char *tag, long offAge) {", code)
static("const bool offInRow = chargeState() != 0 || battLowNow();" in of and
       "drawBattery(44, 3, !offInRow);" in of and "if (offInRow) offlineTag(l, sizeof l, offAge);" in of and
       "drawChargeCard" not in of and "hoursLeft" not in of,
       "source: on the cable or LOW the summary keeps OFF in its top row (no hours), and draws no charging card")


static(re.search(r"lastHeightWake = wakeMin;\s*tipAnswers\+\+;", code) is not None,
       "source: fetchAll() counts each tip it takes (tipAnswers), where it stamps lastHeightWake")
static(re.search(r"if \(!prePaint && dispMode == M_JOE\) \{ fullOnClose\(\); drawJoeFace\(\); return; \}", code)
       is not None, "source: a reconnect that brings JOE back draws JOE, full")
dl = body("  void dockedLoop() {", code)
wl = dl[dl.find("while (usbLow < 6) {"):] if "while (usbLow < 6) {" in dl else ""
_ex = wl.find("if (offline()) { dockOffExit = true; break; }")
_po = [wl.find(x) for x in ["myConnectWiFi()", "http.begin(", "dockPricePoll()", "fetchAll()", "syncNTP()"]]
static(_ex >= 0 and all(i >= 0 for i in _po) and _ex < min(_po),
       "source: each dock step asks OFFLINE before any join or poll")
static("dockOffExit = false;" in dl and "cableGone" not in code,
       "source: the dock's exit has no plug-in history left to end (the V3 keeps none)")
static(all(x not in src for x in ["chargeCardUp", "drawChargeCard", "dockAsked", "CARD_DOCK", "[OPEN DOCK]"]),
       "source: no charging card anywhere (#58), online or OFFLINE: none of its code came back")
static(code.count("dockedLoop();") == 1 and
       "if (!inDocked && guiState == WATCHFACE_STATE && !offline()) {" in code,
       "source: the dock opens on #58's own rule (on USB, from a face) and only when not OFFLINE")
static(body("  int nightAhead(char out[2][34]) {", code).split("{", 1)[1].strip().startswith("if (offlineStale()) return 0;"),
       "source: the night face lists nothing ahead past the day OFFLINE")
static(code.count("- offlineStaleSec();") == 2 and "now -= offlineStaleSec();" in code,
       "source: HLV's dates and heightUtc() are dated at the block seen past the day")

methods = "\n".join(body(s) for s in [
    "  bool loadOffline() {", "  bool storeOffline(bool on) {", "  bool offline() {",
    "  bool offlineEnter() {", "  void offlineLeave(bool fetched) {", "  void offlineAskTry() {",
    "  void offlineCatchUp() {", "  bool offlineTipHeard() {", "  void offlineFeeHeard() {", "  void tipAnswered(long h) {",
    "  bool offlineStale() {", "  long offlineStaleSec() {",
    "  bool myConnectWiFi() {", "  void backOffRadio() {", "  bool radioBackedOff() {",
    "  void maybeFetch() {", "  void syncEnd(bool ok, bool reconnect = false) {",
    "  void upPressed() {", "  void walletToggleView() {",
    "  bool checkAlarms() {", "  bool markMoments() {", "  void checkAges(bool quiet = false) {",
    "  long estHeight() {", "  int estBlocksAhead() {", "  float blocksForward(long minutes) {",
    "  long heightStaleMinutes() {", "  long supMsLeft(int i) {", "  long supMsHeight(int i) {",
    "  int supMsAt(long h) {", "  double supplyBTC(long h) {", "  double supplyCapBTC() {",
    # LOW as Saver (battery_gauge.h): the profile in effect, its tail, and the gate
    "  uint8_t profileNow() {", "  uint8_t profileFor(uint8_t tail) {", "  uint32_t fetchFloorMin() {",
    "  uint32_t walletEveryMin() {", "  long staleAfter() {", "  bool battLowNow() {",
    "  bool lowFeeOk() {", "  bool lowTipOk() {", "  void lowEnds(const char *why) {", "  void lowTick(float v, bool fresh) {",
    "  int chargeState() {"])
methods = re.search(r"  static const int N_SUPMS = \d+;", src).group(0) + "\n" + methods   # the sketch's own
methods = re.search(r"  enum \{ BATT_LIVE = 0, BATT_BALANCED = 1, BATT_SAVER = 2 \};", src).group(0) + "\n" + \
          re.search(r"  enum \{ LT_FETCH = 1, LT_WALLET = 2, LT_FEE = 4, LT_TIP = 8 \};\n  static const uint8_t LT_SCHED = [^;]*;", src).group(0) + "\n" + methods
# the wallet's arming, from drawFaceBody unchanged
_arm = re.search(r"    walletScanArmed = !inWalletScan[^;]*;", src)
methods += "\n  void armWallet(bool timerWake) {\n" + (_arm.group(0) if _arm else "    walletScanArmed = false; // NOT FOUND") + "\n  }\n"
static(_arm is not None, "source: the wallet's arming statement is found in drawFaceBody")
static(seq(code, "int g = restGuard(resting, restLowWakes, chargeState() != 0,", "lowTick(wakeV, wakeFresh);"),
       "source: a run asks chargeState() (restGuard's argument) before lowTick(): the cable ends LOW first")
static(re.search(r"  bool fetchWallet\(\) \{(?:\s*//[^\n]*\n)*\s*lowTail &= \(uint8_t\)~LT_WALLET;", src) is not None,
       "source: every wallet sweep ends LOW's wallet tail first (fetchWallet)")

cpp = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include "offline_mode.h"
#include "charge_state.h"
#include "event_queue.h"
#include "battery_gauge.h"
#define STALE_AFTER_MIN 20
#define WALLET_EVERY_MIN 30
typedef int esp_err_t; typedef uint32_t nvs_handle_t;
enum { ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NVS_NOT_FOUND = 0x1102, ESP_ERR_NVS_INVALID_HANDLE = 0x1107 };
enum { NVS_READONLY, NVS_READWRITE };
// NVS: one namespace, a map, and calls that can be told to fail
static std::map<std::string, uint8_t> nvs;
static bool nsExists = true;
static esp_err_t openErr = ESP_OK, getErr = ESP_OK, setErr = ESP_OK, commitErr = ESP_OK;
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
enum { UP_BTN_PIN = 0, INPUT = 0, GxEPD_BLACK = 0, USB_DET_PIN = 21 };
enum { TRACK_NONE = 0, TRACK_RESOLVE = 1, TRACK_ON = 2 };
#define FETCH_IDLE_MIN 30
#define ALARM_NEAR_BLOCKS 2
#define ALARM_NEAR_EVERY 5
#define MAX_PEOPLE 4
#define WATCH_WHO MAX_PEOPLE
template <class T> T constrain(T v, T a, T b) { return v < a ? a : v > b ? b : v; }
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
struct Display { void display(bool) {} void fillRect(int, int, int, int, int) {} } display;

struct Watch {
  // RTC memory, as a deep-sleep wake keeps it
  bool prefsLoaded = false, offlineOn = false, offGapNow = false; uint8_t offCatchUp = 0;
  int8_t offPrevFace = -1;
  uint32_t wakeMin = 1000, lastFetchMin = 990, lastHeightWake = 990, failCount = 0, nextTryWake = 0;
  uint32_t travelWake = 0, lastWalletMin = 0, lastNtpWake = 500;
  bool inDocked = false, travelActive = false, haveData = true, forceFetch = false, fiatAsk = false,
       pressRun = false, captivePortal = false, fetchPending = false, sawMillion = false,
       vigilPending = false, walletPeek = false, inVigil = false, feeArmed = true,
       retPending = false, halvPending = false, eventOnGlass = false;
  long blockHeight = 930145, alarmHeight = 0, travelHeight = 0, curioSeen = 930145, lastCurio = 0;
  long evBlockH = 0, evCurioH = 0, trackHeight = 0, evConfBlock = 0, retEpoch = 0, halvEra = 0;
  uint32_t retStartT = 0;
  float btcPrice = 92840, btcMcapB = 0, fastFee = 12, evFee = 0, avgBlockSec = 600, diffChangeEst = 0;
  uint16_t feeAlarm = 0, evFeeAt = 0;
  int tempMode = TEMP_OK, dispMode = M_PRICE, walletView = 0, scanCancelled = -1;
  int8_t supMsDone = -1;
  ev_t evQueue = 0, evShown = 0; uint8_t trackState = 0, trackShown = 0, evConfN = 0;
  long long trackSats = 0, evConfSats = 0;
  char trackTxid[65] = "", lastDoneTx[9] = "";
  int charge = CS_CELL;
  // LOW (battery_gauge.h): RTC, and the run's answers
  uint8_t battProfile = 0, lowDownWakes = 0, lowUpWakes = 0, lowTail = 0;
  bool battLow = false, lowAfterReset = false, tipHeardRun = false, feeHeardRun = false;
  bool inWalletScan = false, walletDwell = false, haveWallet = true;
  uint32_t pplMile[MAX_PEOPLE + 1] = {}; uint32_t pplBirth[MAX_PEOPLE] = {}; char pplName[MAX_PEOPLE][9] = {};
  int8_t evAgeWho = -1; uint32_t evAgeN = 0;
  long long watchAgeNow = 0;
  char wifiSsid[3][33] = {"home", "", ""}, wifiPass[3][65] = {"pw", "", ""};
  char fastSsid[33] = ""; uint8_t fastBssid[6] = {}; uint8_t fastChan = 0;
  // the run
  bool syncOn = false, restExitFull = false, offlineTry = false, walletScanArmed = false;
  uint32_t tipAnswers = 0;
  int fetches = 0, probes = 0, faceSteps = 0, buzzes = 0, sweeps = 0, saves = 0;
  uint32_t ntpAtFetch = 999999;
  std::map<int, int> cards;              // EV_* -> times fired
  std::set<long> curious;                // heights curiosity() names
  bool longUp = false, walletSet = true;
  // what the network gives a fetch that got through
  bool answersPrice = false, answersTip = false, answersWallet = true, answersFee = false, diffCaughtUp = true;
  float feeNow = 0;
  int tipStep = 3;                       // blocks a tip moves on

  void loadPrefs() { if (prefsLoaded) return; prefsLoaded = true; offlineOn = loadOffline(); }
  bool fetchAll() {                       // the real one starts the same way
    ++fetches; ntpAtFetch = lastNtpWake;
    if (!myConnectWiFi()) return false;
    if (answersPrice) haveData = true;               // fetchAll's order: price, fees, tip, epoch, era
    if (answersFee) { fastFee = feeNow; offlineFeeHeard(); }
    if (answersTip) tipAnswered(blockHeight + tipStep);   // the sketch's own acceptance
    { long ep = blockHeight / 2016;                  // retargetCheck's gate, as the sketch has it
      if (blockHeight > 0) { if (retEpoch == 0) retEpoch = ep;
        else if (ep > retEpoch && diffCaughtUp) { retEpoch = ep; retPending = true; } } }
    { long era = blockHeight / 210000;               // halvingCheck's (it needs no data to move)
      if (blockHeight > 0) { if (halvEra == 0) halvEra = era;
        else if (era > halvEra) { halvEra = era; halvPending = true; } } }
    return answersPrice;
  }
  bool fetchWallet() { lowTail &= (uint8_t)~LT_WALLET;          // the sketch's first line (source-checked)
    ++sweeps; if (!myConnectWiFi()) return false; return answersWallet; }
  bool walletConfigured() { return walletSet; }
  bool watchIsIdle() { return false; }
  uint32_t fetchEveryMin() { return 15; }
  bool faceShown(int m) { return m != M_FMKT && m != M_FBSK; }   // the default cycle
  void noteOpened() {}
  bool portalCheck(WiFiClient &) { ++probes; return false; }
  void millionScreen() { cards[EV_CURIO]++; sawMillion = true; }
  void saveNetwork(std::string, std::string) {} void rememberAp() {}
  void bootCenter(const char *s, int, int) { ended = s; }
  bool heldFor(int, unsigned long) { return longUp; }
  void buzz(int, int) { ++buzzes; }
  void leaveFace(int to) { dispMode = to; ++faceSteps; }
  int nextFace(int f) { return (f + 1) % NUM_MODES; }
  bool lnConfigured() { return false; }
  void savePrefs() { ++saves; }
  void fireEvent(ev_t ev, bool = false) { cards[ev]++; evQueue |= ev; }
  int digitalRead(int pin) { return pin == USB_DET_PIN && charge == CS_USB ? 1 : 0; }   // GPIO21: the cable
  // the moments' screens: counted as their cards
  const char *curiosity(long h) { return curious.count(h) ? "CURIOUS" : nullptr; }
  void curiosityScreen(long, const char *) {} void supplyScreen(int) {}
  void halvingScreen() {} void retargetScreen() {}
  // the people: none, and the watch's own age as the test sets it
  void loadPeople() {} void noteFirstHeight() {} void savePeople() {}
  int64_t nowUtc64() { return 1797700000; }
  long long watchAge(long) { return watchAgeNow; }
  bool bornBefore(int) { return false; }
  long long ageOf(int, long, int64_t) { return 0; }
  long long milestoneAtOrBelow(long long a, bool) { return a >= 100000 ? (a / 100000) * 100000 : 0; }
'''

post = r'''
};

static int checks = 0, failed = 0;
static void check(bool ok, const char *what) {
  ++checks;
  if (!ok) { ++failed; std::printf("FAIL %s\n", what); }
}
static void flash(int v) { nvs.clear(); nsExists = true; if (v >= 0) nvs[OFFLINE_KEY] = (uint8_t)v; }
// a minute wake: the clock, then the draw's fetch
static void wake(Watch &w) { ++w.wakeMin; w.pressRun = false; w.tipHeardRun = w.feeHeardRun = false; w.maybeFetch(); }
// a reset: RTC memory back to its initial values, flash kept
static void reset(Watch &w) { Watch n; n.wakeMin = 0; n.lastFetchMin = 0; n.lastHeightWake = 0;
  n.haveData = false; n.blockHeight = 0; w = n; }
static void longUp(Watch &w) { w.tipHeardRun = w.feeHeardRun = false;
  w.pressRun = true; w.longUp = true; w.upPressed(); w.longUp = false; w.maybeFetch(); }
// LOW in and out through the sketch's own lowTick(), one fresh reading a wake
static void lowIn(Watch &w)  { for (int i = 0; i < 3; i++) w.lowTick(3.30f, true); }
static void lowOut(Watch &w) { for (int i = 0; i < 3; i++) w.lowTick(3.60f, true); }
static int cardsAll(Watch &w) { int n = 0; for (auto &c : w.cards) n += c.second; return n; }

int main() {
  char l[200];
  // ---- online: an outage backs off as it always has ----
  { flash(-1); Watch w; netThere = false; wifiStatus = WL_IDLE; w.lastFetchMin = 980;
    const uint32_t want[] = {5, 10, 20, 40, 60, 60, 60};
    bool same = true; int tries = 0;
    for (int k = 0; k < 7; k++) {
      int f0 = w.fetches;
      for (int m = 0; m < 70 && w.fetches == f0; m++) wake(w);
      ++tries;
      if (w.nextTryWake - w.wakeMin != want[k]) same = false;
    }
    std::snprintf(l, sizeof l, "online, Wi-Fi gone: the 5-10-20-40-60 min backoff, unchanged (%d tries)", tries);
    check(same && w.fetches == 7 && w.probes == 0, l);
    check(!w.offline() && w.radioBackedOff(), "online: radioBackedOff() is the backoff's");
  }
  // ---- entering, from every face ----
  for (int f = 0; f < NUM_MODES; f++) {
    flash(-1); nsExists = false; Watch w; w.dispMode = f; radioStarts = 0;
    w.vigilPending = w.forceFetch = w.fetchPending = w.captivePortal = true; w.offCatchUp = 3;
    bool ok = !w.offline() && w.offlineEnter();
    std::snprintf(l, sizeof l, "enter from face %d: flash, the summary, the face kept, nothing pending", f);
    check(ok && w.offlineOn && nvs[OFFLINE_KEY] == OFFLINE_YES && w.dispMode == M_HGHT && w.radioBackedOff() &&
          w.offPrevFace == f && radioStarts == 0 && !w.forceFetch && !w.fetchPending &&
          !w.vigilPending && !w.captivePortal && !w.offCatchUp, l);
  }
  // ---- a week, whatever asks, and no alarm from what is cached ----
  { flash(OFFLINE_YES);
    Watch w; netThere = true; wifiStatus = WL_IDLE; radioStarts = 0; joins = 0;
    w.answersPrice = w.answersTip = true;
    w.feeAlarm = 2; w.feeArmed = true; w.fastFee = 1;      // Bitcoin #1: cached fee under it
    w.alarmHeight = 930140;                                 // and a block alarm already passed
    w.trackState = TRACK_ON; w.trackHeight = 930140; w.trackShown = 1;
    w.curious.insert(930146); w.retPending = true; w.halvPending = true;
    uint32_t f0 = w.failCount, n0 = w.nextTryWake;
    for (int m = 0; m < 7 * 1440; m++) {
      if (m % 97 == 0) w.forceFetch = true;            // a ship-mode exit, a pick-up
      if (m % 131 == 0) w.fiatAsk = true;              // the fiat faces' slow clocks
      if (m % 1440 == 600) w.haveData = false;          // nothing to show
      if (m % 211 == 0) w.myConnectWiFi();             // anyone joining directly
      wake(w);
      if (m == 3000) { Watch keep = w; reset(w);        // a reset mid-week: RTC lost
        w.answersPrice = w.answersTip = true; w.feeAlarm = keep.feeAlarm; w.fastFee = 1; w.blockHeight = 930145; }
    }
    std::snprintf(l, sizeof l, "OFFLINE a week (a reset on day 3): radio starts %d, joins %d, fetches %d",
                  radioStarts, joins, w.fetches);
    check(radioStarts == 0 && joins == 0 && w.fetches == 0, l);
    check(w.failCount == f0 && w.nextTryWake == n0 && w.probes == 0, "OFFLINE a week: no backoff, no probe");
    std::snprintf(l, sizeof l, "OFFLINE a week: no card from cached values (fee, block, confirmations, moments): %d",
                  cardsAll(w));
    check(cardsAll(w) == 0 && w.buzzes == 0, l);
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
  // ---- the one try, every outcome ----
  struct Try { const char *what; bool net, price, tip; bool online; };
  Try tries[] = {
    {"a price and a tip", true, true, true, true},
    {"a price, no tip", true, true, false, true},
    {"a tip, no price", true, false, true, true},
    {"no network at all", false, false, false, false},
    {"joined, nothing behind it (a login page)", true, false, false, false},
  };
  for (const Try &t : tries) {
    flash(OFFLINE_YES);
    Watch w; radioStarts = 0; joins = 0; netThere = t.net; wifiStatus = WL_IDLE;
    w.answersPrice = t.price; w.answersTip = t.tip;
    w.failCount = 2; w.nextTryWake = 400;             // left from before OFFLINE
    w.dispMode = M_HGHT; w.offPrevFace = M_SATS; w.syncOn = true;
    longUp(w);
    std::snprintf(l, sizeof l, "long UP, %s: one fetch, NTP due for it (%d fetches, lastNtpWake %u)",
                  t.what, w.fetches, w.ntpAtFetch);
    check(w.fetches == 1 && w.ntpAtFetch == 0 && w.buzzes == 1, l);
    std::snprintf(l, sizeof l, "long UP, %s: %s, in flash too", t.what, t.online ? "back online" : "still OFFLINE");
    check(w.offline() == !t.online && nvs[OFFLINE_KEY] == (t.online ? OFFLINE_NO : OFFLINE_YES), l);
    std::snprintf(l, sizeof l, "long UP, %s: the sync screen ends \"%s\"", t.what, ended);
    check(!std::strcmp(ended, t.online ? "BACK ONLINE" : "STILL OFFLINE. HOLD UP TO RETRY"), l);
    check(w.restExitFull && !w.forceFetch && !w.fetchPending && !w.offlineTry,
          "long UP: the face after it goes full, and the try is spent");
    if (t.online) {
      std::snprintf(l, sizeof l, "back online after %s: the wallet swept once, the face back (%d sweeps, face %d)",
                    t.what, w.sweeps, w.dispMode);
      check(w.sweeps == 1 && w.lastWalletMin == w.wakeMin && w.dispMode == M_SATS && w.offPrevFace == -1 &&
            w.offCatchUp == ((t.tip ? 0 : OFF_CU_TIP) | OFF_CU_FEE) && !w.walletScanArmed, l);
      std::snprintf(l, sizeof l, "back online after %s: failCount %u", t.what, w.failCount);
      check(t.price ? (w.failCount == 0 && w.lastFetchMin == w.wakeMin) : w.failCount == 1, l);
    } else {
      std::snprintf(l, sizeof l, "still OFFLINE after %s: no backoff, no probe, no sweep, the face stays", t.what);
      check(w.failCount == 2 && w.nextTryWake == 400 && w.probes == 0 && !w.captivePortal &&
            w.sweeps == 0 && w.dispMode == M_HGHT && w.offPrevFace == M_SATS, l);
      int before = radioStarts + joins;
      netThere = true; w.answersPrice = true;
      for (int m = 0; m < 1440; m++) wake(w);
      check(radioStarts + joins == before && w.fetches == 1, "still OFFLINE: the next day starts no radio");
    }
  }
  // ---- a long UP from every face, and MENU > Reconnect (COLD: a passing control) ----
  for (int f = 0; f < NUM_MODES; f++) {
    flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = true; w.dispMode = f; w.offPrevFace = M_PRICE;
    w.pressRun = true; w.longUp = true; w.upPressed(); w.longUp = false;
    bool onSummary = f != M_JOE || w.dispMode == M_HGHT;
    w.maybeFetch();
    std::snprintf(l, sizeof l, "long UP on face %d: one try, back online, the face from before", f);
    check(onSummary && w.fetches == 1 && !w.offline() && w.dispMode == M_PRICE, l);
  }
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.tempMode = TEMP_COLD; w.haveData = true;
    w.offlineAskTry(); w.maybeFetch();                    // MENU > Reconnect's own call
    check(w.fetches == 1 && !w.offline() && !w.offlineTry, "MENU > Reconnect in the COLD: the try still goes");
  }
  // ---- Bitcoin #2: no backlog on the way back; the alarms judge fresh data ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.blockHeight = 970969; w.curioSeen = 970969; w.lastHeightWake = w.wakeMin - 600;
    w.curious = {970970, 970971}; w.answersPrice = w.answersTip = true; w.tipStep = 3;   // tip 970972
    w.retPending = false; w.alarmHeight = 970971; w.feeAlarm = 20; w.feeArmed = true; w.fastFee = 12;
    w.watchAgeNow = 200000; w.pplMile[WATCH_WHO] = 100000;                            // a block birthday passed
    w.answersFee = true; w.feeNow = 12;   // the fees answer too
    w.answersWallet = true; w.dispMode = M_HGHT; w.offPrevFace = M_HGHT;
    w.pressRun = true; w.longUp = true; w.upPressed(); w.longUp = false;
    w.maybeFetch();
    std::snprintf(l, sizeof l, "reconnect 970969 -> 970972: no curiosity card for 970970/71 (%d), no recap (%d/%d)",
                  w.cards[EV_CURIO], w.cards[EV_RETG], w.cards[EV_HALV]);
    check(w.cards[EV_CURIO] == 0 && w.cards[EV_RETG] == 0 && w.cards[EV_HALV] == 0 &&
          !w.retPending && !w.halvPending && w.curioSeen == 970972 && w.offCatchUp == 0, l);
    check(w.cards[EV_AGE] == 0 && w.pplMile[WATCH_WHO] == 200000,
          "reconnect: the block birthday the gap passed is marked reached, no card");
    check(w.cards[EV_BLOCK] == 1 && w.cards[EV_FEE] == 1,
          "reconnect: the block alarm (970971 <= 970972) and the fee alarm (12 <= 20) judge the fresh data");
    // the next fetch does not reach back into the gap, and the one after is ordinary
    wifiStatus = WL_IDLE; w.lastFetchMin = 0; w.evQueue = 0; wake(w);   // -> 970975
    check(w.cards[EV_CURIO] == 0 && w.blockHeight == 970975,
          "the fetch after: no gap curiosity (970970/71) comes back with the next block");
    w.curious.insert(970978); wifiStatus = WL_IDLE; w.lastFetchMin = 0; w.evQueue = 0; wake(w);
    check(w.cards[EV_CURIO] == 1, "the fetch after that: a new curiosity (970978) is a card again");
  }
  { // a supply milestone the gap crossed (900K at 971,999): marked, no card, saved
    flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    long ms0 = w.supMsHeight(0);
    w.blockHeight = ms0 - 2; w.curioSeen = ms0 - 2; w.answersTip = w.answersPrice = true; w.tipStep = 4;
    w.offlineAskTry(); w.maybeFetch();
    std::snprintf(l, sizeof l, "reconnect across the %ld milestone: marked (%d), no card, saved", ms0, w.supMsDone);
    check(w.supMsDone == 0 && w.cards[EV_CURIO] == 0 && w.saves >= 1, l);
  }
  // ---- Bitcoin #3 and the stale wallet ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.answersWallet = false; w.lastWalletMin = 77; w.dispMode = M_HGHT;
    w.offlineAskTry(); w.maybeFetch();
    check(!w.offline() && w.sweeps == 1 && w.lastWalletMin == 77,
          "reconnect, the sweep fails: online, the wallet left stale (no new sweep time)");
    flash(OFFLINE_YES); Watch n; netThere = true; wifiStatus = WL_IDLE; n.answersPrice = true; n.walletSet = false;
    n.offlineAskTry(); n.maybeFetch();
    check(!n.offline() && n.sweeps == 0, "reconnect, no wallet set: nothing to sweep");
  }
  // ---- Setup WiFi's leave: the next fetch that hears the network catches up ----
  { flash(OFFLINE_YES); Watch w; w.offlineOn = w.offline(); w.offPrevFace = M_SUPL;
    w.offlineLeave(false);                               // Setup WiFi joined
    check(!w.offline() && nvs[OFFLINE_KEY] == OFFLINE_NO && w.offCatchUp && w.dispMode == M_SUPL,
          "Setup WiFi's leave: flash first, the face back, a catch-up owed");
    netThere = false; wifiStatus = WL_IDLE; w.forceFetch = true; w.curious = {930147};
    w.answersTip = false; w.maybeFetch();
    check(w.offCatchUp && w.sweeps == 0, "...a fetch that hears nothing keeps it owed");
    netThere = true; wifiStatus = WL_IDLE; w.answersTip = w.answersFee = true; w.tipStep = 3; w.forceFetch = true;
    w.maybeFetch();
    check(!w.offCatchUp && w.sweeps == 1 && w.cards[EV_CURIO] == 0, "...the next that hears it catches up");
  }
  // ---- Bitcoin #5: a tip in a minute an earlier fetch stamped; and the trap ----
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = w.answersTip = true; w.lastFetchMin = 900; wake(w);
    check(w.lastHeightWake == w.wakeMin, "same minute: the fetch stamped the tip");
    check(w.offlineEnter(), "same minute: entered");
    w.answersPrice = false; w.answersTip = true; wifiStatus = WL_IDLE;   // a genuine tip-only answer
    longUp(w);
    check(!w.offline(), "same minute: a try whose tip came in this fetch is heard");
    check(w.offlineEnter(), "same minute: entered again");
    netThere = false; wifiStatus = WL_IDLE; w.answersPrice = w.answersTip = false;
    longUp(w);
    check(w.offline(), "same minute: a try that heard nothing stays OFFLINE (the earlier stamp proves nothing)");
  }
  // ---- Bitcoin #4: past the day OFFLINE, the block seen ----
  { flash(OFFLINE_YES); Watch w; w.blockHeight = 930145; w.avgBlockSec = 576; w.wakeMin = 100000;
    w.lastHeightWake = w.wakeMin - 6 * 1440;               // day 6
    check(w.estHeight() == 930145 && w.estBlocksAhead() == 0, "OFFLINE day 6: estHeight() is the block seen");
    check(w.supplyBTC(w.estHeight()) == w.supplyBTC(930145), "OFFLINE day 6: SUP's issuance is the block seen's");
    check(w.offlineStale() && w.offlineStaleSec() == 6L * 1440 * 60, "OFFLINE day 6: projections dated at the block seen");
    w.lastHeightWake = w.wakeMin - 360;                    // 6 h
    check(w.estHeight() > 930145 && !w.offlineStale() && w.offlineStaleSec() == 0,
          "OFFLINE 6 h: the estimate (labelled) as before");
    w.lastHeightWake = w.wakeMin - 1439;
    check(!w.offlineStale() && w.estHeight() > 930145, "OFFLINE a minute short of a day: the estimate");
    w.lastHeightWake = w.wakeMin - 1440;
    check(w.offlineStale() && w.estHeight() == 930145, "OFFLINE exactly a day: the block seen (the day stops it)");
    flash(-1); Watch o; o.blockHeight = 930145; o.avgBlockSec = 576; o.wakeMin = 100000;
    o.lastHeightWake = o.wakeMin - 6 * 1440;
    check(o.estHeight() == 930145 + (long)o.blocksForward(1440) && !o.offlineStale(),
          "online day 6 (an outage): the held +24 h estimate, unchanged");
  }
  // ---- Bitcoin's partial reconnects: a price alone, then the tip ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.blockHeight = 970969; w.curioSeen = 970969; w.retEpoch = 970969 / 2016; w.halvEra = 4;
    w.curious = {970970, 970971}; w.answersPrice = true; w.answersTip = false; w.dispMode = M_HGHT;
    w.offlineAskTry(); w.maybeFetch();
    check(!w.offline() && w.sweeps == 1 && w.offCatchUp == (OFF_CU_TIP | OFF_CU_FEE),
          "price-only reconnect: online, the wallet swept, the tip and fee still owed");
    w.answersTip = true; w.tipStep = 3; wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_CURIO] == 0 && w.offCatchUp == OFF_CU_FEE && w.curioSeen == 970972 && w.sweeps == 1,
          "...the fetch that brings the tip: the gap's curiosities marked seen, no card, no second sweep");
  }
  // ---- Bitcoin's price-only recovery: cached fee, tip and confirmations judged by nothing ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.blockHeight = 930145; w.curioSeen = 930145; w.retEpoch = 930145 / 2016; w.halvEra = 4;
    w.feeAlarm = 2; w.feeArmed = true; w.fastFee = 1;            // Bitcoin: cached fee 1, threshold 2
    w.alarmHeight = 930140;                                       // a block alarm the cached tip passed
    w.trackState = TRACK_ON; w.trackHeight = 930143; w.trackShown = 1;   // 3 conf by the cached tip
    w.watchAgeNow = 200000; w.pplMile[WATCH_WHO] = 100000;        // a birthday the gap passed
    w.answersPrice = true; w.dispMode = M_HGHT;                   // a price, no fee, no tip
    w.offlineAskTry(); w.maybeFetch();
    std::snprintf(l, sizeof l, "price-only recovery: online, and no fee/block/confirmation/age card (%d %d %d %d)",
                  w.cards[EV_FEE], w.cards[EV_BLOCK], w.cards[EV_CONF], w.cards[EV_AGE]);
    check(!w.offline() && w.cards[EV_FEE] == 0 && w.cards[EV_BLOCK] == 0 && w.cards[EV_CONF] == 0 &&
          w.cards[EV_AGE] == 0 && w.feeArmed && w.alarmHeight == 930140 && w.trackShown == 1, l);
    // a second price-only fetch: still nothing judged from the cache
    wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_FEE] == 0 && w.cards[EV_BLOCK] == 0 && w.cards[EV_CONF] == 0,
          "...a second price-only fetch: still no card from the cached fee or tip");
    // the fees answer (1, still under 2): the fee alarm judges that
    w.answersFee = true; w.feeNow = 1; wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_FEE] == 1 && w.cards[EV_BLOCK] == 0 && w.cards[EV_CONF] == 0,
          "...a fee answer: the fee alarm judges it (1 <= 2); the tip's alarms still wait");
    // the tip answers: the block alarm and the confirmations judge it
    w.answersTip = true; w.tipStep = 1; w.evQueue = 0; wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_BLOCK] == 1 && w.cards[EV_CONF] == 1 && w.cards[EV_AGE] == 0 && w.offCatchUp == 0,
          "...a tip: the block alarm and the confirmations judge it; the gap's birthday stays quiet");
  }
  // ---- Bitcoin (962077b): a lower tip answer does not certify the higher height held ----
  for (int st : {-10, 0}) {
    flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.blockHeight = 930145; w.curioSeen = 930145; w.retEpoch = 930145 / 2016; w.halvEra = 4;
    w.alarmHeight = 930140; w.trackState = TRACK_ON; w.trackHeight = 930143; w.trackShown = 1;
    w.answersTip = true; w.tipStep = st; w.dispMode = M_HGHT;        // 930135, or 930145 itself
    w.wakeMin = 2000; w.lastHeightWake = 1500;                       // the held height seen at 1500
    w.offlineAskTry(); w.maybeFetch();
    std::snprintf(l, sizeof l, "reconnect, tip answer %ld against 930145 held: online, height %ld, block/conf cards %d/%d",
                  930145L + st, w.blockHeight, w.cards[EV_BLOCK], w.cards[EV_CONF]);
    if (st < 0)
      check(!w.offline() && w.blockHeight == 930145 && w.cards[EV_BLOCK] == 0 && w.cards[EV_CONF] == 0 &&
            !offlineFresh(w.offCatchUp, OFF_CU_TIP), l);
    else
      check(!w.offline() && w.cards[EV_BLOCK] == 1 && w.cards[EV_CONF] == 1 &&
            offlineFresh(w.offCatchUp, OFF_CU_TIP), l);
    std::snprintf(l, sizeof l, "...and the held height's date: %s (lastHeightWake %u)",
                  st < 0 ? "left at 1500, not re-dated by the lower answer" : "now (2000), seen", w.lastHeightWake);
    check(w.lastHeightWake == (st < 0 ? 1500u : 2000u), l);
  }
  { // online: the same rule dates the height (a lagging answer leaves the age it had)
    flash(OFFLINE_NO); Watch w; netThere = true; wifiStatus = WL_IDLE; w.blockHeight = 930145;
    w.answersTip = w.answersPrice = true; w.tipStep = -1; w.wakeMin = 2000; w.lastHeightWake = 1500; w.lastFetchMin = 0;
    wake(w);
    check(w.fetches == 1 && w.blockHeight == 930145 && w.lastHeightWake == 1500,
          "online, a lower tip answer: the height held, its date left at 1500");
  }
  // ---- online, nothing owed: the alarms judge as ever (the cached fee included) ----
  { flash(OFFLINE_NO); Watch w; netThere = true; wifiStatus = WL_IDLE; w.blockHeight = 930145;
    w.feeAlarm = 2; w.feeArmed = true; w.fastFee = 1; w.answersPrice = true; w.haveData = true;
    w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_FEE] == 1 && w.offCatchUp == 0, "online, never OFFLINE: the fee alarm judges as on ee9058e");
  }
  // ---- a reconnect across a halving and a caught-up retarget: no card ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.blockHeight = 1049998; w.curioSeen = 1049998; w.retEpoch = 1049998 / 2016; w.halvEra = 4;
    w.answersPrice = w.answersTip = true; w.tipStep = 1000; w.diffCaughtUp = true;   // -> 1,050,998
    w.offlineAskTry(); w.maybeFetch();
    std::snprintf(l, sizeof l, "reconnect across the fifth halving and a retarget: no recap (%d/%d), era %ld",
                  w.cards[EV_HALV], w.cards[EV_RETG], w.halvEra);
    check(!w.offline() && w.cards[EV_HALV] == 0 && w.cards[EV_RETG] == 0 && !w.halvPending &&
          !w.retPending && w.halvEra == 5, l);
  }
  // ---- Bitcoin's delayed retarget: the epoch's data lags the tip ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    long b = 2016L * 482;                               // a retarget the gap crossed
    w.blockHeight = b - 5; w.curioSeen = b - 5; w.retEpoch = (b - 5) / 2016; w.halvEra = 4;
    w.answersPrice = w.answersTip = true; w.tipStep = 10; w.diffCaughtUp = false;   // answer not caught up
    w.retStartT = 1797000000;                           // the old epoch's start
    w.offlineAskTry(); w.maybeFetch();
    check(!w.offline() && w.cards[EV_RETG] == 0 && w.retEpoch == b / 2016 && w.retStartT == 0,
          "reconnect across a retarget, its data lagging: the epoch taken as seen, no card");
    w.diffCaughtUp = true; w.tipStep = 1; wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.cards[EV_RETG] == 0 && !w.retPending, "...and when the data catches up, still no card for it");
  }
  // ---- MENU > Reconnect with JOE selected: the try runs, on the summary ----
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.dispMode = M_JOE; w.offPrevFace = M_JOE;
    w.offlineAskTry();                                   // the menu's own call
    check(w.dispMode == M_HGHT, "MENU > Reconnect on JOE: the try runs on the summary");
    w.maybeFetch();
    check(w.fetches == 1 && !w.offline() && w.dispMode == M_JOE, "...heard: online, and JOE back");
  }
  // ---- Setup WiFi (a join) ends OFFLINE: the reconciliation now, JOE or not ----
  for (int f : {M_JOE, M_PRICE}) {
    flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = w.answersTip = w.answersFee = true; w.feeNow = 30; w.lastNtpWake = 99;
    w.dispMode = M_HGHT; w.offPrevFace = f;
    w.offlineLeave(false);                           // mySetupWifi's own call, joined
    std::snprintf(l, sizeof l, "Setup WiFi joined (face before %d): online, everything owed, the clock due, a fetch asked", f);
    check(!w.offline() && w.offCatchUp == OFF_CU_ALL && w.lastNtpWake == 0 && w.forceFetch &&
          w.dispMode == (f == M_JOE ? M_HGHT : f), l);
    w.maybeFetch();                                  // the next face's draw (HGT for JOE)
    std::snprintf(l, sizeof l, "...its fetch: data, the clock, the wallet, then the face %d (now %d)", f, w.dispMode);
    check(w.fetches == 1 && w.ntpAtFetch == 0 && w.sweeps == 1 && w.offCatchUp == 0 &&
          w.dispMode == f && w.offPrevFace == -1, l);
  }
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.dispMode = M_JOE; w.offPrevFace = -1;          // OFFLINE, on JOE, no face kept
    w.offlineLeave(false); w.maybeFetch();
    check(w.fetches == 1 && w.sweeps == 1 && w.dispMode == M_JOE,
          "Setup WiFi from JOE itself: the fetch runs (on HGT), then JOE");
  }

  // ---- back online, the ordinary behaviour is back ----
  { flash(OFFLINE_YES); Watch w; w.charge = CS_USB; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = true; w.dispMode = M_PRICE;
    check(w.radioBackedOff(), "OFFLINE on the cable: the radio held");
    longUp(w);
    check(!w.offline() && w.dispMode == M_PRICE, "reconnected on the cable: online, the same face");
    check(!w.radioBackedOff() && w.failCount == 0, "reconnected: no backoff held");
    w.feeAlarm = 20; w.feeArmed = true; w.fastFee = 12; w.evQueue = 0; int f0 = w.fetches;
    w.answersFee = true; w.feeNow = 12;
    wifiStatus = WL_IDLE; w.lastFetchMin = 0; wake(w);
    check(w.fetches == f0 + 1 && w.cards[EV_FEE] == 1, "reconnected: the schedule fetches and the alarms judge again");
    wifiStatus = WL_IDLE;
    check(w.myConnectWiFi(), "reconnected: anyone may join again (no try needed)");
  }

  // ---- a short UP, the QR, the cable ----
  { flash(OFFLINE_YES); Watch w; radioStarts = 0;
    w.dispMode = M_HGHT; w.pressRun = true; w.upPressed(); w.maybeFetch();
    check(w.dispMode == M_MEMP && w.fetches == 0 && radioStarts == 0 && !w.offlineTry,
          "short UP: the next face, no try");
  }
  { flash(-1); Watch w; w.dispMode = M_WALT; w.walletView = 0;
    w.walletToggleView(); check(w.vigilPending, "online: the QR arms the vigil");
    flash(OFFLINE_YES); Watch o; o.dispMode = M_WALT; o.walletView = 0;
    o.walletToggleView(); check(o.walletView == 1 && !o.vigilPending, "OFFLINE: the QR shows, no vigil");
  }
  // ---- on the cable (#58: no card): online the buttons are the faces', OFFLINE the long UP is the try ----
  { flash(-1); Watch w; w.charge = CS_USB; w.dispMode = M_PRICE; netThere = true; wifiStatus = WL_IDLE;
    w.answersPrice = true; radioStarts = 0;
    w.pressRun = true; w.upPressed();
    const int nx = w.nextFace(M_PRICE);
    check(w.dispMode == nx && !w.forceFetch && w.fetches == 0,
          "online on the cable: a short UP is the next face, as on #58");
    longUp(w);
    check(w.fetches == 1 && !w.offlineTry && !w.offline() && w.dispMode == nx,
          "online on the cable: a long UP is the ordinary fetch-everything (no try, no OFFLINE state)");
    w.dispMode = M_WALT; w.walletView = 0; w.walletToggleView();
    check(w.walletView == 1 && w.vigilPending, "online on the cable: BACK on WAL shows the QR, as on #58");
    flash(OFFLINE_YES); Watch o; o.charge = CS_USB; o.dispMode = M_PRICE; netThere = true; wifiStatus = WL_IDLE;
    o.answersPrice = true;
    o.pressRun = true; o.upPressed();
    check(o.dispMode == o.nextFace(M_PRICE) && o.fetches == 0 && !o.offlineTry,
          "OFFLINE on the cable: a short UP is the next face, no try");
    longUp(o);
    check(o.fetches == 1 && !o.offline(), "OFFLINE on the cable: a long UP still makes the try");
  }
  // ---- a direct join: refused OFFLINE, allowed inside the try ----
  { flash(OFFLINE_YES); Watch w; radioStarts = 0; joins = 0;
    netThere = true; wifiStatus = WL_IDLE;
    check(!w.myConnectWiFi() && radioStarts == 0 && joins == 0, "OFFLINE: myConnectWiFi() refuses, no radio");
    wifiStatus = WL_CONNECTED;
    check(!w.myConnectWiFi(), "OFFLINE: refused even if the radio were somehow up");
    wifiStatus = WL_IDLE; w.offlineTry = true;
    check(w.myConnectWiFi() && joins == 1, "inside the try: it joins");
    w.offlineTry = false; wifiStatus = WL_IDLE;
  }
  // ---- flash failures ----
  { flash(-1); Watch w; setErr = ESP_FAIL;
    check(!w.offlineEnter() && !w.offline() && nvs.count(OFFLINE_KEY) == 0 && w.dispMode == M_PRICE &&
          w.offPrevFace == -1, "entering, the write fails: nothing changed");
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

  // ---- LOW as Saver (battery_gauge.h), through the real maybeFetch, checkAlarms and arming ----
  // (Bitcoin's reviews of 0034c2a and 7d777ff)
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.lastFetchMin = w.wakeMin; lowIn(w);
    check(w.battLow && w.fetchFloorMin() == 60 && w.walletEveryMin() == 120 && w.staleAfter() == 65 && w.battProfile == 0,
          "LOW: Saver's 60 / 120 / 65, the saved Live untouched");
    int f0 = w.fetches;
    for (int m = 0; m < 59; m++) wake(w);
    int f1 = w.fetches; wake(w);
    check(f1 == f0 && w.fetches == f0 + 1, "LOW: no fetch for 59 min, the 60th fetches (Saver's floor; entry asked for none)");
    longUp(w);
    check(w.fetches == f0 + 2, "LOW: a long UP still fetches at once");
  }
  // 1. a block alarm near: the 3-minute poll before and after recovery, not held to +60
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.alarmHeight = w.blockHeight + 2; w.lastFetchMin = w.wakeMin; lowIn(w);
    int f0 = w.fetches;
    for (int m = 0; m < ALARM_NEAR_EVERY; m++) wake(w);
    check(w.fetches == f0 + 1, "LOW, a block alarm near: polled at its own cadence");
    lowOut(w);
    check(!w.battLow && (w.lowTail & Watch::LT_FETCH) && (w.lowTail & Watch::LT_WALLET), "LOW over: both schedulers on Saver's tail");
    int f1 = w.fetches;
    for (int m = 0; m < ALARM_NEAR_EVERY; m++) wake(w);
    std::snprintf(l, sizeof l, "LOW over, a block alarm near: the next poll at +%d, not held to +60 (%d fetches)",
                  ALARM_NEAR_EVERY, w.fetches - f1);
    check(w.fetches == f1 + 1, l);
    check(!(w.lowTail & Watch::LT_FETCH) && w.fetchFloorMin() == 0, "the tail's fetch tried: the saved Live floor again");
  }
  // the tail without an alarm: Saver's next fetch, then Live's cadence
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.lastFetchMin = w.wakeMin; lowIn(w); lowOut(w);
    int f0 = w.fetches;
    for (int m = 0; m < 59; m++) wake(w);
    int f1 = w.fetches; wake(w);
    check(f1 == f0 && w.fetches == f0 + 1, "LOW over: no catch-up, the fetch Saver planned (+60)");
    int f2 = w.fetches;
    for (int m = 0; m < 15; m++) wake(w);
    check(w.fetches == f2 + 1 && (w.lowTail & Watch::LT_SCHED) == Watch::LT_WALLET,
          "then Live's own 15 min again; the wallet's tail waits for its sweep");
  }
  // 2. the wallet: 70 minutes old is not due under Saver, and stays so when LOW ends
  { flash(-1); Watch w; w.dispMode = M_WALT; w.lastWalletMin = w.wakeMin - 70; lowIn(w);
    w.armWallet(true); bool inLow = w.walletScanArmed;
    lowOut(w); w.armWallet(true); bool atOut = w.walletScanArmed;
    w.wakeMin = w.lastWalletMin + 119; w.armWallet(true); bool at119 = w.walletScanArmed;
    w.wakeMin = w.lastWalletMin + 120; w.armWallet(true); bool at120 = w.walletScanArmed;
    check(!inLow && !atOut && !at119 && at120, "the wallet: not due at 70 min in LOW or when it ends; due at Saver's 120");
    w.fetchWallet(); w.lastWalletMin = w.wakeMin;
    check(w.walletEveryMin() == WALLET_EVERY_MIN && !(w.lowTail & Watch::LT_WALLET), "after the tail's sweep: Live's 30 min again");
  }
  // 3. alarms judge only their own feed's answer in this run (LOW and its tail)
  struct A3 { const char *name; bool backoff, net, price, fee, tip; float feeNow; bool wantFee, wantBlock; };
  const A3 cases[] = {
    {"no fetch (a backoff pending)",         true,  true,  true,  true,  true,  1, false, false},
    {"a failed fetch",                       false, false, false, false, false, 1, false, false},
    {"a price only",                         false, true,  true,  false, false, 1, false, false},
    {"a fee answered",                       false, true,  true,  true,  false, 1, true,  false},
    {"a tip answered",                       false, true,  true,  false, true,  1, false, true},
  };
  for (int tail = 0; tail <= 1; tail++)
    for (const A3 &c : cases) {
      flash(-1); Watch w; netThere = c.net; wifiStatus = WL_IDLE;
      w.answersPrice = c.price; w.answersFee = c.fee; w.answersTip = c.tip; w.feeNow = c.feeNow;
      w.fastFee = 1; w.feeAlarm = 2; w.feeArmed = true;                   // a cached fee under the alarm
      w.alarmHeight = w.blockHeight; w.tipStep = 1;                       // a cached tip at the alarm
      w.trackState = TRACK_ON; w.trackHeight = w.blockHeight - 1; w.trackShown = 0;   // and a confirmation
      w.lastFetchMin = w.wakeMin - 100;                                   // 100 min old: due
      lowIn(w); if (tail) lowOut(w);
      if (c.backoff) { w.failCount = 1; w.nextTryWake = w.wakeMin + 30; }
      wake(w);
      bool fee = w.cards[EV_FEE] > 0, block = w.cards[EV_BLOCK] > 0, conf = w.cards[EV_CONF] > 0;
      std::snprintf(l, sizeof l, "%s, %s: fee alarm %s, block alarm and confirmation %s (got %d/%d/%d)",
                    tail ? "LOW's tail" : "LOW", c.name, c.wantFee ? "fires" : "quiet",
                    c.wantBlock ? "fire" : "quiet", fee, block, conf);
      check(fee == c.wantFee && block == c.wantBlock && conf == c.wantBlock, l);
    }
  // after LOW: a tail try that failed or brought a price alone frees nothing, on that
  // wake or the next; each feed's own answer frees its own alarms (A's probe of f4659d7)
  for (int priceOnly = 0; priceOnly <= 1; priceOnly++) {
    flash(-1); Watch w; netThere = priceOnly; wifiStatus = WL_IDLE;
    w.answersPrice = priceOnly; w.answersFee = false; w.answersTip = false;
    w.fastFee = 1; w.feeAlarm = 2; w.feeArmed = true; w.alarmHeight = w.blockHeight; w.tipStep = 1;
    w.lastFetchMin = w.wakeMin - 100; lowIn(w); lowOut(w);
    wake(w);                                              // the tail's try
    bool tried = w.fetches == 1 && !(w.lowTail & Watch::LT_FETCH);
    for (int m = 0; m < 30; m++) wake(w);                 // and wakes after it, Live's fetches with them
    bool quiet = w.cards[EV_FEE] == 0 && w.cards[EV_BLOCK] == 0 &&
                 (w.lowTail & (Watch::LT_FEE | Watch::LT_TIP)) == (Watch::LT_FEE | Watch::LT_TIP);
    std::snprintf(l, sizeof l, "after LOW, the tail's try %s: nothing judged for 30 wakes (%d fetches)",
                  priceOnly ? "a price only" : "failed", w.fetches);
    check(tried && quiet && w.fetches >= 2, l);
    netThere = true; w.answersPrice = true; w.answersFee = true; w.feeNow = 1;
    { int f = w.fetches; for (int m = 0; m < 70 && w.fetches == f; m++) wake(w); }   // the backoff's next try
    bool feeFree = w.cards[EV_FEE] == 1 && w.cards[EV_BLOCK] == 0 && !(w.lowTail & Watch::LT_FEE) && (w.lowTail & Watch::LT_TIP);
    w.answersTip = true;
    { int f = w.fetches; for (int m = 0; m < 70 && w.fetches == f; m++) wake(w); }
    std::snprintf(l, sizeof l, "after LOW (%s): a fee answer frees the fee alarm alone, a tip the block alarm",
                  priceOnly ? "price only" : "failed");
    check(feeFree && w.cards[EV_BLOCK] == 1 && w.lowTail == Watch::LT_WALLET, l);   // the wallet's waits for its sweep
  }
  // a fee answered during LOW frees nothing after it: a newly set alarm waits for a fee since
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersFee = true; w.feeNow = 1;
    w.lastFetchMin = w.wakeMin - 100; lowIn(w);
    wake(w);                                              // a fee in LOW, no alarm set
    bool heard = w.fetches == 1 && w.fastFee == 1;
    w.feeAlarm = 2; w.feeArmed = true;                    // the alarm set after it
    lowOut(w); netThere = false; w.answersFee = false;
    w.lastFetchMin = w.wakeMin - 100;
    for (int m = 0; m < 30; m++) wake(w);
    check(heard && w.cards[EV_FEE] == 0 && (w.lowTail & Watch::LT_FEE),
          "a fee answered in LOW, the alarm set later: after LOW it waits for a fee answered since");
  }
  // LOW held without its marks (A's probe sets battLow alone): a LOW wake marks the feeds
  { flash(-1); Watch w; netThere = false; wifiStatus = WL_IDLE; w.answersPrice = false;
    w.battLow = true; w.lowUpWakes = 2; w.lowTail = 0;
    w.fastFee = 1; w.feeAlarm = 2; w.feeArmed = true; w.alarmHeight = w.blockHeight;
    w.lastFetchMin = w.wakeMin - 100; w.lowTick(3.60f, true);
    wake(w); wake(w);
    check(!w.battLow && w.cards[EV_FEE] == 0 && w.cards[EV_BLOCK] == 0 &&
          (w.lowTail & (Watch::LT_FEE | Watch::LT_TIP)) == (Watch::LT_FEE | Watch::LT_TIP),
          "LOW held alone, then over: its last wake marked the feeds, nothing cached judged");
  }
  // a feed heard in a LOW run frees nothing on the cable in the next run: that run asks
  // chargeState() first (restGuard), so LOW is over before lowTick() could mark again
  for (int tip = 0; tip <= 1; tip++) {
    flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.answersFee = !tip; w.answersTip = tip; w.feeNow = 1; w.tipStep = 1;
    w.lastFetchMin = w.wakeMin - 100; lowIn(w);
    wake(w);                                              // a LOW run's fetch: the feed answered
    bool heard = w.fetches == 1 && (tip ? w.tipHeardRun : w.feeHeardRun);
    w.feeAlarm = 2; w.feeArmed = true; w.alarmHeight = w.blockHeight;   // alarms set after it
    w.answersFee = w.answersTip = false;
    w.charge = CS_USB; ++w.wakeMin; w.pressRun = false; w.tipHeardRun = w.feeHeardRun = false;
    (void)w.chargeState();                                // the run's order: the cable first
    w.lowTick(-1.0f, false);                              // on the cable cellNow() reads nothing
    w.maybeFetch();                                       // Live, not due: no fetch
    const uint8_t bit = tip ? Watch::LT_TIP : Watch::LT_FEE;
    std::snprintf(l, sizeof l, "a %s heard in LOW, the cable next run: LOW over, no fetch, nothing judged until a %s",
                  tip ? "tip" : "fee", tip ? "tip" : "fee");
    check(heard && !w.battLow && w.fetches == 1 && (w.lowTail & bit) &&
          w.cards[EV_FEE] == 0 && w.cards[EV_BLOCK] == 0, l);
  }
  // a cached height raises no moment in LOW or after it, until a tip answers
  for (int after = 0; after <= 1; after++) {
    flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersTip = false;
    w.curioSeen = w.blockHeight - 1; w.curious.insert(w.blockHeight);   // a curiosity at the cached height
    w.lastFetchMin = w.wakeMin - 100; lowIn(w); if (after) lowOut(w);
    wake(w); wake(w);
    bool quiet = w.cards[EV_CURIO] == 0 && w.curioSeen == w.blockHeight - 1;
    w.answersTip = true; w.lastFetchMin = w.wakeMin - 100; wake(w);
    std::snprintf(l, sizeof l, "%s: a cached curiosity waits for a tip, then shows", after ? "after LOW" : "LOW");
    check(quiet && w.cards[EV_CURIO] == 1, l);
  }
  // and the million, from a cached height
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersTip = false;
    w.blockHeight = 1000000; w.curioSeen = w.blockHeight; w.lastFetchMin = w.wakeMin - 100; lowIn(w);
    wake(w);
    bool quiet = !w.sawMillion;
    w.answersTip = true; w.lastFetchMin = w.wakeMin - 100; wake(w);
    check(quiet && w.sawMillion, "LOW: the million waits for a tip, then shows");
  }
  // the ages wait for a tip in LOW, and are not lost
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersTip = false;
    w.pplMile[WATCH_WHO] = 100000; w.watchAgeNow = 200000;                // a milestone reached
    w.lastFetchMin = w.wakeMin - 100; lowIn(w);
    wake(w);
    bool quiet = w.cards[EV_AGE] == 0 && w.pplMile[WATCH_WHO] == 100000;
    w.answersTip = true; w.lastFetchMin = w.wakeMin - 100; wake(w);
    check(quiet && w.cards[EV_AGE] == 1, "LOW: the watch's age waits for a tip, then shows (not marked away)");
  }
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersTip = false;
    w.pplMile[WATCH_WHO] = 100000; w.watchAgeNow = 200000;
    w.lastFetchMin = w.wakeMin - 100; lowIn(w); lowOut(w);
    for (int m = 0; m < 20; m++) wake(w);
    bool quiet = w.cards[EV_AGE] == 0 && w.pplMile[WATCH_WHO] == 100000;
    w.answersTip = true; w.lastFetchMin = w.wakeMin - 100; wake(w);
    check(quiet && w.cards[EV_AGE] == 1, "after LOW: the age waits for a tip past the tail too, then shows");
  }
  // OFFLINE keeps its own rules whatever LOW does
  { flash(OFFLINE_YES); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true;
    w.lastFetchMin = w.wakeMin - 200; lowIn(w); radioStarts = 0;
    for (int m = 0; m < 120; m++) wake(w);
    lowOut(w); for (int m = 0; m < 120; m++) wake(w);
    check(w.fetches == 0 && radioStarts == 0 && w.offline(), "OFFLINE with LOW, then recovered: no radio, still OFFLINE");
  }
  // control: online, not LOW, a fresh fee fires as ever
  { flash(-1); Watch w; netThere = true; wifiStatus = WL_IDLE; w.answersPrice = true; w.answersFee = true; w.feeNow = 1;
    w.feeAlarm = 2; w.feeArmed = true; w.lastFetchMin = w.wakeMin - 100;
    wake(w);
    check(w.cards[EV_FEE] == 1, "control: not LOW, a fee answer under the alarm fires as ever");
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
