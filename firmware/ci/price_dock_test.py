#!/usr/bin/env python3
"""The price's age and the status tag, with the dock's light polls, on the host.

Taken out of BitcoinChronograph.ino unchanged: dockPriceMin and
dockPricePoll(), staleMinutes() and heightStaleMinutes(), the dock loop's
full-fetch block (its scheduler, verbatim) and the status row's tag chain.
fetchAll() and fetchPrice() are scripted stand-ins: each minute either
answers or does not.

What it holds (Lead's rulings, Dec 19):
  - the dock's full fetch fires at exactly the same minutes, and leaves the
    same lastFetchMin, failCount and nextTryWake, whether the light polls
    succeed or fail: a light price never moves the full schedule;
  - docked, the price's age is the newest of the two stamps; after the
    unplug it is the last full fetch's again, which can only overstate it,
    until the next full fetch;
  - a cold dock (no price yet) gets one from a light poll (haveData);
  - the tag: HGT, MEM, SUP and HLV keep their height's age (NO DATA with no
    height); FEE and WAL show no age at all, a blank slot whatever the
    price and the height (no clock the watch keeps measures fees or the
    balance, and none is borrowed), never NO PRICE or NO DATA; MKT and BSK
    their own fiatTag() first; PRC, SAT and CAP say NO DATA when nothing
    came, NO PRICE when chain data came but no price; CAP with a price but
    no fetched height says NO DATA, and with both takes the older age;
    SCAN, PRTL, TRVL, FTCH, DOCK, HOT and the charge tags still outrank
    all of it, on FEE and WAL too;
  - OFFLINE (offline_mode.h): OFF and the age of what the face shows, by
    the same rules (FEE, WAL, MKT and BSK: OFF alone; OFF alone with
    nothing seen); HGT, its summary, the older of the height and the price;
    in days past two; above PRTL, FTCH, DOCK and HOT, below SCAN and TRVL;
    on the cable the charger's tag (CHG/USB) instead, as it outranks OLD.

usage: price_dock_test.py <sketch.ino> <sketch dir> <work dir>
"""
import os
import re
import subprocess
import sys

ino, sketch, work = sys.argv[1:4]
cxx = os.environ.get("CXX", "c++")
src = open(ino).read()
code = "\n".join(re.sub(r"//.*$", "", l) for l in src.split("\n"))
fails = []


