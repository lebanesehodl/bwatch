// What the watch can say afterwards about its last MCU reset and its last
// CHARGE TO RESUME (OP, Dec 27: "some kind of feedback mechanism after
// bugs/restart/brownouts so we know what we are dealing with"). Diagnostics
// only: the sketch fills it at moments it already acts on, and nothing it
// holds is ever read back into a decision. Plain C++, so firmware/ci can test
// it on the build machine (diag_record_test.cpp, diag_path_test.py).
//
// One record in flash (NVS "btcchrono"/DIAG_KEY, a blob), versioned: a
// record of another version or size reads as UNKNOWN, never as data.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define DIAG_KEY "diag1"       // versioned: a new layout gets a new key
#define DIAG_VER 1

// How the last CHARGE TO RESUME began (the check's own cases, rest_guard.h)
enum { DR_NONE = 0,       // none on record
       DR_BROWNOUT = 1,   // a brownout reset: parked at once, unread
       DR_RESET_LOW = 2,  // another reset, and its first reading was low (1LOW)
       DR_TWO_WAKES = 3,  // two deep-sleep wakes in a row read low
       DR_HELD = 4 };     // a run that began with a reset held a rest that
                          // had no entry on record: flash said so (a rest
                          // from before this record, or a write that did not
                          // reach it) or could not be read (kept, below)

// What the record says about itself, this run
enum { DS_UNREAD = 0,     // not read yet
       DS_OK = 1,         // read (or written) as it is
       DS_NONE = 2,       // nothing stored yet: a fresh record
       DS_UNKNOWN = 3,    // stored, but could not be read or is another version
       DS_FAILED = 4 };   // a write in this run did not reach flash

struct DiagRec {          // 28 bytes; stored as one blob, as is
  uint8_t ver;            // DIAG_VER
  uint8_t rstWhy;         // the last reset that was not a deep-sleep wake:
                          // esp_reset_reason() (IDF v4.4: 0-10)
  uint8_t rstCount;       // resets recorded, stopping at DIAG_RST_MAX
  uint8_t route;          // DR_*: how the last CHARGE TO RESUME began
  uint8_t why;            // at that entry: esp_reset_reason()
  uint8_t wake;           //   esp_sleep_get_wakeup_cause()
  uint8_t lowWakes;       //   restLowWakes before the check (the wakes already low)
  uint8_t kept;           //   what flash said of the rest (KEPT_*, rest_guard.h)
  uint8_t open;           // 1 from that entry until USB ends the rest
  uint8_t pad[3];
  uint16_t vMed, vLo, vHi;  // the entry's raw reading, mV: the median of the
                            // five samples and the lowest and highest of them
                            // (0: none, as on a brownout or a held rest)
  uint16_t restCount;     // rests recorded, saturating at 65535
  uint32_t rstAt, restAt; // the watch's clock at each (Unix s; 0: unknown)
};
static_assert(sizeof(DiagRec) == 28, "DiagRec is stored as is");

static inline DiagRec diagFresh() { DiagRec d; memset(&d, 0, sizeof d); d.ver = DIAG_VER; return d; }

// A blob as read: ok is nvs_get_blob() == ESP_OK, n the size it read
static inline uint8_t diagFrom(DiagRec &d, bool ok, bool notFound, size_t n) {
  if (notFound) { d = diagFresh(); return DS_NONE; }
  if (!ok || n != sizeof(DiagRec) || d.ver != DIAG_VER) { d = diagFresh(); return DS_UNKNOWN; }
  return DS_OK;
}

// A run that began with a reset. True when the record changed (a write is
// due). One global stop (A, Dec 27): once DIAG_RST_MAX resets are on record
// ("x15+"), no reset writes again, whatever its reason, so a reset loop
// writes at most 15 times in all, even one that alternates reasons. The
// reason shown is then the last one recorded, the 15th.
#define DIAG_RST_MAX 15
static inline bool diagNoteReset(DiagRec &d, uint8_t why, uint32_t at) {
  if (d.rstCount >= DIAG_RST_MAX) return false;
  d.rstWhy = why;
  d.rstCount++;
  d.rstAt = at;
  return true;
}

