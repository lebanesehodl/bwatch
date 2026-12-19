// Host test for firmware/BitcoinChronograph/rest_guard.h, run by build.sh
// before the sketch compiles:
//   c++ -I<sketch> rest_guard_test.cpp && ./a.out <sketch>/BitcoinChronograph.ino
// 1. With no rest up, on a deep-sleep wake, a rest starts exactly when the
//    inline check it replaced (copied below as oldGuard, from main f5dbed1)
//    started one, over every state it can meet.
// 2. Every rest holds until USB: through a rebound of the cell (the #42
//    sequence of Dec 19), and through a reset of any reason, because the rest
//    is kept in flash. A brownout reset on the cell starts one.
// 3. USB ends any rest. Plugged in and then unplugged before another draw,
//    the watch carries on at a fair reading and rests again at a low one.
// 4. COLD, rule by rule (rest_guard.h, rule 4).
// 5. The reset loops of Dec 18 and 19 as a model: the old check and the
//    first containment (a861396) restart the radio; this one never does.
// 6. The sketch calls it where it must, with the run's reset and the rest
//    from flash, and keeps flash in step.
// Built against a861396's rest_guard.h (REST_GUARD_API unset) it runs the same
// cases through an adapter, to show which ones that head fails.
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

static int reads;
static float volts;
static float readV() { reads++; return volts; }

#if defined(REST_GUARD_API) && REST_GUARD_API >= 2
static const bool NEW_API = true;
static int guard(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run,
                 uint8_t kept, bool cold) {
  return restGuard(rest, cnt, chg, run, kept, cold, readV);
}
#else   // a861396: the reset reason only as "brownout", and nothing in flash
static const bool NEW_API = false;
enum { RUN_WAKE = 0, RUN_BOOT = 1, RUN_BROWNOUT = 2 };
static int guard(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run,
                 uint8_t kept, bool cold) {
  (void)kept;
  bool pend = run == RUN_BROWNOUT;
  run = RUN_WAKE;
  return restGuard(rest, cnt, chg, pend, cold, readV);
}
#endif

// The flash copy, as the sketch keeps it: written whenever resting changes.
static uint8_t flash;
static int flashWrites;
// The sketch's restKept: flash on the first check after a reset, RTC memory
// otherwise (the two agree after every check).
static int check1(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run, bool cold) {
  uint8_t kept = run != RUN_WAKE ? flash : rest;
  int g = guard(rest, cnt, chg, run, kept, cold);
  if (rest != kept) { flash = rest; flashWrites++; }
  return g;
}

// main f5dbed1, BitcoinChronograph.ino:8007-8019, with chargeState() as cs
// and battVoltsTrue() as readV(). Returns 0 carry on, 1 stopped (painted),
// 2 stopped (already resting).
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

static void entry() {
  const float V[] = { 2.90f, 3.30f, 3.359f, 3.36f, 3.361f, 3.70f, 4.15f };
  int n = 0, bad = 0;
  // the counts a wake can meet: 0, or 1 while COLD (updateTempMode() clears
  // it whenever the case is not COLD)
  for (int cold = 0; cold <= 1; cold++)
    for (uint8_t c = 0; c <= (uint8_t)cold; c++)
      for (int ch = 0; ch <= 1; ch++)
        for (float v : V) {
          volts = v;
          bool ro = false; uint8_t co = c;
          int o = oldGuard(ro, co, ch, cold);
          uint8_t rn = RESTING_NO, cn = c, run = RUN_WAKE;
          reads = 0;
          int g = guard(rn, cn, ch != 0, run, RESTING_NO, cold != 0);
          n++;
          bool same = g == o && (rn != RESTING_NO) == ro && (!NEW_API || reads <= 1) &&
                      (o != RG_GO || cn == co || ch);   // a charger clears it
          if (!same) {
            bad++;
            if (bad <= 5)
              printf("  differs: cold %d count %u charger %d %.3fV: old %d/%d/%u,"
                     " new %d/%d/%u (%d reads)\n", cold, c, ch, v, o, (int)ro, co,
                     g, rn, cn, reads);
          }
        }
  char what[96];
  snprintf(what, sizeof what,
           "no rest up, minute wake: a rest starts when the old check started one (%d/%d)",
           n - bad, n);
  check(bad == 0, what);
}

