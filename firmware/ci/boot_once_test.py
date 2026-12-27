#!/usr/bin/env python3
"""Host test: the automatic startup block runs once per run, run by build.sh.

drawFaceBody()'s startup block (the `if` around bootAnimation(): the panel
reset, the FIAT faces' asks, the animation, paintedDark / qrDrawnIdx and
the conditional SYNCING screen) is taken from BitcoinChronograph.ino
unchanged, with the latch it is guarded by when there is one, and compiled
against counting stubs. esp_reset_reason() holds for a whole run, and a run
that began with a reset can draw many times without sleeping (the dock's
redraws and the unplug's, the vigil, the wallet's re-render). Each draw ran
the whole block again before the latch (Bitcoin at ee9058e, OP's unplug
report on Dec 27).

For every reset reason: the first draw does it all once, and two later
draws in the same run (the dock, the unplug) do none of it, whatever they
find; a deep-sleep wake never does it; the sync screen's own conditions
hold on the first draw; a new run (a new reset) does it again. Source: the
latch is a plain member (not RTC), the block's first statement sets it, and
the Start Screen preview does not touch it.

  boot_once_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++]
"""
import os
import re
import subprocess
import sys

ino, sketch, work = sys.argv[1:4]
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
src = open(ino).read()
fails = []


