// Host test for firmware/BitcoinChronograph/boot_diag.h (TEST IMAGE ONLY),
// run by build.sh before the sketch compiles:
//   c++ -I<sketch> boot_diag_test.cpp && ./a.out <sketch>/BitcoinChronograph.ino
// The marker word and when it is believed, the bounded writes, the names,
// the ring, and where the sketch sets each stage. Exit status: the number of
// failed checks.
#include <stdio.h>
#include <string.h>
#include <string>
#include <fstream>
#include <sstream>
#include "boot_diag.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

// esp_reset_reason_t, IDF v4.4.7
enum { R_UNKNOWN, R_POWERON, R_EXT, R_SW, R_PANIC, R_INT_WDT, R_TASK_WDT,
       R_WDT, R_DEEPSLEEP, R_BROWNOUT, R_SDIO };

static void marker() {
  for (int s = 0; s < DG_N; s++)
    for (int run : { 0, 1, 37, 255 }) {
      uint32_t w = diagWord((uint8_t)s, (uint8_t)run);
      if (!diagValid(w) || diagStageOf(w) != s || diagRunOf(w) != run)
        check(false, "marker: a stage and run read back");
    }
  check(diagValid(diagWord(DG_WIFI_IN, 3)), "marker: a written word is valid");
  check(!diagValid(0), "marker: zero is not a marker");
  check(!diagValid(0xFFFFFFFFu), "marker: all ones is not a marker");
  check(!diagValid(0xD1A0FF02u) && !diagValid(0xD1A00002u),
        "marker: another version is not this marker");
  check(!diagValid(0xD1B10002u), "marker: a wrong magic is not a marker");
  check(!diagValid(DIAG_MAGIC | (DIAG_VERSION << 16) | 0x7F), "marker: a stage past the list is not a marker");
  check(diagStageOf(0x12345678u) == DG_NONE && diagRunOf(0x12345678u) == 0,
        "marker: garbage reads as no stage, no run");
  // a crude sweep: how often do random words pass?
  uint32_t x = 12345, pass = 0;
  for (int i = 0; i < 1000000; i++) { x = x * 1664525u + 1013904223u; pass += diagValid(x); }
  char what[96];
  snprintf(what, sizeof what, "marker: %u of 1,000,000 random words pass (want < 40)", pass);
  check(pass < 40, what);
}

static void wake() {
  // a deep-sleep wake: no line, and the run of true boots is over
  DiagBoot b = diagOnWake(diagWord(DG_FETCHED, 7), R_DEEPSLEEP);
  check(!b.write && diagRunOf(b.word) == 0 && diagStageOf(b.word) == DG_WAKE,
        "wake: a deep-sleep wake writes nothing and ends the run");
  // a brownout mid-join, after a run that slept: run 1, stage WIFI>
  b = diagOnWake(diagWord(DG_WIFI_IN, 0), R_BROWNOUT);
  check(b.write && b.prev == DG_WIFI_IN && b.run == 1, "wake: brownout after WIFI> is written, run 1");
  check(diagStageOf(b.word) == DG_WAKE && diagRunOf(b.word) == 1, "wake: and this run starts at WAKE, run 1");
  // panics and watchdogs keep the marker too
  for (int r : { R_PANIC, R_INT_WDT, R_TASK_WDT, R_WDT, R_SW, R_EXT, R_BROWNOUT }) {
    b = diagOnWake(diagWord(DG_SYNC_SHOWN, 2), (uint8_t)r);
    if (!(b.prev == DG_SYNC_SHOWN && b.run == 3 && b.write))
      check(false, "wake: a reset that keeps RTC memory presents the marker");
  }
  // a power-on never presents one, even a valid-looking leftover
  b = diagOnWake(diagWord(DG_WIFI_IN, 5), R_POWERON);
  check(b.prev == DG_NONE && b.run == 1 && b.write, "wake: power-on: no stage, a new run");
  b = diagOnWake(diagWord(DG_WIFI_IN, 5), R_UNKNOWN);
  check(b.prev == DG_NONE && b.run == 1, "wake: unknown reset: no stage, a new run");
  // garbage after a brownout: no stage, run 1
  b = diagOnWake(0x5A5A5A5Au, R_BROWNOUT);
  check(b.prev == DG_NONE && b.run == 1 && b.write, "wake: garbage marker: no stage, run 1");

  // a loop of 300 brownouts: which boots write a line
  uint32_t w = diagWord(DG_WIFI_IN, 0);
  int writes = 0, lastWritten = 0; bool order = true;
  for (int i = 1; i <= 300; i++) {
    b = diagOnWake(w, R_BROWNOUT);
    if (b.run != (i < 255 ? i : 255)) order = false;
    if (b.write) { writes++; lastWritten = i; }
    w = b.word; w = diagWord(DG_WIFI_IN, diagRunOf(w));   // it got to the join again
  }
  char what[112];
  snprintf(what, sizeof what, "wake: 300 boots in a loop write %d lines (want 13: 1-8, 16, 32, 64, 128, 255)", writes);
  check(writes == 13, what);
  check(lastWritten == 255, "wake: the last line written is the 255th boot");
  check(order, "wake: the run counts each boot, and stops at 255");
}

