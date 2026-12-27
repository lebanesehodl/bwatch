// Host test for firmware/BitcoinChronograph/rest_guard.h, run by build.sh
// before the sketch compiles:
//   c++ -I<sketch> rest_guard_test.cpp && ./a.out <sketch>/BitcoinChronograph.ino
// 1. With no rest up, on a deep-sleep wake, a rest starts exactly when the
//    rule says (API 4, Dec 27): a raw reading below REST_EMPTY_V on the
//    second wake in a row, over every state it can meet. (Before API 4 the
//    reference was the inline check it replaced, main f5dbed1's: one low
//    reading, two only while COLD.)
// 2. Every rest holds until USB: through a rebound of the cell (the #42
//    sequence of Dec 19), and through a reset of any reason, because the rest
//    is kept in flash. A rest carried over is held quietly: no paint, no
//    read, no write. A brownout reset on the cell starts one.
// 3. Flash: what each read result means, writes checked, a failed USB clear
//    stays held, a failed entry still rests, and an interrupted write can
//    land either way after a reset.
// 4. USB ends any rest. Plugged in and then unplugged before another draw,
//    the watch carries on at a fair reading and rests again at a low one.
// 5. Two wakes, rule by rule (rest_guard.h, rule 5): COLD or not, a count
//    of wakes and not of draws, and nothing counted without a reading.
// 6. The reset loops of Dec 18 and 19 as a model.
// 7. The sketch calls it where it must, and sleeps on every rest.
// Built against an older rest_guard.h (a861396: no REST_GUARD_API; ac716f6:
// API 2) it runs the same cases through an adapter, to show which ones that
// head fails.
// Exit status: the number of failed checks (at most 125).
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
static bool freshNext = true;     // the next reading is its wake's first
static __attribute__((unused)) float readV() { reads++; return volts; }
static __attribute__((unused)) float readV4(bool &f) { reads++; f = freshNext; return volts; }

// ---- flash, as NVS behaves for the sketch's loadRest()/storeRest() ----
enum { W_OK, W_FAIL_OLD, W_FAIL_NEW };    // a write: done; failed, nothing
                                          // landed; failed, but it landed
struct Flash {
  bool ns = true;          // the namespace exists
  bool key = false;        // the key exists
  uint8_t v = 0;
  bool readErr = false;    // the read fails (not NOT_FOUND)
  bool wrongType = false;  // the key holds another type
  int mode = W_OK;
  int writes = 0;          // write attempts
};
static Flash fl;
static __attribute__((unused)) bool storeF(uint8_t v) {
  fl.writes++;
  if (fl.mode != W_FAIL_OLD) { fl.ns = true; fl.key = true; fl.v = v; fl.wrongType = false; }
  return fl.mode == W_OK;
}
static __attribute__((unused)) uint8_t flashByte() { return fl.key ? fl.v : 0; }

#if defined(REST_GUARD_API) && REST_GUARD_API >= 3
static const int API = REST_GUARD_API;
static uint8_t keptNow() {
  if (!fl.ns) return keptFrom(false, false, false, 0);
  if (!fl.key) return keptFrom(true, true, false, 0);
  if (fl.readErr || fl.wrongType) return keptFrom(true, false, false, 0);
  return keptFrom(true, false, true, fl.v);
}
// one check; each call is one wake's first draw unless freshNext says not.
// cold: API 3's COLD flag (API 4 has none: every wake waits for a second)
static int guard(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run, bool cold) {
  uint8_t kept = run != RUN_WAKE ? keptNow() : (uint8_t)KEPT_NONE;
#if REST_GUARD_API >= 4
  (void)cold;
  return restGuard(rest, cnt, chg, run, kept, readV4, storeF);
#else
  return restGuard(rest, cnt, chg, run, kept, cold, readV, storeF);
#endif
}
static bool holds(uint8_t &rest, bool chg) { return restHoldsButtons(rest, chg, storeF); }
#elif defined(REST_GUARD_API)            // ac716f6: unchecked writes, repaints
static const int API = 2;
static int guard(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run, bool cold) {
  uint8_t kept = run != RUN_WAKE ? flashByte() : rest;
  int g = restGuard(rest, cnt, chg, run, kept, cold, readV);
  if (rest != kept) storeF(rest);         // its saveRest(), result ignored
  return g;
}
static bool holds(uint8_t &rest, bool chg) {
  uint8_t was = rest; bool h = restHoldsButtons(rest, chg);
  if (rest != was) storeF(rest);
  return h;
}
#else                                     // a861396: nothing in flash
static const int API = 1;
enum { RUN_WAKE = 0, RUN_BOOT = 1, RUN_BROWNOUT = 2 };
static int guard(uint8_t &rest, uint8_t &cnt, bool chg, uint8_t &run, bool cold) {
  bool pend = run == RUN_BROWNOUT;
  run = RUN_WAKE;
  return restGuard(rest, cnt, chg, pend, cold, readV);
}
static bool holds(uint8_t &rest, bool chg) { return restHoldsButtons(rest, chg); }
#endif