// esp_reset_reason_t, ESP-IDF v4.4.7 (the core 2.0.17 ships it):
// tools/sdk/esp32s3/include/esp_system/include/esp_system.h:41-53
enum { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW,
       ESP_RST_PANIC, ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT,
       ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO, ESP_RST_N };
static const char *RN[] = { "UNKNOWN", "POWERON", "EXT", "SW", "PANIC",
                            "INT_WDT", "TASK_WDT", "WDT", "DEEPSLEEP",
                            "BROWNOUT", "SDIO" };
// the call site's expression
static uint8_t runOf(int why) {
  return why == ESP_RST_DEEPSLEEP ? RUN_WAKE
       : why == ESP_RST_BROWNOUT  ? RUN_BROWNOUT : RUN_BOOT;
}

static void resets() {
  char what[120];
  for (int r = 0; r < ESP_RST_N; r++) {
    if (r == ESP_RST_DEEPSLEEP) continue;
    uint8_t rest, cnt, run;
    // a low-battery boot: RTC reloaded, nothing in flash, the cell low
    rest = RESTING_NO; cnt = 0; run = runOf(r); flash = RESTING_NO;
    volts = 3.30f;
    int g = check1(rest, cnt, false, run, false);
    snprintf(what, sizeof what, "low-battery boot, %s: rests, screen repainted", RN[r]);
    check(g == RG_PAINT && rest != RESTING_NO, what);
    snprintf(what, sizeof what, "low-battery boot, %s: the rest is in flash", RN[r]);
    check(flash == rest, what);
    // then deep-sleep wakes with the cell rebounding to 3.9 V
    bool held = true;
    for (int w = 0; w < 5; w++) {
      volts = 3.40f + 0.1f * w; reads = 0;
      held = held && check1(rest, cnt, false, run, false) == RG_HOLD && reads == 0;
    }
    snprintf(what, sizeof what, "%s rest: a rebound to 3.8 V holds, nothing read or drawn", RN[r]);
    check(held, what);
    // a reset in the middle of the rest, any reason, at a fair reading
    for (int r2 = 0; r2 < ESP_RST_N; r2++) {
      if (r2 == ESP_RST_DEEPSLEEP) continue;
      uint8_t rest2 = RESTING_NO, cnt2 = 0, run2 = runOf(r2);   // RTC reloaded
      volts = 3.90f; reads = 0;
      int g2 = check1(rest2, cnt2, false, run2, false);
      snprintf(what, sizeof what, "%s rest, then a %s reset at 3.9 V: still resting, repainted",
               RN[r], RN[r2]);
      check(g2 == RG_PAINT && rest2 != RESTING_NO && reads == 0, what);
      volts = 3.90f;
      check1(rest2, cnt2, false, run2, false);
    }
    // a healthy boot, nothing kept: only a brownout rests
    rest = RESTING_NO; cnt = 0; run = runOf(r); flash = RESTING_NO; volts = 3.80f;
    g = check1(rest, cnt, false, run, false);
    snprintf(what, sizeof what, "healthy boot, %s, nothing kept: %s", RN[r],
             r == ESP_RST_BROWNOUT ? "rests (the reset is the proof)" : "carries on");
    check(r == ESP_RST_BROWNOUT ? (g == RG_PAINT && rest == RESTING_BROWNOUT)
                                : (g == RG_GO && rest == RESTING_NO && flash == RESTING_NO), what);
  }
  // the rest it keeps says why; an odd byte in flash still counts as a rest
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_BOOT;
  flash = RESTING_BROWNOUT; volts = 3.9f;
  check1(rest, cnt, false, run, false);
  check(rest == RESTING_BROWNOUT, "a kept brownout rest comes back as one");
  rest = RESTING_NO; run = RUN_BOOT; flash = 0x7f;
  check(check1(rest, cnt, false, run, false) == RG_PAINT && rest == RESTING_FLAT,
        "an odd byte in flash rests (as flat) rather than starting the radio");
  // a deep-sleep wake does not consult flash: RTC memory has it
  rest = RESTING_NO; run = RUN_WAKE; flash = RESTING_FLAT; volts = 3.9f;
  uint8_t r0 = RESTING_NO;
  check(guard(rest, cnt, false, run, r0, false) == RG_GO,
        "a deep-sleep wake goes by RTC memory, not flash");
}

