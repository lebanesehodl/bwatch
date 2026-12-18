// The price alerts (Dec 18): what each one decides from a price. Plain C++
// with no Arduino in it, so firmware/ci/build.sh tests it on the build machine
// (firmware/ci/price_alarm_test.cpp) before the sketch compiles. The sketch
// keeps the state in RTC memory and flash, and passes it in.
//
// Three alerts, in Alarms > Price, all on the USD price:
//   TARGET  a price, ABOVE or BELOW. Rings once, at the first fresh price at
//           or past it, then turns itself off.
//   24H     the rolling day change, PRC's 24H %: the price now against the
//           close nearest 24 h back. Rings on entering +X % or -X %; that direction
//           re-arms once the change is back inside half of X.
//   STEP    a move of $N or X % since the last STEP buzz (the anchor). Buzzes
//           and re-anchors at the price that moved it, so it repeats.
// Every input is a fresh USD price: the sketch never passes one kept from an
// older answer, nor the display currency. Percentages are whole tenths
// (25 = 2.5 %) and are compared by cross-multiplying in double, so an exact
// 5.0 % is 5.0 %, not a float's 4.9999.
#pragma once
#include <stdint.h>

enum { PX_ABOVE = 1, PX_BELOW = 2 };
enum { PX_STEP_OFF = 0, PX_STEP_USD = 1, PX_STEP_PCT = 2 };

#define PX_TGT_MIN        1000UL       // TARGET, whole USD
#define PX_TGT_MAX    10000000UL
#define PX_USD_MIN         100         // STEP in USD
#define PX_USD_MAX       50000
#define PX_USD_DEF        1000         // what the watch always buzzed at
#define PX_PCT10_MIN         1         // 0.1 %, for 24H and STEP in %
#define PX_PCT10_MAX       250         // 25.0 %
#define PX_PCT10_DEF        10         // 1.0 %
#define PX24_FRESH_MIN      45         // candles older than this: no 24H.
                                       // With the day-ago close chosen
                                       // within 30 min of 24 h back, the
                                       // baseline is within 75 min of 24 h
                                       // before the price it meets. The
                                       // dock refreshes candles at <= 45 min

// 24H latch bits (px24State)
#define PX24_UP     0x01               // rang on the way up, not re-armed yet
#define PX24_DOWN   0x02
#define PX24_SEEDED 0x80               // a reading has set the latches

// A price an alert may act on: above zero and below a trillion. NaN fails
// both comparisons, and infinity the second.
static inline bool pxUsable(double usd) { return usd > 0 && usd < 1e12; }

// TARGET: true when this price rings it. Then it is off (*target = 0): it
// rings once. Off (0), no direction, or no usable price: nothing.
static inline bool pxTargetStep(uint32_t *target, uint8_t dir, double usd) {
  if (*target == 0 || !pxUsable(usd)) return false;
  bool hit = (dir == PX_ABOVE) ? usd >= (double)*target
           : (dir == PX_BELOW) ? usd <= (double)*target
           : false;
  if (hit) *target = 0;
  return hit;
}

// STEP: +1 a move up, -1 down, 0 none. On a move the anchor becomes this
// price. No anchor yet (0, or garbage): this price becomes it, without a buzz.
// The unit is explicit: never guessed from the size of a number.
static inline int pxStepMove(float *anchor, double usd, uint8_t unit,
                             uint16_t usdStep, uint16_t pct10) {
  if (unit != PX_STEP_USD && unit != PX_STEP_PCT) return 0;
  if (!pxUsable(usd)) return 0;
  if (!pxUsable(*anchor)) { *anchor = (float)usd; return 0; }   // arm only
  double a = *anchor, up = usd - a;
  int dir = 0;
  if (unit == PX_STEP_USD) {
    if (usdStep == 0) return 0;
    if (up >= usdStep) dir = 1;
    else if (-up >= usdStep) dir = -1;
  } else {
    if (pct10 == 0) return 0;
    double x = (double)pct10 * a;                // X % of the anchor, x1000
    if (up * 1000.0 >= x) dir = 1;
    else if (-up * 1000.0 >= x) dir = -1;
  }
  if (dir) *anchor = (float)usd;
  return dir;
}

// 24H's day-ago close is good enough to ring on: the last accepted candle
// answer gave one (full: price_input.h's pxDayAgoClose found the close
// nearest 24 h back), and that answer is at most PX24_FRESH_MIN minutes old
// on the wake clock (candleWake is stamped only when an answer is accepted).
static inline bool px24DayOk(bool full, uint32_t candleWake, uint32_t wakeMin) {
  return full && candleWake != 0 && wakeMin >= candleWake &&
         wakeMin - candleWake <= PX24_FRESH_MIN;
}

