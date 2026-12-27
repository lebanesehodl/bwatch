// Host test for diag_record.h, run by build.sh: the record's own rules.
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string>
#include "diag_record.h"

static int checks = 0, failed = 0;
static void check(bool ok, const char *what) {
  ++checks;
  if (!ok) { ++failed; std::printf("FAIL %s\n", what); }
}
// measured with room to spare: a line longer than About's would show here, not be cut
static std::string line(const DiagRec &d, uint8_t st) {
  char b[96]; diagLine(b, sizeof b, d, st); return b;
}

int main() {
  // reading a blob
  { DiagRec d; memset(&d, 0x5A, sizeof d);
    check(diagFrom(d, false, true, 0) == DS_NONE && d.ver == DIAG_VER && d.rstCount == 0 && d.route == DR_NONE,
          "no record yet: a fresh one, NONE"); }
  { DiagRec d = diagFresh(); d.rstCount = 7;
    check(diagFrom(d, false, false, sizeof d) == DS_UNKNOWN && d.rstCount == 0, "a read error: UNKNOWN, nothing kept"); }
  { DiagRec d = diagFresh(); d.rstCount = 7;
    check(diagFrom(d, true, false, sizeof d - 1) == DS_UNKNOWN && d.rstCount == 0, "another size: UNKNOWN"); }
  { DiagRec d = diagFresh(); d.ver = DIAG_VER + 1; d.rstCount = 7;
    check(diagFrom(d, true, false, sizeof d) == DS_UNKNOWN && d.rstCount == 0, "another version: UNKNOWN"); }
  { DiagRec d = diagFresh(); d.rstCount = 7;
    check(diagFrom(d, true, false, sizeof d) == DS_OK && d.rstCount == 7, "a good record: OK, as it is"); }

  // resets
  { DiagRec d = diagFresh();
    bool w1 = diagNoteReset(d, 1, 100), w2 = diagNoteReset(d, 4, 200);
    check(w1 && w2 && d.rstWhy == 4 && d.rstCount == 2 && d.rstAt == 200, "resets: the last reason, every one counted");
    int writes = 0;
    for (int i = 0; i < 400; i++) writes += diagNoteReset(d, 4, 300 + i);
    check(DIAG_RST_MAX == 15 && d.rstCount == 15 && writes == 13, "a reset loop: counted to 15, then no more writes");
    check(!diagNoteReset(d, 9, 999) && d.rstWhy == 4 && d.rstCount == 15 && d.rstAt != 999,
          "...and none for a new reason either: one global stop (A)"); }
  { DiagRec d = diagFresh(); int writes = 0;          // a loop that alternates its reason
    for (int i = 0; i < 400; i++) writes += diagNoteReset(d, i % 2 ? 4 : 9, i);
    check(writes == 15 && d.rstCount == 15, "a loop alternating PANIC and BRWN: 15 writes in all"); }

  // rests
  { DiagRec d = diagFresh();
    diagEnter(d, DR_TWO_WAKES, 8, 4, 1, 0, 3.284f, 3.271f, 3.296f, 5000);
    check(d.route == DR_TWO_WAKES && d.why == 8 && d.wake == 4 && d.lowWakes == 1 && d.vMed == 3284 &&
          d.vLo == 3271 && d.vHi == 3296 && d.open == 1 && d.restCount == 1 && d.restAt == 5000,
          "an entry: its route, causes, count before it, readings, open");
    check(!diagHeld(d, 1, 0, 1, 6000) && d.route == DR_TWO_WAKES && d.restAt == 5000,
          "a held rest with the entry on record: the entry stays");
    check(diagCleared(d) && d.open == 0 && d.route == DR_TWO_WAKES && d.vMed == 3284,
          "USB ends it: closed, the entry still readable");
    check(!diagCleared(d), "...once");
    check(diagHeld(d, 1, 0, 3, 7000) && d.route == DR_HELD && d.kept == 3 && d.vMed == 0 && d.open == 1 &&
          d.restCount == 2, "a held rest with none on record: HELD, what flash said, no reading");
    check(!diagHeld(d, 1, 0, 3, 8000) && d.restAt == 7000, "...noted once"); }
  { DiagRec d = diagFresh();
    diagEnter(d, DR_BROWNOUT, 9, 0, 0, 0, -1.0f, 0, 0, 0);
    check(d.vMed == 0 && d.vLo == 0 && d.vHi == 0, "a brownout entry: no reading, as the check took none"); }
  check(diagMv(0.4f) == 0 && diagMv(-1.0f) == 0 && diagMv(99.0f) == 0 && diagMv(10.0f) == 0 &&
        diagMv(3.9204f) == 3920 && diagMv(9.99f) == 9990, "millivolts: none below 0.5 V or past 9.99, else rounded");

  // About's line
  { DiagRec d = diagFresh();
    check(line(d, DS_NONE) == "BOOT --  REST --", "nothing yet");
    check(line(d, DS_UNKNOWN) == "DIAG UNKNOWN" && line(d, DS_UNREAD) == "DIAG UNKNOWN", "unreadable: UNKNOWN, nothing else");
    check(line(d, DS_FAILED) == "DIAG WRITE FAILED", "a failed write: says so");
    diagNoteReset(d, 4, 1); diagNoteReset(d, 4, 2); diagNoteReset(d, 4, 3);
    diagEnter(d, DR_TWO_WAKES, 8, 4, 1, 0, 3.284f, 3.27f, 3.30f, 9);
    check(line(d, DS_OK) == "BOOT PANIC x3  REST 2WAKE 3.28V", "a reset and a rest");
    diagEnter(d, DR_BROWNOUT, 9, 0, 0, 0, -1, 0, 0, 9);
    check(line(d, DS_OK) == "BOOT PANIC x3  REST BRWN", "a brownout rest: no figure");
    for (int i = 0; i < 40; i++) diagNoteReset(d, 4, 10 + i);
    check(line(d, DS_OK) == "BOOT PANIC x15+  REST BRWN", "the count at its stop: x15+");
    diagEnter(d, DR_RESET_LOW, 1, 0, 0, 0, 3.214f, 3.18f, 3.25f, 9); d.rstWhy = 1;
    check(line(d, DS_OK) == "BOOT PWRON x15+  REST 1LOW 3.21V", "the longest real line: 32"); }
  { size_t worst = 0;                    // every reason, route, count and figure
    for (int r = 0; r <= 11; r++) for (int ro = 0; ro <= 5; ro++) for (int c : {1, 9, 14, 15, 99, 255})
      for (int mv : {0, 3284, 9990, 9999, 65535}) {               // stored values, reachable or not
        DiagRec d = diagFresh(); d.rstWhy = r; d.rstCount = c; d.route = ro; d.vMed = (uint16_t)mv;
        worst = std::max(worst, line(d, DS_OK).size());
      }
    char w[48]; std::snprintf(w, sizeof w, "every line fits the 6 px font's 33 (longest %u)", (unsigned)worst);
    check(worst <= DIAG_LINE_MAX, w); }
  check(!strcmp(diagResetName(1), "PWRON") && !strcmp(diagResetName(9), "BRWN") && !strcmp(diagResetName(10), "SDIO") &&
        !strcmp(diagResetName(11), "?") && !strcmp(diagWakeName(4), "TIMER") && !strcmp(diagWakeName(0), "BOOT") &&
        !strcmp(diagRouteName(2), "1LOW") && !strcmp(diagRouteName(3), "2WAKE") && !strcmp(diagRouteName(9), "?"),
        "names: IDF v4.4's reasons and causes, anything else ?");
  std::printf("diag_record_test: %d checks, %d failed\n", checks, failed);
  return failed ? 1 : 0;
}
