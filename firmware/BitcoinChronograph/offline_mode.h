// OFFLINE: radio silence by the wearer's choice (MENU > Go Offline), until
// they ask for one try to reconnect (a long UP, MENU > Reconnect, or Settings
// > Setup WiFi). The decisions are here, in plain C++ with no Arduino in it,
// so firmware/ci/offline_mode_test.cpp can test them before the sketch
// compiles. The sketch keeps the radio and the drawing.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

// NVS "btcchrono"/OFFLINE_KEY: 1 while OFFLINE. In flash, not RTC memory, so
// a reset (a brownout, a panic, a reflash) cannot hand the radio back to a
// wearer who switched it off. Read once a run (loadPrefs), written on entry
// and on a reconnect that hears the network.
#define OFFLINE_KEY "offln1"   // versioned: a new meaning gets a new key
enum { OFFLINE_NO = 0, OFFLINE_YES = 1 };

// What flash says, from the IDF calls (Preferences' getters return the
// default on any error, which here would be "online"):
//   nsMissing  nvs_open() said ESP_ERR_NVS_NOT_FOUND: no namespace yet, a
//              store nobody has written (a fresh flash, a wiped one)
//   opened     nvs_open() returned ESP_OK
//   notFound   nvs_get_u8() said ESP_ERR_NVS_NOT_FOUND: never chosen
//   readOk     nvs_get_u8() returned ESP_OK, and v is what it read
// Only a store nobody wrote, a key never set or a stored 0 is online. Every
// other answer is OFFLINE: a wearer who chose silence must not get the radio
// back from a read error. Fails closed, visibly: the face says OFFLINE, and
// a long UP still makes the one try.
static inline bool offlineFrom(bool nsMissing, bool opened, bool notFound,
                               bool readOk, uint8_t v) {
  if (nsMissing) return false;
  if (!opened) return true;
  if (notFound) return false;
  if (!readOk) return true;
  return v != OFFLINE_NO;
}

// May anything start the radio now? Online, always; OFFLINE, only inside the
// one try the wearer asked for.
static inline bool offlineRadioOk(bool offline, bool tryAsked) {
  return !offline || tryAsked;
}

// After the one try: did the watch hear the network? The price came
// (fetchAll's ok), or a tip came in this very fetch. Either ends OFFLINE; the
// ordinary schedule and its backoff take care of the rest. A joined network
// that answered nothing (a login page, the APIs down) leaves OFFLINE as it
// was.
static inline bool offlineHeard(bool priceOk, bool tipThisFetch) {
  return priceOk || tipThisFetch;
}

// The corner while OFFLINE: OFF and the age of what the face shows, in the
// tag's usual units, in days past two (a week off the grid is OFF 7D, not a
// capped 48H). age < 0: the face makes no age claim, or has nothing: OFF.
// n >= 8.
static inline void offlineTag(char *out, size_t n, long age) {
  if (age < 0)          snprintf(out, n, "OFF");
  else if (age < 60)    snprintf(out, n, "OFF %ldM", age);
  else if (age < 2880)  snprintf(out, n, "OFF %ldH", age / 60);
  else                  snprintf(out, n, "OFF %ldD", age / 1440 > 99 ? 99L : age / 1440);
}

// The summary's current-height estimate stops a day after the last block
// seen, at the day itself: the same day estHeight() caps its walk at. From
// it the face says there is none, rather than a held number with a +/- that
// no longer means anything (the sketch's offlineStale() starts there too).
#define OFFLINE_EST_MAX_MIN 1440
static inline bool offlineEstShown(long heightAgeMin, long lastHeight) {
  return lastHeight > 0 && heightAgeMin >= 0 && heightAgeMin < OFFLINE_EST_MAX_MIN;
}

// After OFFLINE every cached feed is stale until an answer refreshes it
// (RTC offCatchUp, all set by the try before its fetch, or by a join): the
// wallet, swept on the first fetch that hears the network; the tip, whose
// first answer closes the gap (its moments marked seen) and lets the block
// and confirmation alarms judge again; the fee, whose first answer lets the
// fee alarm judge again. A price alone refreshes neither (A, Dec 20: per-feed
// freshness). Online the bits are 0 and nothing waits.
enum { OFF_CU_WALLET = 1, OFF_CU_TIP = 2, OFF_CU_FEE = 4, OFF_CU_ALL = 7 };
static inline bool offlineFresh(uint8_t owed, uint8_t feed) { return (owed & feed) == 0; }

// "(+38 BLK +/-6)": what the estimate adds to the last block seen. ahead and
// err are estBlocksAhead() and estUncertainty(), both 0 while the last fetch
// is still fresh (the estimate is then the block seen). n >= 24.
static inline void offlineEstNote(char *out, size_t n, int ahead, int err) {
  if (ahead <= 0) snprintf(out, n, "(+0 BLK)");
  else            snprintf(out, n, "(+%d BLK +/-%d)", ahead, err);
}

// EPOC and HALV as whole percents, rounded down, of the last block seen: a
// dial one block short of a retarget says 99%, never 100%.
static inline int offlinePct(long height, long period) {
  if (height <= 0 || period <= 0) return -1;
  return (int)((height % period) * 100L / period);
}
