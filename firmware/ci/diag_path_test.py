#!/usr/bin/env python3
"""Host test: the diagnostics record (diag_record.h) through the sketch's own
check, run by build.sh.

drawFaceBody()'s out-of-charge check block, loadRest(), storeRest(),
restStopsPress() and the diagnostics' members (diagLoad, diagSave,
diagSerial, diagAfterCheck, diagAfterClear) are taken from
BitcoinChronograph.ino unchanged and run against an NVS fake that keeps the
u8 rest marker and blobs apart, counts every write by key, and can fail blob
reads and writes. A deep-sleep wake keeps RTC memory (resting, restLowWakes);
any other reset reloads it; flash keeps everything.

It checks what the record says after each route into CHARGE TO RESUME, that
it survives USB ending the rest, that held wakes and ordinary wakes write
nothing, that a reset loop's writes stop, and that the check decides exactly
the same with the diagnostics' reads and writes failing.

  diag_path_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++]
"""
import os
import subprocess
import sys

ino, sketch, work = sys.argv[1:4]
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
src = open(ino).read()
fails = []


def static(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def block_at(text, a):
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


def method(sig):
    a = src.find(sig)
    if a < 0:
        static(False, "source: %s found" % sig.strip())
        return ""
    return block_at(src, a)


# the check block: the braces around restRunAsked's block, the guard and lowTick
fb = src.find("  void drawFaceBody() {")
a = src.find("\n    {\n      if (!restRunAsked) {", fb)
static(fb >= 0 and a > fb, "source: the check block is found in drawFaceBody")
chk = block_at(src, a + 1) if a > 0 else "{}"
dac = chk.find("diagAfterCheck(g, dRun, dRest, dLow, wakeV, wakeFresh);")
static(dac > chk.find("restGuard(") > 0 and dac < chk.find("restingScreen();") and dac < chk.find("restSleep();"),
       "source: the diagnostics follow the guard, before the paint and the sleep")
static(chk.find("if (restRun != RUN_WAKE) diagResetWhy = (uint8_t)why;") > chk.find("restKept = ") > 0,
       "source: a reset run notes its reason, with no I/O, after reading the rest marker")
before = chk[:chk.find("int g = restGuard(")]
static(all(x not in before for x in ("diagLoad", "diagSave", "diagAfter", "diagSerial", "nvs_get_blob", "rtcNow")),
       "source: nothing of the diagnostics reads, writes or asks the clock before the check's reading")
# nothing the diagnostics hold is read into a decision: only their own calls in the check
bare = chk.replace("diagAfterCheck(", "").replace("diagResetWhy = (uint8_t)why", "")
for name in ("diag.", "diagSt", "diagResetWhy", "cellLo", "cellHi"):
    static(name not in bare, "source: the check reads nothing of the diagnostics (%s)" % name)
members = src[src.find("  DiagRec diag = diagFresh();"):src.find("  void diagLoad() {")]
static(members.count(";") == 4 and "RTC_DATA_ATTR" not in members and "static" not in members,
       "source: the diagnostics' state is plain members, not RTC")
fns = "\n".join(method(s) for s in [
    "  uint8_t loadRest() {", "  bool storeRest(uint8_t v) {", "  bool restStopsPress() {",
    "  void diagLoad() {", "  void diagSave() {", "  void diagSerial(const char *what) {",
    "  void diagAfterCheck(int g, uint8_t run0, uint8_t rest0, uint8_t low0, float v, bool fresh) {",
    "  void diagAfterClear() {"])
cv = method("  bool cellVolts(float &v) {")
static(cv.find("cellLo = s[0]; cellHi = s[4];") > cv.find("v = median5(s);") > 0,
       "source: the sample's extremes are noted after its median, the median untouched")
ab = method("  void myShowAbout() {")
static("diagLine(dl, sizeof dl, diag, diagSt);" in ab and "diagSave" not in ab and "nvs_set" not in ab,
       "source: About reads the record and never writes it")

cpp = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>
#include "rest_guard.h"
#include "diag_record.h"
typedef int esp_err_t; typedef uint32_t nvs_handle_t;
enum { ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NVS_NOT_FOUND = 0x1102 };
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
// flash: the u8 marker and the blob apart, writes counted by key
static std::map<std::string, std::vector<uint8_t>> nv;
static std::map<std::string, int> writes;
static std::string ev;                         // the order of the run's I/O
static uint32_t clk() { ev += "clock;"; return 1798000000u; }
static bool nsThere = true, blobGetFails = false, blobSetFails = false;
esp_err_t nvs_open(const char *, nvs_open_mode_t m, nvs_handle_t *h) {
  *h = 1; if (!nsThere && m == NVS_READONLY) return ESP_ERR_NVS_NOT_FOUND; nsThere = true; return ESP_OK; }
esp_err_t nvs_get_u8(nvs_handle_t, const char *k, uint8_t *v) {
  ev += "u8-read;"; auto i = nv.find(k); if (i == nv.end()) return ESP_ERR_NVS_NOT_FOUND; *v = i->second[0]; return ESP_OK; }
esp_err_t nvs_set_u8(nvs_handle_t, const char *k, uint8_t v) { nv[k] = {v}; writes[k]++; return ESP_OK; }
esp_err_t nvs_get_blob(nvs_handle_t, const char *k, void *out, size_t *n) {
  ev += "blob-read;"; if (blobGetFails) return ESP_FAIL;
  auto i = nv.find(k); if (i == nv.end()) return ESP_ERR_NVS_NOT_FOUND;
  if (*n < i->second.size()) return ESP_FAIL;
  memcpy(out, i->second.data(), i->second.size()); *n = i->second.size(); return ESP_OK; }
esp_err_t nvs_set_blob(nvs_handle_t, const char *k, const void *p, size_t n) {
  ev += "blob-write;"; writes[k]++; if (blobSetFails) return ESP_FAIL;
  nv[k] = std::vector<uint8_t>((const uint8_t *)p, (const uint8_t *)p + n); return ESP_OK; }
esp_err_t nvs_commit(nvs_handle_t) { return ESP_OK; }
void nvs_close(nvs_handle_t) {}
const char *esp_err_to_name(esp_err_t) { return "ERR"; }
struct SerialT { void println(const char *) {} void printf(const char *, ...) {} } Serial;
typedef enum { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT,
               ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO } esp_reset_reason_t;
typedef enum { ESP_SLEEP_WAKEUP_UNDEFINED, ESP_SLEEP_WAKEUP_ALL, ESP_SLEEP_WAKEUP_EXT0, ESP_SLEEP_WAKEUP_EXT1,
               ESP_SLEEP_WAKEUP_TIMER } esp_sleep_wakeup_cause_t;
static esp_reset_reason_t sWhy = ESP_RST_DEEPSLEEP;
static esp_sleep_wakeup_cause_t sWake = ESP_SLEEP_WAKEUP_TIMER;
esp_reset_reason_t esp_reset_reason() { return sWhy; }
esp_sleep_wakeup_cause_t esp_sleep_get_wakeup_cause() { return sWake; }
static bool sUsb = false; static float sV = 3.9f, sLo = 0, sHi = 0; static uint32_t sClock = 1798000000;
struct Sleep {};
static int paints = 0, sleeps = 0;

struct Watch {
  // RTC memory
  uint8_t resting = RESTING_NO, restLowWakes = 0;
  // the run
  bool restRunAsked = false; uint8_t restRun = RUN_WAKE, restKept = KEPT_NONE;
  int chargeState() { return sUsb ? 1 : 0; }
  bool sampled = false;
  float cellNow(bool *f = nullptr) {             // the wake's reading: cellVolts' median and extremes
    if (f) *f = false;
    if (sUsb || !(sV > 0.5f)) return -1;
    if (!sampled) { sampled = true; ev += "adc;"; cellLo = sLo; cellHi = sHi; if (f) *f = true; }
    return sV;
  }
  void batteryAfterReset() { restLowWakes = 0; }
  void lowTick(float, bool) {}
  void restingScreen() { paints++; }
  void restSleep() { sleeps++; throw Sleep(); }
  uint32_t rtcNow() { clk(); return sClock; }
'''
cpp += members + fns + "\n  void check() " + chk + r'''
};

static int checks = 0, failed = 0;
static void check(bool ok, const char *what) { ++checks; if (!ok) { ++failed; std::printf("FAIL %s\n", what); } }
static DiagRec rec() {
  DiagRec d = diagFresh(); auto i = nv.find(DIAG_KEY);
  if (i != nv.end() && i->second.size() == sizeof d) memcpy(&d, i->second.data(), sizeof d);
  return d;
}
static int rest1() { auto i = nv.find(REST_KEY); return i == nv.end() ? -1 : i->second[0]; }
// one run: a deep-sleep wake keeps RTC memory, any other reset reloads it
struct Out { bool slept; int paints, restW, diagW; };
static Out run(Watch &w, esp_reset_reason_t why, esp_sleep_wakeup_cause_t wake, bool usb, float v,
               float lo = 0, float hi = 0) {
  Watch n;
  if (why == ESP_RST_DEEPSLEEP) { n.resting = w.resting; n.restLowWakes = w.restLowWakes; }
  w = n; sWhy = why; sWake = wake; sUsb = usb; sV = v; sLo = lo; sHi = hi; sClock += 60; ev.clear();
  int p0 = paints, r0 = writes[REST_KEY], d0 = writes[DIAG_KEY]; bool slept = false;
  try { w.check(); } catch (Sleep &) { slept = true; }
  return { slept, paints - p0, writes[REST_KEY] - r0, writes[DIAG_KEY] - d0 };
}
static void wipe() { nv.clear(); writes.clear(); nsThere = true; blobGetFails = blobSetFails = false; }
static const esp_reset_reason_t DS = ESP_RST_DEEPSLEEP;
static const esp_sleep_wakeup_cause_t TM = ESP_SLEEP_WAKEUP_TIMER, B0 = ESP_SLEEP_WAKEUP_UNDEFINED,
                                      E0 = ESP_SLEEP_WAKEUP_EXT0, E1 = ESP_SLEEP_WAKEUP_EXT1;

int main() {
  char l[200];
  // ordinary wakes: nothing written
  { wipe(); Watch w; int dw = 0;
    for (int i = 0; i < 200; i++) dw += run(w, DS, TM, i % 2, 3.80f).diagW;
    check(dw == 0 && writes[REST_KEY] == 0 && nv.count(DIAG_KEY) == 0, "200 ordinary wakes, cell and cable: no write"); }
  // two low wakes: 2WAKE, with the reading, one write after rest1's
  { wipe(); Watch w;
    Out a = run(w, DS, TM, false, 3.29f, 3.28f, 3.30f);
    Out b = run(w, DS, TM, false, 3.284f, 3.271f, 3.296f);
    DiagRec d = rec();
    check(!a.slept && a.diagW == 0 && b.slept && b.paints == 1 && b.restW == 1 && b.diagW == 1,
          "two low wakes: the rest, then one diagnostics write");
    check(d.route == DR_TWO_WAKES && d.why == ESP_RST_DEEPSLEEP && d.wake == ESP_SLEEP_WAKEUP_TIMER && d.lowWakes == 1 &&
          d.vMed == 3284 && d.vLo == 3271 && d.vHi == 3296 && d.open == 1 && d.restCount == 1 && d.rstCount == 0,
          "...on record: 2WAKE, DEEPSLEEP/TIMER, one wake already low, median 3284 lo 3271 hi 3296 mV, open");
    int dw = 0; for (int i = 0; i < 30; i++) dw += run(w, DS, i % 3 ? TM : E1, false, 3.6f).diagW;
    check(dw == 0 && rec().route == DR_TWO_WAKES && rec().restAt == d.restAt,
          "30 held wakes (timer, buttons): no write, the entry as it was");
    Out u = run(w, DS, E0, true, -1);
    d = rec();
    check(!u.slept && u.restW == 1 && u.diagW == 1 && rest1() == RESTING_NO && d.open == 0 && d.route == DR_TWO_WAKES &&
          d.vMed == 3284, "USB ends it: rest1 cleared, the record closed and still readable");
    int dw2 = 0; for (int i = 0; i < 30; i++) dw2 += run(w, DS, TM, i % 2, 3.9f).diagW;
    check(dw2 == 0 && rec().route == DR_TWO_WAKES, "after it, ordinary wakes write nothing and the entry stays"); }
  // a brownout reset on the cell: BRWN, unread, the reset noted in the same write
  { wipe(); Watch w;
    Out a = run(w, ESP_RST_BROWNOUT, B0, false, 3.9f, 3.8f, 4.0f);
    DiagRec d = rec();
    check(a.slept && a.paints == 1 && a.restW == 1 && a.diagW == 1, "a brownout: the rest, one diagnostics write");
    check(d.route == DR_BROWNOUT && d.why == ESP_RST_BROWNOUT && d.wake == ESP_SLEEP_WAKEUP_UNDEFINED && d.vMed == 0 &&
          d.vLo == 0 && d.rstWhy == ESP_RST_BROWNOUT && d.rstCount == 1,
          "...BRWN, no reading (none was taken), the reset BRWN x1");
    for (int i = 0; i < 3; i++) run(w, ESP_RST_BROWNOUT, B0, false, 3.9f);
    d = rec();
    check(d.rstCount == 4 && d.route == DR_BROWNOUT && d.restCount == 1 && d.open == 1 && DIAG_RST_MAX > 5,
          "three more brownouts, held from flash: counted, the first entry kept, no new rest");
    run(w, ESP_RST_POWERON, B0, true, -1);
    d = rec();
    check(rest1() == RESTING_NO && d.open == 0 && d.rstWhy == ESP_RST_POWERON && d.rstCount == 5 && d.route == DR_BROWNOUT,
          "a power-on on USB ends it: closed, the reset PWRON x5, the entry BRWN"); }
  // another reset and a low first reading: RESET
  { wipe(); Watch w;
    Out a = run(w, ESP_RST_PANIC, B0, false, 3.21f, 3.18f, 3.25f);
    DiagRec d = rec();
    check(a.slept && a.paints == 1 && a.diagW == 1 && d.route == DR_RESET_LOW && d.why == ESP_RST_PANIC && d.vMed == 3210 &&
          d.vLo == 3180 && d.vHi == 3250 && d.rstWhy == ESP_RST_PANIC && d.rstCount == 1,
          "a panic reset, first reading low: RESET with its reading, the reset PANIC, one write"); }
  // a rest held from flash with no entry on record: HELD, once
  for (int kept : {(int)RESTING_FLAT, (int)RESTING_BROWNOUT, 7}) {
    wipe(); nv[REST_KEY] = {(uint8_t)kept}; Watch w;
    Out a = run(w, ESP_RST_POWERON, B0, false, 3.9f);
    Out b = run(w, ESP_RST_SW, B0, false, 3.9f);
    DiagRec d = rec();
    std::snprintf(l, sizeof l, "flash holds %d, nothing on record: HELD (kept %u) once, each reset counted", kept, d.kept);
    check(a.slept && a.paints == 0 && b.paints == 0 && a.diagW == 1 && b.diagW == 1 && d.route == DR_HELD &&
          d.kept == (kept == RESTING_FLAT ? KEPT_FLAT : kept == RESTING_BROWNOUT ? KEPT_BROWNOUT : KEPT_UNSURE) &&
          d.restCount == 1 && d.rstCount == 2 && d.rstWhy == ESP_RST_SW && d.vMed == 0, l);
  }
  // USB ends a rest on the button path (restStopsPress)
  { wipe(); Watch w; run(w, DS, TM, false, 3.2f); run(w, DS, TM, false, 3.2f);
    int d0 = writes[DIAG_KEY];
    sUsb = true; bool stop = w.restStopsPress();
    check(!stop && w.resting == RESTING_NO && rest1() == RESTING_NO && rec().open == 0 && rec().route == DR_TWO_WAKES &&
          writes[DIAG_KEY] == d0 + 1, "USB on a press ends it: one write, closed, the entry kept");
    sUsb = false; d0 = writes[DIAG_KEY];
    check(!w.restStopsPress() && writes[DIAG_KEY] == d0, "a press with no rest: no write"); }
  // the run's I/O in order: the diagnostics only after the check's reading
  { wipe(); Watch w; run(w, ESP_RST_POWERON, B0, false, 3.9f);
    std::string a = ev;
    run(w, ESP_RST_PANIC, B0, false, 3.2f, 3.1f, 3.3f);
    std::string b = ev;
    std::snprintf(l, sizeof l, "a reset run: the marker, the reading, then the record (%s | %s)", a.c_str(), b.c_str());
    check(a == "u8-read;adc;blob-read;clock;blob-write;" &&
          b.find("u8-read;adc;blob-read;clock;") == 0 && b.find("blob-write;") != std::string::npos &&
          b.find("blob-write;") > b.find("adc;"), l); }
  // a reset loop: bounded
  { wipe(); Watch w; int dw = 0;
    for (int i = 0; i < 400; i++) dw += run(w, ESP_RST_POWERON, B0, true, -1).diagW;
    std::snprintf(l, sizeof l, "400 power-on resets: %d writes, then none (count %u)", dw, rec().rstCount);
    check(dw == 15 && rec().rstCount == 15 && rec().rstWhy == ESP_RST_POWERON, l);   // A: tight, not 255
    check(run(w, ESP_RST_TASK_WDT, B0, true, -1).diagW == 0 && rec().rstWhy == ESP_RST_POWERON,
          "...and a new reason writes nothing either: one global stop (A)"); }
  { wipe(); Watch w; int dw = 0;                       // a loop alternating its reason
    for (int i = 0; i < 400; i++) dw += run(w, i % 2 ? ESP_RST_PANIC : ESP_RST_POWERON, B0, i % 3 == 0, -1).diagW;
    std::snprintf(l, sizeof l, "400 resets alternating PANIC and PWRON, cable in and out: %d writes in all", dw);
    check(dw == 15 && rec().rstCount == 15, l); }
  // no record yet, an unreadable one
  { wipe(); nsThere = false; Watch w; Out a = run(w, DS, TM, false, 3.9f);
    check(a.diagW == 0 && w.diagSt == DS_UNREAD, "a fresh store, an ordinary wake: not even read"); }
  { wipe(); blobGetFails = true; Watch w; run(w, ESP_RST_POWERON, B0, false, 3.9f);
    check(rec().rstCount == 1 && w.diagSt == DS_OK, "an unreadable record: a reset writes a fresh one (count from 1)"); }
  // the check decides the same with the diagnostics failing: a whole life, twice
  { struct Step { esp_reset_reason_t why; esp_sleep_wakeup_cause_t wake; bool usb; float v; };
    const Step life[] = { {DS, TM, false, 3.9f}, {DS, TM, false, 3.25f}, {DS, TM, false, 3.25f}, {DS, E1, false, 3.6f},
                          {ESP_RST_BROWNOUT, B0, false, 3.9f}, {ESP_RST_POWERON, B0, false, 3.9f}, {DS, E0, true, -1},
                          {ESP_RST_PANIC, B0, false, 3.1f}, {DS, TM, true, -1}, {ESP_RST_BROWNOUT, B0, false, 3.9f},
                          {DS, TM, false, 3.9f}, {DS, E0, true, -1}, {DS, TM, false, 3.9f}, {ESP_RST_SW, B0, false, 3.9f} };
    std::string trace[2]; int restW[2];
    for (int f = 0; f < 2; f++) {
      wipe(); blobGetFails = blobSetFails = f == 1; Watch w;
      for (const Step &s : life) {
        Out o = run(w, s.why, s.wake, s.usb, s.v);
        char t[40]; std::snprintf(t, sizeof t, "%d%d%d%d;", o.slept, o.paints, w.resting, rest1()); trace[f] += t;
      }
      restW[f] = writes[REST_KEY];
    }
    std::snprintf(l, sizeof l, "every read and write of the record failing: the same rests, paints, sleeps and marker writes (%s)",
                  trace[0].c_str());
    check(trace[0] == trace[1] && restW[0] == restW[1], l);
    wipe(); blobSetFails = true; Watch w; run(w, ESP_RST_POWERON, B0, false, 3.9f);
    char dl[DIAG_LINE_MAX + 1]; diagLine(dl, sizeof dl, w.diag, w.diagSt);
    check(w.diagSt == DS_FAILED && std::string(dl) == "DIAG WRITE FAILED", "a failed write says so in its run"); }
  std::printf("diag_path_test: %d checks, %d failed\n", checks, failed);
  return failed ? 1 : 0;
}
'''

os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "diag_path_test.cpp")
exe = os.path.join(work, "diag_path_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", "-Wno-format-truncation",
                "-I", sketch, cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("diag_path_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
