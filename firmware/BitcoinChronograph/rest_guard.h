// The out-of-charge check that opens every face draw (drawFaceBody), and the
// rest it starts. Plain C++ with no Arduino in it, so firmware/ci/build.sh can
// test it on the build machine (firmware/ci/rest_guard_test.cpp and
// rest_boot_test.py) before the sketch compiles.
#pragma once
#include <stdint.h>

#define REST_GUARD_API 4       // 3: every rest holds until USB, kept in flash
                               //    with checked writes, held quietly
                               // 4: the raw reading (no calibration), and two
                               //    wakes in a row below it, COLD or not

#define REST_EMPTY_V 3.30f     // raw (battery_gauge.h): below this the cell is
                               // out of charge. A starting value OP approved
                               // for testing (Dec 27), not a measured optimum
#define REST_LOW_WAKES 2       // consecutive wakes below it on a deep-sleep wake

// What `resting` holds (RTC). 1 is what the old bool's true was, so a watch
// updated mid-rest keeps the same meaning. Flash keeps the same values under
// NVS "btcchrono"/REST_KEY, so a reset that reloads RTC memory cannot end a
// rest.
enum { RESTING_NO = 0, RESTING_FLAT = 1, RESTING_BROWNOUT = 2 };
#define REST_KEY "rest1"       // versioned: a new meaning gets a new key

// What the draw does next. Every outcome but RG_GO ends the run in deep sleep
// right there: nothing after the check may draw, buzz or start the radio.
enum { RG_GO = 0,       // nothing to stop for: draw the face
       RG_PAINT = 1,    // a rest begins: put up the resting screen once
       RG_HOLD = 2 };   // a rest carries on: touch nothing, the glass keeps
                        // what it has (CHARGE TO RESUME, or whatever an
                        // interrupted first paint left)

// How this run began, for its first check only.
enum { RUN_WAKE = 0,       // a deep-sleep wake: RTC memory carried over
       RUN_BOOT = 1,       // any other reset: RTC memory was just reloaded
       RUN_BROWNOUT = 2 }; // ... and the chip put the reset down to a brownout

// What flash says, read once on a run that began with a reset.
enum { KEPT_NONE = 0,      // opened, and the key is absent or holds 0
       KEPT_FLAT = 1, KEPT_BROWNOUT = 2,
       KEPT_UNSURE = 3 };  // anything else: held as a rest
// opened      nvs_open() on the namespace returned ESP_OK
// notFound    nvs_get_u8() on the key returned ESP_ERR_NVS_NOT_FOUND
// readOk      nvs_get_u8() returned ESP_OK, and v is what it read
// Only an opened namespace without the key, or a stored 0, is "no rest". A
// namespace that does not exist is a fresh or erased store, and holds until
// USB like any failure: the watch's first boot after a flash is on USB.
static inline uint8_t keptFrom(bool opened, bool notFound, bool readOk, uint8_t v) {
  if (!opened) return KEPT_UNSURE;
  if (notFound) return KEPT_NONE;
  if (!readOk) return KEPT_UNSURE;
  if (v == RESTING_NO) return KEPT_NONE;
  if (v == RESTING_FLAT) return KEPT_FLAT;
  if (v == RESTING_BROWNOUT) return KEPT_BROWNOUT;
  return KEPT_UNSURE;
}

// One check's decision.
//   onCharger   chargeState() != 0
//   run         how this run began (above). The first check uses it up,
//               whatever it decides: esp_reset_reason() says the same thing
//               for the whole run, so taken from there directly, a run that
//               saw a charger and was then unplugged would read as a fresh
//               reset. Only the next reset can raise it.
//   kept        keptFrom() of flash, on a run that began with a reset
//   readV(f)    the wake's raw cell reading (the sketch's cellNow(): one a
//               minute, the cell only), or <= 0.5 for none. Asked at most
//               once, and only when no rest is up. f is true when this is
//               the wake's own first reading, which is the one a count of
//               wakes may count: a wake can draw more than once.
//   store(v)    write v to flash and commit; true only when both succeeded.
//               Called at most once per check: when a rest starts (before
//               the paint) and when USB ends one.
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
//   2. USB ends it in flash first. If that write fails the rest goes on in
//      this run (held, quietly) and the next run tries again: a clear that
//      did not reach flash would come back after a reset.
//   3. A rest starts on readings below REST_EMPTY_V (rule 5), or on a
//      brownout reset (the reset is the proof: no reading needed). Flash
//      first, then one paint. A failed write still rests this run; only a
//      reset can lose it.
//   4. A rest carried over (RTC on a wake, flash after a reset) is held
//      quietly: no paint, no read, no write. Repainting on every reset is
//      exactly the heavy load a weak cell cannot carry, and the library's
//      reset path would add a full refresh and a buzz of its own.
//   5. Two wakes. A cell sags under a load and recovers, cold or not, so on
//      a deep-sleep wake a low reading rests only when REST_LOW_WAKES wakes
//      in a row read low (lowWakes counts them, once per wake: f). Before
//      Dec 27 only COLD waited for a second; everything else rested on one.
//      A run that began with a reset rests on its first low reading: the
//      count went with RTC memory, and a reset at that level is a reset loop
//      in the making. A wake with no reading counts nothing either way. The
//      count goes back to 0 on a reading at or above empty, on a charger and
//      when a rest starts.
template <typename ReadV, typename Store>
static inline int restGuard(uint8_t &resting, uint8_t &lowWakes,
                            bool onCharger, uint8_t &run, uint8_t kept,
                            ReadV readV, Store store) {
  uint8_t r = run;
  run = RUN_WAKE;
  if (r != RUN_WAKE && kept != KEPT_NONE)        // the rest RTC memory lost
    resting = kept == KEPT_BROWNOUT ? RESTING_BROWNOUT : RESTING_FLAT;
  if (onCharger) {
    lowWakes = 0;
    if (resting == RESTING_NO) return RG_GO;
    if (!store(RESTING_NO)) return RG_HOLD;       // rule 2
    resting = RESTING_NO;
    return RG_GO;                                 // back to life
  }
  if (resting != RESTING_NO) return RG_HOLD;      // rule 4
  uint8_t enter = RESTING_BROWNOUT;
  if (r != RUN_BROWNOUT) {
    bool fresh = false;
    float v = readV(fresh);
    if (!(v > 0.5f)) return RG_GO;                // no reading: nothing to judge
    if (v >= REST_EMPTY_V) { lowWakes = 0; return RG_GO; }
    if (r == RUN_WAKE) {                          // rule 5
      if (fresh && lowWakes < 255) lowWakes++;
      if (lowWakes < REST_LOW_WAKES) return RG_GO;
    }
    enter = RESTING_FLAT;
  }
  lowWakes = 0;
  resting = enter;
  store(enter);                                   // rule 3
  return RG_PAINT;
}

// A button wake, and every step of the handler's fast loop, during any rest
// does nothing at all: a press is how the radio would start again (Settings >
// Sync NTP, a long UP), and a menu would cover CHARGE TO RESUME. A charger
// ends the rest here as it does in the draw, flash first (rule 2): cleared,
// not just stepped round, or a press on the cable followed by an unplug
// before any draw held the buttons again (Bitcoin, 1aa6344). True: stop.
template <typename Store>
static inline bool restHoldsButtons(uint8_t &resting, bool onCharger, Store store) {
  if (resting == RESTING_NO) return false;
  if (!onCharger) return true;
  if (!store(RESTING_NO)) return true;
  resting = RESTING_NO;
  return false;
}
