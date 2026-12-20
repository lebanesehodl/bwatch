// offline_mode.h on the build machine: what flash means, who may start the
// radio, when a try ends OFFLINE, the corner tag, the estimate's day and the
// summary's notes. Run by build.sh before the sketch compiles.
#include "offline_mode.h"
#include <cstdio>
#include <cstring>

static int checks = 0, fails = 0;
static void check(bool ok, const char *what) {
  ++checks;
  if (!ok) { ++fails; std::printf("FAIL %s\n", what); }
}

int main() {
  // ---- flash: only a store nobody wrote, no key, or a 0 is online ----
  check(!offlineFrom(true, false, false, false, 0), "no namespace yet (fresh or wiped store): online");
  check(offlineFrom(false, false, false, false, 0), "open failed otherwise: held OFFLINE");
  check(!offlineFrom(false, true, true, false, 0), "opened, key never set: online");
  check(offlineFrom(false, true, false, false, 0), "opened, read failed: held OFFLINE");
  check(!offlineFrom(false, true, false, true, OFFLINE_NO), "stored 0: online");
  check(offlineFrom(false, true, false, true, OFFLINE_YES), "stored 1: OFFLINE");
  for (int v = 2; v < 256; v++) {
    char w[48]; std::snprintf(w, sizeof w, "stored %d (no meaning): held OFFLINE", v);
    check(offlineFrom(false, true, false, true, (uint8_t)v), w);
  }
  // the value read means nothing unless the read succeeded
  check(offlineFrom(false, true, false, false, OFFLINE_NO), "read failed with 0 in the buffer: held OFFLINE");

  // ---- the radio ----
  check(offlineRadioOk(false, false) && offlineRadioOk(false, true), "online: the radio may go");
  check(!offlineRadioOk(true, false), "OFFLINE: refused");
  check(offlineRadioOk(true, true), "OFFLINE, the one try: allowed");

  // ---- the try ----
  check(offlineHeard(true, false), "the price came: heard");
  check(offlineHeard(false, true), "a tip came, no price: heard");
  check(offlineHeard(true, true), "both: heard");
  check(!offlineHeard(false, false), "nothing (no network, a login page, the APIs down): still OFFLINE");

  // ---- the corner ----
  struct T { long age; const char *want; } tags[] = {
    {-1, "OFF"}, {-99, "OFF"}, {0, "OFF 0M"}, {59, "OFF 59M"}, {60, "OFF 1H"}, {119, "OFF 1H"},
    {360, "OFF 6H"}, {2879, "OFF 47H"}, {2880, "OFF 2D"}, {7 * 1440, "OFF 7D"},
    {99 * 1440, "OFF 99D"}, {500 * 1440L, "OFF 99D"}, {0x7fffffffL, "OFF 99D"},
  };
  for (const T &t : tags) {
    char o[10]; offlineTag(o, sizeof o, t.age);
    char w[64]; std::snprintf(w, sizeof w, "tag %ld -> %s (%s)", t.age, t.want, o);
    check(!std::strcmp(o, t.want), w);
  }
  { char o[10]; offlineTag(o, sizeof o, 99 * 1440L);   // the longest fits the slot
    check(std::strlen(o) <= 7, "the longest tag is 7 characters (the corner's slot)"); }

  // ---- the estimate's day ----
  check(!offlineEstShown(0, 0), "no block seen: no estimate");
  check(!offlineEstShown(10, -1), "no block (negative): no estimate");
  check(offlineEstShown(0, 930145), "just seen: shown (it is the block seen)");
  check(offlineEstShown(OFFLINE_EST_MAX_MIN - 1, 930145), "a minute short of a day: shown");
  check(!offlineEstShown(OFFLINE_EST_MAX_MIN, 930145), "exactly a day: none (the day itself stops it)");
  check(!offlineEstShown(OFFLINE_EST_MAX_MIN + 1, 930145), "a day and a minute: none");
  check(!offlineEstShown(7 * 1440, 930145), "a week: none");
  check(!offlineEstShown(-1, 930145), "a negative age: none");
  check(OFFLINE_EST_MAX_MIN == 1440, "the day is estHeight()'s cap, 1440 min");
  check((OFF_CU_WALLET & OFF_CU_TIP) == 0 && (OFF_CU_WALLET & OFF_CU_FEE) == 0 && (OFF_CU_TIP & OFF_CU_FEE) == 0 &&
        OFF_CU_ALL == (OFF_CU_WALLET | OFF_CU_TIP | OFF_CU_FEE), "the owed feeds are separate bits; ALL is the three");
  check(offlineFresh(0, OFF_CU_FEE) && offlineFresh(0, OFF_CU_TIP), "online (nothing owed): every feed fresh");
  check(!offlineFresh(OFF_CU_ALL, OFF_CU_FEE) && !offlineFresh(OFF_CU_ALL, OFF_CU_TIP), "after OFFLINE: fee and tip owed");
  check(offlineFresh(OFF_CU_TIP | OFF_CU_WALLET, OFF_CU_FEE) && !offlineFresh(OFF_CU_TIP | OFF_CU_WALLET, OFF_CU_TIP),
        "a fee answer frees the fee only, not the tip");

  { char o[24];
    offlineEstNote(o, sizeof o, 38, 6);  check(!std::strcmp(o, "(+38 BLK +/-6)"), "note: +38 +/-6");
    offlineEstNote(o, sizeof o, 0, 0);   check(!std::strcmp(o, "(+0 BLK)"), "note: nothing added yet");
    offlineEstNote(o, sizeof o, -3, 2);  check(!std::strcmp(o, "(+0 BLK)"), "note: never a minus");
    offlineEstNote(o, sizeof o, 999, 32); check(!std::strcmp(o, "(+999 BLK +/-32)"), "note: the widest fits");
  }

  // ---- EPOC and HALV, of the block seen ----
  check(offlinePct(930145, 2016) == (int)((930145 % 2016) * 100 / 2016), "EPOC of 930,145");
  check(offlinePct(2016L * 462 + 2015, 2016) == 99, "a block short of a retarget: 99, never 100");
  check(offlinePct(2016L * 462, 2016) == 0, "a retarget block: 0");
  check(offlinePct(840000 + 105000, 210000) == 50, "half an era: 50");
  check(offlinePct(0, 2016) == -1 && offlinePct(-5, 2016) == -1, "no block: -1");
  check(offlinePct(100, 0) == -1, "no period: -1");

  std::printf("offline_mode_test: %d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
