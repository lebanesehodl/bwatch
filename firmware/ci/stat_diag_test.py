#!/usr/bin/env python3
"""Host test for the GPIO10 diagnostic (TEST IMAGE ONLY, fw/stat-diag).

The sketch's own chargeState(), cableGone(), cableOut() and the STAT_DIAG
block (statDiag(), statDiagRows()) are taken out of BitcoinChronograph.ino
unchanged and compiled against a pin model: CHG_STAT_PIN's mode is
tracked through every pinMode(), and analogRead()/analogReadMilliVolts()
put the pin in ANALOG mode, as the core's __adcAttachPin() does.

Checks:
  - stripped of its STAT_DIAG blocks, the sketch is #51 4468bbd byte for
    byte (sha256 below);
  - statDiag() leaves the pin as chargeState() leaves it (INPUT_PULLUP)
    and touches no other pin;
  - statDiag() writes nothing the watch keeps: every RTC variable
    chargeState() and the card read, and every member, is unchanged;
  - chargeState()'s verdicts and state are the same, step for step, with
    statDiag() run before and after every call as without it;
  - the counts: 16 pull-up reads, the medians of five, MAX only at 4095;
  - every row fits the panel (32 characters from x 8) at the extremes.

  stat_diag_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++]

Exit status: the number of failed checks (at most 125).
"""
import hashlib
import pathlib
import re
import subprocess
import sys

ino, sketch, work = (pathlib.Path(a) for a in sys.argv[1:4])
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
src = ino.read_text()

BASE_SHA256 = "690558a9fe8e012f4a8bfbdab81b27e1a7d61397d7a9a727e176e8e91e81fcaa"   # 4468bbd's sketch
src_fails = 0
src_checks = 0
stripped = re.sub(r"(?ms)^#if(?:ndef)? STAT_DIAG\b.*?^#endif  // STAT_DIAG[^\n]*\n", "", src)
ok = hashlib.sha256(stripped.encode()).hexdigest() == BASE_SHA256
print(("PASS" if ok else "FAIL") + " source: without its STAT_DIAG blocks the sketch is #51 4468bbd's, byte for byte")
src_fails += not ok; src_checks += 1
blocks = re.findall(r"(?ms)^#if(?:ndef)? STAT_DIAG\b.*?^#endif  // STAT_DIAG", src)
ok = len(blocks) == 3
print(("PASS" if ok else "FAIL") + f" source: three STAT_DIAG blocks (the switch, the reader, the card's rows): {len(blocks)}")
src_fails += not ok; src_checks += 1
diag = next((b for b in blocks if "void statDiag(StatDiag &d)" in b), "")
code = re.sub(r"//[^\n]*", "", diag)        # what it does, not what its comments say
for bad in ("RTC_DATA_ATTR", "Preferences", "nvs_", "WiFi", "chargeState(", "savePrefs", "putFloat", "putInt"):
    ok = bad not in code
    print(("PASS" if ok else "FAIL") + f" source: the reader has no {bad}")
    src_fails += not ok; src_checks += 1


def extract(sig):
    p = src.index(sig)
    q = src.index("\n  }\n", p) + len("\n  }")
    return src[p:q]


methods = "\n".join(extract(s) for s in ["  int chargeState() {", "  void cableOut() {", "  void cableGone() {"])
reader = diag.split("\n", 1)[1].rsplit("\n", 1)[0] if diag else "struct StatDiag {}; void statDiag(StatDiag &) {}"

pre = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
#include "charge_state.h"
#define USB_DET_PIN 21
#define CHG_STAT_PIN 10
#define USB_SETTLE_MIN 3
#define LOW 0
#define HIGH 1
enum { INPUT = 0x01, INPUT_PULLUP = 0x05, ANALOG = 0xC0, UNSET = -1 };
static int mode10 = UNSET, mode21 = UNSET, otherModes = 0, adcReads = 0, digReads10 = 0;
static bool usbIn = false;
static int lowPattern = 0;      // 0 never LOW, 1 always LOW, 2 every other read LOW (the
                                // counts only: a line that pulses with the reads, not with time)