// 300 true boots and no deep-sleep wake, as Bitcoin characterized a2bf33f:
// how many lines does diagBoot() add, ring bound included?
static int loopWrites(int mode) {
  DiagRing g; memset(&g, 0, sizeof g);
  uint32_t marker = diagWord(DG_WIFI_IN, 0);
  int writes = 0;
  for (int i = 0; i < 300; i++) {
    uint8_t r = mode == 1 ? R_POWERON : R_BROWNOUT;
    DiagBoot b = diagOnWake(mode == 2 ? 0u : marker, r);
    if (diagWorthWriting(g, b)) { diagAppend(g, r, b.prev, 3.4f, b.run); writes++; }
    marker = diagWord(DG_WIFI_IN, diagRunOf(b.word));
  }
  return writes;
}

static void budget() {
  int a = loopWrites(0), p = loopWrites(1), l = loopWrites(2);
  char what[120];
  snprintf(what, sizeof what, "budget: 300 boots, marker kept: %d lines (want 13)", a);
  check(a == 13, what);
  snprintf(what, sizeof what, "budget: 300 power-ons: %d lines (want %d, the ring's bound)", p, DIAG_FIRST);
  check(p == DIAG_FIRST, what);
  snprintf(what, sizeof what, "budget: 300 brownouts, marker lost each time: %d lines (want %d)", l, DIAG_FIRST);
  check(l == DIAG_FIRST, what);
  // a trusted line ends a marker-less streak, and the next marker-less boot writes again
  DiagRing g; memset(&g, 0, sizeof g);
  for (int i = 0; i < 20; i++) {
    DiagBoot b = diagOnWake(0, R_POWERON);
    if (diagWorthWriting(g, b)) diagAppend(g, R_POWERON, b.prev, 4.0f, b.run);
  }
  uint32_t before = g.count;
  DiagBoot t = diagOnWake(diagWord(DG_WIFI_IN, 0), R_BROWNOUT);
  check(diagWorthWriting(g, t), "budget: a brownout with its marker is written after a marker-less streak");
  diagAppend(g, R_BROWNOUT, t.prev, 3.4f, t.run);
  DiagBoot p2 = diagOnWake(0, R_POWERON);
  check(diagWorthWriting(g, p2) && before == DIAG_FIRST,
        "budget: and the next power-on is written again");
  // a deep-sleep wake still writes nothing at all
  DiagBoot d = diagOnWake(diagWord(DG_SENT, 0), R_DEEPSLEEP);
  check(!diagWorthWriting(g, d), "budget: a deep-sleep wake writes nothing");
}

static void names() {
  check(!strcmp(diagStageName(DG_WIFI_IN), "WIFI>"), "names: WIFI>");
  check(!strcmp(diagStageName(DG_NONE), "-"), "names: none");
  check(!strcmp(diagStageName(200), "?"), "names: unknown stage");
  check(!strcmp(diagRstName(R_BROWNOUT), "BROWNOUT"), "names: 9 is BROWNOUT (IDF v4.4.7)");
  check(!strcmp(diagRstName(R_PANIC), "PANIC"), "names: 4 is PANIC");
  check(!strcmp(diagRstName(R_TASK_WDT), "TASK_WDT"), "names: 6 is TASK_WDT");
  check(!strcmp(diagRstName(R_POWERON), "POWERON"), "names: 1 is POWERON");
  check(!strcmp(diagRstName(11), "?"), "names: past SDIO");
  bool fit = true;
  for (int s = 0; s < DG_N; s++) fit = fit && strlen(diagStageName((uint8_t)s)) <= 7;
  for (int r = 0; r <= 10; r++) fit = fit && strlen(diagRstName((uint8_t)r)) <= 8;
  check(fit, "names: every reason and stage fits its column");
}

