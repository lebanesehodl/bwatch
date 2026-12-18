// Host test for firmware/BitcoinChronograph/price_alarm.h, run by build.sh
// before the sketch compiles:
//   c++ -std=c++11 -I<sketch> price_alarm_test.cpp
// TARGET, STEP (in USD and in %) and 24H, each at its exact threshold, past
// it in one jump, both ways and the wrong way; the first price, prices that
// are not prices, the one-shot, the anchor and the latches; the two percent
// baselines side by side; one buzz per price; and STEP's settings in flash.
// Exit status: the number of failed checks.
#include <stdio.h>
#include <math.h>
#include <float.h>
#include "price_alarm.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

// the next float below / above v (prices arrive as floats: fxRate[])
static float below(float v) { return nextafterf(v, 0.0f); }
static float above(float v) { return nextafterf(v, FLT_MAX); }

static void testTarget() {
  uint32_t t;
  t = 105000; check(pxTargetStep(&t, PX_ABOVE, 105000.0f) && t == 0, "target: exact hit above");
  t = 95000;  check(pxTargetStep(&t, PX_BELOW, 95000.0f) && t == 0, "target: exact hit below");
  t = 105000; check(!pxTargetStep(&t, PX_ABOVE, below(105000.0f)) && t == 105000, "target: one float under, above");
  t = 95000;  check(!pxTargetStep(&t, PX_BELOW, above(95000.0f)) && t == 95000, "target: one float over, below");
  t = 105000; check(pxTargetStep(&t, PX_ABOVE, 118000.0f), "target: a fetch that jumps past, above");
  t = 95000;  check(pxTargetStep(&t, PX_BELOW, 81000.0f), "target: a fetch that jumps past, below");
  t = 105000; check(!pxTargetStep(&t, PX_ABOVE, 90000.0f), "target: the wrong way, above");
  t = 95000;  check(!pxTargetStep(&t, PX_BELOW, 99000.0f), "target: the wrong way, below");
  // one-shot: once rung it is off, and nothing after rings it
  t = 105000; pxTargetStep(&t, PX_ABOVE, 106000.0f);
  check(t == 0 && !pxTargetStep(&t, PX_ABOVE, 107000.0f), "target: rings once");
  t = 0;      check(!pxTargetStep(&t, PX_ABOVE, 1e9f), "target: off never rings");
  t = 105000; check(!pxTargetStep(&t, 0, 200000.0f) && t == 105000, "target: no direction never rings");
  // not prices
  const double bad[] = { 0.0, -105000.0, NAN, INFINITY, -INFINITY, 1e12 };
  for (double b : bad) {
    t = 95000; check(!pxTargetStep(&t, PX_BELOW, b) && t == 95000, "target: below, not a price");
    t = 1000;  check(!pxTargetStep(&t, PX_ABOVE, b) && t == 1000,  "target: above, not a price");
  }
  // the ends of the editor's range
  t = PX_TGT_MAX; check(pxTargetStep(&t, PX_ABOVE, 10000000.0f), "target: $10M exact");
  t = PX_TGT_MIN; check(pxTargetStep(&t, PX_BELOW, 1000.0f), "target: $1k exact");
}

