// The out-of-charge check that opens every face draw (drawFaceBody), and the
// rest it starts. Plain C++ with no Arduino in it, so firmware/ci/build.sh can
// test it on the build machine (firmware/ci/rest_guard_test.cpp) before the
// sketch compiles.
#pragma once
#include <stdint.h>

#define REST_GUARD_API 2       // 2: every rest holds until USB, kept in flash

#define REST_EMPTY_V 3.36f     // a resting cell below this is out of charge

// What `resting` holds. 1 is what the old bool's true was, so a watch updated
// mid-rest keeps the same meaning. The same values are kept in flash (NVS
// "rest"), so a reset that reloads RTC memory cannot end a rest.
enum { RESTING_NO = 0, RESTING_FLAT = 1, RESTING_BROWNOUT = 2 };

// What the draw does next.
enum { RG_GO = 0,       // nothing to stop for: draw the face
       RG_PAINT = 1,    // put up the resting screen, then stop
       RG_HOLD = 2 };   // resting, screen already up: stop, draw nothing

// How this run began, for its first check only.
enum { RUN_WAKE = 0,       // a deep-sleep wake: RTC memory carried over
       RUN_BOOT = 1,       // any other reset: RTC memory was just reloaded
       RUN_BROWNOUT = 2 }; // ... and the chip put the reset down to a brownout

// One check's decision.
//   onCharger   chargeState() != 0
//   run         how this run began (above). The first check uses it up,
//               whatever it decides: esp_reset_reason() says the same thing
//               for the whole run, so taken from there directly, a run that
//               saw a charger and was then unplugged (docked, say) would
//               read as a fresh reset. Only the next reset can raise it.
//   kept        the rest kept in flash. Read only on a run that began with a
//               reset, because RTC memory has just lost it.
//   cold        tempMode == TEMP_COLD
//   readV()     the calibrated cell voltage, read at most once, and only
//               when no rest is up
//
// The rules:
//   1. USB ends any rest, and nothing else does. Unloaded, a cell that ran
//      out reads above REST_EMPTY_V again within minutes, and a reset (a
//      brownout, a power-on after a deeper collapse, a watchdog) reloads RTC
//      memory with no data and nothing backed off, so the next run goes
//      straight to the radio. Dec 18 and 19 on #42: a flat rest gave way
//      on the rebound, the radio started before anything was drawn, and the
//      watch reset over and over. So a rest, once up, holds through any
//      reading and any reset, until a charger is seen.
//   2. A rest starts on a reading below REST_EMPTY_V, or on a brownout reset
//      (the reset is the proof: no reading needed).
//   3. The first check after a reset always repaints: the library's reset
//      path sends a full refresh of whatever the buffer holds.
//   4. COLD. A cold cell sags without being empty, so on a deep-sleep wake
//      a low reading rests only when the wake before read low too
//      (coldLowVolt counts them). The first check after a reset believes a
//      low reading at once: the count went with RTC memory, and the radio
//      is next. Once a rest is up, cold changes nothing. The count goes back
//      to 0 on a reading at or above empty, on a charger, and when a rest
//      starts; updateTempMode() also clears it whenever the case is not COLD.
template <typename ReadV>
static inline int restGuard(uint8_t &resting, uint8_t &coldLowVolt,
                            bool onCharger, uint8_t &run, uint8_t kept,
                            bool cold, ReadV readV) {
  uint8_t r = run;
  run = RUN_WAKE;
  if (r != RUN_WAKE) {                  // the rest RTC memory just lost
    uint8_t k = kept == RESTING_BROWNOUT ? RESTING_BROWNOUT
              : kept ? RESTING_FLAT : RESTING_NO;   // any other byte: a rest
    if (r == RUN_BROWNOUT) k = RESTING_BROWNOUT;
    if (k > resting) resting = k;
  }
  if (onCharger) {                      // back to life
    resting = RESTING_NO;
    coldLowVolt = 0;
    return RG_GO;
  }
  if (resting) return r != RUN_WAKE ? RG_PAINT : RG_HOLD;
  if (readV() >= REST_EMPTY_V) { coldLowVolt = 0; return RG_GO; }
  if (cold && r == RUN_WAKE && ++coldLowVolt < 2) return RG_GO;
  coldLowVolt = 0;
  resting = RESTING_FLAT;
  return RG_PAINT;
}

// A button wake during any rest does nothing at all: a press is how the
// radio would start again (Settings > Sync NTP), and a menu would cover
// CHARGE TO RESUME. A charger ends the rest here as it does in the draw:
// cleared, not just stepped round, or a press on the cable followed by an
// unplug before any draw held the buttons again (Bitcoin, 1aa6344). The
// caller keeps flash in step when this clears it. True: hold this press.
static inline bool restHoldsButtons(uint8_t &resting, bool onCharger) {
  if (resting == RESTING_NO) return false;
  if (onCharger) { resting = RESTING_NO; return false; }
  return true;
}