def static(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def extract(start, end):
    a = src.index(start)
    return src[a:src.index(end, a)].rstrip()


# ---- from the source ----
static(re.search(r"inDocked = true;\s*dockPriceMin = 0;", code) is not None,
       "source: dock entry clears dockPriceMin")
static(re.search(r"inDocked = false;\s*dockPriceMin = 0;", code) is not None,
       "source: dock exit clears dockPriceMin")
static(not re.search(r"RTC_DATA_ATTR[^\n]*dockPriceMin", code),
       "source: dockPriceMin is not RTC state")
writers = [l for l in code.split("\n") if re.search(r"\bdockPriceMin\s*=(?!=)", l)]
static(len(writers) == 4, "source: dockPriceMin written only at its declaration, entry, exit and the poll (%d)"
       % len(writers))
sched = [l for l in code.split("\n") if "lastFetchMin" in l and re.search(r"\blastFetchMin\s*=(?!=)", l)]
static(len(sched) == 4, "source: lastFetchMin written only at its declaration, the two full-fetch successes and the reset (%d)"
       % len(sched))
pv = code[code.index("  void buildValue(char *big) {"):]
pv = pv[:pv.index("\n  }\n")]
live = pv[pv.rindex("      case M_PRICE:"):]
static(re.search(r"case M_PRICE:\s*if \(btcPrice <= 0\) \{ strcpy\(big, \"----\"\); break; \}", live) is not None,
       "source: PRC with no price says ----, not 0")
static(re.search(r"case M_MCAP:\s*if \(btcMcapB <= 0\) \{ strcpy\(big, \"----\"\); break; \}", live) is not None,
       "source: CAP with no price says ----, not 0.0")
static("\"DEMO\"" not in code, "source: no DEMO tag left")

poll = extract("  uint32_t dockPriceMin = 0;", "\n  // ---------------- ")
poll = poll[:poll.index("\n  }\n", poll.index("bool dockPricePoll()")) + 4]
stale = extract("  long staleMinutes() {", "\n  // the timechain keeps ticking")
full = extract("      if (!dockNetDown &&\n          (forceFetch || wakeMin - lastFetchMin >= FETCH_EVERY_MIN)",
               "\n      if (checkAlarms())")
tag = extract("    char tag[10];", "\n    display.setCursor(188 - (int)strlen(tag) * 6, 3);")
fi = "\n".join([extract("  static float fiChg(float now, float base) {", "\n  static float fiInBtc("),
                extract("  static float fiInBtc(float usd, float btcUsd) {", "\n  // a 10-year bond"),
                extract("  static void fiPct(char *o, size_t n, float v, bool sign) {", "\n  }\n") + "\n  }"])
mk = code[code.index("  void drawFiatMarkets() {"):]
mk = mk[:mk.index("\n  }\n")]
bk = code[code.index("  void drawFiatBasket() {"):]
bk = bk[:bk.index("\n  }\n")]
st = code[code.index("  void fiStairs("):]
st = st[:st.index("\n  }\n")]
fb = code[code.index("  void fiBox("):]
fb = fb[:fb.index("\n  }\n")]
static(mk.count("if (btc > 0) snprintf(val") == 3 and "if (btc > 0) {" in bk,
       "source: MKT and BSK print their BTC/SAT box values only with a price")
static("if (val[0]) printCellValue" in fb, "source: an empty box value prints nothing")
static("v[4] = btc > 0 ? fiBsk[i] / btc : 0;" in bk and "if (v[k] <= 0) continue;" in st,
       "source: BSK's stairs skip today's bar without a price")
static(re.search(r"bp\[3\] = \{fiChg\(btc,", mk) is not None and "fiPct(c, 10, b[k], true);" in mk,
       "source: MKT's BEAT and IN BTC rows come from fiChg(btc, ...), -- when it is NAN")

cpp = r'''
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <vector>
#include "charge_state.h"
#include "offline_mode.h"
#include "battery_gauge.h"
#define FETCH_EVERY_MIN 15
#define NUM_CUR 20
enum { PXP_NONE = 0, PXP_COINBASE = 1, PXP_BITPAY = 2 };
enum { M_HGHT, M_MEMP, M_PRICE, M_SATS, M_MCAP, M_FEES, M_SUPL, M_HALV,
       M_WALT, M_FMKT, M_FBSK, M_JOE, NUM_MODES };
enum { TEMP_OK = 0, TEMP_HOT = 1, TEMP_COLD = 2 };   // case_temp.h
struct SerialStub { void println(const char *) {} } Serial;
uint32_t wakeMin = 0, lastFetchMin = 0, lastHeightWake = 0, failCount = 0, nextTryWake = 0;
bool forceFetch = false, dockNetDown = false, inDocked = false, haveData = false;
bool walletScanArmed = false, captivePortal = false, travelActive = false, fetchPending = false;
int dispMode = M_PRICE, tempMode = TEMP_OK, chargeNow = 0;
long blockHeight = 0;
// A positive model must not substitute for an actually fetched height in
// CAP's availability gate. The production tag must use blockHeight itself.
long estHeight() { return blockHeight + 42; }
float fxRate[NUM_CUR] = {};
int chargeState() { return chargeNow; }
bool lowNow = false;                               // LOW (battery_gauge.h), on the cell only
bool battLowNow() { return chargeNow == 0 && lowNow; }
bool offlineNow = false;
bool offline() { return offlineNow; }
#include <cmath>
using std::isnan;                                  // the sketch's math, as Arduino gives it
''' + fi + r'''

long staleAfter() { return 20; }
void fiatTag(char *t, size_t) { strcpy(t, "FIAT"); }
// scripted: what this minute's requests do
bool fullAnswers = false, lightAnswers = false;
std::vector<uint32_t> fullAt;
bool fetchAll() { fullAt.push_back(wakeMin); if (fullAnswers) haveData = true; return fullAnswers; }
void markMoments() {}
bool offGapNow = false; void checkAges(bool) {}   // OFFLINE's gap (offline_path_test)
int fetchPrice(float *u) { *u = lightAnswers ? 100000 : 0; return lightAnswers ? PXP_COINBASE : PXP_NONE; }
int observed = 0;
void priceObserved(float, bool) { ++observed; }
void applyCurrency() {}
''' + poll + "\n" + stale + r'''
void fullBlock() {
  bool redraw = false;
''' + full + r'''
  (void)redraw;
}
const char *tagNow() {
  static char tag[10];
''' + tag[len("    char tag[10];"):] + r'''
  return tag;
}

static int checks = 0, fails = 0;
static void check(bool ok, const char *label) {
  ++checks; if (!ok) ++fails;
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", label);
}

struct Snap { uint32_t last, fail, next; bool force; };
// A dock session from wakeMin = from for `mins` minutes: each minute the
// light poll (a realtime dock polls every 60 s), then the full block, as the
// loop orders them. full(m): does the full fetch answer at minute m.
template <class F>
static std::vector<Snap> dock(uint32_t from, int mins, bool light, F full, std::vector<long> *ages) {
  wakeMin = from; inDocked = true; dockPriceMin = 0; fullAt.clear();
  std::vector<Snap> s;
  for (int k = 0; k < mins; ++k) {
    ++wakeMin;
    lightAnswers = light;
    dockPricePoll();
    fullAnswers = full(wakeMin);
    fullBlock();
    s.push_back({lastFetchMin, failCount, nextTryWake, forceFetch});
    if (ages) ages->push_back(staleMinutes());
  }
  return s;
}
static void state(uint32_t last, bool have) {
  lastFetchMin = last; haveData = have; failCount = 0; nextTryWake = 0; forceFetch = false;
}
static bool same(const std::vector<Snap> &a, const std::vector<Snap> &b) {
  if (a.size() != b.size()) return false;
  for (size_t i = 0; i < a.size(); i++)
    if (a[i].last != b[i].last || a[i].fail != b[i].fail || a[i].next != b[i].next || a[i].force != b[i].force)
      return false;
  return true;
}

int main() {
  // ---- the full schedule does not see the light polls ----
  auto healthy = [](uint32_t) { return true; };
  auto flaky = [](uint32_t m) { return m % 7 != 3 && m % 11 != 5; };
  auto down = [](uint32_t) { return false; };
  struct Sc { const char *label; uint32_t from, last; bool have; int which; };
  Sc sc[] = {{"healthy dock", 1000, 995, true, 0}, {"flaky full fetches", 1000, 990, true, 1},
             {"full fetches all failing", 1000, 980, true, 2}, {"cold dock (no price yet)", 3, 0, false, 0},
             {"cold dock, full fetches failing", 30, 0, false, 2}};
  for (const Sc &c : sc) {
    for (int force = 0; force < 2; ++force) {
      auto f = [&](uint32_t m) { return c.which == 0 ? healthy(m) : c.which == 1 ? flaky(m) : down(m); };
      state(c.last, c.have); forceFetch = force;
      std::vector<Snap> base = dock(c.from, 120, false, f, nullptr);
      std::vector<uint32_t> baseAt = fullAt;
      state(c.last, c.have); forceFetch = force;
      std::vector<Snap> lit = dock(c.from, 120, true, f, nullptr);
      char l[160];
      snprintf(l, sizeof l, "schedule, %s%s: full fetches at the same minutes (%zu), same stamps and backoff",
               c.label, force ? ", forced" : "", fullAt.size());
      check(baseAt == fullAt && same(base, lit) && !fullAt.empty(), l);
    }
  }

  // ---- docked: the newest stamp; unplugged: the last full fetch's ----
  {
    std::vector<long> ages;
    state(0, false); blockHeight = 900000; lastHeightWake = 3;
    observed = 0;
    dock(3, 10, true, down, &ages);                 // cold, full fetches failing
    long worst = 0; for (long a : ages) if (a > worst) worst = a;
    check(haveData && worst == 0 && observed == 10, "cold dock: a light poll gives a price, age 0 while docked");
    check(lastFetchMin == 0 && fullAt.empty(),
          "cold dock at boot: lastFetchMin untouched; the full fetch keeps its own time (wakeMin 15), as before");
    inDocked = false; dockPriceMin = 0;            // the unplug, as the exit does it
    check(staleMinutes() == (long)wakeMin, "unplugged: the age falls back to the last full fetch (never)");
  }
  {
    std::vector<long> ages;
    state(1000, true);
    dock(1000, 40, true, [](uint32_t m) { return m <= 1015; }, &ages);   // full fails after 1015
    bool fresh = true; for (long a : ages) if (a > 1) fresh = false;
    check(fresh && lastFetchMin == 1015, "light success, full failure: docked age stays the light poll's (<= 1 min)");
    uint32_t lightAt = dockPriceMin;
    inDocked = false; dockPriceMin = 0;
    long age = staleMinutes();
    check(age == (long)(wakeMin - 1015) && age >= (long)(wakeMin - lightAt),
          "unplugged: the age is the last full fetch's, never fresher than the true age");
    char t[12]; strcpy(t, (dispMode = M_PRICE, tagNow()));
    check(!strcmp(t, "OLD 25M"), "unplugged: the tag says OLD 25M, conservatively (it was 0 min docked)");
    lastFetchMin = wakeMin;                         // the next full fetch on the wrist
    check(staleMinutes() == 0 && !strcmp(tagNow(), "LIVE"), "the next full fetch: LIVE again");
  }
  {
    state(1000, true); inDocked = true; dockPriceMin = 990; wakeMin = 1010;
    check(staleMinutes() == 10, "docked: an older light stamp does not hide a newer full fetch");
    inDocked = false;
    check(staleMinutes() == 10, "unplugged: the same, from lastFetchMin");
    dockPriceMin = wakeMin;                        // a stamp left over off the dock
    check(staleMinutes() == 10, "off the dock, a left-over light stamp is ignored");
    inDocked = true; dockPriceMin = 0;
  }

  // ---- the tag ----
  inDocked = false; chargeNow = 0; tempMode = TEMP_OK;
  struct T { const char *label; int mode; bool have; long height; uint32_t heightAt, priceAt; const char *want; };
  wakeMin = 2000;
  T tags[] = {
    {"HGT, no price, live tip", M_HGHT, false, 900000, 1995, 0, "LIVE"},
    {"MEM, no price, live tip", M_MEMP, false, 900000, 1999, 0, "LIVE"},
    {"HGT, no price, tip 30 min old", M_HGHT, false, 900000, 1970, 0, "OLD 30M"},
    {"HGT, nothing fetched", M_HGHT, false, 0, 0, 0, "NO DATA"},
    {"HGT, a price but no height yet", M_HGHT, true, 0, 0, 1995, "NO DATA"},
    {"SUP, no price, live tip", M_SUPL, false, 900000, 1995, 0, "LIVE"},
    {"HLV, no price, tip 30 min old", M_HALV, false, 900000, 1970, 0, "OLD 30M"},
    {"SUP, price fresh, tip 2 h old: the height's age", M_SUPL, true, 900000, 1880, 1995, "OLD 2H"},
    {"HLV, nothing fetched", M_HALV, false, 0, 0, 0, "NO DATA"},
    {"CAP, a price but no fetched height: NO DATA", M_MCAP, true, 0, 0, 1995, "NO DATA"},
    {"CAP, price fresh, tip 2 h old: the older", M_MCAP, true, 900000, 1880, 1995, "OLD 2H"},
    {"CAP, tip fresh, price 30 min old: the older", M_MCAP, true, 900000, 1999, 1970, "OLD 30M"},
    {"CAP, both fresh", M_MCAP, true, 900000, 1999, 1995, "LIVE"},
    {"PRC, no price, chain data", M_PRICE, false, 900000, 1995, 0, "NO PRICE"},
    {"SAT, no price, chain data", M_SATS, false, 900000, 1995, 0, "NO PRICE"},
    {"CAP, neither price nor height: completely cold", M_MCAP, false, 0, 0, 0, "NO DATA"},
    {"CAP, height present but no price", M_MCAP, false, 900000, 1995, 0, "NO PRICE"},
    {"PRC, nothing fetched", M_PRICE, false, 0, 0, 0, "NO DATA"},
    {"SAT, nothing fetched", M_SATS, false, 0, 0, 0, "NO DATA"},
    {"FEE, price and tip fresh: blank, no age claim", M_FEES, true, 900000, 1999, 1999, ""},
    {"FEE, no price, live tip: blank", M_FEES, false, 900000, 1995, 0, ""},
    {"FEE, nothing fetched: blank (never NO DATA/NO PRICE)", M_FEES, false, 0, 0, 0, ""},
    {"FEE, both 2 h old: blank (no clock measures fees)", M_FEES, true, 900000, 1880, 1880, ""},
    {"WAL, price and tip fresh: blank", M_WALT, true, 900000, 1999, 1999, ""},
    {"WAL, no price, no height: blank", M_WALT, false, 0, 0, 0, ""},
    {"WAL, price but no height: blank", M_WALT, true, 0, 0, 1995, ""},
    {"MKT, no price: its own reading's tag first", M_FMKT, false, 900000, 1995, 0, "FIAT"},
    {"BSK, nothing fetched: its own tag", M_FBSK, false, 0, 0, 0, "FIAT"},
    {"PRC, a fresh price", M_PRICE, true, 900000, 1995, 1995, "LIVE"},
    {"PRC, a price 90 min old", M_PRICE, true, 900000, 1995, 1910, "OLD 1H"},
    {"HGT, price fine, tip fresh", M_HGHT, true, 900000, 1999, 1900, "LIVE"},
    {"MKT, price fine", M_FMKT, true, 900000, 1995, 1995, "FIAT"},
  };
  for (const T &t : tags) {
    dispMode = t.mode; haveData = t.have; blockHeight = t.height; lastHeightWake = t.heightAt;
    lastFetchMin = t.priceAt;
    char l[120]; snprintf(l, sizeof l, "tag: %s -> %s (%s)", t.label, t.want, tagNow());
    check(!strcmp(tagNow(), t.want), l);
  }
  haveData = false; blockHeight = 900000; dispMode = M_PRICE;
  inDocked = true; check(!strcmp(tagNow(), "DOCK"), "tag: DOCK still outranks NO PRICE");
  inDocked = false; chargeNow = CS_USB;
  check(!strcmp(tagNow(), chargeTag(CS_USB)), "tag: the cable's USB still outranks NO PRICE");
  chargeNow = 0; travelActive = true; check(!strcmp(tagNow(), "TRVL"), "tag: TRVL still outranks it");
  travelActive = false; fetchPending = true; check(!strcmp(tagNow(), "FTCH"), "tag: FTCH still outranks it");
  fetchPending = false; captivePortal = true; check(!strcmp(tagNow(), "PRTL"), "tag: PRTL still outranks it");
  captivePortal = false; tempMode = TEMP_HOT; check(!strcmp(tagNow(), "HOT"), "tag: HOT still outranks it");
  tempMode = TEMP_OK;
  // FEE and WAL: blank, but every higher tag still shows there
  for (int m : {M_FEES, M_WALT}) {
    dispMode = m; haveData = true; blockHeight = 900000; lastHeightWake = wakeMin; lastFetchMin = wakeMin;
    const char *nm = m == M_FEES ? "FEE" : "WAL";
    char l[80];
    inDocked = true; snprintf(l, sizeof l, "tag: %s docked: DOCK", nm); check(!strcmp(tagNow(), "DOCK"), l);
    dockNetDown = true; snprintf(l, sizeof l, "tag: %s docked, Wi-Fi down: DK-", nm); check(!strcmp(tagNow(), "DK-"), l);
    dockNetDown = false; inDocked = false;
    chargeNow = CS_USB; snprintf(l, sizeof l, "tag: %s on the cable: USB", nm);
    check(!strcmp(tagNow(), chargeTag(CS_USB)), l); chargeNow = 0;
    travelActive = true; snprintf(l, sizeof l, "tag: %s travelling: TRVL", nm); check(!strcmp(tagNow(), "TRVL"), l);
    travelActive = false; fetchPending = true; snprintf(l, sizeof l, "tag: %s fetching: %s", nm, m == M_WALT ? "SCAN" : "FTCH");
    check(!strcmp(tagNow(), m == M_WALT ? "SCAN" : "FTCH"), l); fetchPending = false;
    captivePortal = true; snprintf(l, sizeof l, "tag: %s behind a login page: PRTL", nm); check(!strcmp(tagNow(), "PRTL"), l);
    captivePortal = false; tempMode = TEMP_HOT; snprintf(l, sizeof l, "tag: %s HOT", nm); check(!strcmp(tagNow(), "HOT"), l);
    tempMode = TEMP_COLD; snprintf(l, sizeof l, "tag: %s cold: blank too (COLD only ever stood in for LIVE)", nm);
    check(!strcmp(tagNow(), ""), l); tempMode = TEMP_OK;
    walletScanArmed = true; snprintf(l, sizeof l, "tag: %s scan armed: SCAN", nm); check(!strcmp(tagNow(), "SCAN"), l);
    walletScanArmed = false;
  }

  // ---- OFFLINE: OFF and the age, under the same rules ----
  {
    inDocked = false; chargeNow = 0; tempMode = TEMP_OK; captivePortal = false;
    fetchPending = false; travelActive = false; walletScanArmed = false;
    offlineNow = true; wakeMin = 20000;
    T off[] = {
      {"HGT, tip 6 h, price 6 h: OFF 6H", M_HGHT, true, 900000, 20000 - 360, 20000 - 360, "OFF 6H"},
      {"HGT, tip fresh: OFF 5M, never LIVE", M_HGHT, true, 900000, 19995, 19995, "OFF 5M"},
      {"HGT (the summary), price older than the tip: the older", M_HGHT, true, 900000, 19995, 19880, "OFF 2H"},
      {"HGT, tip older than the price: the older", M_HGHT, true, 900000, 19880, 19995, "OFF 2H"},
      {"HGT, a week: days", M_HGHT, true, 900000, 20000 - 7 * 1440, 20000 - 7 * 1440, "OFF 7D"},
      {"HGT, 47 h: still hours", M_HGHT, true, 900000, 20000 - 47 * 60, 20000 - 47 * 60, "OFF 47H"},
      {"HGT, nothing seen: OFF", M_HGHT, false, 0, 0, 0, "OFF"},
      {"HGT, a price but no height: the price's age", M_HGHT, true, 0, 0, 19940, "OFF 1H"},
      {"MEM, tip 30 min: the height's", M_MEMP, true, 900000, 19970, 19995, "OFF 30M"},
      {"SUP, price fresh, tip 2 h: the height's", M_SUPL, true, 900000, 19880, 19995, "OFF 2H"},
      {"HLV, nothing seen: OFF", M_HALV, false, 0, 0, 0, "OFF"},
      {"PRC, price 90 min: the price's", M_PRICE, true, 900000, 19995, 19910, "OFF 1H"},
      {"PRC, no price: OFF", M_PRICE, false, 900000, 19995, 0, "OFF"},
      {"SAT, price 3 days: days", M_SATS, true, 900000, 19995, 20000 - 3 * 1440, "OFF 3D"},
      {"CAP, both, tip older: the older", M_MCAP, true, 900000, 19880, 19995, "OFF 2H"},
      {"CAP, price but no height: OFF", M_MCAP, true, 0, 0, 19995, "OFF"},
      {"CAP, height but no price: OFF", M_MCAP, false, 900000, 19995, 0, "OFF"},
      {"FEE: OFF alone (no age claim)", M_FEES, true, 900000, 19995, 19995, "OFF"},
      {"WAL: OFF alone", M_WALT, true, 900000, 19995, 19995, "OFF"},
      {"MKT: OFF, not its reading's tag", M_FMKT, true, 900000, 19995, 19995, "OFF"},
      {"BSK: OFF", M_FBSK, false, 0, 0, 0, "OFF"},
    };
    for (const T &t : off) {
      dispMode = t.mode; haveData = t.have; blockHeight = t.height; lastHeightWake = t.heightAt;
      lastFetchMin = t.priceAt;
      char l[140]; snprintf(l, sizeof l, "OFFLINE tag: %s -> %s (%s)", t.label, t.want, tagNow());
      check(!strcmp(tagNow(), t.want), l);
    }
    dispMode = M_HGHT; haveData = true; blockHeight = 900000; lastHeightWake = 19640; lastFetchMin = 19640;
    captivePortal = true; check(!strcmp(tagNow(), "OFF 6H"), "OFFLINE tag: OFF outranks PRTL");
    captivePortal = false; fetchPending = true; check(!strcmp(tagNow(), "OFF 6H"), "OFFLINE tag: OFF outranks FTCH");
    fetchPending = false; inDocked = true; check(!strcmp(tagNow(), "OFF 6H"), "OFFLINE tag: OFF outranks DOCK");
    inDocked = false; tempMode = TEMP_HOT; check(!strcmp(tagNow(), "OFF 6H"), "OFFLINE tag: OFF outranks HOT");
    tempMode = TEMP_COLD; check(!strcmp(tagNow(), "OFF 6H"), "OFFLINE tag: OFF outranks COLD");
    tempMode = TEMP_OK; chargeNow = CS_USB;
    check(!strcmp(tagNow(), "USB"),
          "OFFLINE tag: on the cable USB, as it outranks OLD; the summary carries OFF");
    dispMode = M_FEES; chargeNow = CS_USB;
    check(!strcmp(tagNow(), "USB"), "OFFLINE tag: FEE on the cable: USB");
    dispMode = M_HGHT;
    chargeNow = 0; travelActive = true; check(!strcmp(tagNow(), "TRVL"), "OFFLINE tag: a trip keeps TRVL");
    travelActive = false; dispMode = M_WALT; walletScanArmed = true;
    check(!strcmp(tagNow(), "SCAN"), "OFFLINE tag: SCAN, the one sweep a reconnect can arm, keeps SCAN");
    walletScanArmed = false; offlineNow = false; dispMode = M_HGHT;
    check(!strcmp(tagNow(), "OLD 6H"), "online again: the same face says OLD 6H");
  }

  // ---- LOW (battery_gauge.h): the corner on the cell, with the face's age once it is OLD ----
  {
    wakeMin = 20000; inDocked = false; chargeNow = 0; tempMode = TEMP_OK; captivePortal = false;
    fetchPending = false; travelActive = false; walletScanArmed = false; offlineNow = false;
    lowNow = true;
    struct T { const char *label; int mode; bool have; long height; uint32_t heightAt, priceAt; const char *want; };
    const T low[] = {
      {"PRC, fresh", M_PRICE, true, 900000, 19995, 19995, "LOW"},
      {"PRC, 25 min (OLD at staleAfter 20)", M_PRICE, true, 900000, 19995, 19975, "LOW 25M"},
      {"PRC, 6 h", M_PRICE, true, 900000, 19995, 19640, "LOW 6H"},
      {"HGT, the older of height and price", M_HGHT, true, 900000, 19640, 19995, "LOW 6H"},
      {"MEM, its height's age", M_MEMP, true, 900000, 19880, 19995, "LOW 2H"},
      {"CAP, the older of the two", M_MCAP, true, 900000, 19995, 19880, "LOW 2H"},
      {"CAP, no fetched height: no age claim", M_MCAP, true, 0, 0, 19880, "LOW"},
      {"FEE: no age claim", M_FEES, true, 900000, 19640, 19640, "LOW"},
      {"WAL: no age claim", M_WALT, true, 900000, 19640, 19640, "LOW"},
      {"MKT: no age claim, not its reading's tag", M_FMKT, true, 900000, 19640, 19640, "LOW"},
      {"PRC, nothing ever came", M_PRICE, false, 0, 0, 0, "LOW"},
      {"PRC, 3 days: capped at 48H", M_PRICE, true, 900000, 19995, 15000, "LOW 48H"},
    };
    for (const T &t : low) {
      dispMode = t.mode; haveData = t.have; blockHeight = t.height; lastHeightWake = t.heightAt;
      lastFetchMin = t.priceAt;
      char l[140]; snprintf(l, sizeof l, "LOW tag: %s -> %s (%s)", t.label, t.want, tagNow());
      check(!strcmp(tagNow(), t.want), l);
    }
    dispMode = M_PRICE; haveData = true; blockHeight = 900000; lastHeightWake = 19995; lastFetchMin = 19995;
    captivePortal = true; check(!strcmp(tagNow(), "LOW"), "LOW tag: outranks PRTL");
    captivePortal = false; fetchPending = true; check(!strcmp(tagNow(), "LOW"), "LOW tag: outranks FTCH");
    fetchPending = false; tempMode = TEMP_HOT; check(!strcmp(tagNow(), "LOW"), "LOW tag: outranks HOT");
    tempMode = TEMP_COLD; check(!strcmp(tagNow(), "LOW"), "LOW tag: outranks COLD");
    tempMode = TEMP_OK; offlineNow = true; check(!strcmp(tagNow(), "LOW"), "LOW tag: outranks OFF (the summary carries OFF)");
    offlineNow = false; travelActive = true; check(!strcmp(tagNow(), "TRVL"), "LOW tag: a trip keeps TRVL");
    travelActive = false; walletScanArmed = true; check(!strcmp(tagNow(), "SCAN"), "LOW tag: SCAN keeps SCAN");
    walletScanArmed = false; chargeNow = CS_USB; check(!strcmp(tagNow(), "USB"), "LOW on the cable: USB (the cable ends LOW)");
    chargeNow = 0; lowNow = false; check(!strcmp(tagNow(), "LIVE"), "control: LOW off, fresh: LIVE");
    lastFetchMin = 19640; check(!strcmp(tagNow(), "OLD 6H"), "control: LOW off, 6 h: OLD 6H");
  }

  // ---- MKT and BSK without a price: their BTC comparisons print no number ----
  {
    float noBtc = fiChg(0, 50000);                 // fiBtcUsd() is 0 with no price
    char c[10];
    fiPct(c, sizeof c, fiInBtc(fiChg(5000, 4000), noBtc), true);
    check(std::isnan(noBtc) && !strcmp(c, "--"), "MKT/BSK, no price: the IN BTC row says --");
    fiPct(c, sizeof c, fiInBtc(fiChg(5000, 4000), fiChg(98000, 50000)), true);
    check(strcmp(c, "--") != 0, "MKT/BSK, a price: the IN BTC row has a number");
  }

  std::printf("price_dock_test: %d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
'''

os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "price_dock_test.cpp")
exe = os.path.join(work, "price_dock_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-format-truncation", "-I", sketch, cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("price_dock_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
