// Host test for firmware/BitcoinChronograph/event_queue.h, run by build.sh
// before the sketch compiles:
//   c++ -std=c++11 -I<sketch> event_queue_test.cpp
// The price alerts took bits 8 and 9 of a queue whose first eight were all
// used. These walk every kind through what the sketch does with it: next up
// (firstEvent), the card on the glass (visibleEvent), a press clearing it
// (dismissEvent), UP replaying it (canReplay), the card drawn and the buzz.
// Exit status: the number of failed checks.
#include <stdio.h>
#include "event_queue.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

static const ev_t KINDS[] = { EV_BLOCK, EV_FEE, EV_CONF, EV_PAY, EV_CURIO,
                              EV_RETG, EV_HALV, EV_AGE, EV_PRICE, EV_P24 };
static const int NK = sizeof(KINDS) / sizeof(KINDS[0]);

int main() {
  // the type holds them all, and fireEvent's |= keeps them
  ev_t q = 0;
  for (int i = 0; i < NK; i++) q |= KINDS[i];
  check(q == EV_ALL, "every kind fits in ev_t");
  check(EV_PRICE == 256 && EV_P24 == 512, "the price cards are bits 8 and 9");
  for (int i = 0; i < NK; i++)
    for (int j = 0; j < NK; j++)
      check(i == j || !(KINDS[i] & KINDS[j]), "one bit per kind");

  // next up: each kind alone, and lowest first
  for (int i = 0; i < NK; i++) check(evFirst(KINDS[i]) == KINDS[i], "evFirst: a kind alone");
  check(evFirst(0) == 0, "evFirst: empty");
  check(evFirst(EV_PRICE | EV_P24) == EV_PRICE, "evFirst: TARGET before 24H");
  check(evFirst(EV_AGE | EV_PRICE) == EV_AGE, "evFirst: bit 7 before bit 8");
  check(evFirst(EV_P24) == EV_P24, "evFirst: bit 9 alone");
  check(evFirst(EV_BLOCK | EV_P24) == EV_BLOCK, "evFirst: an alarm before 24H");

  // the card on the glass, if still waiting
  check(evVisible(EV_P24, EV_P24) == EV_P24, "evVisible: 24H on the glass");
  check(evVisible(EV_PRICE | EV_P24, EV_P24) == EV_P24, "evVisible: 24H over TARGET");
  check(evVisible(EV_PRICE, EV_P24) == 0, "evVisible: 24H already cleared");
  check(evVisible(EV_PRICE, 0) == 0, "evVisible: nothing on the glass");

  // a press clears that one kind, and only it: a uint8_t mask would also
  // clear bits 8 and 9
  check(evClear(EV_PRICE | EV_P24 | EV_BLOCK, EV_BLOCK) == (EV_PRICE | EV_P24),
        "evClear: BLOCK leaves both price cards");
  check(evClear(EV_PRICE | EV_P24 | EV_BLOCK, EV_P24) == (EV_PRICE | EV_BLOCK),
        "evClear: 24H leaves TARGET and BLOCK");
  check(evClear(EV_PRICE | EV_P24, EV_PRICE) == EV_P24, "evClear: TARGET leaves 24H");
  check(evClear(EV_ALL, EV_AGE) == (EV_ALL & ~EV_AGE), "evClear: bit 7 leaves 8 and 9");
  check(evClear(EV_P24, 0) == EV_P24, "evClear: nothing visible clears nothing");
  for (int i = 0; i < NK; i++)
    check(evClear(EV_ALL, KINDS[i]) == (ev_t)(EV_ALL ^ KINDS[i]), "evClear: each kind alone");

  // the whole queue, seen card by card, as showEvent then a press does it
  q = EV_P24 | EV_PRICE | EV_BLOCK | EV_AGE;
  const ev_t order[] = { EV_BLOCK, EV_AGE, EV_PRICE, EV_P24 };
  bool inOrder = true;
  for (int k = 0; k < 4; k++) {
    ev_t shown = evFirst(q);                    // showEvent: the card goes up
    if (shown != order[k]) inOrder = false;
    q = evClear(q, evVisible(q, shown));        // eventPress: OK
  }
  check(inOrder && q == 0, "queue walk: BLOCK, AGE, TARGET, 24H, then empty");

  // UP replays only the celebrations: on a price card UP is OK
  check(!evCanReplay(EV_PRICE) && !evCanReplay(EV_P24), "replay: not the price cards");
  check(evCanReplay(EV_RETG) && evCanReplay(EV_HALV) && evCanReplay(EV_CURIO), "replay: the celebrations");
  check(!evCanReplay(EV_BLOCK) && !evCanReplay(EV_FEE) && !evCanReplay(EV_CONF) &&
        !evCanReplay(EV_PAY) && !evCanReplay(EV_AGE), "replay: not the alarms, PAY or ages");

  // every kind its own card; CONF only for EV_CONF; anything else, none
  const int cards[] = { CARD_BLOCK, CARD_FEE, CARD_CONF, CARD_PAY, CARD_CURIO,
                        CARD_RETG, CARD_HALV, CARD_AGE, CARD_PRICE, CARD_P24 };
  for (int i = 0; i < NK; i++) check(evCard(KINDS[i]) == cards[i], "evCard: each kind its card");
  check(evCard(EV_PRICE) != CARD_CONF && evCard(EV_P24) != CARD_CONF, "evCard: price cards are not CONF");
  check(evCard(1024) == CARD_NONE && evCard(0) == CARD_NONE, "evCard: an unknown kind draws no card");
  check(evCard(EV_PRICE | EV_P24) == CARD_NONE, "evCard: two kinds at once is not a kind");
  int confs = 0;
  for (ev_t b = 1; b; b = (ev_t)(b << 1)) if (evCard(b) == CARD_CONF) confs++;
  check(confs == 1, "evCard: CONF from exactly one bit");

  // the buzz: the price cards share the alarm pattern, the rest as before
  check(evBuzz(EV_PRICE) == EVB_PRICE && evBuzz(EV_P24) == EVB_PRICE, "evBuzz: price cards");
  check(evBuzz(EV_BLOCK) == EVB_LONG, "evBuzz: block, one long");
  check(evBuzz(EV_FEE) == EVB_TWO_SHORT, "evBuzz: fee, two short");
  check(evBuzz(EV_CONF) == EVB_CONF_TICKS, "evBuzz: confirmations, ticks");
  check(evBuzz(EV_PAY) == EVB_SILENT && evBuzz(EV_CURIO) == EVB_SILENT &&
        evBuzz(EV_RETG) == EVB_SILENT && evBuzz(EV_HALV) == EVB_SILENT &&
        evBuzz(EV_AGE) == EVB_SILENT, "evBuzz: the silent ones");
  check(evBuzz(1024) == EVB_SILENT, "evBuzz: an unknown kind is silent, not CONF ticks");

  printf("event_queue_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
