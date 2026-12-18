// Host test for firmware/BitcoinChronograph/rest_guard.h, run by build.sh
// before the sketch compiles:
//   c++ -I<sketch> rest_guard_test.cpp && ./a.out <sketch>/BitcoinChronograph.ino
// 1. Without a brownout, restGuard() decides exactly what the inline check
//    it replaced decided (copied below as oldGuard, from main f5dbed1), with
//    the same voltage reads, over every state it can meet.
// 2. A brownout on the cell rests at once and holds until a charger.
//    Only the brownout reset reason does that: a panic, a watchdog or a
//    power-on boot takes the old path. The reason counts once per run (A's
//    review of bfa32f0: a run that saw a charger, then was unplugged, rested
//    again at 3.80 V), and a later brownout is a new one. A brownout rest
//    holds the buttons; a flat-cell rest does not.
// 3. The boot loop of Dec 18 as a model: each true boot reloads RTC memory,
//    then either rests or starts the radio; a cell too weak for the radio
//    browns out and boots again. The old check starts the radio on every
//    boot until the cell reads empty; the new one never again after the
//    first brownout.
// 4. The sketch calls it where it must: first in drawFaceBody(), before the
//    boot animation and the fetch, with the reset reason.
// Exit status: the number of failed checks.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#include <fstream>
#include <sstream>
#include "rest_guard.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

// main f5dbed1, BitcoinChronograph.ino:8007-8019, with chargeState() as cs
// and battVoltsTrue() as readV(). Returns 0 carry on, 1 stopped (painted),
// 2 stopped (already resting).
static int reads;
static float volts;
static float readV() { reads++; return volts; }
static int oldGuard(bool &resting, uint8_t &coldLowVolt, int cs, bool cold) {
  if (cs != 0 && resting) {
    resting = false;
  } else if (cs == 0 && readV() < 3.36f &&
             (!cold || resting || ++coldLowVolt >= 2)) {
    if (!resting) { resting = true; return 1; }
    return 2;
  } else if (cold && readV() >= 3.36f) coldLowVolt = 0;
  return 0;
}

static void equivalence() {
  const float V[] = { 2.90f, 3.30f, 3.359f, 3.36f, 3.361f, 3.70f, 4.15f };
  const uint8_t C[] = { 0, 1, 2, 3, 254, 255 };
  int n = 0, bad = 0;
  for (int r = 0; r <= 1; r++)
    for (uint8_t c : C)
      for (int ch = 0; ch <= 1; ch++)
        for (int cold = 0; cold <= 1; cold++)
          for (float v : V) {
            volts = v;
            bool ro = r; uint8_t co = c;
            reads = 0; int o = oldGuard(ro, co, ch, cold); int ro_reads = reads;
            uint8_t rn = r; uint8_t cn = c;
            reads = 0;
            bool pend = false;
            int g = restGuard(rn, cn, ch != 0, pend, cold != 0, readV);
            int rn_reads = reads;
            n++;
            if (g != o || rn != (uint8_t)ro || cn != co || rn_reads != ro_reads) {
              bad++;
              if (bad <= 5)
                printf("  differs: resting %d cold %d count %u charger %d %.3fV:"
                       " old %d/%d/%u/%d reads, new %d/%d/%u/%d reads\n",
                       r, cold, c, ch, v, o, (int)ro, co, ro_reads,
                       g, rn, cn, rn_reads);
            }
          }
  char what[80];
  snprintf(what, sizeof what, "no brownout: same as the old check in %d/%d states", n - bad, n);
  check(bad == 0, what);
}

// esp_reset_reason_t, ESP-IDF v4.4.7 (the core 2.0.17 ships it):
// tools/sdk/esp32s3/include/esp_system/include/esp_system.h:41-53
enum { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW,
       ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT,
       ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO, ESP_RST_N };