static void charger() {
  const uint8_t K[] = { RESTING_FLAT, RESTING_BROWNOUT };
  char what[120];
  for (uint8_t k : K) {
    const char *kn = k == RESTING_FLAT ? "flat" : "brownout";
    uint8_t rest = k, cnt = 1, run = RUN_WAKE; flash = k; volts = 4.10f; reads = 0;
    int g = check1(rest, cnt, true, run, false);
    snprintf(what, sizeof what, "%s rest, USB in: back to life, flash cleared", kn);
    check(g == RG_GO && rest == RESTING_NO && flash == RESTING_NO && reads == 0, what);
    check(cnt == 0, "USB clears the cold count");
    volts = 3.80f;
    snprintf(what, sizeof what, "%s rest, USB in, unplugged at 3.8 V: no stale hold", kn);
    check(check1(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO, what);
    volts = 3.30f;
    snprintf(what, sizeof what, "%s rest, USB in, unplugged, then a low reading: rests again", kn);
    check(check1(rest, cnt, false, run, false) == RG_PAINT && rest == RESTING_FLAT &&
          flash == RESTING_FLAT, what);
    // a boot with the rest in flash, on USB, then unplugged in the same run
    rest = RESTING_NO; cnt = 0; run = RUN_BOOT; flash = k; volts = 4.10f;
    snprintf(what, sizeof what, "kept %s rest, boot on USB: carries on, flash cleared", kn);
    check(check1(rest, cnt, true, run, false) == RG_GO && rest == RESTING_NO &&
          flash == RESTING_NO, what);
    volts = 3.80f;
    snprintf(what, sizeof what, "kept %s rest, boot on USB, unplugged in that run: no rest", kn);
    check(check1(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO, what);
  }
  // a brownout on the charger: the charger carries it
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_BROWNOUT; flash = RESTING_NO; volts = 3.92f;
  check(check1(rest, cnt, true, run, false) == RG_GO && rest == RESTING_NO,
        "brownout on the charger: no rest");
  volts = 3.80f;
  check(check1(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO,
        "the same run, unplugged at 3.8 V: the reason was used up, no rest");
  // re-entry: one run calls the check more than once; the screen goes up once
  rest = RESTING_NO; run = RUN_BOOT; flash = RESTING_NO; volts = 3.30f;
  check1(rest, cnt, false, run, false);
  check(check1(rest, cnt, false, run, false) == RG_HOLD, "a second check in the run holds");
  // writes: one when a rest starts, one when USB ends it, none while it holds
  rest = RESTING_NO; cnt = 0; run = RUN_WAKE; flash = RESTING_NO; flashWrites = 0;
  volts = 3.30f; check1(rest, cnt, false, run, false);
  for (int w = 0; w < 60; w++) { volts = 3.5f; check1(rest, cnt, false, run, false); }
  volts = 4.1f; check1(rest, cnt, true, run, false);
  for (int w = 0; w < 60; w++) { volts = 4.1f; check1(rest, cnt, true, run, false); }
  check(flashWrites == 2, "flash: two writes for a whole rest and charge");
}

static void cold() {
  uint8_t rest, cnt, run;
  // 4a: on a deep-sleep wake, two low readings in a row
  rest = RESTING_NO; cnt = 0; run = RUN_WAKE; flash = RESTING_NO; volts = 3.30f;
  check(check1(rest, cnt, false, run, true) == RG_GO && cnt == 1,
        "COLD, minute wake: the first low reading only counts");
  check(check1(rest, cnt, false, run, true) == RG_PAINT && rest == RESTING_FLAT,
        "COLD, minute wake: the second in a row rests");
  check(cnt == 0, "COLD: a rest starting clears the count");
  // 4b: a reading at or above empty in between starts the count again
  rest = RESTING_NO; cnt = 0; volts = 3.30f;
  check1(rest, cnt, false, run, true);
  volts = 3.36f;
  check(check1(rest, cnt, false, run, true) == RG_GO && cnt == 0,
        "COLD: a reading at empty clears the count");
  volts = 3.30f;
  check(check1(rest, cnt, false, run, true) == RG_GO && cnt == 1,
        "COLD: so the next low reading only counts again");
  // 4c: a count left from before a charge does not carry past the charger
  check1(rest, cnt, true, run, true);
  check(cnt == 0, "COLD: the charger clears the count");
  check(check1(rest, cnt, false, run, true) == RG_GO,
        "COLD: the first low reading after the charger only counts");
  // 4d: the first check after a reset believes a low reading at once
  for (int r = 0; r < ESP_RST_N; r++) {
    if (r == ESP_RST_DEEPSLEEP) continue;
    rest = RESTING_NO; cnt = 0; run = runOf(r); flash = RESTING_NO; volts = 3.30f;
    char what[96];
    snprintf(what, sizeof what, "COLD, low-battery boot (%s): rests at once", RN[r]);
    check(check1(rest, cnt, false, run, true) == RG_PAINT, what);
  }
  // 4e: once resting, cold changes nothing
  rest = RESTING_FLAT; cnt = 0; run = RUN_WAKE; flash = RESTING_FLAT; volts = 3.90f;
  check(check1(rest, cnt, false, run, true) == RG_HOLD, "COLD, resting, 3.9 V: holds");
  // 4f: a brownout while COLD rests at once, the count untouched
  rest = RESTING_NO; cnt = 0; run = RUN_BROWNOUT; flash = RESTING_NO; volts = 3.50f;
  check(check1(rest, cnt, false, run, true) == RG_PAINT && cnt == 0,
        "COLD, brownout: rests at once");
  // 4g: COLD with a healthy cell is ordinary
  rest = RESTING_NO; cnt = 0; run = RUN_WAKE; volts = 3.80f;
  check(check1(rest, cnt, false, run, true) == RG_GO && rest == RESTING_NO,
        "COLD, 3.8 V: carries on");
}

static void buttons() {
  uint8_t r;
  r = RESTING_FLAT;
  check(restHoldsButtons(r, false) && r == RESTING_FLAT,
        "buttons: held in a flat rest (MENU > Sync NTP was the way to the radio)");
  r = RESTING_BROWNOUT;
  check(restHoldsButtons(r, false) && r == RESTING_BROWNOUT, "buttons: held in a brownout rest");
  r = RESTING_FLAT;
  check(!restHoldsButtons(r, true) && r == RESTING_NO,
        "buttons: on the charger they go through, and the rest is over");
  check(!restHoldsButtons(r, false), "buttons: then unplugged, still free (Bitcoin, 1aa6344)");
  r = RESTING_NO;
  check(!restHoldsButtons(r, false) && !restHoldsButtons(r, true), "buttons: no rest, no hold");
}

// A night as runs. The cell reads `lowV` on the first check after a reset
// and `reboundV` on later wakes; starting the radio on a cell below `weakV`
// resets the chip with reason `why`, which reloads RTC memory (resting and
// the cold count back to 0) but not flash. Returns how many times the radio
// started in `runs` runs. A run that rests just wakes again.
static int radioStarts(int why, float lowV, float reboundV, float weakV, int runs) {
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_WAKE;
  flash = RESTING_NO;
  int starts = 0;
  bool fresh = false;
  for (int i = 0; i < runs; i++) {
    volts = fresh ? lowV : reboundV;
    if (check1(rest, cnt, false, run, false) != RG_GO) { fresh = false; continue; }
    starts++;                              // no data: the fetch is due at once
    if (volts < weakV) {                   // the radio takes it down
      rest = RESTING_NO; cnt = 0; run = runOf(why); fresh = true;
    } else fresh = false;
  }
  return starts;
}

static void loops() {
  // Dec 19: low after each reset, above empty a wake later, too weak for Wi-Fi
  int whys[] = { ESP_RST_POWERON, ESP_RST_BROWNOUT, ESP_RST_TASK_WDT, ESP_RST_PANIC };
  for (int why : whys) {
    int n = radioStarts(why, 3.30f, 3.40f, 3.60f, 100);
    char what[120];
    printf("  Dec 19 loop, resets as %s: %d radio starts in 100 runs\n", RN[why], n);
    snprintf(what, sizeof what, "Dec 19 loop (%s resets): a flat rest never starts the radio",
             RN[why]);
    // the first run is a minute wake at 3.40 V with nothing up: one start,
    // then the reset rests and holds
    check(n <= 1, what);
  }
  // Dec 18: above empty even right after the reset (genesis, WIFI SEARCHING)
  for (int why : whys) {
    // it starts resting the ordinary way: a low reading on a minute wake
    uint8_t rest = RESTING_NO, cnt = 0, run = RUN_WAKE; flash = RESTING_NO;
    volts = 3.30f; check1(rest, cnt, false, run, false);
    // then a reset of `why`, and the cell reads 3.45 V on every check
    rest = RESTING_NO; cnt = 0; run = runOf(why);
    int starts = 0;
    for (int i = 0; i < 100; i++) {
      volts = 3.45f;
      if (check1(rest, cnt, false, run, false) == RG_GO) {
        starts++; rest = RESTING_NO; cnt = 0; run = runOf(why);   // radio, reset
      }
    }
    char what[120];
    snprintf(what, sizeof what, "Dec 18 loop (%s resets after a rest): no radio", RN[why]);
    check(starts == 0, what);
  }
  // a cell that can carry the radio: an ordinary night, one start per fetch
  check(radioStarts(ESP_RST_POWERON, 3.90f, 3.90f, 3.60f, 10) == 10,
        "model: a healthy cell fetches as before");
}

// the call site: drawFaceBody() consults the check before anything is drawn
// or fetched, with the run's reset and the kept rest, stops on a rest, and
// writes flash when resting changes; the button path holds every rest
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
  size_t prefs = s.find("loadPrefs();", body);
  check(call != std::string::npos && anim != std::string::npos &&
        fetch != std::string::npos && sync != std::string::npos &&
        call < anim && call < sync && call < fetch && call < prefs,
        "source: the check comes before the boot animation, the sync screen and the fetch");
  size_t end = s.find(";", call);
  std::string args = s.substr(call, end - call);
  check(args.find("restRun, restKept") != std::string::npos &&
        args.find("chargeState() != 0") != std::string::npos &&
        args.find("tempMode == TEMP_COLD") != std::string::npos,
        "source: the check is given the run, the kept rest, the charger and COLD");
  // the run comes from the reset reason, once per run, right there
  size_t asked = s.rfind("if (!restRunAsked) {", call);
  if (asked != std::string::npos && asked > body && asked < call) {
    std::string blk = s.substr(asked, call - asked), norm;
    for (size_t i = 0; i < blk.size(); i++) {
      if (blk.compare(i, 2, "//") == 0) { while (i < blk.size() && blk[i] != '\n') i++; continue; }
      if (blk[i] != ' ' && blk[i] != '\n') norm += blk[i];
    }
    check(norm == "if(!restRunAsked){restRunAsked=true;"
                  "esp_reset_reason_twhy=esp_reset_reason();"
                  "restRun=why==ESP_RST_DEEPSLEEP?RUN_WAKE"
                  ":why==ESP_RST_BROWNOUT?RUN_BROWNOUT:RUN_BOOT;"
                  "restKept=restRun==RUN_WAKE?resting:loadRest();}intg=",
          "source: the run and the kept rest are read once per run, and only there");
  } else check(false, "source: the once-per-run block is found before the check");
  int runWrites = 0;
  for (size_t p = s.find("restRun = "); p != std::string::npos; p = s.find("restRun = ", p + 1))
    runWrites++;
  check(runWrites == 2 && s.find("uint8_t restRun = RUN_WAKE, restKept = RESTING_NO;") !=
        std::string::npos && s.find("RTC_DATA_ATTR uint8_t restRun") == std::string::npos,
        "source: nothing else sets the run, and it lives in the run, not RTC memory");
  size_t save = s.find("if (resting != restKept) saveRest();", call);
  size_t paint = s.find("restingScreen();", call);
  check(save != std::string::npos && paint != std::string::npos && save < paint,
        "source: flash follows resting, before the resting screen's refresh");
  size_t stop = s.find("if (g != RG_GO) {", call);
  size_t ret = s.find("return;", stop);
  size_t jf = s.find("justFull = true;", stop);
  check(stop != std::string::npos && jf != std::string::npos && jf < ret &&
        ret - stop < 600,
        "source: a rest stops the draw and holds back the closing partial");
  // saveRest writes the "rest" key and nothing else writes it
  size_t sr = s.find("void saveRest() {");
  check(sr != std::string::npos && s.find("p.putUChar(\"rest\", resting);", sr) < s.find("\n  }", sr),
        "source: saveRest() writes resting to flash");
  int keyWrites = 0;
  for (size_t p = s.find("\"rest\""); p != std::string::npos; p = s.find("\"rest\"", p + 1))
    keyWrites++;
  check(keyWrites == 2, "source: the \"rest\" key is read in loadRest() and written in saveRest() only");
  // the buttons: held before anything a press can start, flash kept in step
  size_t hb = s.find("void handleButtonPress() override {");
  size_t hold = s.find("bool restHeld = restHoldsButtons(resting, chargeState() != 0);", hb);
  size_t hsave = s.find("if (resting != restWas) saveRest();", hold);
  size_t held = s.find("if (restHeld) {", hold);
  size_t holdRet = s.find("return;", held);
  size_t firstAct = s.find("wakeMin += catchUpWakeClock();", hb);
  check(hb != std::string::npos && hold != std::string::npos && firstAct != std::string::npos &&
        hsave < held && held < firstAct && holdRet < firstAct,
        "source: a press is held, and returns, before it touches anything");
  std::string before = s.substr(hb, hold - hb);
  check(before.find("sanitizeState();") != std::string::npos &&
        before.find("myConnectWiFi") == std::string::npos &&
        before.find("openMenu") == std::string::npos &&
        before.find("vibMotor") == std::string::npos &&
        before.find("buzz(") == std::string::npos,
        "source: before the hold, only the state check and ship mode");
  // nothing else may write the rest state
  int writes = 0;
  for (size_t p = s.find("resting = "); p != std::string::npos;
       p = s.find("resting = ", p + 1)) writes++;
  check(writes == 1, "source: only sanitizeState() writes resting outside rest_guard.h");
}

int main(int argc, char **argv) {
#if !defined(REST_GUARD_API) || REST_GUARD_API < 2
  printf("  (built against the a861396 header: adapter in use)\n");
#endif
  entry();
  resets();
  charger();
  cold();
  buttons();
  loops();
  if (argc > 1) callSite(argv[1]);
  else check(false, "source: sketch path given");
  printf("rest_guard_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
