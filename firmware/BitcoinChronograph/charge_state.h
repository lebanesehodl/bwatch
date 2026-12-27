// What the watch knows about power on a Watchy V3: whether the USB cable is
// in (GPIO21, USB_DET_PIN), and nothing else. Plain C++ with no Arduino in
// it, so firmware/ci/build.sh can test it on the build machine
// (firmware/ci/charge_state_test.cpp, and the sketch's own battery code in
// firmware/ci/charge_path_test.py) before the sketch compiles.
//
// The V3 cannot report charging or full (OP's reading of the SQFMI v3 Rev 3.0
// schematic, Dec 27, 2026): GPIO10 sits on a divider, R5 51K from VBUS and R6
// 100K in series to the TP4054's STAT pin. While the TP4054 charges it pulls
// its STAT low and the node still reads about 3.3 V; when it finishes, VBUS
// pulls the node high. HIGH either way, and the ADC saturates on both. So the
// firmware never reads GPIO10: the cable is in, or it is not. On the cable
// there is no level at all (the ADC reads the charger's rail): the glyph is
// the bolt. Only the cell, off the cable, is measured (battery_gauge.h).
#pragma once

enum { CS_CELL = 0,       // no cable: running on the cell
       CS_USB  = 1 };     // the cable is in; nothing more is known

// The corner tag on the cable. Not for the cell: the caller shows its own tag
// there.
static inline const char *chargeTag(int cs) {
  return cs == CS_USB ? "USB" : "";
}

// About's status line on the cable (9 pt bold mono, at most 18 characters,
// the case temperature after it when it fits: short enough that it always
// does, " -15C" included). The cable is all it can say: the ADC reads the
// charger's rail while it is in, never the cell, so no voltage is shown
// there either.
static inline const char *chargeAboutLine(int cs) {
  return cs == CS_USB ? "USB  CABLE" : "";   // OP's choice, Dec 27
}
#define CHARGE_ABOUT_MAX 18    // characters on that line