static void reasons() {
  // a fresh boot (RTC reloaded) on the cell, reading a fair 3.80 V: the call
  // site's own expression, `esp_reset_reason() == ESP_RST_BROWNOUT`
  static const char *N[] = { "UNKNOWN", "POWERON", "EXT", "SW", "PANIC",
                             "INT_WDT", "TASK_WDT", "WDT", "DEEPSLEEP",
                             "BROWNOUT", "SDIO" };
  for (int r = 0; r < ESP_RST_N; r++) {
    uint8_t rest = RESTING_NO, cnt = 0; volts = 3.80f;
    bool pend = (r == ESP_RST_BROWNOUT);           // the call site's expression
    int g = restGuard(rest, cnt, false, pend, false, readV);
    char what[80];
    snprintf(what, sizeof what, "reset reason %s: %s", N[r],
             r == ESP_RST_BROWNOUT ? "rests" : "carries on as before");
    check(r == ESP_RST_BROWNOUT ? (g == RG_PAINT && rest == RESTING_BROWNOUT)
                                : (g == RG_GO && rest == RESTING_NO), what);
  }
}

static void brownout() {
  uint8_t rest, cnt;
  bool pend;

  // on the cell, a healthy-looking reading: rests anyway, without reading
  rest = RESTING_NO; cnt = 0; volts = 3.80f; reads = 0; pend = true;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_PAINT,
        "brownout on the cell: the resting screen goes up");
  check(rest == RESTING_BROWNOUT, "brownout on the cell: resting says why");
  check(reads == 0, "brownout on the cell: no voltage read needed");
  check(!pend, "brownout on the cell: the reason is used up");

  // the next wakes are deep-sleep wakes: nothing pending, cell reads fine
  for (int w = 0; w < 3; w++) {
    volts = 3.90f; reads = 0; pend = false;
    int g = restGuard(rest, cnt, false, pend, false, readV);
    check(g == RG_HOLD, "after a brownout, a recovered cell still holds");
    check(reads == 0, "a brownout hold reads nothing");
  }
  check(rest == RESTING_BROWNOUT, "the hold keeps its reason");

  // a charger ends it, and the watch carries on from there
  volts = 3.92f; pend = false;
  check(restGuard(rest, cnt, true, pend, false, readV) == RG_GO,
        "a charger ends a brownout rest");
  check(rest == RESTING_NO, "a charger clears resting");
  volts = 3.70f;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_GO,
        "unplugged again with a fair cell: the face draws");

  // A's sequence: one run, brownout reset; the charger is in at the first
  // check, then out at a later one (docked, then unplugged). The reason is
  // the same all run, but it has been acted on: no rest at 3.80 V.
  rest = RESTING_NO; cnt = 0; pend = true; volts = 3.92f;
  check(restGuard(rest, cnt, true, pend, false, readV) == RG_GO,
        "brownout run, on the charger: carries on");
  check(!pend, "brownout run, on the charger: the reason is used up");
  volts = 3.80f;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_GO && rest == RESTING_NO,
        "same run, unplugged at 3.80 V: no rest");
  // and its other order: rests, the charger ends it, unplugged in that run
  rest = RESTING_NO; cnt = 0; pend = true; volts = 3.80f;
  restGuard(rest, cnt, false, pend, false, readV);
  volts = 3.92f;
  check(restGuard(rest, cnt, true, pend, false, readV) == RG_GO && rest == RESTING_NO,
        "brownout rest, then the charger in the same run: back to life");
  volts = 3.80f;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_GO && rest == RESTING_NO,
        "then unplugged in that run at 3.80 V: no second rest");
  // a later, distinct brownout is a new reset, and rests again
  pend = true;                                     // the next run's reason
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_PAINT &&
        rest == RESTING_BROWNOUT, "a later brownout rests again");

  // a brownout while plugged in: the charger carries it, no rest
  rest = RESTING_NO; volts = 3.92f; pend = true;
  check(restGuard(rest, cnt, true, pend, false, readV) == RG_GO,
        "brownout on the charger: no rest");
  check(rest == RESTING_NO, "brownout on the charger: resting stays clear");

  // cold: the reset is the proof, no second reading
  rest = RESTING_NO; cnt = 0; volts = 3.50f; pend = true;
  check(restGuard(rest, cnt, false, pend, true, readV) == RG_PAINT,
        "brownout while COLD rests at once");
  check(cnt == 0, "brownout while COLD leaves the cold count alone");

  // a brownout run calls the check more than once (a re-entry): the screen
  // goes up once
  rest = RESTING_NO; cnt = 0; volts = 3.80f; pend = true;
  restGuard(rest, cnt, false, pend, false, readV);
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_HOLD,
        "a second check in the brownout run holds, no second screen");

  // a flat-cell rest that was already up when the watch browned out
  rest = RESTING_FLAT; volts = 3.30f; pend = true;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_PAINT,
        "brownout over a flat rest: becomes a brownout rest");
  check(rest == RESTING_BROWNOUT, "and is held as one");

  // a flat-cell rest still ends the old way when the cell reads above empty
  rest = RESTING_FLAT; volts = 3.40f; pend = false;
  check(restGuard(rest, cnt, false, pend, false, readV) == RG_GO,
        "a flat rest is unchanged: above empty, it carries on");

  // the buttons
  uint8_t r;
  r = RESTING_BROWNOUT;
  check(restHoldsButtons(r, false) && r == RESTING_BROWNOUT, "buttons: held in a brownout rest");
  check(!restHoldsButtons(r, true) && r == RESTING_NO,
        "buttons: on the charger they go through, and the brownout rest is over");
  check(!restHoldsButtons(r, false), "buttons: then unplugged, still free (Bitcoin, 1aa6344)");
  r = RESTING_FLAT;
  check(!restHoldsButtons(r, false) && r == RESTING_FLAT, "buttons: a flat rest keeps them as before");
  check(!restHoldsButtons(r, true) && r == RESTING_FLAT, "buttons: a flat rest is left to the draw's check");
  r = RESTING_NO;
  check(!restHoldsButtons(r, false) && !restHoldsButtons(r, true), "buttons: no rest, no hold");
}