static void ring() {
  DiagRing g; memset(&g, 0, sizeof g);
  const uint8_t *e;
  check(!diagNewest(g, 0, &e), "ring: empty has no newest");
  diagAppend(g, R_BROWNOUT, DG_WIFI_IN, 3.41f, 1);
  check(diagNewest(g, 0, &e) && e[0] == R_BROWNOUT && e[1] == DG_WIFI_IN && e[2] == 171 && e[3] == 1,
        "ring: one boot reads back (3.41 V = 171)");
  check(!diagNewest(g, 1, &e), "ring: nothing before the first");
  for (int i = 0; i < 30; i++)
    diagAppend(g, (uint8_t)(i % 11), (uint8_t)(i % DG_N), 3.0f + i * 0.01f, (uint8_t)(i + 2));
  check(g.count == 31, "ring: counts every line");
  bool order = true;
  for (int k = 0; k < DIAG_N; k++) {
    int i = 29 - k;
    if (!diagNewest(g, k, &e) || e[0] != i % 11 || e[1] != i % DG_N ||
        e[2] != diagV50(3.0f + i * 0.01f) || e[3] != i + 2) order = false;
  }
  check(order, "ring: the newest fourteen, newest first, after wrapping");
  check(!diagNewest(g, DIAG_N, &e), "ring: only fourteen kept");
  check(diagV50(0) == 0 && diagV50(-1) == 0 && diagV50(9.9f) == 254 && diagV50(4.2f) == 210,
        "ring: volts stored as vlog does, clamped");
  g.next = 200;                                  // a blob that is not ours
  check(!diagNewest(g, 0, &e), "ring: a bad slot index reads nothing");
  diagAppend(g, 1, 0, 4.0f, 1);
  check(g.next == 1 && diagNewest(g, 0, &e) && e[0] == 1, "ring: and writes from slot 0");
  // a whole loop's lines fit with room: 13 of a run, 14 kept
  check(DIAG_N >= 13, "ring: a run's 13 lines all fit");
}

static std::string body(const std::string &s, const char *head) {
  size_t a = s.find(head);
  if (a == std::string::npos) return "";
  size_t b = s.find("\n  }\n", a);
  return s.substr(a, b == std::string::npos ? std::string::npos : b - a);
}

