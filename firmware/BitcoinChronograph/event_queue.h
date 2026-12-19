// The event queue's bookkeeping: which card is next, which one a press
// clears, which ones replay, and what each kind draws and plays. Plain C++
// with no Arduino in it, so firmware/ci/build.sh tests it on the build machine
// (firmware/ci/event_queue_test.cpp) before the sketch compiles. The queue
// itself is evQueue in RTC memory, one bit per kind waiting to be seen.
//
// Sixteen bits since the price alerts (Dec 18). The first eight kinds took
// every bit of the old uint8_t, and a uint8_t anywhere on the way drops bit 8
// without a word: (uint8_t)~ev clears both price cards along with the one
// meant. Everything that holds a kind is an ev_t.
#pragma once
#include <stdint.h>

typedef uint16_t ev_t;

enum { EV_BLOCK = 1, EV_FEE = 2, EV_CONF = 4, EV_PAY = 8, EV_CURIO = 16,
       EV_RETG = 32, EV_HALV = 64, EV_AGE = 128,
       EV_PRICE = 256,      // TARGET: the price reached the one set
       EV_P24 = 512 };      // 24H: the day's change reached +/- X %
#define EV_ALL 0x03FF

static_assert(EV_ALL <= (ev_t)~(ev_t)0, "ev_t must hold every EV_ bit");

// the oldest kind waiting: the lowest bit
static inline ev_t evFirst(ev_t q) {
  for (ev_t b = 1; b; b = (ev_t)(b << 1)) if (q & b) return b;
  return 0;
}

// the card on the glass, if it is still waiting (0: nothing to acknowledge)
static inline ev_t evVisible(ev_t q, ev_t shown) {
  return (shown && (q & shown)) ? shown : 0;
}

// the queue once one kind has been seen
static inline ev_t evClear(ev_t q, ev_t ev) { return (ev_t)(q & (ev_t)~ev); }

// UP plays it again: the celebrations, which have an animation of their own
static inline bool evCanReplay(ev_t ev) {
  return ev == EV_RETG || ev == EV_HALV || ev == EV_CURIO;
}

// The card drawEventScreen() puts up for a kind. Each kind is named: a kind
// nobody gave a card gets CARD_NONE, never the last one in a list (the CONF
// card used to be whatever was left over).
enum { CARD_NONE = 0, CARD_BLOCK, CARD_FEE, CARD_CONF, CARD_PAY, CARD_CURIO,
       CARD_RETG, CARD_HALV, CARD_AGE, CARD_PRICE, CARD_P24 };
static inline int evCard(ev_t ev) {
  switch (ev) {
    case EV_BLOCK: return CARD_BLOCK;
    case EV_FEE:   return CARD_FEE;
    case EV_CONF:  return CARD_CONF;
    case EV_PAY:   return CARD_PAY;
    case EV_CURIO: return CARD_CURIO;
    case EV_RETG:  return CARD_RETG;
    case EV_HALV:  return CARD_HALV;
    case EV_AGE:   return CARD_AGE;
    case EV_PRICE: return CARD_PRICE;
    case EV_P24:   return CARD_P24;
    default:       return CARD_NONE;
  }
}

// The buzz fireEvent() plays, so the wrist knows which before the eyes do.
// SILENT: whoever saw it land has played its own (a payment, a celebration's
// animation). The price cards share one alarm pattern, long-short-long.
enum { EVB_SILENT = 0, EVB_LONG, EVB_TWO_SHORT, EVB_CONF_TICKS, EVB_PRICE };
static inline int evBuzz(ev_t ev) {
  switch (ev) {
    case EV_BLOCK: return EVB_LONG;
    case EV_FEE:   return EVB_TWO_SHORT;
    case EV_CONF:  return EVB_CONF_TICKS;
    case EV_PRICE:
    case EV_P24:   return EVB_PRICE;
    default:       return EVB_SILENT;
  }
}
