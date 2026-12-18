// What the charger is doing, from the charge IC's status pin alone. Plain
// C++ with no Arduino in it, so firmware/ci/build.sh can test it on the
// build machine (firmware/ci/charge_state_test.cpp, and the sketch's own
// battery code in firmware/ci/charge_path_test.py) before the sketch
// compiles.
//
// The pin is open-drain with a pull-up: LOW while the IC charges, released
// HIGH otherwise. HIGH therefore means any of: the charge finished, it has
// not started yet, it never will (the cell is above the IC's recharge
// threshold, a weak supply), or the line does not reach the pin at all.
// Some units never pull it LOW, though they charge (Dec 18: OP's watch,
// 10% to 3.92 V on the cable with the pin HIGH the whole time).
//
// The ADC cannot settle any of that: with the cable in it reads the
// charger's rail (about 3.92 V on this board), never the cell. Until Dec 18
// a HIGH pin after the settle counted as full whenever that rail reading
// passed 4.15 V calibrated, so on such a unit every plug-in read 100% after
// three minutes, and opened the realtime dock, whatever the cell held.
//
// So full has to come from the IC itself: it was seen charging on this
// plug-in, and has stopped. Anything else with the cable in is UNKNOWN,
// never full, and never "charging" either.
#pragma once

enum { CS_CELL = 0,       // no cable: running on the cell
       CS_CHARGING = 1,   // the IC says it is charging
       CS_FULL = 2,       // the IC charged on this plug-in, and stopped
       CS_UNKNOWN = 3 };  // cable in, the IC says nothing we can use

// usb        the cable is in
// statLow    the status pin reads LOW now
// chgSeenOn  the pin read LOW at some point on this plug-in (kept by the
//            caller in RTC memory; cleared here when the cable comes out)
// settled    the cable has been in for USB_SETTLE_MIN: a LOW then HIGH
//            sooner than that is a top-off or a glitch, not yet a finish
static inline int chargeVerdict(bool usb, bool statLow, bool &chgSeenOn,
                                bool settled) {
  if (!usb) { chgSeenOn = false; return CS_CELL; }
  if (statLow) { chgSeenOn = true; return CS_CHARGING; }
  if (!chgSeenOn) return CS_UNKNOWN;          // never seen charging: no claim
  return settled ? CS_FULL : CS_UNKNOWN;
}

// What the watch says about it (Voice's copy, Lead-approved Dec 18). Nothing
// here claims charging unless the IC does, and nothing claims full unless the
// IC finished a charge it was seen doing.
//
// The corner tag on the cable: CHG only while the IC says it is charging;
// USB otherwise (no signal, a stop not yet confirmed, or finished). Not for
// the cell: the caller shows its own tag there.
static inline const char *chargeTag(int cs) {
  return cs == CS_CHARGING ? "CHG" : "USB";
}

// About's status line on the cable (9 pt bold mono, at most 18 characters,
// the case temperature after it when it fits). UNKNOWN has two causes: the
// pin was never LOW on this plug-in (no signal at all), or it was LOW and has
// gone HIGH before the cable settled (a stop being confirmed).
static inline const char *chargeAboutLine(int cs, bool chgSeenOn) {
  switch (cs) {
    case CS_CHARGING: return "USB  CHARGING";
    case CS_FULL:     return "USB  FULL";
    case CS_UNKNOWN:  return chgSeenOn ? "USB  CHECKING" : "USB  FULL UNKNOWN";
    default:          return "";
  }
}
#define CHARGE_ABOUT_MAX 18    // characters on that line