// The raw ADC figure (battery_gauge.h) never reaches 5 V; anything past 9.99
// is no reading, and About's figure stays four characters
static inline uint16_t diagMv(float v) {
  if (!(v > 0.5f) || v > 9.99f) return 0;
  return (uint16_t)(v * 1000.0f + 0.5f);
}

// A rest that began in this check (RG_PAINT): always a write
static inline void diagEnter(DiagRec &d, uint8_t route, uint8_t why, uint8_t wake,
                             uint8_t lowWakes, uint8_t kept, float med, float lo, float hi,
                             uint32_t at) {
  d.route = route; d.why = why; d.wake = wake; d.lowWakes = lowWakes; d.kept = kept;
  d.vMed = diagMv(med); d.vLo = diagMv(lo); d.vHi = diagMv(hi);
  d.open = 1; d.restAt = at;
  if (d.restCount < 65535) d.restCount++;
}

// A run that began with a reset held a rest (RG_HOLD). The entry on record
// stays as it is: only a rest with none on record is noted, and only once.
// True when the record changed.
static inline bool diagHeld(DiagRec &d, uint8_t why, uint8_t wake, uint8_t kept, uint32_t at) {
  if (d.open) return false;
  diagEnter(d, DR_HELD, why, wake, 0, kept, 0, 0, 0, at);
  return true;
}

// USB ended the rest (flash first, rest_guard.h). The entry stays readable.
static inline bool diagCleared(DiagRec &d) {
  if (!d.open) return false;
  d.open = 0;
  return true;
}

static inline const char *diagResetName(uint8_t r) {
  static const char *N[] = { "UNKN", "PWRON", "EXT", "SW", "PANIC", "IWDT", "TWDT",
                             "WDT", "DSLP", "BRWN", "SDIO" };
  return r < sizeof N / sizeof N[0] ? N[r] : "?";
}
static inline const char *diagWakeName(uint8_t w) {
  static const char *N[] = { "BOOT", "ALL", "EXT0", "EXT1", "TIMER" };
  return w < sizeof N / sizeof N[0] ? N[w] : "?";
}
static inline const char *diagRouteName(uint8_t r) {
  static const char *N[] = { "--", "BRWN", "1LOW", "2WAKE", "HELD" };   // Voice: not RESET
  return r < sizeof N / sizeof N[0] ? N[r] : "?";
}

// About's line, in the 6 px font (33 characters): the last restart (BOOT,
// not RST, one letter from REST) and the last rest, e.g. "BOOT PANIC x3
// REST 2WAKE 3.28V"; a count at its stop reads "x15+" (Voice's copy review).
// "--" is nothing recorded since this build. A record that cannot be trusted
// says so and nothing else.
#define DIAG_LINE_MAX 33
static inline void diagLine(char *out, size_t n, const DiagRec &d, uint8_t st) {
  if (st == DS_UNKNOWN || st == DS_UNREAD) { snprintf(out, n, "DIAG UNKNOWN"); return; }
  if (st == DS_FAILED) { snprintf(out, n, "DIAG WRITE FAILED"); return; }
  char r[32], s[32];                     // room for any value: the test measures the line
  unsigned c = d.rstCount > DIAG_RST_MAX ? DIAG_RST_MAX : d.rstCount;
  if (c) snprintf(r, sizeof r, "BOOT %s x%u%s", diagResetName(d.rstWhy), c, c >= DIAG_RST_MAX ? "+" : "");
  else snprintf(r, sizeof r, "BOOT --");
  if (d.route == DR_NONE) snprintf(s, sizeof s, "REST --");
  else if (d.vMed && d.vMed <= 9990) snprintf(s, sizeof s, "REST %s %.2fV", diagRouteName(d.route), d.vMed / 1000.0);
  else snprintf(s, sizeof s, "REST %s", diagRouteName(d.route));
  snprintf(out, n, "%s  %s", r, s);
}