#if defined(REST_GUARD_API) && REST_GUARD_API >= 3
// "no rest" only for an opened namespace without the key, or a stored 0;
// 1 and 2 as themselves; everything else a rest
static bool keptFromOk() {
  for (int o = 0; o <= 1; o++) for (int nf = 0; nf <= 1; nf++) for (int ok = 0; ok <= 1; ok++)
    for (int v = 0; v < 256; v++) {
      uint8_t k = keptFrom(o, nf, ok, (uint8_t)v);
      bool none = o && (nf || (ok && v == 0));
      uint8_t want = none ? KEPT_NONE
                   : (o && !nf && ok && v == 1) ? KEPT_FLAT
                   : (o && !nf && ok && v == 2) ? KEPT_BROWNOUT : KEPT_UNSURE;
      if (k != want) return false;
    }
  return true;
}
#else
static bool keptFromOk() { return false; }
#endif

// The rule (rest_guard.h API 4), as a reference: no rest up, a deep-sleep
// wake's first reading, count c before it. Returns 0 carry on, 1 painted.
static int rule(uint8_t &c, int cs, float v) {
  if (cs != 0) { c = 0; return 0; }
  if (v >= 3.30f) { c = 0; return 0; }
  if (++c < 2) return 0;
  c = 0;
  return 1;
}

static void fresh() { fl = Flash(); }