// One night as boots: the cell reads restV unloaded, and starting the radio
// browns it out while restV < weakV. Each brownout reloads RTC memory
// (resting and the cold count back to 0) and the next run has the brownout
// reset reason. Returns how many times the radio was started.
static int radioStarts(bool newGuard, float restV, float weakV, float perBoot) {
  uint8_t rest = RESTING_NO, cnt = 0;
  bool oldRest = false;
  bool browned = false;                    // this run's pending reason
  int starts = 0;
  for (int boot = 0; boot < 1000 && restV > 3.0f; boot++) {
    volts = restV;
    int g;
    if (newGuard) g = restGuard(rest, cnt, false, browned, false, readV);
    else g = oldGuard(oldRest, cnt, 0, false);
    if (g != RG_GO) return starts;          // resting: no radio again
    starts++;
    restV -= perBoot;                       // the boot animation, the scan
    if (restV < weakV) {                    // brownout: a true boot follows
      rest = RESTING_NO; oldRest = false; cnt = 0;
      browned = true;
    } else return starts;                   // it held: an ordinary night
  }
  return starts;
}

static void bootLoop() {
  // a cell that browns out under the radio from 3.60 V down, 10 mV a pass
  int o = radioStarts(false, 3.60f, 3.60f, 0.01f);
  int n = radioStarts(true, 3.60f, 3.60f, 0.01f);
  printf("  boot loop model: old check %d radio starts, new %d\n", o, n);
  check(o > 1, "model: the old check restarts the radio after a brownout");
  check(n == 1, "model: the new check never restarts it after a brownout");
  // a cell that can carry the radio: both start it once and carry on
  check(radioStarts(false, 3.90f, 3.60f, 0.01f) == 1 &&
        radioStarts(true, 3.90f, 3.60f, 0.01f) == 1,
        "model: a healthy cell runs the same under both");
}

