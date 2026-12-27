// The V3's battery, from the raw ADC reading alone (OP's choice, Dec 27,
// 2026: stock Watchy's bars, no percentage, no hours, no calibration). Plain
// C++ with no Arduino in it, so firmware/ci/build.sh can test it on the build
// machine (firmware/ci/battery_gauge_test.cpp) before the sketch compiles.
//
// "Raw" is what the sketch's cellVolts() returns: the median of five reads of
// the library's figure (analogReadMilliVolts(9) x 460/360 on a V3), taken on
// the cell only, never on the cable (the ADC reads the charger's rail there).
// It is honest below about 3.9 V and saturates above: a full 4.2 V cell puts
// ~3.29 V on the pin, past the top of the ADC's 11 dB range, so it reads about
// 3.92 V. That is why the top bar starts at 3.85 V and not stock's 4.0 V,
// which a V3 never reads. Every value here is a starting point OP approved
// for testing, to be adjusted from readings on the wrist (natural discharge
// only), not a measured optimum.
#pragma once
#include <stdint.h>
#include <stdio.h>

#define BATT_BAR3_V    3.85f   // at or above: 3 bars (at or near the ADC's top)
#define BATT_BAR2_V    3.60f   // 2 bars
#define BATT_BAR1_V    3.40f   // 1 bar; below it, none
#define BATT_LOW_V     3.40f   // LOW starts below this ...
#define BATT_LOW_OK_V  3.50f   // ... and ends at or above this
#define BATT_LOW_WAKES 3       // consecutive wakes, either way

// Bars for one raw reading: 0..3, or -1 when there is no reading at all.
static inline int battBars(float raw) {
  if (!(raw > 0.5f)) return -1;
  if (raw >= BATT_BAR3_V) return 3;
  if (raw >= BATT_BAR2_V) return 2;
  if (raw >= BATT_BAR1_V) return 1;
  return 0;
}

// LOW: the watch runs as Battery Saver until it ends (the sketch's
// profileNow(): fetches at least an hour apart, the wallet two, LIVE until 65
// minutes), without touching the wearer's saved profile, which is back as
// soon as LOW is over (OP, Dec 27). Everything else works as it does under
// Saver. One step per wake that read the cell, never per draw (a wake can
// draw several times):
//   low          RTC: LOW is on
//   down, up     RTC: consecutive wakes below BATT_LOW_V (while off), and at
//                or above BATT_LOW_OK_V (while on)
//   raw          this wake's reading (> 0.5 V; callers skip a wake with none)
//   afterReset   the first reading of a run that began with a reset. LOW and
//                its counts start again with that run (the sketch's
//                batteryAfterReset()), and a reset must not be a way out of
//                LOW. So a reset run starts LOW at once below BATT_LOW_OK_V,
//                the level LOW would need to end.
// Returns true when LOW changed. USB ends LOW elsewhere (the sketch's
// chargeState(), the one place that always sees the cable).
static inline bool battLowStep(bool &low, uint8_t &down, uint8_t &up, float raw,
                               bool afterReset) {
  if (!low) {
    up = 0;
    if (afterReset && raw < BATT_LOW_OK_V) { low = true; down = 0; return true; }
    if (raw >= BATT_LOW_V) { down = 0; return false; }
    if (++down < BATT_LOW_WAKES) return false;
    low = true; down = 0;
    return true;
  }
  down = 0;
  if (raw < BATT_LOW_OK_V) { up = 0; return false; }
  if (++up < BATT_LOW_WAKES) return false;
  low = false; up = 0;
  return true;
}

// The corner on the cell while LOW. LOW outranks OLD there, so the age goes
// with it once the face would read OLD (Saver's line: 65 minutes; ageMin and
// staleAfter in minutes; ageMin < 0 for a face that makes no age claim).
// At most 7 characters plus the NUL ("LOW 48H").
static inline void battLowTag(char *out, size_t n, long ageMin, long staleAfter) {
  if (ageMin < 0 || ageMin < staleAfter) snprintf(out, n, "LOW");
  else if (ageMin < 60)                 snprintf(out, n, "LOW %ldM", ageMin);
  else snprintf(out, n, "LOW %ldH", ageMin / 60 > 48 ? 48L : ageMin / 60);
}
