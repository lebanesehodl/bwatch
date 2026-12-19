// The out-of-charge check that opens every face draw (drawFaceBody), and the
// rest it starts. Plain C++ with no Arduino in it, so firmware/ci/build.sh can
// test it on the build machine (firmware/ci/rest_guard_test.cpp and
// rest_boot_test.py) before the sketch compiles.
#pragma once
#include <stdint.h>

#define REST_GUARD_API 3       // 3: every rest holds until USB, kept in flash
                               //    with checked writes, held quietly

#define REST_EMPTY_V 3.36f     // a resting cell below this is out of charge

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
//   cold        tempMode == TEMP_COLD
//   readV()     the calibrated cell voltage, read at most once, and only
//               when no rest is up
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
//   3. A rest starts on a reading below REST_EMPTY_V, or on a brownout reset
//      (the reset is the proof: no reading needed). Flash first, then one
//      paint. A failed write still rests this run; only a reset can lose it.
//   4. A rest carried over (RTC on a wake, flash after a reset) is held
//      quietly: no paint, no read, no write. Repainting on every reset is
//      exactly the heavy load a weak cell cannot carry, and the library's
//      reset path would add a full refresh and a buzz of its own.
//   5. COLD. A cold cell sags without being empty, so on a deep-sleep wake
//      a low reading rests only when the wake before read low too
//      (coldLowVolt counts them). A true low-voltage boot, a run that began
//      with a reset, rests on its first low reading: the count went with RTC
//      memory, and the boot's radio is next. Once a rest is up, cold changes
//      nothing. The count goes back to 0 on a reading at or above empty, on
//      a charger and when a rest starts; updateTempMode() also clears it
//      whenever the case is not COLD.
template <typename ReadV, typename Store>
static inline int restGuard(uint8_t &resting, uint8_t &coldLowVolt,
                            bool onCharger, uint8_t &run, uint8_t kept,
                            bool cold, ReadV readV, Store store) {
  uint8_t r = run;
  run = RUN_WAKE;
  if (r != RUN_WAKE && kept != KEPT_NONE)        // the rest RTC memory lost
    resting = kept == KEPT_BROWNOUT ? RESTING_BROWNOUT : RESTING_FLAT;
  if (onCharger) {
    coldLowVolt = 0;
    if (resting == RESTING_NO) return RG_GO;
    if (!store(RESTING_NO)) return RG_HOLD;       // rule 2
    resting = RESTING_NO;
    return RG_GO;                                 // back to life
  }
  if (resting != RESTING_NO) return RG_HOLD;      // rule 4
  uint8_t enter = RESTING_BROWNOUT;
  if (r != RUN_BROWNOUT) {
    if (readV() >= REST_EMPTY_V) { coldLowVolt = 0; return RG_GO; }
    if (cold && r == RUN_WAKE && ++coldLowVolt < 2) return RG_GO;
    enter = RESTING_FLAT;
  }
  coldLowVolt = 0;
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