static void entry() {
  const float V[] = { 2.90f, 3.29f, 3.299f, 3.30f, 3.301f, 3.36f, 3.70f, 4.15f };
  int n = 0, bad = 0;
  // the counts a wake can meet: 0 (none yet) or 1 (the wake before read low)
  for (uint8_t c = 0; c <= 1; c++)
    for (int ch = 0; ch <= 1; ch++)
      for (float v : V) {
        volts = v; fresh(); freshNext = true;
        uint8_t co = c;
        int o = rule(co, ch, v);
        uint8_t rn = RESTING_NO, cn = c, run = RUN_WAKE;
        reads = 0;
        int g = guard(rn, cn, ch != 0, run, false);
        n++;
        bool same = (g == RG_PAINT) == (o == 1) && (g == RG_GO) == (o == 0) &&
                    (rn != RESTING_NO) == (o == 1) && reads <= 1 && cn == co;
        if (!same) {
          bad++;
          if (bad <= 5)
            printf("  differs: count %u charger %d %.3fV: rule %d/%u, guard %d/%d/%u (%d reads)\n",
                   c, ch, v, o, co, g, rn, cn, reads);
        }
      }
  char what[100];
  snprintf(what, sizeof what,
           "no rest up, minute wake: a rest starts exactly as the two-wake rule says (%d/%d)",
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
  char what[140];
  for (int r = 0; r < ESP_RST_N; r++) {
    if (r == ESP_RST_DEEPSLEEP) continue;
    uint8_t rest, cnt, run;
    // a low-battery boot: RTC reloaded, nothing in flash, the cell low
    fresh(); rest = RESTING_NO; cnt = 0; run = runOf(r); volts = 3.29f;
    int g = guard(rest, cnt, false, run, false);
    snprintf(what, sizeof what, "low-battery boot, %s: a rest starts at once, painted once", RN[r]);
    check(g == RG_PAINT && rest != RESTING_NO, what);
    snprintf(what, sizeof what, "low-battery boot, %s: flash says so, one write", RN[r]);
    check(flashByte() == rest && fl.writes == 1, what);
    // deep-sleep wakes, the cell rebounding to 3.8 V
    bool held = true; int w0 = fl.writes;
    for (int w = 0; w < 5; w++) {
      volts = 3.40f + 0.1f * w; reads = 0;
      held = held && guard(rest, cnt, false, run, false) == RG_HOLD && reads == 0;
    }
    snprintf(what, sizeof what, "%s rest: a rebound to 3.8 V holds, nothing read, drawn or written", RN[r]);
    check(held && fl.writes == w0, what);
    // resets in the middle of the rest, any reason, at a fair reading
    for (int r2 = 0; r2 < ESP_RST_N; r2++) {
      if (r2 == ESP_RST_DEEPSLEEP) continue;
      int quiet = 0, w1 = fl.writes;
      for (int b = 0; b < 3; b++) {               // three marked boots in a row
        uint8_t rest2 = RESTING_NO, cnt2 = 0, run2 = runOf(r2);   // RTC reloaded
        volts = 3.90f; reads = 0;
        if (guard(rest2, cnt2, false, run2, false) == RG_HOLD && rest2 != RESTING_NO &&
            reads == 0) quiet++;
      }
      snprintf(what, sizeof what, "%s rest, then %s resets at 3.9 V: held quietly, no write",
               RN[r], RN[r2]);
      check(quiet == 3 && fl.writes == w1, what);
    }
    // a healthy boot, nothing kept: only a brownout rests
    fresh(); rest = RESTING_NO; cnt = 0; run = runOf(r); volts = 3.80f;
    g = guard(rest, cnt, false, run, false);
    snprintf(what, sizeof what, "control: healthy boot, %s, nothing kept: %s", RN[r],
             r == ESP_RST_BROWNOUT ? "rests (the reset is the proof)" : "carries on, no write");
    check(r == ESP_RST_BROWNOUT ? (g == RG_PAINT && rest == RESTING_BROWNOUT)
                                : (g == RG_GO && rest == RESTING_NO && fl.writes == 0), what);
  }
  // a brownout over a kept flat rest stays quiet
  fresh(); fl.key = true; fl.v = RESTING_FLAT;
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_BROWNOUT; volts = 3.9f;
  check(guard(rest, cnt, false, run, false) == RG_HOLD && fl.writes == 0,
        "a brownout reset over a kept rest: held quietly, no write");
  // the kept rest says why
  fresh(); fl.key = true; fl.v = RESTING_BROWNOUT;
  rest = RESTING_NO; run = RUN_BOOT;
  guard(rest, cnt, false, run, false);
  check(rest == RESTING_BROWNOUT, "a kept brownout rest comes back as one");
}

static void flashStates() {
  struct Case { const char *name; bool ns, key, readErr, wrongType; uint8_t v; bool rests; };
  const Case C[] = {
    { "fresh store (no namespace)",    false, false, false, false, 0,    true },
    { "namespace, no key",             true,  false, false, false, 0,    false },
    { "key holds 0 (cleared)",         true,  true,  false, false, 0,    false },
    { "key holds 1 (flat)",            true,  true,  false, false, 1,    true },
    { "key holds 2 (brownout)",        true,  true,  false, false, 2,    true },
    { "key holds 0x7f",                true,  true,  false, false, 0x7f, true },
    { "key holds 0xff",                true,  true,  false, false, 0xff, true },
    { "read fails",                    true,  true,  true,  false, 0,    true },
    { "key of another type",           true,  true,  false, true,  0,    true },
  };
  char what[140];
  for (const Case &c : C) {
    for (int usb = 0; usb <= 1; usb++) {
      fresh(); fl.ns = c.ns; fl.key = c.key; fl.readErr = c.readErr;
      fl.wrongType = c.wrongType; fl.v = c.v;
      uint8_t rest = RESTING_NO, cnt = 0, run = RUN_BOOT; volts = 3.90f; reads = 0;
      int g = guard(rest, cnt, usb != 0, run, false);
      if (!usb) {
        snprintf(what, sizeof what, "boot at 3.9 V off USB, %s: %s", c.name,
                 c.rests ? "held quietly, nothing read or written" : "carries on");
        check(c.rests ? (g == RG_HOLD && reads == 0 && fl.writes == 0)
                      : (g == RG_GO && rest == RESTING_NO && fl.writes == 0), what);
      } else {
        snprintf(what, sizeof what, "boot on USB, %s: %s", c.name,
                 c.rests ? "cleared in flash, then carries on" : "carries on, no write");
        check(c.rests ? (g == RG_GO && rest == RESTING_NO && fl.writes == 1 &&
                         fl.key && fl.v == RESTING_NO)
                      : (g == RG_GO && fl.writes == 0), what);
      }
    }
  }
  // the mapping itself, exactly
  check(keptFromOk(), "keptFrom: only an opened namespace without the key, or a 0, is no rest");
}

static void charger() {
  const uint8_t K[] = { RESTING_FLAT, RESTING_BROWNOUT };
  char what[140];
  for (uint8_t k : K) {
    const char *kn = k == RESTING_FLAT ? "flat" : "brownout";
    // on a deep-sleep wake
    fresh(); fl.key = true; fl.v = k;
    uint8_t rest = k, cnt = 1, run = RUN_WAKE; volts = 4.10f; reads = 0;
    int g = guard(rest, cnt, true, run, false);
    snprintf(what, sizeof what, "%s rest, USB in: back to life, flash cleared, one write", kn);
    check(g == RG_GO && rest == RESTING_NO && fl.v == RESTING_NO && fl.writes == 1 &&
          reads == 0, what);
    check(cnt == 0, "USB clears the count of low wakes");
    volts = 3.80f;
    snprintf(what, sizeof what, "%s rest, USB in, unplugged at 3.8 V: no stale hold", kn);
    check(guard(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO, what);
    volts = 3.29f;
    snprintf(what, sizeof what, "%s rest, USB in, unplugged, then two low wakes: rests again on the second", kn);
    check(guard(rest, cnt, false, run, false) == RG_GO &&
          guard(rest, cnt, false, run, false) == RG_PAINT && rest == RESTING_FLAT &&
          fl.v == RESTING_FLAT, what);
    // the clear fails and nothing lands: still resting, the next run tries again
    fresh(); fl.key = true; fl.v = k; fl.mode = W_FAIL_OLD;
    rest = k; run = RUN_WAKE; volts = 4.10f;
    g = guard(rest, cnt, true, run, false);
    snprintf(what, sizeof what, "%s rest, USB in, the clear fails: still held this run", kn);
    check(g == RG_HOLD && rest == k && fl.v == k && fl.writes == 1, what);
    check(guard(rest, cnt, true, run, false) == RG_HOLD && fl.writes == 2,
          "a failed clear: the next check tries once more, and still holds");
    fl.mode = W_OK;
    check(guard(rest, cnt, true, run, false) == RG_GO && rest == RESTING_NO && fl.v == 0,
          "a failed clear: once a write succeeds, back to life");
    // the clear fails but lands (REMOVE_FAILED): held now, released after a reset
    fresh(); fl.key = true; fl.v = k; fl.mode = W_FAIL_NEW;
    rest = k; run = RUN_WAKE; volts = 4.10f;
    g = guard(rest, cnt, true, run, false);
    snprintf(what, sizeof what, "%s rest, the clear reports failure but lands: held this run", kn);
    check(g == RG_HOLD && rest == k, what);
    fl.mode = W_OK;
    rest = RESTING_NO; run = RUN_BOOT; volts = 3.80f;     // a reset, unplugged
    snprintf(what, sizeof what, "%s rest, a landed clear, then a reset off USB at 3.8 V: carries on", kn);
    check(guard(rest, cnt, false, run, false) == RG_GO, what);
    // and the same interrupted clear landing the old way: held after the reset
    fresh(); fl.key = true; fl.v = k; fl.mode = W_FAIL_OLD;
    rest = k; run = RUN_WAKE; volts = 4.10f;
    guard(rest, cnt, true, run, false);
    fl.mode = W_OK;
    rest = RESTING_NO; run = RUN_BOOT; volts = 3.80f; int w = fl.writes;
    snprintf(what, sizeof what, "%s rest, a lost clear, then a reset off USB: held quietly", kn);
    check(guard(rest, cnt, false, run, false) == RG_HOLD && fl.writes == w, what);
    // a boot with the rest in flash, on USB, then unplugged in the same run
    fresh(); fl.key = true; fl.v = k;
    rest = RESTING_NO; cnt = 0; run = RUN_BOOT; volts = 4.10f;
    snprintf(what, sizeof what, "kept %s rest, boot on USB: cleared, carries on", kn);
    check(guard(rest, cnt, true, run, false) == RG_GO && rest == RESTING_NO &&
          fl.v == RESTING_NO, what);
    volts = 3.80f;
    snprintf(what, sizeof what, "kept %s rest, boot on USB, unplugged in that run: no rest", kn);
    check(guard(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO, what);
  }
  // a brownout on the charger: the charger carries it
  fresh();
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_BROWNOUT; volts = 3.92f;
  check(guard(rest, cnt, true, run, false) == RG_GO && rest == RESTING_NO && fl.writes == 0,
        "brownout on the charger: no rest, no write");
  volts = 3.80f;
  check(guard(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO,
        "the same run, unplugged at 3.8 V: the reason was used up, no rest");
  // writes: one when a rest starts, one when USB ends it, none while it holds
  fresh(); rest = RESTING_NO; cnt = 0; run = RUN_WAKE;
  volts = 3.29f; guard(rest, cnt, false, run, false); guard(rest, cnt, false, run, false);
  for (int w = 0; w < 60; w++) { volts = 3.5f; guard(rest, cnt, false, run, false); }
  for (int b = 0; b < 5; b++) { uint8_t r2 = 0, c2 = 0, run2 = RUN_BOOT; guard(r2, c2, false, run2, false); }
  volts = 4.1f; guard(rest, cnt, true, run, false);
  for (int w = 0; w < 60; w++) { volts = 4.1f; guard(rest, cnt, true, run, false); }
  check(fl.writes == 2, "flash: two writes for a rest, 60 held wakes, 5 marked boots and a charge");
}

static void entryWrites() {
  // the entry write fails and nothing lands: the rest still holds this run
  fresh(); fl.mode = W_FAIL_OLD;
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_WAKE; volts = 3.29f;
  guard(rest, cnt, false, run, false);
  check(guard(rest, cnt, false, run, false) == RG_PAINT && rest == RESTING_FLAT,
        "a failed entry write: rests anyway (fail closed)");
  volts = 3.9f;
  check(guard(rest, cnt, false, run, false) == RG_HOLD && fl.writes == 1,
        "a failed entry write: held wakes do not retry it");
  // after a reset that rest is gone from RTC and never reached flash: the
  // first check reads the cell again (a low one paints again, once)
  fl.mode = W_OK;
  uint8_t r2 = RESTING_NO, c2 = 0, run2 = RUN_BOOT; volts = 3.29f;
  check(guard(r2, c2, false, run2, false) == RG_PAINT && fl.writes == 2,
        "a lost entry write, then a low reset: paints again, one write");
  r2 = RESTING_NO; c2 = 0; run2 = RUN_BOOT; volts = 3.9f;
  check(guard(r2, c2, false, run2, false) == RG_HOLD,
        "and the boot after that is quiet");
  // the entry write reports failure but lands: the next reset is quiet
  fresh(); fl.mode = W_FAIL_NEW;
  rest = RESTING_NO; cnt = 0; run = RUN_WAKE; volts = 3.29f;
  guard(rest, cnt, false, run, false); guard(rest, cnt, false, run, false);
  fl.mode = W_OK;
  r2 = RESTING_NO; run2 = RUN_BOOT; volts = 3.9f;
  check(guard(r2, c2, false, run2, false) == RG_HOLD && fl.writes == 1,
        "a landed entry write, then a reset: held quietly");
  // an interrupted first paint: flash was written, the reset came mid-paint;
  // every boot after it is quiet, the glass keeps what the paint left
  fresh(); rest = RESTING_NO; cnt = 0; run = RUN_WAKE; volts = 3.29f;
  guard(rest, cnt, false, run, false);
  guard(rest, cnt, false, run, false);           // PAINT: interrupted
  int paints = 0;
  for (int b = 0; b < 10; b++) {
    r2 = RESTING_NO; c2 = 0; run2 = RUN_BROWNOUT; volts = 3.29f + 0.05f * b;
    if (guard(r2, c2, false, run2, false) != RG_HOLD) paints++;
  }
  check(paints == 0 && fl.writes == 1,
        "an interrupted first paint: 10 resets after it, no repaint and no write");
}

static void cold() {
  uint8_t rest, cnt, run;
  char what[120];
  // warm and cold alike: two low wakes in a row on a minute wake
  fresh(); rest = RESTING_NO; cnt = 0; run = RUN_WAKE; volts = 3.29f; freshNext = true;
  check(guard(rest, cnt, false, run, false) == RG_GO && cnt == 1 && rest == RESTING_NO,
        "two wakes: the first low reading only counts (no rest, no write)");
  check(fl.writes == 0, "two wakes: nothing written on the first");
  check(guard(rest, cnt, false, run, false) == RG_PAINT && rest == RESTING_FLAT && fl.writes == 1,
        "two wakes: the second in a row rests, flash first");
  check(cnt == 0, "two wakes: a rest starting clears the count");
  // the line itself: 3.30 is not below 3.30
  fresh(); rest = RESTING_NO; cnt = 0; volts = 3.30f;
  guard(rest, cnt, false, run, false);
  check(guard(rest, cnt, false, run, false) == RG_GO && cnt == 0,
        "two wakes: 3.30 V twice is no rest (the threshold is below 3.30)");
  // a reading at or above empty in between starts the count again
  fresh(); rest = RESTING_NO; cnt = 0; volts = 3.29f;
  guard(rest, cnt, false, run, false);
  volts = 3.30f;
  check(guard(rest, cnt, false, run, false) == RG_GO && cnt == 0,
        "two wakes: a reading at empty clears the count");
  volts = 3.29f;
  check(guard(rest, cnt, false, run, false) == RG_GO && cnt == 1,
        "two wakes: so the next low reading only counts again");
  // a second draw in the same wake is not a second wake
  fresh(); rest = RESTING_NO; cnt = 0; volts = 3.29f; freshNext = true;
  guard(rest, cnt, false, run, false);
  freshNext = false;
  int extra = 0;
  for (int d = 0; d < 5; d++) if (guard(rest, cnt, false, run, false) != RG_GO) extra++;
  check(extra == 0 && cnt == 1 && rest == RESTING_NO,
        "two wakes: five more draws in the same wake count nothing (a count of wakes, not draws)");
  freshNext = true;
  check(guard(rest, cnt, false, run, false) == RG_PAINT,
        "two wakes: the next wake's reading is the second");
  // no reading (a cable pulse refused the sample): nothing counted or cleared
  fresh(); rest = RESTING_NO; cnt = 0; volts = 3.29f;
  guard(rest, cnt, false, run, false);
  volts = -1.0f;
  check(guard(rest, cnt, false, run, false) == RG_GO && cnt == 1,
        "two wakes: a wake with no reading neither counts nor clears");
  volts = 3.29f;
  check(guard(rest, cnt, false, run, false) == RG_PAINT,
        "two wakes: and the next low wake is still the second");
  // a count left from before a charge does not carry past the charger
  fresh(); rest = RESTING_NO; cnt = 0; volts = 3.29f;
  guard(rest, cnt, false, run, false);
  guard(rest, cnt, true, run, false);
  check(cnt == 0, "two wakes: the charger clears the count");
  check(guard(rest, cnt, false, run, false) == RG_GO,
        "two wakes: the first low reading after the charger only counts");
  // a true low-voltage boot rests on its first low reading: the count went
  // with RTC memory
  for (int r = 0; r < ESP_RST_N; r++) {
    if (r == ESP_RST_DEEPSLEEP) continue;
    fresh(); rest = RESTING_NO; cnt = 0; run = runOf(r); volts = 3.29f;
    snprintf(what, sizeof what, "true low-voltage boot (%s): rests at once", RN[r]);
    check(guard(rest, cnt, false, run, false) == RG_PAINT, what);
  }
  // once resting, readings change nothing
  fresh(); fl.key = true; fl.v = RESTING_FLAT;
  rest = RESTING_FLAT; cnt = 0; run = RUN_WAKE; volts = 3.90f; reads = 0;
  check(guard(rest, cnt, false, run, false) == RG_HOLD && guard(rest, cnt, false, run, false) == RG_HOLD &&
        reads == 0, "resting, 3.9 V: holds, nothing read");
  // a brownout rests at once, with no reading
  fresh(); rest = RESTING_NO; cnt = 0; run = RUN_BROWNOUT; volts = 3.80f; reads = 0;
  check(guard(rest, cnt, false, run, false) == RG_PAINT && cnt == 0 && reads == 0,
        "brownout: rests at once, nothing read");
  // a healthy cell is ordinary
  fresh(); rest = RESTING_NO; cnt = 0; run = RUN_WAKE; volts = 3.80f;
  check(guard(rest, cnt, false, run, false) == RG_GO && rest == RESTING_NO,
        "control: 3.8 V: carries on");
}

static void buttons() {
  uint8_t r;
  fresh(); fl.key = true; fl.v = RESTING_FLAT; r = RESTING_FLAT;
  check(holds(r, false) && r == RESTING_FLAT && fl.writes == 0,
        "buttons: held in a flat rest (MENU > Sync NTP was the way to the radio)");
  r = RESTING_BROWNOUT;
  check(holds(r, false) && r == RESTING_BROWNOUT, "buttons: held in a brownout rest");
  r = RESTING_FLAT;
  check(!holds(r, true) && r == RESTING_NO && fl.v == RESTING_NO,
        "buttons: on the charger they go through, and the rest is over in flash");
  check(!holds(r, false), "buttons: then unplugged, still free (Bitcoin, 1aa6344)");
  fresh(); fl.key = true; fl.v = RESTING_FLAT; fl.mode = W_FAIL_OLD; r = RESTING_FLAT;
  check(holds(r, true) && r == RESTING_FLAT,
        "buttons: on the charger, a failed clear keeps them held");
  fresh(); r = RESTING_NO;
  check(!holds(r, false) && !holds(r, true) && fl.writes == 0,
        "control: buttons, no rest: no hold, no write");
}

// A night as runs. The cell reads `lowV` on the first check after a reset
// and `reboundV` on later wakes; starting the radio on a cell below `weakV`
// resets the chip with reason `why`, which reloads RTC memory (resting and
// the cold count back to 0) but not flash. Counts radio starts and paints
// in `runs` runs. A run that rests just wakes again.
static int radioStarts(int why, float lowV, float reboundV, float weakV, int runs,
                       int *paints = nullptr) {
  uint8_t rest = RESTING_NO, cnt = 0, run = RUN_WAKE;
  fresh();
  int starts = 0, p = 0;
  bool after = false;
  for (int i = 0; i < runs; i++) {
    volts = after ? lowV : reboundV;
    int g = guard(rest, cnt, false, run, false);
    if (g == RG_PAINT) p++;
    if (g != RG_GO) { after = false; continue; }
    starts++;                              // no data: the fetch is due at once
    if (volts < weakV) {                   // the radio takes it down
      rest = RESTING_NO; cnt = 0; run = runOf(why); after = true;
    } else after = false;
  }
  if (paints) *paints = p;
  return starts;
}

static void loops() {
  int whys[] = { ESP_RST_POWERON, ESP_RST_BROWNOUT, ESP_RST_TASK_WDT, ESP_RST_PANIC };
  char what[120];
  // Dec 19: low after each reset, above empty a wake later, too weak for Wi-Fi
  for (int why : whys) {
    int p = 0;
    int n = radioStarts(why, 3.29f, 3.40f, 3.60f, 100, &p);
    printf("  Dec 19 loop, resets as %s: %d radio starts, %d paints in 100 runs\n", RN[why], n, p);
    // the first run is a minute wake at 3.40 V with nothing up: one start,
    // then the reset rests and holds
    snprintf(what, sizeof what, "Dec 19 loop (%s resets): no radio once resting, one paint", RN[why]);
    check(n <= 1 && p == 1, what);
  }
  // Dec 18: a rest, then resets reading above empty (genesis, WIFI SEARCHING)
  for (int why : whys) {
    fresh();
    uint8_t rest = RESTING_NO, cnt = 0, run = RUN_WAKE;
    volts = 3.29f; guard(rest, cnt, false, run, false); guard(rest, cnt, false, run, false);
    int starts = 0, paints = 0;
    for (int i = 0; i < 100; i++) {
      rest = RESTING_NO; cnt = 0; run = runOf(why);           // a reset
      volts = 3.45f;
      int g = guard(rest, cnt, false, run, false);
      if (g == RG_GO) starts++;
      if (g == RG_PAINT) paints++;
    }
    snprintf(what, sizeof what, "Dec 18 loop (%s resets after a rest): no radio, no repaint", RN[why]);
    check(starts == 0 && paints == 0, what);
  }
  check(radioStarts(ESP_RST_POWERON, 3.90f, 3.90f, 3.60f, 10) == 10,
        "control: a healthy cell fetches as before");
}

// the call site: drawFaceBody() consults the check before anything is drawn
// or fetched, with the run's reset and flash's answer, and sleeps on every
// rest; the button path holds every rest at entry and at every step
static std::string bodyOf(const std::string &s, const char *sig) {
  size_t p = s.find(sig);
  if (p == std::string::npos) return "";
  size_t q = s.find("\n  }\n", p);
  return s.substr(p, q == std::string::npos ? std::string::npos : q - p);
}
static int count(const std::string &s, const char *x) {
  int n = 0;
  for (size_t p = s.find(x); p != std::string::npos; p = s.find(x, p + 1)) n++;
  return n;
}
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
  size_t end = s.find("});", call);
  std::string args = s.substr(call, end == std::string::npos ? 0 : end - call);
  check(args.find("restRun, restKept") != std::string::npos &&
        args.find("chargeState() != 0") != std::string::npos &&
        args.find("wakeV = cellNow(&f); wakeFresh = f; return wakeV;") != std::string::npos &&
        args.find("restGuard(resting, restLowWakes,") != std::string::npos &&
        args.find("TEMP_COLD") == std::string::npos &&
        args.find("return storeRest(v);") != std::string::npos,
        "source: the check is given the run, flash's answer, the charger, the wake's raw reading and the checked write");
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
                  "restKept=restRun==RUN_WAKE?(uint8_t)KEPT_NONE:loadRest();"
                  "if(restRun!=RUN_WAKE)batteryAfterReset();"
                  "if(restRun!=RUN_WAKE)diagResetWhy=(uint8_t)why;}floatwakeV=-1;boolwakeFresh=false;"
                  "constuint8_tdRun=restRun,dRest=resting,dLow=restLowWakes;intg=",
          "source: the run and flash's answer are read once per run, only after a reset "
          "(the diagnostics note it, diag_path_test.py)");
  } else check(false, "source: the once-per-run block is found before the check");
  check(count(s, "restRun = ") == 2 &&
        s.find("RTC_DATA_ATTR uint8_t restRun") == std::string::npos,
        "source: nothing else sets the run, and it lives in the run, not RTC memory");
  size_t paint = s.find("restingScreen();", call);
  size_t sleep = s.find("if (g != RG_GO) { restSleep(); return; }", call);
  size_t prefs2 = s.find("loadPrefs();", call);
  check(paint != std::string::npos && sleep != std::string::npos && paint < sleep &&
        sleep < prefs2 && s.find("justFull = true;", call) > prefs2,
        "source: a new rest paints once, and every rest sleeps before anything else");
  std::string rs = bodyOf(s, "  void restSleep() {");
  check(rs.find("esp_sleep_disable_wakeup_source(ESP_SLEEP_WAKEUP_ALL);") != std::string::npos &&
        rs.find("deepSleep();") != std::string::npos &&
        rs.find("display") == std::string::npos && rs.find("vibMotor") == std::string::npos,
        "source: restSleep() only clears the wake sources and calls Watchy's deepSleep()");
  // flash through the IDF calls, every status kept
  std::string lr = bodyOf(s, "  uint8_t loadRest() {");
  check(lr.find("nvs_open(\"btcchrono\", NVS_READONLY, &h);") != std::string::npos &&
        lr.find("nvs_get_u8(h, REST_KEY, &v);") != std::string::npos &&
        lr.find("keptFrom(true, g == ESP_ERR_NVS_NOT_FOUND, g == ESP_OK, v)") != std::string::npos &&
        lr.find("keptFrom(false,") != std::string::npos &&
        lr.find("Preferences") == std::string::npos && lr.find("getUChar") == std::string::npos,
        "source: loadRest() reads with status, and only NOT_FOUND on an open namespace is absent");
  std::string sr = bodyOf(s, "  bool storeRest(uint8_t v) {");
  check(sr.find("nvs_set_u8(h, REST_KEY, v);") != std::string::npos &&
        sr.find("if (e == ESP_OK) e = nvs_commit(h);") != std::string::npos &&
        sr.find("return e == ESP_OK;") != std::string::npos,
        "source: storeRest() is true only when set and commit both succeed");
  check(count(s, "(h, REST_KEY") == 2 && count(s, "\"rest1\"") == 0,
        "source: the key is read in loadRest() and written in storeRest() only");
  // the buttons: entry, after the first dispatch, and every fast-loop step
  std::string hb = bodyOf(s, "  void handleButtonPress() override {");
  size_t hold = hb.find("if (restStopsPress()) {");
  size_t firstAct = hb.find("wakeMin += catchUpWakeClock();");
  size_t before = hb.find("    if (restStopsPress()) return;\n    // fast loop");
  size_t loop = hb.find("while (!timeout) {");
  size_t step = hb.find("if (restStopsPress()) return;", loop);
  size_t next = hb.find("if (millis() - lastTimeout > 5000)", loop);
  check(hold != std::string::npos && firstAct != std::string::npos && hold < firstAct &&
        before != std::string::npos && before < loop && step != std::string::npos &&
        step < next,
        "source: a rest stops a press at entry, before the fast loop and at every step of it");
  check(hb.substr(0, hold).find("myConnectWiFi") == std::string::npos &&
        hb.substr(0, hold).find("openMenu") == std::string::npos &&
        hb.substr(0, hold).find("vibMotor") == std::string::npos,
        "source: before the hold, only the state check and ship mode");
  check(count(s, "resting = ") == 1, "source: only sanitizeState() writes resting outside rest_guard.h");
}

int main(int argc, char **argv) {
  if (API < 3) printf("  (built against an older rest_guard.h, API %d: adapter in use)\n", API);
  entry();
  resets();
  flashStates();
  charger();
  entryWrites();
  cold();
  buttons();
  loops();
  if (argc > 1) callSite(argv[1]);
  else check(false, "source: sketch path given");
  printf("rest_guard_test: %d checks, %d failed\n", checks, fails);
  return fails > 125 ? 125 : fails;       // not a signal-looking status
}
