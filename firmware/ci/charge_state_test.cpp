// Host test for firmware/BitcoinChronograph/charge_state.h, run by build.sh
// before the sketch compiles:  c++ -I<sketch> charge_state_test.cpp
// On a Watchy V3 the cable is all the watch knows (GPIO21); GPIO10 is never
// read, so there is no charging and no full to claim.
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
  check(CS_CELL == 0, "the cell is 0: callers test chargeState() != 0 for the cable");
  check(CS_USB != CS_CELL, "the cable is its own state");
  // the corner tag: USB on the cable, never CHG
  check(!strcmp(chargeTag(CS_USB), "USB"), "tag: USB on the cable");
  check(!strcmp(chargeTag(CS_CELL), ""), "tag: nothing for the cell (the caller shows its own)");
  // About's line: the cable, honestly, and nothing about charging or full
  const char *u = chargeAboutLine(CS_USB);
  check(!strcmp(u, "USB  CABLE IN"), "About on the cable: USB  CABLE IN");
  check(strstr(u, "CHARG") == NULL && strstr(u, "FULL") == NULL && strstr(u, "CHECK") == NULL &&
        strstr(u, "UNKNOWN") == NULL, "About on the cable: no charging, full, checking or unknown claim");
  check(strlen(u) <= CHARGE_ABOUT_MAX, "About's cable line fits its 18 characters");
  check(strlen(u) + 3 <= CHARGE_ABOUT_MAX, "a one-digit case temperature (\" 9C\") still fits after it");
  check(strlen(u) + 4 <= CHARGE_ABOUT_MAX, "a two-digit one (\" 21C\") fits too");
  check(strlen(u) + 5 <= CHARGE_ABOUT_MAX, "and a two-digit frost (\" -15C\")");
  check(!strcmp(chargeAboutLine(CS_CELL), ""), "About: nothing from this header on the cell");
  printf("charge_state_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
