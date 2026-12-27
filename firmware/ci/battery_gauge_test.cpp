// Host test for firmware/BitcoinChronograph/battery_gauge.h, run by build.sh
// before the sketch compiles:  c++ -I<sketch> battery_gauge_test.cpp
// The bars at every boundary, LOW's three wakes in and three wakes out, the
// reset rule, and the corner's words.
// Exit status: the number of failed checks.
#include <stdio.h>
#include <string.h>
#include "battery_gauge.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

// one LOW step per entry of v[], from a fresh state; returns LOW after each
static void run(const float *v, int n, bool *out, bool afterFirst = false,
                bool startLow = false) {
  bool low = startLow; uint8_t d = 0, u = 0;
  for (int i = 0; i < n; i++) {
    battLowStep(low, d, u, v[i], afterFirst && i == 0);
    out[i] = low;
  }
}

int main() {
  char what[160];
  // the bars: 3 >= 3.85, 2 >= 3.60, 1 >= 3.40, else 0; no reading -1
  struct { float v; int want; } B[] = {
    { 4.20f, 3 }, { 3.92f, 3 }, { 3.85f, 3 }, { 3.849f, 2 }, { 3.60f, 2 }, { 3.599f, 1 },
    { 3.40f, 1 }, { 3.399f, 0 }, { 3.00f, 0 }, { 0.60f, 0 }, { 0.5f, -1 }, { 0.0f, -1 }, { -1.0f, -1 },
  };
  for (auto &b : B) {
    snprintf(what, sizeof what, "bars: %.3f V raw is %d (got %d)", b.v, b.want, battBars(b.v));
    check(battBars(b.v) == b.want, what);
  }
  float nan = 0.0f / 0.0f;
  check(battBars(nan) == -1, "bars: NaN is no reading");
  check(BATT_BAR3_V == 3.85f && BATT_BAR2_V == 3.60f && BATT_BAR1_V == 3.40f &&
        BATT_LOW_V == 3.40f && BATT_LOW_OK_V == 3.50f && BATT_LOW_WAKES == 3,
        "the values OP approved for testing (3.85 / 3.60 / 3.40; LOW < 3.40 x3, >= 3.50 x3)");

  bool o[8];
  // entry: 1, 2 wakes below do nothing; the 3rd starts LOW
  { float v[] = { 3.39f, 3.39f, 3.39f };
    run(v, 3, o);
    check(!o[0] && !o[1] && o[2], "LOW: not after 1 or 2 low wakes, on the 3rd"); }
  // a wake at the line breaks the run: 3.40 is not below 3.40
  { float v[] = { 3.39f, 3.39f, 3.40f, 3.39f, 3.39f, 3.39f };
    run(v, 6, o);
    check(!o[2] && !o[3] && !o[4] && o[5], "LOW: a wake at 3.40 restarts the count"); }
  // between the lines, LOW neither starts nor ends
  { float v[] = { 3.45f, 3.45f, 3.45f, 3.45f };
    run(v, 4, o);
    check(!o[0] && !o[1] && !o[2] && !o[3], "LOW: never starts between 3.40 and 3.50");
    run(v, 4, o, false, true);
    check(o[0] && o[1] && o[2] && o[3], "LOW: never ends between 3.40 and 3.50 (hysteresis)"); }
  // exit: 1, 2 wakes at or above 3.50 keep it; the 3rd ends it
  { float v[] = { 3.50f, 3.50f, 3.50f };
    run(v, 3, o, false, true);
    check(o[0] && o[1] && !o[2], "LOW: kept after 1 or 2 recovered wakes, over on the 3rd"); }
  { float v[] = { 3.55f, 3.55f, 3.49f, 3.55f, 3.55f, 3.55f };
    run(v, 6, o, false, true);
    check(o[2] && o[3] && o[4] && !o[5], "LOW: a wake below 3.50 restarts the recovery count"); }
  // the step says when LOW changed, and only then
  { bool low = false; uint8_t d = 0, u = 0; int changes = 0;
    float v[] = { 3.3f, 3.3f, 3.3f, 3.3f, 3.6f, 3.6f, 3.6f, 3.6f };
    for (float x : v) if (battLowStep(low, d, u, x, false)) changes++;
    check(changes == 2 && !low, "LOW: in once, out once, reported each time"); }
  // after a reset: below the exit line, LOW at once; above it, the usual rules
  { float v[] = { 3.49f };
    run(v, 1, o, true);
    check(o[0], "after a reset: 3.49 V starts LOW at once (a reset is no way out of LOW)"); }
  { float v[] = { 3.50f, 3.39f, 3.39f, 3.39f };
    run(v, 4, o, true);
    check(!o[0] && !o[1] && !o[2] && o[3], "after a reset at 3.50 V: no LOW, then the usual 3 wakes"); }
  { float v[] = { 3.45f, 3.45f };
    bool low = true; uint8_t d = 0, u = 0;
    battLowStep(low, d, u, v[0], true);
    check(low, "after a reset, LOW already on: stays on"); }

  // the corner
  char t[10];
  battLowTag(t, sizeof t, -1, 65);   check(!strcmp(t, "LOW"), "tag: no age claim: LOW");
  battLowTag(t, sizeof t, 64, 65);   check(!strcmp(t, "LOW"), "tag: fresh under Saver (64 < 65): LOW");
  battLowTag(t, sizeof t, 65, 65);   check(!strcmp(t, "LOW 1H"), "tag: at the stale line, its age (65 min: LOW 1H)");
  battLowTag(t, sizeof t, 25, 20);   check(!strcmp(t, "LOW 25M"), "tag: stale under 60 min: LOW 25M");
  battLowTag(t, sizeof t, 600, 65);  check(!strcmp(t, "LOW 10H"), "tag: hours: LOW 10H");
  battLowTag(t, sizeof t, 99999, 65); check(!strcmp(t, "LOW 48H"), "tag: capped at 48H");
  check(strlen("LOW 48H") < sizeof t, "tag: the widest fits the corner's buffer");

  printf("battery_gauge_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
