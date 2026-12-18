// Host test for firmware/BitcoinChronograph/charge_state.h, run by build.sh
// before the sketch compiles:  c++ -I<sketch> charge_state_test.cpp
// Every pin history a plug-in can have, and what each step may claim.
// Exit status: the number of failed checks.
#include <stdio.h>
#include <string.h>
#include "charge_state.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

int main() {
  bool seen;

  // no cable: on the cell, and the history is forgotten
  seen = true;
  check(chargeVerdict(false, false, seen, true) == CS_CELL && !seen, "unplugged: the cell, history cleared");
  seen = true;
  check(chargeVerdict(false, true, seen, false) == CS_CELL && !seen, "unplugged: a LOW pin means nothing off the cable");

  // a pin that never goes LOW (OP's unit): never full, never charging, however long
  seen = false;
  bool never = true;
  for (int m = 0; m < 600; m++)
    if (chargeVerdict(true, false, seen, m >= 3) != CS_UNKNOWN) never = false;
  check(never && !seen, "pin never LOW: 10 hours on the cable, UNKNOWN throughout");

  // a working charger: LOW while charging, then HIGH once done
  seen = false;
  check(chargeVerdict(true, false, seen, false) == CS_UNKNOWN, "plug-in before the IC starts: UNKNOWN, not charging");
  check(chargeVerdict(true, true, seen, false) == CS_CHARGING && seen, "the IC starts: CHARGING");
  bool charging = true;
  for (int m = 1; m < 40; m++) if (chargeVerdict(true, true, seen, true) != CS_CHARGING) charging = false;
  check(charging, "while LOW: CHARGING");
  check(chargeVerdict(true, false, seen, true) == CS_FULL, "LOW then HIGH, settled: FULL");
  check(chargeVerdict(true, false, seen, true) == CS_FULL, "and stays FULL while HIGH");
  check(chargeVerdict(true, true, seen, true) == CS_CHARGING, "a top-up after full: CHARGING again");

  // LOW then HIGH before the cable has settled: not yet a finish
  seen = false;
  chargeVerdict(true, true, seen, false);
  check(chargeVerdict(true, false, seen, false) == CS_UNKNOWN, "LOW then HIGH inside the settle: UNKNOWN");
  check(chargeVerdict(true, false, seen, true) == CS_FULL, "then settled, still HIGH: FULL");

  // unplug and replug: the last plug-in's charge does not count
  chargeVerdict(false, false, seen, false);
  check(!seen, "unplug forgets the charge seen");
  check(chargeVerdict(true, false, seen, true) == CS_UNKNOWN,
        "replug, the IC silent (a full cell above its recharge threshold): UNKNOWN, not FULL");

  // only a LOW raises the history
  seen = false;
  for (int m = 0; m < 10; m++) chargeVerdict(true, false, seen, m >= 3);
  check(!seen, "HIGH readings never raise the charge-seen flag");

  // what the watch says (Voice's copy): the corner tag and About's line
  check(!strcmp(chargeTag(CS_CHARGING), "CHG"), "tag: CHG while charging");
  check(!strcmp(chargeTag(CS_UNKNOWN), "USB") && !strcmp(chargeTag(CS_FULL), "USB"),
        "tag: USB for unknown, a stop being confirmed, and full");
  check(!strcmp(chargeAboutLine(CS_CHARGING, true), "USB  CHARGING"), "About: USB  CHARGING");
  check(!strcmp(chargeAboutLine(CS_FULL, true), "USB  FULL"), "About: USB  FULL");
  check(!strcmp(chargeAboutLine(CS_UNKNOWN, false), "USB  FULL UNKNOWN"), "About: never LOW, USB  FULL UNKNOWN");
  check(!strcmp(chargeAboutLine(CS_UNKNOWN, true), "USB  CHECKING"), "About: LOW then HIGH, unsettled, USB  CHECKING");
  bool fits = true, noIdle = true;
  for (int cs = 0; cs <= 3; cs++)
    for (int seen = 0; seen <= 1; seen++) {
      const char *u = chargeAboutLine(cs, seen != 0);
      if (strlen(u) > CHARGE_ABOUT_MAX) fits = false;
      if (strstr(u, "IDLE")) noIdle = false;
    }
  check(fits, "About: every line fits 18 characters");
  check(noIdle, "About: IDLE is gone");
  // the states as a plug-in runs through them, with the line each one gives
  seen = false;
  check(!strcmp(chargeAboutLine(chargeVerdict(true, false, seen, false), seen), "USB  FULL UNKNOWN"),
        "walk: plugged in, IC not started: FULL UNKNOWN");
  check(!strcmp(chargeAboutLine(chargeVerdict(true, true, seen, false), seen), "USB  CHARGING"),
        "walk: the IC starts: CHARGING");
  check(!strcmp(chargeAboutLine(chargeVerdict(true, false, seen, false), seen), "USB  CHECKING"),
        "walk: it stops inside the settle: CHECKING");
  check(!strcmp(chargeAboutLine(chargeVerdict(true, false, seen, true), seen), "USB  FULL"),
        "walk: settled and still stopped: FULL");
  chargeVerdict(false, false, seen, false);
  check(!strcmp(chargeAboutLine(chargeVerdict(true, false, seen, true), seen), "USB  FULL UNKNOWN"),
        "walk: replugged with the IC silent: FULL UNKNOWN again, not FULL");

  printf("charge_state_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