static void testStepUsd() {
  float a = 0;
  check(pxStepMove(&a, 100000.0f, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f,
        "step $: the first price arms, no buzz");
  check(pxStepMove(&a, 101499.0f, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f, "step $: under the step");
  check(pxStepMove(&a, 101500.0f, PX_STEP_USD, 1500, 0) == 1 && a == 101500.0f, "step $: exact up, re-anchors");
  check(pxStepMove(&a, 100000.0f, PX_STEP_USD, 1500, 0) == -1 && a == 100000.0f, "step $: exact down, re-anchors");
  check(pxStepMove(&a, 106000.0f, PX_STEP_USD, 1500, 0) == 1 && a == 106000.0f,
        "step $: a jump of four steps is one buzz, anchored where it landed");
  check(pxStepMove(&a, 104501.0f, PX_STEP_USD, 1500, 0) == 0, "step $: from the new anchor, not the old");
  check(pxStepMove(&a, 104500.0f, PX_STEP_USD, 1500, 0) == -1, "step $: down from the new anchor");
  a = 100000.0f;
  check(pxStepMove(&a, 0.0f, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f, "step $: zero price ignored");
  check(pxStepMove(&a, NAN, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f, "step $: NaN ignored");
  check(pxStepMove(&a, INFINITY, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f, "step $: infinity ignored");
  check(pxStepMove(&a, -5.0f, PX_STEP_USD, 1500, 0) == 0 && a == 100000.0f, "step $: negative ignored");
  check(pxStepMove(&a, 200000.0f, PX_STEP_OFF, 1500, 10) == 0 && a == 100000.0f, "step: off");
  check(pxStepMove(&a, 200000.0f, 7, 1500, 10) == 0 && a == 100000.0f, "step: an unknown unit is off");
  check(pxStepMove(&a, 200000.0f, PX_STEP_USD, 0, 10) == 0, "step $: a zero step never buzzes");
  a = NAN;
  check(pxStepMove(&a, 97000.0f, PX_STEP_USD, 1500, 0) == 0 && a == 97000.0f, "step: a garbage anchor re-arms");
  a = -3.0f;
  check(pxStepMove(&a, 97000.0f, PX_STEP_USD, 1500, 0) == 0 && a == 97000.0f, "step: a negative anchor re-arms");
}

static void testStepPct() {
  float a = 0;
  check(pxStepMove(&a, 100000.0f, PX_STEP_PCT, 1500, 50) == 0 && a == 100000.0f, "step %: the first price arms");
  check(pxStepMove(&a, below(105000.0f), PX_STEP_PCT, 1500, 50) == 0, "step %: one float under +5.0 %");
  check(pxStepMove(&a, 105000.0f, PX_STEP_PCT, 1500, 50) == 1 && a == 105000.0f, "step %: exact +5.0 %, re-anchors");
  // the next 5 % is of the new anchor: 110,250, not 110,000
  check(pxStepMove(&a, 110000.0f, PX_STEP_PCT, 1500, 50) == 0, "step %: +4.76 % of the new anchor is not 5 %");
  check(pxStepMove(&a, 110250.0f, PX_STEP_PCT, 1500, 50) == 1 && a == 110250.0f, "step %: 110,250 is 5 % on");
  a = 100000.0f;
  check(pxStepMove(&a, above(95000.0f), PX_STEP_PCT, 1500, 50) == 0, "step %: one float over -5.0 %");
  check(pxStepMove(&a, 95000.0f, PX_STEP_PCT, 1500, 50) == -1 && a == 95000.0f, "step %: exact -5.0 %, re-anchors");
  a = 100000.0f;
  check(pxStepMove(&a, 88000.0f, PX_STEP_PCT, 1500, 50) == -1 && a == 88000.0f,
        "step %: a 12 % drop is one buzz, anchored where it landed");
  // under 1 %
  a = 100000.0f;
  check(pxStepMove(&a, 100099.0f, PX_STEP_PCT, 0, 1) == 0, "step %: 0.099 % is not 0.1 %");
  check(pxStepMove(&a, 100100.0f, PX_STEP_PCT, 0, 1) == 1, "step %: exact 0.1 %");
  a = 100000.0f;
  check(pxStepMove(&a, 100500.0f, PX_STEP_PCT, 0, 5) == 1, "step %: exact 0.5 %");
  a = 100000.0f;
  check(pxStepMove(&a, 102500.0f, PX_STEP_PCT, 0, 25) == 1, "step %: exact 2.5 %");
  // the unit is what was stored, never the size of the number: 25 as $25 and
  // 25 as 2.5 % disagree about a $100 move
  a = 100000.0f;
  check(pxStepMove(&a, 100100.0f, PX_STEP_USD, 25, 25) == 1, "unit: $25 buzzes at +$100");
  a = 100000.0f;
  check(pxStepMove(&a, 100100.0f, PX_STEP_PCT, 25, 25) == 0, "unit: 2.5 % does not buzz at +$100");
  check(pxStepMove(&a, 200000.0f, PX_STEP_PCT, 1500, 0) == 0, "step %: a zero percent never buzzes");
  // no precision lost at either end of the range: exact thresholds, and the
  // float either side, at $1k, $100k and $10M
  const float bases[] = { 1000.0f, 100000.0f, 10000000.0f };
  const uint16_t pcts[] = { 1, 5, 25, 50, 250 };
  for (float b : bases) for (uint16_t p : pcts) {
    float upT = (float)((double)b * (1000.0 + p) / 1000.0);   // exact in float
    float dnT = (float)((double)b * (1000.0 - p) / 1000.0);
    a = b; check(pxStepMove(&a, upT, PX_STEP_PCT, 0, p) == 1, "precision: exact up");
    a = b; check(pxStepMove(&a, below(upT), PX_STEP_PCT, 0, p) == 0, "precision: a float under up");
    a = b; check(pxStepMove(&a, dnT, PX_STEP_PCT, 0, p) == -1, "precision: exact down");
    a = b; check(pxStepMove(&a, above(dnT), PX_STEP_PCT, 0, p) == 0, "precision: a float over down");
  }
}

// a whole day: 24 rows, 23 hours first to last, fresh
static const bool DAY = true;

static void test24h() {
  // the candle checks
  check(px24Full(24, 1766000000L, 1766000000L - 23 * 3600), "24h full: 24 rows over 23 h");
  check(!px24Full(23, 1766000000L, 1766000000L - 22 * 3600), "24h full: 23 rows is not a day");
  check(!px24Full(10, 1766000000L, 1766000000L - 9 * 3600), "24h full: a short answer is not a day");
  check(!px24Full(24, 1766000000L, 1766000000L - 24 * 3600), "24h full: a gap in the rows");
  check(!px24Full(24, 1766000000L, 1766000000L - 22 * 3600), "24h full: rows closer than an hour");
  check(!px24Full(24, 0, 0), "24h full: no times");
  check(px24DayOk(true, 1000, 1000) && px24DayOk(true, 1000, 1090), "24h fresh: up to 90 min");
  check(!px24DayOk(true, 1000, 1091), "24h fresh: 91 min is stale");
  check(!px24DayOk(false, 1000, 1000), "24h fresh: not a whole day");
  check(!px24DayOk(true, 0, 5), "24h fresh: never fetched");
  check(!px24DayOk(true, 1000, 999), "24h fresh: a wake clock that went back");

  uint8_t s = 0;
  // the first reading only seeds
  check(px24Step(&s, 50, 101000.0, 100000.0, DAY) == 0 && s == PX24_SEEDED, "24h: first reading seeds");
  check(px24Step(&s, 50, below(105000.0f), 100000.0, DAY) == 0, "24h: a float under +5.0 %");
  check(px24Step(&s, 50, 105000.0, 100000.0, DAY) == 1 && (s & PX24_UP), "24h: exact +5.0 % rings up");
  // no repeat while it stays beyond, or anywhere above the re-arm line
  check(px24Step(&s, 50, 107000.0, 100000.0, DAY) == 0, "24h: no repeat at +7 %");
  check(px24Step(&s, 50, 105000.0, 100000.0, DAY) == 0, "24h: no repeat at +5 % again");
  check(px24Step(&s, 50, 103000.0, 100000.0, DAY) == 0, "24h: no repeat at +3 %");
  check(px24Step(&s, 50, 102500.0, 100000.0, DAY) == 0 && (s & PX24_UP), "24h: exactly +2.5 % stays latched");
  check(px24Step(&s, 50, 105000.0, 100000.0, DAY) == 0, "24h: still latched, so +5 % is quiet");
  check(px24Step(&s, 50, below(102500.0f), 100000.0, DAY) == 0 && !(s & PX24_UP), "24h: inside +2.5 % re-arms");
  check(px24Step(&s, 50, 105000.0, 100000.0, DAY) == 1, "24h: re-armed, +5 % rings again");
  // down, the mirror
  s = PX24_SEEDED;
  check(px24Step(&s, 50, above(95000.0f), 100000.0, DAY) == 0, "24h: a float over -5.0 %");
  check(px24Step(&s, 50, 95000.0, 100000.0, DAY) == -1 && (s & PX24_DOWN), "24h: exact -5.0 % rings down");
  check(px24Step(&s, 50, 93000.0, 100000.0, DAY) == 0, "24h: no repeat at -7 %");
  check(px24Step(&s, 50, 97500.0, 100000.0, DAY) == 0 && (s & PX24_DOWN), "24h: exactly -2.5 % stays latched");
  check(px24Step(&s, 50, above(97500.0f), 100000.0, DAY) == 0 && !(s & PX24_DOWN), "24h: inside -2.5 % re-arms");
  check(px24Step(&s, 50, 94000.0, 100000.0, DAY) == -1, "24h: re-armed, -6 % rings again");
  // the two directions are separate
  s = PX24_SEEDED | PX24_UP;
  check(px24Step(&s, 50, 94000.0, 100000.0, DAY) == -1 && (s & PX24_DOWN) && !(s & PX24_UP),
        "24h: +5 % then -6 % in one fetch: up re-arms, down rings");
  // a jump past it in one fetch
  s = PX24_SEEDED;
  check(px24Step(&s, 50, 112000.0, 100000.0, DAY) == 1, "24h: 0 to +12 % in one fetch rings once");
  // seeded beyond: already up 6 % when set does not ring, and needs re-arming
  s = 0;
  check(px24Step(&s, 50, 106000.0, 100000.0, DAY) == 0 && (s & PX24_UP), "24h: set while +6 %, seeds latched");
  check(px24Step(&s, 50, 107000.0, 100000.0, DAY) == 0, "24h: seeded latch is quiet");
  // under 1 %
  s = PX24_SEEDED;
  check(px24Step(&s, 5, 100499.0, 100000.0, DAY) == 0, "24h: 0.499 % is not 0.5 %");
  check(px24Step(&s, 5, 100500.0, 100000.0, DAY) == 1, "24h: exact 0.5 %");
  check(px24Step(&s, 5, 100250.0, 100000.0, DAY) == 0 && (s & PX24_UP), "24h: exactly +0.25 % stays latched");
  check(px24Step(&s, 5, 100249.0, 100000.0, DAY) == 0 && !(s & PX24_UP), "24h: inside +0.25 % re-arms");
  // missing or stale candles: nothing rings and the latches hold
  s = PX24_SEEDED;
  check(px24Step(&s, 50, 106000.0, 0.0, DAY) == 0 && s == PX24_SEEDED, "24h: no day-ago close");
  check(px24Step(&s, 50, 106000.0, NAN, DAY) == 0 && s == PX24_SEEDED, "24h: NaN day-ago close");
  check(px24Step(&s, 50, 106000.0, 100000.0, false) == 0 && s == PX24_SEEDED, "24h: stale or short candles");
  check(px24Step(&s, 50, 0.0, 100000.0, DAY) == 0 && s == PX24_SEEDED, "24h: no price");
  check(px24Step(&s, 50, INFINITY, 100000.0, DAY) == 0 && s == PX24_SEEDED, "24h: infinite price");
  check(px24Step(&s, 0, 106000.0, 100000.0, DAY) == 0 && s == PX24_SEEDED, "24h: off");
  s = 0;
  check(px24Step(&s, 50, 106000.0, 100000.0, false) == 0 && s == 0, "24h: bad candles do not seed");
  // a move during a gap still rings once, when the candles are back
  s = PX24_SEEDED;
  px24Step(&s, 50, 106000.0, 100000.0, false);
  check(px24Step(&s, 50, 106000.0, 100000.0, DAY) == 1, "24h: entered during a gap rings when data returns");
  // precision at the ends of the range
  const double bases[] = { 1000.0, 100000.0, 10000000.0 };
  const uint16_t pcts[] = { 1, 5, 50, 250 };
  for (double b : bases) for (uint16_t p : pcts) {
    float upT = (float)(b * (1000.0 + p) / 1000.0), dnT = (float)(b * (1000.0 - p) / 1000.0);
    s = PX24_SEEDED; check(px24Step(&s, p, upT, b, DAY) == 1, "24h precision: exact up");
    s = PX24_SEEDED; check(px24Step(&s, p, below(upT), b, DAY) == 0, "24h precision: a float under up");
    s = PX24_SEEDED; check(px24Step(&s, p, dnT, b, DAY) == -1, "24h precision: exact down");
    s = PX24_SEEDED; check(px24Step(&s, p, above(dnT), b, DAY) == 0, "24h precision: a float over down");
  }
}

// both percent alerts on, at 5 %, nothing else
static PxState bothAt5(float anchor) {
  PxState st;
  st.tgtUsd = 0; st.tgtDir = 0;
  st.p24Pct10 = 50; st.p24State = PX24_SEEDED;
  st.stepUnit = PX_STEP_PCT; st.stepUsd = PX_USD_DEF; st.stepPct10 = 50;
  st.anchor = anchor;
  return st;
}

// The two percent baselines disagree, and each is right about its own
// question (A's example, Dec 18): a STEP anchored at $80,000 rings 5 % at
// $84,000; at $100,000 against a day-ago close of $97,000 the day is +3.1 %.
// Through pxObserve, the way the sketch runs them: one price, both alerts.
static void testBaselines() {
  PxState st = bothAt5(80000.0f);
  PxResult r = pxObserve(&st, 84000.0, 83000.0, DAY);
  check(r.step == 1 && r.d24 == 0, "baselines: 84,000 is STEP +5 % from 80,000, only +1.2 % on the day");
  check(st.anchor == 84000.0f, "baselines: STEP re-anchored at 84,000");
  r = pxObserve(&st, 100000.0, 97000.0, DAY);
  check(r.step == 1 && r.d24 == 0, "baselines: 100,000 is STEP +19 %, the day only +3.1 %");
  // the other way: the day crosses 5 % while STEP is under it
  st = bothAt5(100000.0f);
  r = pxObserve(&st, 103000.0, 98000.0, DAY);
  check(r.step == 0 && r.d24 == 1, "baselines: 103,000 is STEP +3 %, the day +5.1 %");
  check(st.anchor == 100000.0f, "baselines: 24H ringing leaves STEP's anchor alone");
  check((st.p24State & PX24_UP) != 0, "baselines: and STEP leaves 24H's latch to 24H");
  // with no candles, STEP goes on and 24H waits
  st = bothAt5(100000.0f);
  r = pxObserve(&st, 106000.0, 100000.0, false);
  check(r.step == 1 && r.d24 == 0 && st.p24State == PX24_SEEDED, "baselines: no candles, only STEP");
}

// One buzz for one price, every alert's state kept.
static void testObserve() {
  PxState st = bothAt5(100000.0f);
  st.tgtUsd = 105000; st.tgtDir = PX_ABOVE;
  PxResult r = pxObserve(&st, 106000.0, 100000.0, DAY);
  check(r.target && r.targetAt == 105000 && r.targetDir == PX_ABOVE, "observe: TARGET rang, says what it was");
  check(r.d24 == 1 && r.step == 1, "observe: 24H and STEP moved on the same price");
  check(r.buzz == PX_BUZZ_ALARM, "observe: one buzz, the alarm's");
  check(st.tgtUsd == 0, "observe: TARGET is off");
  check(st.anchor == 106000.0f && (st.p24State & PX24_UP), "observe: STEP re-anchored, 24H latched");
  r = pxObserve(&st, 106000.0, 100000.0, DAY);
  check(!r.target && r.d24 == 0 && r.step == 0 && r.buzz == PX_BUZZ_NONE, "observe: the same price again is nothing");
  // STEP alone gets its own pattern
  st = bothAt5(100000.0f); st.p24Pct10 = 0;
  r = pxObserve(&st, 94000.0, 100000.0, DAY);
  check(r.step == -1 && r.buzz == PX_BUZZ_DOWN, "observe: STEP alone, down");
  // TARGET below with STEP up in one price: the alarm's buzz
  st = bothAt5(100000.0f); st.p24Pct10 = 0;
  st.tgtUsd = 120000; st.tgtDir = PX_BELOW;
  r = pxObserve(&st, 110000.0, 100000.0, DAY);
  check(r.target && r.step == 1 && r.buzz == PX_BUZZ_ALARM, "observe: TARGET below, STEP up: the alarm's");
  // a price that is not one changes nothing at all
  st = bothAt5(100000.0f); st.tgtUsd = 90000; st.tgtDir = PX_BELOW;
  r = pxObserve(&st, 0.0, 100000.0, DAY);
  check(!r.target && r.d24 == 0 && r.step == 0 && r.buzz == PX_BUZZ_NONE &&
        st.tgtUsd == 90000 && st.anchor == 100000.0f && st.p24State == PX24_SEEDED,
        "observe: no price, nothing moves");
}

static void testBuzz() {
  check(pxBuzzFor(true, 0, 0) == PX_BUZZ_ALARM, "buzz: TARGET");
  check(pxBuzzFor(false, 1, 0) == PX_BUZZ_ALARM && pxBuzzFor(false, -1, 0) == PX_BUZZ_ALARM, "buzz: 24H");
  check(pxBuzzFor(true, 1, 1) == PX_BUZZ_ALARM, "buzz: all three at once is one alarm buzz");
  check(pxBuzzFor(true, 0, -1) == PX_BUZZ_ALARM, "buzz: TARGET with a STEP is the alarm's");
  check(pxBuzzFor(false, 0, 1) == PX_BUZZ_UP, "buzz: STEP up");
  check(pxBuzzFor(false, 0, -1) == PX_BUZZ_DOWN, "buzz: STEP down");
  check(pxBuzzFor(false, 0, 0) == PX_BUZZ_NONE, "buzz: nothing");
}

static void testPrefs() {
  PxStepPrefs r;
  r = pxStepDecode(false, 0, 0, 0, 0);
  check(r.unit == PX_STEP_OFF && r.usd == PX_USD_DEF && r.pct10 == PX_PCT10_DEF, "prefs: old 0 is off");
  r = pxStepDecode(false, 0, 0, 0, 1000);
  check(r.unit == PX_STEP_USD && r.usd == 1000, "prefs: old $1000 stays $1000");
  r = pxStepDecode(false, 0, 0, 0, 5000);
  check(r.unit == PX_STEP_USD && r.usd == 5000, "prefs: old $5000 stays $5000");
  r = pxStepDecode(false, 0, 0, 0, 500);
  check(r.unit == PX_STEP_USD && r.usd == 500, "prefs: old $500 stays $500");
  r = pxStepDecode(true, PX_STEP_PCT, 1500, 25, 0);
  check(r.unit == PX_STEP_PCT && r.usd == 1500 && r.pct10 == 25, "prefs: % is read as %");
  r = pxStepDecode(true, PX_STEP_USD, 1500, 25, 0);
  check(r.unit == PX_STEP_USD && r.usd == 1500 && r.pct10 == 25, "prefs: $ is read as $, legacy 0 ignored");
  r = pxStepDecode(true, PX_STEP_OFF, 1500, 25, 1000);
  check(r.unit == PX_STEP_OFF && r.usd == 1500 && r.pct10 == 25, "prefs: off keeps both values, legacy ignored");
  r = pxStepDecode(true, 9, 1500, 25, 1000);
  check(r.unit == PX_STEP_OFF, "prefs: an unknown unit is off");
  r = pxStepDecode(true, PX_STEP_USD, 99, 0, 0);
  check(r.usd == PX_USD_DEF && r.pct10 == PX_PCT10_DEF, "prefs: out of range back to defaults (low)");
  r = pxStepDecode(true, PX_STEP_PCT, 50001, 251, 0);
  check(r.usd == PX_USD_DEF && r.pct10 == PX_PCT10_DEF, "prefs: out of range back to defaults (high)");
  r = pxStepDecode(true, PX_STEP_PCT, 100, 1, 0);
  check(r.usd == 100 && r.pct10 == 1, "prefs: the low ends are allowed");
  r = pxStepDecode(true, PX_STEP_PCT, 50000, 250, 0);
  check(r.usd == 50000 && r.pct10 == 250, "prefs: the high ends are allowed");
  check(pxStepLegacy(PX_STEP_USD, 1500) == 1500, "prefs: legacy key keeps a USD step");
  check(pxStepLegacy(PX_STEP_PCT, 1500) == 0, "prefs: legacy key says off for %");
  check(pxStepLegacy(PX_STEP_OFF, 1500) == 0, "prefs: legacy key says off for off");
  // round trip through the legacy key alone: an older image reads what it can
  r = pxStepDecode(false, 0, 0, 0, pxStepLegacy(PX_STEP_PCT, 1500));
  check(r.unit == PX_STEP_OFF, "prefs: % flashed back to an old image reads off");
}

int main() {
  testTarget();
  testStepUsd();
  testStepPct();
  test24h();
  testBaselines();
  testObserve();
  testBuzz();
  testPrefs();
  printf("price_alarm_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
