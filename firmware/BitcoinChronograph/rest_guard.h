// The out-of-charge check that opens every face draw (drawFaceBody), and the
// rest it starts. Plain C++ with no Arduino in it, so firmware/ci/build.sh can
// test it on the build machine (firmware/ci/rest_guard_test.cpp) before the
// sketch compiles.
#pragma once
#include <stdint.h>

#define REST_EMPTY_V 3.36f     // a resting cell below this is out of charge

// What `resting` holds. 1 is what the old bool's true was, so a watch updated
// mid-rest keeps the same meaning.
enum { RESTING_NO = 0, RESTING_FLAT = 1, RESTING_BROWNOUT = 2 };

// What the draw does next.
enum { RG_GO = 0,       // nothing to stop for: draw the face
       RG_PAINT = 1,    // a rest begins: put up the resting screen, then stop
       RG_HOLD = 2 };   // resting, screen already up: stop, draw nothing

// One wake's decision.
//   onCharger        chargeState() != 0
//   brownoutPending  this run began with a brownout reset and no check has
//                    acted on it yet. The check consumes it, whatever it
//                    decides: esp_reset_reason() says BROWNOUT for the whole
//                    run, so taken from there directly, a run that saw a
//                    charger and was then unplugged (docked, say) would read
//                    as a fresh brownout. Only the next reset can raise it.
//   cold             tempMode == TEMP_COLD
//   readV()          the calibrated cell voltage, read only when it is
//                    needed: the same reads the check made before it moved
//
// A brownout reset is the cell failing under load: the radio starting, a
// refresh. Unloaded, the same cell reads above REST_EMPTY_V again, so the
// voltage alone would let the boot carry on, and every true boot starts the
// radio straight away (no data, nothing backed off: RTC memory was reloaded
// with the reset). From there it browns out again, and again, until the cell
// is flat. So a brownout on the cell is out of charge, without the cold
// cell's second reading (the reset is the proof), and that rest is held
// until a charger is seen, whatever the cell reads at rest meanwhile.
template <typename ReadV>
static inline int restGuard(uint8_t &resting, uint8_t &coldLowVolt,
                            bool onCharger, bool &brownoutPending, bool cold,
                            ReadV readV) {
  bool browned = brownoutPending;
  brownoutPending = false;
  if (onCharger) {
    if (resting) { resting = RESTING_NO; return RG_GO; }   // back to life
  } else if (browned || resting == RESTING_BROWNOUT) {
    if (resting == RESTING_BROWNOUT) return RG_HOLD;
    resting = RESTING_BROWNOUT;
    return RG_PAINT;
  } else if (readV() < REST_EMPTY_V &&
             // a cold cell sags without being empty: believe it only when
             // the next wake reads low too
             // (once resting, stay: the count would wrap at 255)
             (!cold || resting || ++coldLowVolt >= 2)) {
    if (resting) return RG_HOLD;
    resting = RESTING_FLAT;
    return RG_PAINT;
  }
  if (cold && readV() >= REST_EMPTY_V) coldLowVolt = 0;
  return RG_GO;
}

// A button wake during a brownout rest does nothing at all: a press is how
// the radio would start again (Settings > Sync NTP), and a menu would cover
// CHARGE TO RESUME. A charger ends that rest here as it does in the draw:
// cleared, not just stepped round, or a press on the cable followed by an
// unplug before any draw held the buttons again (Bitcoin, 1aa6344). A
// flat-cell rest keeps the buttons as before, and the draw's check still
// clears it on the charger. True: hold this press.
static inline bool restHoldsButtons(uint8_t &resting, bool onCharger) {
  if (resting != RESTING_BROWNOUT) return false;
  if (onCharger) { resting = RESTING_NO; return false; }
  return true;
}
