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
#include <stdio.h>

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

// ---- The charging card --------------------------------------------------
// What the face shows on the cable when the dock is not open: it replaces
// the face body, under the status row. Voice's copy with Lead's
// clarifications (Dec 18), word for word. One rule for every number on it:
//   ~58%  an estimate from time on the cable (CHARGING only)
//   58%   a voltage-derived reading taken on battery
//   --%   no reading
// and nothing read from the USB rail, which the ADC sees with the cable in.
// UNKNOWN shows how long the cable has been in and the last reading on
// battery, with no estimate: the IC has said nothing, so nothing animates.
//
// Pure: the sketch passes in what it knows (chargeState(), its plug-in
// history, batteryPctShown()), and draws what comes back (drawChargeCard()).
enum { CC_UNKNOWN,     // pin never LOW on this plug-in
       CC_CHECKING,    // LOW, then HIGH before the cable settled
       CC_CHARGING,    // the IC says charging
       CC_TOPUP,       // charging again after a FULL on this plug-in
       CC_FULL };      // the IC charged and stopped

static inline int chargeCardKind(int cs, bool chgSeenOn, bool chgLearned) {
  if (cs == CS_FULL) return CC_FULL;
  if (cs == CS_CHARGING) return chgLearned ? CC_TOPUP : CC_CHARGING;
  return chgSeenOn ? CC_CHECKING : CC_UNKNOWN;
}

#define CARD_BIG_MAX   18      // 9 pt bold mono on the 200 px panel
#define CARD_SMALL_MAX 33      // the 6 px built-in font
#define CARD_DOCK      "[OPEN DOCK]"                    // beside DOWN
#define CARD_WIFI      "Live Wi-Fi may slow charging"
#define CARD_COLD      "TOO COLD TO CHARGE"            // the face's own warning

struct ChargeCard {
  int  kind;
  char big[4][CARD_BIG_MAX + 1];   // 9 pt lines, top down
  int  nBig;
  const char *small[3];            // 6 px lines under them
  int  nSmall;
  bool wifi;                       // CARD_WIFI above the dock label
};

// "On USB 42 min", "On USB 1h 05m"; just "On USB" when the plug-in time is
// not known (the clock was not sane when the cable went in)
static inline void chargeCardUsbLine(char *out, long usbMin) {
  if (usbMin < 0) { snprintf(out, CARD_BIG_MAX + 1, "On USB"); return; }
  if (usbMin < 60) { snprintf(out, CARD_BIG_MAX + 1, "On USB %ld min", usbMin); return; }
  long h = usbMin / 60; if (h > 999) h = 999;
  snprintf(out, CARD_BIG_MAX + 1, "On USB %ldh %02ldm", h, usbMin % 60);
}

// cs, chgSeenOn, chgLearned  the charge state and its plug-in history
// pct, est    batteryPctShown() and battEstimated: on CHARGING the capped
//             estimate (-1 when the start is unknown); on UNKNOWN the last
//             reading on battery
// startPct    the plug-in's start, the last reading on battery (chgFromPct)
// usbMin      minutes since the cable went in, -1 if not known
// cold        the case reads at or below 0 C: the face's own warning, shown
//             again here (a case temperature, not the IC's verdict)
static inline void chargeCard(ChargeCard &c, int cs, bool chgSeenOn,
                              bool chgLearned, int pct, bool est,
                              int startPct, long usbMin, bool cold) {
  c.kind = chargeCardKind(cs, chgSeenOn, chgLearned);
  c.nBig = 0; c.nSmall = 0; c.wifi = false;
  char usb[CARD_BIG_MAX + 1]; chargeCardUsbLine(usb, usbMin);
  char batt[CARD_BIG_MAX + 1];
  if (startPct >= 0 && startPct <= 100)
    snprintf(batt, sizeof batt, "On battery: %d%%", startPct);
  else snprintf(batt, sizeof batt, "On battery: --%%");
  #define CARD_BIG(s) snprintf(c.big[c.nBig++], CARD_BIG_MAX + 1, "%s", (s))
  switch (c.kind) {
    case CC_UNKNOWN:
      CARD_BIG("USB POWER"); CARD_BIG("FULL UNKNOWN"); CARD_BIG(usb); CARD_BIG(batt);
      c.small[c.nSmall++] = "Charge chip gives no signal";
      c.wifi = true;
      break;
    case CC_CHECKING:
      CARD_BIG("CHARGER STOPPED"); CARD_BIG(usb); CARD_BIG(batt);
      c.small[c.nSmall++] = "Confirming charge";
      c.wifi = true;
      break;
    case CC_CHARGING: {
      CARD_BIG("CHARGING");
      char fig[CARD_BIG_MAX + 1];
      if (pct >= 0 && est) {
        snprintf(fig, sizeof fig, "~%d%%", pct > 95 ? 95 : pct);   // the cap, here too
        CARD_BIG(fig); CARD_BIG(usb);
        c.small[c.nSmall++] = "Estimate, capped at 95%";
        c.small[c.nSmall++] = "Read on battery once unplugged";
      } else {
        CARD_BIG("--%"); CARD_BIG(usb);
        c.small[c.nSmall++] = "Start level unknown";
      }
      c.wifi = true;
      break;
    }
    case CC_TOPUP:
      CARD_BIG("FULL"); CARD_BIG("100%"); CARD_BIG(usb);
      c.small[c.nSmall++] = "Topping up";
      c.wifi = true;
      break;
    default:                                        // CC_FULL
      CARD_BIG("FULL"); CARD_BIG("100%"); CARD_BIG(usb);
      c.small[c.nSmall++] = "Charger reports finished";
      c.small[c.nSmall++] = "Opening DOCK...";
      break;                                        // realtime: no Wi-Fi line
  }
  #undef CARD_BIG
  if (cold && c.nSmall < 3) c.small[c.nSmall++] = CARD_COLD;
}