static void callSites(const char *ino) {
  std::ifstream f(ino);
  if (!f) { check(false, "source: sketch readable"); return; }
  std::stringstream ss; ss << f.rdbuf();
  std::string s = ss.str();
  std::string setup = body(s, "void setup() {");
  check(setup.find("watchy.diagBoot();") != std::string::npos &&
        setup.find("watchy.diagBoot();") < setup.find("watchy.init();"),
        "source: setup() takes the marker before init()");
  std::string db = body(s, "void diagBoot() {");
  size_t onw = db.find("diagOnWake(diagStage, (uint8_t)r)"), set = db.find("diagStage = b.word;"),
         ds = db.find("if (r == ESP_RST_DEEPSLEEP) return;"), wr = db.find("if (!b.write) return;"),
         put = db.find("p.putBytes(\"ring\"");
  check(onw != std::string::npos && set != std::string::npos && ds != std::string::npos &&
        wr != std::string::npos && put != std::string::npos &&
        onw < set && set < ds && ds < wr && wr < put,
        "source: the marker is taken and replaced first, and a line is written only when diagOnWake says");
  check(s.find("RTC_NOINIT_ATTR uint32_t diagStage;") != std::string::npos &&
        s.find("RTC_DATA_ATTR uint32_t diagStage") == std::string::npos,
        "source: the marker lives in no-init memory");
  std::string w = body(s, "bool myConnectWiFi() {");
  size_t in = w.find("diagMark(DG_WIFI_IN);"), call = w.find("myConnectWiFiInner();"),
         out = w.find("diagMark(ok ? DG_WIFI_OK : DG_WIFI_FAIL);");
  check(in != std::string::npos && call != std::string::npos && out != std::string::npos &&
        in < call && call < out, "source: every join is marked before and after");
  std::string inner = body(s, "bool myConnectWiFiInner() {");
  check(!inner.empty() && inner.find("myConnectWiFi()") == std::string::npos &&
        inner.find("myConnectWiFiInner()", 10) == std::string::npos &&
        inner.find("Watchy::connectWiFi()") != std::string::npos,
        "source: the join calls neither wrapper nor itself, and still the library's connect");
  std::string fa = body(s, "bool fetchAll() {");
  size_t ssid = fa.find("syncStep(SY_WIFI, WiFi.SSID()"), mk = fa.find("if (syncOn) diagMark(DG_SYNC_SHOWN);"),
         ntp = fa.find("syncStep(SY_TIME, \"NTP\", 0);");
  check(ssid != std::string::npos && mk != std::string::npos && ntp != std::string::npos &&
        ssid < mk && mk < ntp,
        "source: SYNC is marked right after the joined network is drawn, and only with the sync screen up");
  // syncStep() draws only while syncOn: the marker must ask the same thing
  std::string st = body(s, "void syncStep(int row, const char *val, int state) {");
  check(st.find("if (!syncOn) return;") != std::string::npos,
        "source: syncStep() still draws only while the sync screen is on");
  check(s.find("bool fok = fetchAll();\n      diagMark(DG_FETCHED);") != std::string::npos,
        "source: FETCHED is marked when fetchAll() returns");
  check(s.find("if (drawDepth == 0) diagMark(DG_BODY);") != std::string::npos,
        "source: BODY is marked when the outermost face body returns");
  // SENT only after the minute wake's closing refresh, right before sleep
  std::string dwf = body(s, "void drawWatchFace() override {");
  size_t body1 = dwf.find("diagMark(DG_BODY);"),
         fullSent = dwf.find("if (full) { displayFull(); diagMark(DG_SENT); }"),
         partSent = dwf.find("else if (!justFull) { partialSync(); diagMark(DG_SENT); }"),
         sl = dwf.find("deepSleep();");
  check(body1 != std::string::npos && fullSent != std::string::npos && partSent != std::string::npos &&
        sl != std::string::npos && body1 < fullSent && fullSent < partSent && partSent < sl,
        "source: SENT is marked inside each closing-refresh branch, after its call and before sleep; BODY before");
  int sents = 0;
  for (size_t p = s.find("diagMark(DG_SENT)"); p != std::string::npos; p = s.find("diagMark(DG_SENT)", p + 1)) sents++;
  check(sents == 2, "source: SENT is marked nowhere else (so a skipped closing refresh leaves BODY)");
  check(s.find("DG_DRAWN") == std::string::npos, "source: no DRAWN marker is left");
  int marks = 0;
  for (size_t p = s.find("diagStage = "); p != std::string::npos; p = s.find("diagStage = ", p + 1)) marks++;
  check(marks == 2, "source: only diagMark() and diagBoot() write the marker");
  check(db.find("if (!diagWorthWriting(g, b)) {") != std::string::npos &&
        db.find("if (!diagWorthWriting(g, b)) {") < db.find("diagAppend("),
        "source: the ring's own bound is asked before a line is added");
  // what the diagnostics may not record or show
  std::string d = db + body(s, "void diagScreen() {");
  const char *banned[] = { "SSID", "BSSID", "psk", "wifiPass", "wifiSsid", "zpub",
                           "xpub", "desc", "Address", "lnAddr" };
  bool clean = d.size() > 200;
  for (const char *b : banned) if (d.find(b) != std::string::npos) clean = false;
  check(clean, "source: the diagnostics hold no network names, keys or addresses");
}

int main(int argc, char **argv) {
  marker();
  wake();
  budget();
  names();
  ring();
  if (argc > 1) callSites(argv[1]);
  else check(false, "source: sketch path given");
  printf("boot_diag_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