def static(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def block_at(text, a):
    """From text[a] (an `if`) to its matching brace; comments and strings skipped."""
    depth, i, started = 0, a, False
    while True:
        c = text[i]
        if c == "{":
            depth += 1; started = True
        elif c == "}":
            depth -= 1
            if started and depth == 0:
                return text[a:i + 1]
        elif c == "/" and text[i + 1] == "/":
            i = text.index("\n", i) - 1
        elif c == '"':
            i += 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        i += 1


# the startup block: the `if` after "BITCOIN IS TIME on every true boot" in drawFaceBody
body_at = src.find("  void drawFaceBody() {")
note = src.find("// BITCOIN IS TIME on every true boot", body_at)
m = re.compile(r"\n    if \(").search(src, note)          # the first statement after its comment
static(body_at >= 0 and note > body_at and m is not None, "source: the startup block is found in drawFaceBody")
blk = block_at(src, m.start() + 1) if m else "if (false) {}"
static("bootAnimation();" in blk and "panelReset();" in blk and "syncBegin();" in blk and
       "esp_reset_reason() != ESP_RST_DEEPSLEEP" in blk.split("{", 1)[0],
       "source: the block tests the reset reason and holds the panel reset, the animation and the sync screen")
latch = re.search(r"\n  bool bootBlockDone = false;", src)
static(latch is not None and src.rfind("RTC_DATA_ATTR", 0, latch.start()) < src.rfind("\n", 0, latch.start() + 1)
       and "RTC_DATA_ATTR bool bootBlockDone" not in src and "static bool bootBlockDone" not in src,
       "source: the latch is a plain member of the watch, not RTC and not static")
static(re.match(r"\s*if \(!bootBlockDone && esp_reset_reason\(\) != ESP_RST_DEEPSLEEP\) \{\s*bootBlockDone = true;", blk)
       is not None, "source: the block's own test reads the latch and its first statement sets it")
ss = src.find("  void startScreenScreen() {")
static(ss >= 0 and "bootBlockDone" not in block_at(src, ss) and "bootSeq(" in block_at(src, ss),
       "source: the Start Screen preview plays its sequence with no say from the latch")
nocomment = re.sub(r"//[^\n]*", "", src)
static(nocomment.count("bootBlockDone") == (3 if latch else 0) and nocomment.count("bootBlockDone") == blk.count("bootBlockDone") + 1
       if latch else False, "source: the latch is used by the block alone (its test and its set) and declared once")

cpp = r'''
#include <cstdio>
#include <cstdint>
typedef enum { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC, ESP_RST_INT_WDT,
               ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_DEEPSLEEP, ESP_RST_BROWNOUT, ESP_RST_SDIO,
               ESP_RST_USB } esp_reset_reason_t;           // IDF v4.4's order
static esp_reset_reason_t why = ESP_RST_POWERON;
esp_reset_reason_t esp_reset_reason() { return why; }
enum { M_HGHT, M_FMKT, M_FBSK, NUM_MODES };
struct Watch {
''' + (latch.group(0).strip() + "\n" if latch else "") + r'''
  // RTC (as a run finds it) and the counters
  bool haveData = false, forceFetch = false, offlineOn = false, fiatOn = true, fiatAsk = false;
  bool paintedDark = false, syncOn = false;
  int qrDrawnIdx = 5;
  uint32_t fiMktWake = 9, fiLiveWake = 9, fiBskWake = 9;
  int resets = 0, anims = 0, syncs = 0;
  void panelReset() { ++resets; }
  void bootAnimation() { ++anims; }
  void syncBegin() { ++syncs; syncOn = true; }
  bool offline() { return offlineOn; }
  bool faceShown(int m) { return fiatOn && (m == M_FMKT || m == M_FBSK); }
  void draw() {
''' + blk + r'''
  }
};
static int checks = 0, failed = 0;
static void check(bool ok, const char *what) { ++checks; if (!ok) { ++failed; std::printf("FAIL %s\n", what); } }

int main() {
  char l[200];
  const esp_reset_reason_t R[] = { ESP_RST_UNKNOWN, ESP_RST_POWERON, ESP_RST_EXT, ESP_RST_SW, ESP_RST_PANIC,
                                   ESP_RST_INT_WDT, ESP_RST_TASK_WDT, ESP_RST_WDT, ESP_RST_BROWNOUT,
                                   ESP_RST_SDIO, ESP_RST_USB };
  for (esp_reset_reason_t r : R) {
    why = r; Watch w;
    w.draw();                                           // the run's first draw
    bool first = w.resets == 1 && w.anims == 1 && w.syncs == 1 && w.fiatAsk &&
                 w.fiMktWake == 0 && w.fiLiveWake == 0 && w.fiBskWake == 0 && w.paintedDark && w.qrDrawnIdx == -1;
    // what the run did after it: the sync failed (no data), a fetch filled FIAT's clock, the face is up
    w.syncOn = false; w.fiatAsk = false; w.fiMktWake = 7; w.paintedDark = false; w.qrDrawnIdx = 2;
    w.forceFetch = true;                                // a long UP on the dock
    w.draw();                                           // the dock's redraw
    w.draw();                                           // the unplug's
    std::snprintf(l, sizeof l, "reset %d: the first draw does it all once", (int)r);
    check(first, l);
    std::snprintf(l, sizeof l, "reset %d: two later draws in the run do none of it (got %d resets, %d animations, %d syncs)",
                  (int)r, w.resets, w.anims, w.syncs);
    check(w.resets == 1 && w.anims == 1 && w.syncs == 1 && !w.fiatAsk && w.fiMktWake == 7 &&
          !w.paintedDark && w.qrDrawnIdx == 2 && !w.syncOn, l);
    Watch n; n.draw();                                  // a new reset: a new run
    std::snprintf(l, sizeof l, "reset %d: the next reset's run does it again", (int)r);
    check(n.resets == 1 && n.anims == 1 && n.syncs == 1, l);
  }
  { why = ESP_RST_DEEPSLEEP; Watch w;
    for (int i = 0; i < 3; i++) w.draw();
    check(w.resets == 0 && w.anims == 0 && w.syncs == 0 && !w.fiatAsk && w.fiMktWake == 9 && !w.paintedDark &&
          w.qrDrawnIdx == 5, "a deep-sleep wake: none of it, on any draw"); }
  // the sync screen's own conditions, on the first draw, unchanged
  struct { bool have, force, off; int want; const char *name; } S[] = {
    { false, false, false, 1, "no data" }, { true, false, false, 0, "data, nothing asked" },
    { true, true, false, 1, "data, a fetch asked" }, { false, false, true, 0, "OFFLINE, no data" },
    { false, true, true, 0, "OFFLINE, a fetch asked" } };
  for (auto &c : S) {
    why = ESP_RST_POWERON; Watch w; w.haveData = c.have; w.forceFetch = c.force; w.offlineOn = c.off;
    w.draw(); w.draw();
    std::snprintf(l, sizeof l, "a true boot, %s: the sync screen %s, once at most (got %d)",
                  c.name, c.want ? "shows" : "does not show", w.syncs);
    check(w.syncs == c.want && w.anims == 1, l);
  }
  { why = ESP_RST_POWERON; Watch w; w.fiatOn = false; w.draw();
    check(w.anims == 1 && !w.fiatAsk && w.fiMktWake == 9, "no FIAT face shown: no FIAT asks, the rest as ever"); }
  std::printf("boot_once_test: %d checks, %d failed\n", checks, failed);
  return failed ? 1 : 0;
}
'''

os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "boot_once_test.cpp")
exe = os.path.join(work, "boot_once_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", sketch, cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("boot_once_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