// the call site: drawFaceBody() must consult the check before anything is
// drawn or fetched, with the real reset reason, and stop on a rest
static void callSite(const char *ino) {
  std::ifstream f(ino);
  if (!f) { check(false, "source: sketch readable"); return; }
  std::stringstream ss; ss << f.rdbuf();
  std::string s = ss.str();
  size_t body = s.find("void drawFaceBody() {");
  check(body != std::string::npos, "source: drawFaceBody() found");
  if (body == std::string::npos) return;
  size_t call = s.find("restGuard(", body);
  size_t anim = s.find("bootAnimation();", body);
  size_t fetch = s.find("maybeFetch();", body);
  size_t sync = s.find("syncBegin();", body);
  check(call != std::string::npos && anim != std::string::npos &&
        fetch != std::string::npos && sync != std::string::npos &&
        call < anim && call < sync && call < fetch,
        "source: the check comes before the boot animation, the sync screen and the fetch");
  size_t end = s.find(";", call);
  std::string args = s.substr(call, end - call);
  check(args.find("brownoutPending") != std::string::npos,
        "source: the check is given this run's pending brownout");
  check(args.find("chargeState() != 0") != std::string::npos,
        "source: the check is given the charger state");
  // brownoutPending comes from the reset reason, once per run, right there
  size_t asked = s.rfind("if (!brownoutAsked) {", call);
  size_t from = s.find("brownoutPending = esp_reset_reason() == ESP_RST_BROWNOUT;", asked);
  check(asked != std::string::npos && asked > body && from != std::string::npos && from < call,
        "source: the pending brownout is the reset reason, taken once per run");
  // and exactly so: the block, without comments or spaces, is nothing else
  if (asked != std::string::npos && call != std::string::npos && asked < call) {
    std::string blk = s.substr(asked, call - asked), norm;
    for (size_t i = 0; i < blk.size(); i++) {
      if (blk.compare(i, 2, "//") == 0) { while (i < blk.size() && blk[i] != '\n') i++; continue; }
      if (blk[i] != ' ' && blk[i] != '\n') norm += blk[i];
    }
    check(norm == "if(!brownoutAsked){brownoutAsked=true;"
                  "brownoutPending=esp_reset_reason()==ESP_RST_BROWNOUT;}intg=",
          "source: the reason is read inside the once-per-run block, and only there");
  }
  // every assignment to it: the declaration's false, and the reset reason
  int pendWrites = 0, pendTrue = 0;
  for (size_t p = s.find("brownoutPending = "); p != std::string::npos;
       p = s.find("brownoutPending = ", p + 1)) {
    pendWrites++;
    if (s.compare(p, 23, "brownoutPending = false") != 0) pendTrue++;
  }
  check(pendWrites == 2 && pendTrue == 1, "source: nothing else raises the pending brownout");
  check(s.find("bool brownoutAsked = false, brownoutPending = false;") != std::string::npos &&
        s.find("RTC_DATA_ATTR bool brownoutPending") == std::string::npos,
        "source: the pending brownout lives in the run, not in RTC memory");
  // the buttons: held before anything a press can start
  size_t hb = s.find("void handleButtonPress() override {");
  size_t hold = s.find("if (restHoldsButtons(resting, chargeState() != 0)) {", hb);
  size_t holdRet = s.find("return;", hold);
  size_t firstAct = s.find("wakeMin += catchUpWakeClock();", hb);
  check(hb != std::string::npos && hold != std::string::npos && firstAct != std::string::npos &&
        hold < firstAct && holdRet < firstAct,
        "source: a press is held, and returns, before it touches anything");
  std::string before = s.substr(hb, hold - hb);
  check(before.find("sanitizeState();") != std::string::npos &&
        before.find("myConnectWiFi") == std::string::npos &&
        before.find("openMenu") == std::string::npos &&
        before.find("vibMotor") == std::string::npos &&
        before.find("buzz(") == std::string::npos,
        "source: before the hold, only the state check and ship mode");
  size_t stop = s.find("if (g != RG_GO) {", call);
  size_t ret = s.find("return;", stop);
  size_t jf = s.find("justFull = true;", stop);
  check(stop != std::string::npos && jf != std::string::npos && jf < ret &&
        ret - stop < 600,
        "source: a rest stops the draw and holds back the closing partial");
  // nothing else may write the rest state
  int writes = 0;
  for (size_t p = s.find("resting = "); p != std::string::npos;
       p = s.find("resting = ", p + 1)) writes++;
  check(writes == 1, "source: only sanitizeState() writes resting outside rest_guard.h");
}

int main(int argc, char **argv) {
  equivalence();
  reasons();
  brownout();
  bootLoop();
  if (argc > 1) callSite(argv[1]);
  else check(false, "source: sketch path given");
  printf("rest_guard_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
