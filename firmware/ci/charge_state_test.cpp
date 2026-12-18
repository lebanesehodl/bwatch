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

  // ---- the charging card: Voice's copy, word for word, per state ----
  {
    ChargeCard c;
    char buf[160];
    // all lines of a card in one string, "|" between them, for exact checks
    auto all = [&](const ChargeCard &k) {
      buf[0] = 0;
      for (int i = 0; i < k.nBig; i++) { strcat(buf, k.big[i]); strcat(buf, "|"); }
      strcat(buf, "/");
      for (int i = 0; i < k.nSmall; i++) { strcat(buf, k.small[i]); strcat(buf, "|"); }
      if (k.wifi) strcat(buf, "W");
      return (const char *)buf;
    };
    chargeCard(c, CS_UNKNOWN, false, false, 62, false, 62, 65, false);
    check(c.kind == CC_UNKNOWN && !strcmp(all(c),
          "USB POWER|FULL UNKNOWN|On USB 1h 05m|On battery: 62%|/Charge chip gives no signal|W"),
          "card, UNKNOWN: USB POWER / FULL UNKNOWN / On USB 1h 05m / On battery: 62%, the chip line, Wi-Fi");
    chargeCard(c, CS_UNKNOWN, false, false, -1, false, -1, 42, false);
    check(!strcmp(all(c), "USB POWER|FULL UNKNOWN|On USB 42 min|On battery: --%|/Charge chip gives no signal|W"),
          "card, UNKNOWN with no reading: On USB 42 min / On battery: --%");
    chargeCard(c, CS_UNKNOWN, true, false, 62, false, 62, 2, false);
    check(c.kind == CC_CHECKING && !strcmp(all(c), "CHARGER STOPPED|On USB 2 min|On battery: 62%|/confirming charge|W"),
          "card, LOW then HIGH unsettled: CHARGER STOPPED / On USB 2 min / On battery / confirming charge");
    chargeCard(c, CS_CHARGING, true, false, 58, true, 40, 42, false);
    check(c.kind == CC_CHARGING && !strcmp(all(c),
          "CHARGING|~58%|On USB 42 min|/Estimate, capped at 95%|Read on battery once unplugged|W"),
          "card, CHARGING: CHARGING / ~58% / On USB 42 min / the estimate lines, Wi-Fi");
    chargeCard(c, CS_CHARGING, true, false, 95, true, 40, 200, false);
    check(!strcmp(c.big[1], "~95%"), "card, CHARGING at the cap: ~95%, never 95% or 100%");
    chargeCard(c, CS_CHARGING, true, false, 100, true, 40, 200, false);
    check(!strcmp(c.big[1], "~95%"), "card, CHARGING: the cap holds even if handed more");
    chargeCard(c, CS_CHARGING, true, false, -1, false, -1, 5, false);
    check(!strcmp(all(c), "CHARGING|--%|On USB 5 min|/start level unknown|W"),
          "card, CHARGING with the start unknown: --% / start level unknown");
    chargeCard(c, CS_CHARGING, true, true, 100, false, 40, 130, false);
    check(c.kind == CC_TOPUP && !strcmp(all(c), "FULL|100%|On USB 2h 10m|/topping up|W"),
          "card, a top-up after FULL: FULL / 100% / topping up");
    chargeCard(c, CS_FULL, true, true, 100, false, 40, 130, false);
    check(c.kind == CC_FULL && !strcmp(all(c), "FULL|100%|On USB 2h 10m|/Charger reports finished|Opening DOCK...|"),
          "card, FULL: FULL / 100% / On USB 2h 10m / Charger reports finished / Opening DOCK..., no Wi-Fi line");
    chargeCard(c, CS_UNKNOWN, false, false, 62, false, 62, -1, true);
    check(!strcmp(c.big[2], "On USB") && c.nSmall == 2 && !strcmp(c.small[1], "TOO COLD TO CHARGE"),
          "card: no plug-in time, just On USB; cold adds the face's TOO COLD TO CHARGE");
    char u[CARD_BIG_MAX + 1];
    chargeCardUsbLine(u, 0);  bool d0 = !strcmp(u, "On USB 0 min");
    chargeCardUsbLine(u, 59); bool d59 = !strcmp(u, "On USB 59 min");
    chargeCardUsbLine(u, 60); bool d60 = !strcmp(u, "On USB 1h 00m");
    chargeCardUsbLine(u, 999L * 60 + 300); bool dcap = !strcmp(u, "On USB 999h 00m");
    check(d0 && d59 && d60 && dcap, "card: On USB 0 min, 59 min, 1h 00m, and the hours capped at 999");

    // every state and input: the rules that hold whatever the numbers
    bool fit = true, tildeOnlyCharging = true, fullOnlyFull = true, noRail = true,
         battLine = true, wifiRule = true, noIdle = true;
    for (int cs = 1; cs <= 3; cs++)
      for (int sn = 0; sn < 2; sn++)
        for (int ln = 0; ln < 2; ln++)
          for (int pct = -1; pct <= 100; pct += 7)
            for (int est = 0; est < 2; est++)
              for (long mins = -1; mins < 70000; mins = mins < 0 ? 0 : mins * 3 + 7)
                for (int cold = 0; cold < 2; cold++) {
                  if (cs == CS_FULL && !sn) continue;          // FULL implies LOW seen
                  if (ln && !sn) continue;                     // learned implies seen
                  chargeCard(c, cs, sn, ln, pct, est, pct, mins, cold);
                  for (int i = 0; i < c.nBig; i++) {
                    if (strlen(c.big[i]) > CARD_BIG_MAX) fit = false;
                    if (strchr(c.big[i], '~') && c.kind != CC_CHARGING) tildeOnlyCharging = false;
                    if (strstr(c.big[i], "100%") && c.kind != CC_FULL && c.kind != CC_TOPUP) fullOnlyFull = false;
                    if (strstr(c.big[i], "IDLE")) noIdle = false;
                  }
                  for (int i = 0; i < c.nSmall; i++) if (strlen(c.small[i]) > CARD_SMALL_MAX) fit = false;
                  bool hasBatt = false;
                  for (int i = 0; i < c.nBig; i++) if (!strncmp(c.big[i], "On battery: ", 12)) hasBatt = true;
                  if (hasBatt != (c.kind == CC_UNKNOWN || c.kind == CC_CHECKING)) battLine = false;
                  if (c.wifi != (c.kind != CC_FULL)) wifiRule = false;
                  // UNKNOWN never shows the figure it is handed as anything but
                  // the reading on battery: no ~, and nothing beyond that line
                  if ((c.kind == CC_UNKNOWN || c.kind == CC_CHECKING) && c.nBig > 4) noRail = false;
                }
    check(fit, "card: every big line fits 18 characters, every small line 33");
    check(tildeOnlyCharging, "card: a ~ only while the IC says charging");
    check(fullOnlyFull, "card: 100% only at FULL (or its top-up)");
    check(battLine, "card: the On battery line on UNKNOWN and CHECKING, and only there");
    check(wifiRule, "card: the Wi-Fi line everywhere but FULL (the dock runs realtime there)");
    check(noRail && noIdle, "card: nothing past the reading on battery for UNKNOWN; no IDLE anywhere");
    check(!strcmp(CARD_DOCK, "[OPEN DOCK]") && !strcmp(CARD_WIFI, "Live Wi-Fi may slow charging") &&
          strlen(CARD_WIFI) <= CARD_SMALL_MAX, "card: [OPEN DOCK] and the Wi-Fi line, word for word");
    check(chargeCardKind(CS_UNKNOWN, false, false) == CC_UNKNOWN && chargeCardKind(CS_UNKNOWN, true, false) == CC_CHECKING &&
          chargeCardKind(CS_CHARGING, true, false) == CC_CHARGING && chargeCardKind(CS_CHARGING, true, true) == CC_TOPUP &&
          chargeCardKind(CS_FULL, true, true) == CC_FULL, "card: the kind follows the IC and the plug-in's history");
  }

  printf("charge_state_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