// 24H: +1 it entered +X %, -1 it entered -X %, 0 nothing. Each direction
// rings once, and re-arms only when the change is back inside half of X
// (a 5 % rise re-arms below +2.5 %). The first reading after it is set (or
// after RTC memory was reset) only sets the latches: "already up 6 % when
// set" is not news. A reading that cannot be trusted (dayOk false, no price,
// no day-ago close) leaves the latches as they were, so a move that happened
// while the candles were missing still rings, once, when they are back.
static inline int px24Step(uint8_t *state, uint16_t pct10, double usd,
                           double dayAgo, bool dayOk) {
  if (pct10 == 0 || !dayOk || !pxUsable(usd) || !pxUsable(dayAgo)) return 0;
  double up = usd - dayAgo, x = (double)pct10 * dayAgo;
  bool beyondUp   =  up * 1000.0 >= x;          // >= +X %
  bool beyondDown = -up * 1000.0 >= x;          // <= -X %
  bool insideUp   =  up * 2000.0 <  x;          // below +X/2 %
  bool insideDown = -up * 2000.0 <  x;          // above -X/2 %
  uint8_t s = *state;
  if (!(s & PX24_SEEDED)) {
    *state = (uint8_t)(PX24_SEEDED | (beyondUp ? PX24_UP : 0) |
                       (beyondDown ? PX24_DOWN : 0));
    return 0;
  }
  int fired = 0;
  if (s & PX24_UP) { if (insideUp) s &= (uint8_t)~PX24_UP; }
  else if (beyondUp) { s |= PX24_UP; fired = 1; }
  if (s & PX24_DOWN) { if (insideDown) s &= (uint8_t)~PX24_DOWN; }
  else if (beyondDown) { s |= PX24_DOWN; fired = -1; }
  *state = s;
  return fired;
}

// STEP's settings from flash. hasUnit: the key "hPrU" is there. Before it,
// the watch kept only "hPrc", a USD step where 0 meant off: that is the one
// place the unit is worked out, from what the old firmware could have meant.
struct PxStepPrefs { uint8_t unit; uint16_t usd; uint16_t pct10; };
static inline PxStepPrefs pxStepDecode(bool hasUnit, uint8_t unit, uint16_t usd,
                                       uint16_t pct10, uint16_t legacy) {
  PxStepPrefs r;
  if (!hasUnit) {
    r.unit  = (uint8_t)(legacy ? PX_STEP_USD : PX_STEP_OFF);
    r.usd   = legacy ? legacy : PX_USD_DEF;
    r.pct10 = PX_PCT10_DEF;
  } else {
    r.unit  = unit <= PX_STEP_PCT ? unit : (uint8_t)PX_STEP_OFF;
    r.usd   = usd;
    r.pct10 = pct10;
  }
  if (r.usd < PX_USD_MIN || r.usd > PX_USD_MAX) r.usd = PX_USD_DEF;
  if (r.pct10 < PX_PCT10_MIN || r.pct10 > PX_PCT10_MAX) r.pct10 = PX_PCT10_DEF;
  return r;
}

// What "hPrc" holds for an older image flashed back: the USD step when that
// is the unit, else 0 (off), never a dollar step nobody chose.
static inline uint16_t pxStepLegacy(uint8_t unit, uint16_t usd) {
  return unit == PX_STEP_USD ? usd : 0;
}

// At most one buzz for one price: the order they get it in.
enum { PX_BUZZ_NONE = 0, PX_BUZZ_ALARM = 1, PX_BUZZ_UP = 2, PX_BUZZ_DOWN = 3 };
static inline int pxBuzzFor(bool target, int d24, int step) {
  if (target || d24) return PX_BUZZ_ALARM;
  if (step > 0) return PX_BUZZ_UP;
  if (step < 0) return PX_BUZZ_DOWN;
  return PX_BUZZ_NONE;
}

// All three alerts, from one fresh price. The sketch's priceObserved() copies
// its RTC state in, calls this, copies it back, and does what it says: the
// cards, the flash write for TARGET, the one buzz. Every alert keeps its own
// state even when another one has the buzz (a STEP that lands with TARGET
// still re-anchors). Each has its own baseline: 24H the day-ago close, STEP
// its anchor, TARGET the price set.
struct PxState {
  uint32_t tgtUsd;  uint8_t tgtDir;                    // TARGET (0: off)
  uint16_t p24Pct10; uint8_t p24State;                 // 24H (0: off)
  uint8_t  stepUnit; uint16_t stepUsd, stepPct10; float anchor;   // STEP
};
struct PxResult {
  bool target; uint32_t targetAt; uint8_t targetDir;   // what TARGET was
  int d24, step, buzz;
};
static inline PxResult pxObserve(PxState *st, double usd, double dayAgo, bool dayOk) {
  PxResult r;
  r.targetAt  = st->tgtUsd;
  r.targetDir = st->tgtDir;
  r.target = pxTargetStep(&st->tgtUsd, st->tgtDir, usd);
  r.d24    = px24Step(&st->p24State, st->p24Pct10, usd, dayAgo, dayOk);
  r.step   = pxStepMove(&st->anchor, usd, st->stepUnit, st->stepUsd, st->stepPct10);
  r.buzz   = pxBuzzFor(r.target, r.d24, r.step);
  return r;
}