static uint16_t adcRaw[5] = {4095,4095,4095,4095,4095}, adcMv[5] = {3100,3100,3100,3100,3100};
static int adcI = 0, adcJ = 0;
static unsigned long nowMs = 0;
unsigned long millis() { return nowMs; }
void delayMicroseconds(unsigned) {}
void pinMode(int p, int m) { if (p == CHG_STAT_PIN) mode10 = m; else if (p == USB_DET_PIN) mode21 = m; else otherModes++; }
int digitalRead(int p) {
  if (p == USB_DET_PIN) return usbIn ? 1 : 0;
  if (p != CHG_STAT_PIN) return 1;
  digReads10++;
  if (mode10 == ANALOG) return 0;               // the input is off in ANALOG mode
  bool low = lowPattern == 1 || (lowPattern == 2 && (digReads10 & 1));
  if (low) return 0;
  return 1;                                     // Hi-Z on the divider, with or without the pull-up
}
int analogRead(int p) { if (p == CHG_STAT_PIN) mode10 = ANALOG; adcReads++; return adcRaw[adcI++ % 5]; }
uint32_t analogReadMilliVolts(int p) { if (p == CHG_STAT_PIN) mode10 = ANALOG; adcReads++; return adcMv[adcJ++ % 5]; }
// the watch's RTC state that chargeState(), cableGone() and the card read
struct Rtc {
  bool chgSeenOn, chgLearned; uint32_t usbSeenWake, wakeMin, chgFromT, runStartT;
  int8_t chgFromPct, shownBattPct, runStartPct; uint8_t runProf, battProfile;
};
static Rtc rtc;
#define chgSeenOn rtc.chgSeenOn
#define chgLearned rtc.chgLearned
#define usbSeenWake rtc.usbSeenWake
#define wakeMin rtc.wakeMin
#define chgFromT rtc.chgFromT
#define runStartT rtc.runStartT
#define chgFromPct rtc.chgFromPct
#define shownBattPct rtc.shownBattPct
#define runStartPct rtc.runStartPct
#define runProf rtc.runProf
#define battProfile rtc.battProfile
struct W {
  bool plugInNow = false, dockAsked = false;
  uint32_t rtcNow() { return 1797600000u + nowMs / 1000; }
'''

post = r'''
};
typedef W::StatDiag StatDiag;
static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; std::printf("FAIL %s\n", what); }
}
static void resetAll() {
  memset(&rtc, 0, sizeof rtc); chgFromPct = -1; shownBattPct = -1; runStartPct = -1;
  mode10 = mode21 = UNSET; otherModes = adcReads = digReads10 = 0; usbIn = false; lowPattern = 0;
  adcI = adcJ = 0; nowMs = 0;
}
struct Step { int cs; Rtc r; bool plug, ask; };
// a plug-in on OP's pin, a working charge, a stop and an unplug, a replug
static std::vector<Step> run(bool withDiag) {
  resetAll(); W w; std::vector<Step> out;
  struct In { bool usb; int low; int mins; } seq[] = {
    {false,0,0},{true,0,0},{true,0,1},{true,0,5},{false,0,1},{true,1,1},{true,1,1},{true,1,1},
    {true,0,1},{true,0,4},{true,0,1},{false,0,1},{true,0,1},{true,1,0},{false,1,1},{true,0,6} };
  for (auto &s : seq) {
    usbIn = s.usb; lowPattern = s.low; nowMs += (unsigned long)s.mins * 60000UL; wakeMin += s.mins;
    StatDiag d;
    if (withDiag) w.statDiag(d);
    int cs = w.chargeState();
    if (withDiag) w.statDiag(d);
    int cs2 = w.chargeState();                   // the card's later calls in the same draw
    out.push_back({cs * 10 + cs2, rtc, w.plugInNow, w.dockAsked});
  }
  return out;
}
int main() {
  char what[200];
  W w; StatDiag d;
  // 1. the pin ends as chargeState() leaves it, every time, from any mode
  for (int from : { (int)UNSET, (int)INPUT, (int)INPUT_PULLUP, (int)ANALOG }) {
    resetAll(); usbIn = true; mode10 = from;
    w.statDiag(d);
    snprintf(what, sizeof what, "pin: from mode 0x%x, statDiag() leaves GPIO10 INPUT_PULLUP (0x%x), touching no other pin", from & 0xff, mode10);
    check(mode10 == INPUT_PULLUP && mode21 == UNSET && otherModes == 0, what);
  }
  // and the next chargeState() read is the one it would have been
  resetAll(); usbIn = true; lowPattern = 1; w.statDiag(d);
  int csAfter = w.chargeState();
  check(csAfter == CS_CHARGING, "pin: right after the reader, a LOW line still reads as charging");
  // 2. nothing kept is written: the RTC state and the members, byte for byte
  for (int lp : {0, 1, 2}) {
    resetAll(); usbIn = true; lowPattern = lp;
    wakeMin = 77; usbSeenWake = 70; chgFromT = 1797500000u; chgFromPct = 45; chgSeenOn = lp == 1;
    Rtc before = rtc; W w2; w2.plugInNow = true; w2.dockAsked = true;
    w2.statDiag(d);
    char rows[3][33]; W::statDiagRows(rows, d, chgSeenOn, 4.18f);
    snprintf(what, sizeof what, "state: pattern %d, the reader and its rows write no RTC state and no member", lp);
    check(memcmp(&before, &rtc, sizeof rtc) == 0 && w2.plugInNow && w2.dockAsked, what);
  }
  // 3. chargeState() decides the same, step for step, with the reader around every call
  std::vector<Step> a = run(false), b = run(true);
  bool same = a.size() == b.size();
  for (size_t i = 0; same && i < a.size(); i++)
    same = a[i].cs == b[i].cs && memcmp(&a[i].r, &b[i].r, sizeof(Rtc)) == 0 && a[i].plug == b[i].plug && a[i].ask == b[i].ask;
  check(same, "decisions: 16 steps (OP's pin, a charge, a stop, unplug, replug): the same verdicts and state with the reader as without");
  bool sawCharging = false, sawFull = false;
  for (auto &s : a) { if (s.cs / 10 == CS_CHARGING) sawCharging = true; if (s.cs / 10 == CS_FULL) sawFull = true; }
  check(sawCharging && sawFull, "decisions: the sequence reaches both CHARGING and FULL (the comparison is not vacuous)");
  // 4. the counts
  resetAll(); usbIn = true; lowPattern = 0; w.statDiag(d);
  check(d.n == 16 && d.puLow == 0 && d.np, "counts: a line never LOW reads 0/16 LOW, nopull H");
  resetAll(); usbIn = true; lowPattern = 1; w.statDiag(d);
  snprintf(what, sizeof what, "counts: a line held LOW reads 16/16 LOW (%u/%u), nopull L", d.puLow, d.n);
  check(d.puLow == 16 && !d.np, what);
  resetAll(); usbIn = true; lowPattern = 2; w.statDiag(d);
  snprintf(what, sizeof what, "counts: a line LOW every other read reads 8/16 LOW (%u/%u)", d.puLow, d.n);
  check(d.puLow == 8, what);
  resetAll(); { uint16_t r[5] = {10, 4095, 2000, 30, 2500}, m[5] = {9, 3100, 1700, 25, 2100};
    memcpy(adcRaw, r, sizeof r); memcpy(adcMv, m, sizeof m); }
  w.statDiag(d);
  snprintf(what, sizeof what, "counts: the medians of five (raw %u, %u mV), five reads of each (%d)", d.raw, d.mv, adcReads);
  check(d.raw == 2000 && d.mv == 1700 && adcReads == 10, what);
  // 5. the rows: MAX only at the top of the range, and every row fits
  char rows[3][33];
  d.puLow = 0; d.n = 16; d.np = true; d.mv = 3100; d.raw = 4095;
  W::statDiagRows(rows, d, false, 4.18f);
  std::printf("  rows at the top: '%s' | '%s' | '%s'\n", rows[0], rows[1], rows[2]);
  check(strstr(rows[1], " MAX") != nullptr, "rows: raw 4095 is marked MAX");
  d.raw = 4094; W::statDiagRows(rows, d, false, 4.18f);
  check(strstr(rows[1], "MAX") == nullptr, "rows: raw 4094 is not marked MAX");
  bool fit = true; size_t widest = 0;
  for (int pu : {0, 9, 16}) for (int np : {0, 1}) for (int mv : {0, 950, 3100, 9999, 65535})
    for (int raw : {0, 4094, 4095, 65535}) for (int seen : {0, 1}) for (float bat : {-1.0f, 0.0f, 4.2f, 9.99f, 42.0f}) {
      d.puLow = (uint8_t)pu; d.n = 16; d.np = np; d.mv = (uint16_t)mv; d.raw = (uint16_t)raw;
      memset(rows, 'x', sizeof rows);
      W::statDiagRows(rows, d, seen, bat);
      for (int i = 0; i < 3; i++) {
        size_t n = strnlen(rows[i], 33);
        if (n == 0 || n > 32 || 8 + (int)n * 6 > 200) { fit = false; continue; }
        if (n > widest) widest = n;
      }
      // and nothing was cut off: each row still ends the way it is written
      size_t n0 = strlen(rows[0]), n1 = strlen(rows[1]), n2 = strlen(rows[2]);
      if (!(rows[0][n0 - 1] == (np ? 'H' : 'L'))) fit = false;
      if (!((n1 >= 3 && !strcmp(rows[1] + n1 - 3, "MAX")) || (rows[1][n1 - 1] >= '0' && rows[1][n1 - 1] <= '9'))) fit = false;
      if (!(n2 >= 2 && !strcmp(rows[2] + n2 - 2, " V"))) fit = false;
    }
  snprintf(what, sizeof what, "rows: every row at every extreme fits the panel, none cut short (widest %zu of 32 characters)", widest);
  check(fit, what);
  std::printf("stat_diag_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
'''

work.mkdir(parents=True, exist_ok=True)
cpp = work / "stat_diag_test.cpp"
cpp.write_text(pre + methods + "\n" + reader + post)
exe = work / "stat_diag_test"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-Wno-format-truncation", "-I", str(sketch), str(cpp), "-o", str(exe)], check=True)
rc = subprocess.run([str(exe)]).returncode
print(f"stat_diag_test source: {src_checks} checks, {src_fails} failed")
sys.exit(min(125, rc + src_fails))
