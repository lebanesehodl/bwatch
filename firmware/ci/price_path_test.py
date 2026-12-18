#!/usr/bin/env python3
"""The price path as the sketch runs it, on the host.

readRates(), fetchCandles() and priceObserved() are taken out of
BitcoinChronograph.ino unchanged and built against the pinned ArduinoJson
with stand-ins for the radio, the RTC and the motor. The periodic fetch
(fetchAll: candles, other network work, then priceObserved) and the dock's
poll (readRates, then priceObserved) are both run in their real order.
Then, from the source itself: PRC's 24H pair (dayAgoUsd, dayAgoFull,
btcChange24h) is written only by priceObserved and the reset (a candle
answer changes the chart and the closes kept, nothing PRC shows), and
fetchAll and the dock each make one observation.

This keeps Bitcoin's reproductions on #44 as part of the build:
selection_review.py at 491a0f7; the fetchAll-order check at e16b299 (PRC
kept +5.2632 % beside the $100,000 close priceObserved had just chosen);
and the candle-only check at d9ca036 (a new candle answer, then failed
rates: PRC went to +10 % while the price shown stayed $100,000).

usage: price_path_test.py <sketch.ino> <ArduinoJson/src> <sketch dir> <work dir>
"""
import os
import re
import subprocess
import sys

ino, aj, sketch, work = sys.argv[1:5]
cxx = os.environ.get("CXX", "c++")
src = open(ino).read()
# the source checks read code, not what the comments say about it
code = "\n".join(re.sub(r"//.*$", "", l) for l in src.split("\n"))
lines = code.split("\n")
fails = []


def static(ok, label):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        fails.append(label)


def extract(start, end):
    a = src.index(start)
    return src[a:src.index(end, a)].rstrip()


# ---- from the source: one publisher of the 24H pair, one observation each ----
fn = re.compile(r"^  [A-Za-z_][\w\s\*&:<>,]*?\b(\w+)\s*\([^;]*\)\s*(const\s*)?\{")
writers = set()
for i, l in enumerate(lines):
    if l.startswith("RTC_DATA_ATTR"):
        continue
    if re.search(r"\b(btcChange24h|dayAgoUsd|dayAgoFull)\s*=(?!=)", l):
        j = i
        while j >= 0 and not fn.match(lines[j]):
            j -= 1
        writers.add(fn.match(lines[j]).group(1) if j >= 0 else "?")
static(writers == {"priceObserved", "sanitizeState"},
       "source: only priceObserved (and the reset) writes PRC's 24H pair (%s)"
       % ", ".join(sorted(writers)))
static(not re.search(r"\b(refresh24h|refreshDayAgo|dayAgoAt)\s*\(", code),
       "source: no second 24H refresh at another moment")
fa = code[code.index("  bool fetchAll("):]
fa = fa[:fa.index("\n  }\n")]
static(fa.count("priceObserved(") == 1 and fa.count("readRates(") == 0,
       "source: fetchAll makes one observation, after its network work")
static(code.count("priceObserved(usdNow)") == 2,
       "source: two observations in all, fetchAll's and the dock's")
dock = code[code.index("if (readRates(http, &usdNow)) {"):]
dock = dock[:dock.index("\n        }")]
static(dock.count("priceObserved(usdNow)") == 1,
       "source: the dock's poll observes its own fresh price once")

funcs = "\n".join([
    extract("  bool readRates(HTTPClient &http, float *usdNow)", "\n  bool fetchRates("),
    extract("  bool fetchCandles(WiFiClientSecure &client)", "\n  // ---------------- data ----------------"),
    extract("  void priceObserved(float usd)", "\n  // Unix time now,"),
])
a = src.index("const char *CUR_CODES[NUM_CUR]")
codes = src[a:src.index(";", a) + 1]

cpp = r'''
#include <cstdio>
#include <cstdint>
#include <cmath>
#include <string>
#include <cstring>
#include "price_input.h"
#include "event_queue.h"
using String = std::string;
static String response;
struct WiFiClientSecure {};
struct HTTPClient {
  void setConnectTimeout(int) {}
  bool begin(WiFiClientSecure &, const char *) { return true; }
  int GET() { return 200; }
  String getString() { return response; }
  void end() {}
};
struct SerialStub {
  void println(const char *) {}
  template <typename... A> void printf(const char *, A...) {}
} Serial;
#define NUM_CUR 20
#define SPARK_POINTS 48
float fxRate[NUM_CUR] = {}, spark[SPARK_POINTS] = {};
float dayAgoUsd = 0, btcChange24h = 0, priceAnchor = 0;
bool dayAgoFull = false; int sparkHead = 0;
uint32_t candleWake = 0, wakeMin = 1000, pxTgtUsd = 0, evPxAt = 0, evPxT = 0, ev24T = 0;
uint8_t pxTgtDir = 0, px24State = PX24_SEEDED, pxStepUnit = PX_STEP_OFF, evPxDir = 0;
uint16_t px24Pct10 = 50, priceStep = 1000, pxStepPct10 = 10, ev24At = 0;
float evPxSeen = 0, ev24Seen = 0, ev24From = 0; int8_t ev24Dir = 0;
PxDayRefs dayRefs = {};
uint32_t mockUtc = 0; ev_t fired = 0; int buzzes = 0;
uint32_t rtcUtcNow() { return mockUtc; }
void savePrefs() {}
void fireEvent(ev_t ev, bool) { fired |= ev; }
void playEventBuzz(int) { buzzes++; }
void vibMotor(int, int) { buzzes++; }
void delay(int) {}
''' + codes + "\n" + funcs + r'''

static int checks = 0, fails = 0;
static void check(bool ok, const char *label) {
  ++checks; if (!ok) ++fails;
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", label);
}
static const uint32_t S0 = 1800000000U;
// 30 hourly rows from S0 back; row 25 (closing exactly 24 h before S0) at
// 95,000, every other close 100,000: before :30 past S0 the day-ago close
// is 95,000, after it 100,000 (Bitcoin's fixture).
static String candles() {
  String b = "[";
  for (int k = 0; k < 30; ++k) {
    if (k) b += ",";
    b += "[" + std::to_string((long long)S0 - 3600LL * k) + ",90000,110000,100000," +
         (k == 25 ? "95000" : "100000") + ",1]";
  }
  return b + "]";
}
static String rates(const char *usd) {
  return std::string("{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"") + usd + "\"}}}";
}
static bool pair(float day, float pct) {   // PRC's pair as published
  return dayAgoUsd == day && fabsf(btcChange24h - pct) < 0.0005f && dayAgoFull == (day > 0);
}
static void fresh() {                      // a new wake's state
  dayAgoUsd = 0; btcChange24h = 0; dayAgoFull = false; dayRefs = PxDayRefs();
  px24State = PX24_SEEDED; pxTgtUsd = 0; pxStepUnit = PX_STEP_OFF; priceAnchor = 0;
  fired = 0; buzzes = 0; fxRate[0] = 0;
  response = candles(); mockUtc = S0 + 1740; wakeMin = 1000;
  WiFiClientSecure c;
  if (fetchCandles(c)) candleWake = wakeMin;        // as fetchAll stamps it
}

int main() {
  // ---- the periodic fetch: candles, other network work, then one price ----
  fresh();
  check(candleWake == 1000 && dayRefs.n > 0 && pair(0, 0),
        "periodic: candles alone keep the closes and publish nothing");
  priceObserved(100000);                            // a fresh price at :29
  check(pair(95000, 100000.0f / 95000 * 100 - 100),
        "periodic: a :29 price publishes 95,000 and +5.2632 %");
  fired = 0; px24State = PX24_SEEDED;
  mockUtc = S0 + 1860; wakeMin = 1002;              // the other work crosses :30
  priceObserved(100000);
  std::printf("periodic :31: base=%.0f PRC=%.4f event=%u\n", dayAgoUsd, btcChange24h, fired);
  check(pair(100000, 0) && !(fired & EV_P24),
        "periodic: the :31 price publishes its own close and 0 %, no 24H card");
  fresh();
  priceObserved(99000);                             // same time as the candles
  check(pair(95000, 99000.0f / 95000 * 100 - 100) && !(fired & EV_P24),
        "periodic: before :30, 99,000 on 95,000 is +4.2 %, under 5 %");
  fresh();
  mockUtc = S0 + 1800;                              // the midpoint: earlier close
  priceObserved(100000);
  check(pair(95000, 100000.0f / 95000 * 100 - 100) && (fired & EV_P24) && ev24From == 95000,
        "periodic: at :30 the earlier close, +5.26 % rings 24H from it");

  // ---- the dock: readRates, then priceObserved, at its own time ----
  fresh();
  mockUtc = S0 + 1860; wakeMin = 1001;
  response = rates("100000");
  HTTPClient h; float usdNow = -1;
  if (readRates(h, &usdNow)) priceObserved(usdNow);
  check(usdNow == 100000 && fxRate[0] == 100000 && pair(100000, 0) && !(fired & EV_P24),
        "dock: a :31 poll publishes its own close and 0 %");
  float before = btcChange24h; uint32_t was = pxTgtUsd;
  pxTgtUsd = 95000; pxTgtDir = PX_BELOW;
  response = "{'data':{'currency':'BTC','rates':{'USD':'94000'}}}";
  usdNow = -1;
  bool took = readRates(h, &usdNow);
  if (took) priceObserved(usdNow);
  check(!took && usdNow == 0 && fxRate[0] == 100000 && pxTgtUsd == 95000 && btcChange24h == before,
        "dock: a single-quoted answer is no price: TARGET kept, PRC unchanged");
  response = "{data:{currency:\"BTC\",rates:{USD:\"94000\"}}}";
  usdNow = -1;
  took = readRates(h, &usdNow);
  if (took) priceObserved(usdNow);
  check(!took && usdNow == 0 && pxTgtUsd == 95000, "dock: an unquoted-key answer is no price either");
  pxTgtUsd = was;

  // ---- candles, then failed rates: the shown price keeps its own pair ----
  {
    auto flat = [](int newest) {                    // Bitcoin's candle_only_review
      String b = "[";
      for (int k = 0; k < 30; ++k) {
        if (k) b += ",";
        b += "[" + std::to_string((long long)S0 - 3600LL * k) + ",90000,110000,100000," +
             std::to_string(k == 0 ? newest : 100000) + ",1]";
      }
      return b + "]";
    };
    fresh();
    WiFiClientSecure c;
    mockUtc = S0 + 1860; wakeMin = 1000; candleWake = 0;
    response = flat(100000);
    if (fetchCandles(c)) candleWake = wakeMin;
    response = rates("100000"); usdNow = -1;
    if (readRates(h, &usdNow)) priceObserved(usdNow);
    check(fxRate[0] == 100000 && pair(100000, 0), "candles+rates: 100,000 shown with 0 %");
    PxDayRefs was1 = dayRefs;
    mockUtc = S0 + 3660; wakeMin = 1030;            // the next fetch
    response = flat(110000);
    bool tookC = fetchCandles(c);
    if (tookC) candleWake = wakeMin;
    response = "{\"error\":\"rates unavailable\"}"; usdNow = -1;
    bool tookR = readRates(h, &usdNow);
    priceObserved(usdNow);                          // fetchAll calls it anyway
    std::printf("candle-only: shown=%.0f fresh=%.0f base=%.0f PRC=%.4f\n", fxRate[0], usdNow, dayAgoUsd, btcChange24h);
    check(tookC && !tookR && usdNow == 0 && fxRate[0] == 100000 && pair(100000, 0),
          "candles, then failed rates: PRC keeps the shown price's 0 %, not +10 %");
    check(memcmp(&was1, &dayRefs, sizeof dayRefs) != 0, "candles, then failed rates: the new closes are kept");
    response = rates("110000"); usdNow = -1;
    if (readRates(h, &usdNow)) priceObserved(usdNow);
    check(pair(100000, 10), "the next fresh price, 110,000, publishes +10 % from the new closes");
  }

  // ---- no day-ago close: PRC says --, 24H waits, TARGET and STEP still work ----
  fresh();
  mockUtc = 0; wakeMin = 1003;                      // no usable clock
  pxTgtUsd = 105000; pxTgtDir = PX_ABOVE;
  priceObserved(110000);
  check(dayAgoUsd == 0 && !dayAgoFull && !(fired & EV_P24) && px24State == PX24_SEEDED,
        "no clock: no close, PRC says --, 24H frozen");
  check((fired & EV_PRICE) && pxTgtUsd == 0 && buzzes == 1, "no clock: TARGET still rings once");
  fresh();
  mockUtc = S0 + 1860; wakeMin = 1000 + 91;         // candles 91 min old
  pxStepUnit = PX_STEP_USD; priceStep = 1000; priceAnchor = 100000;
  priceObserved(101500);
  check(dayAgoUsd == 0 && !(fired & EV_P24) && buzzes == 2 && priceAnchor == 101500,   // two quick: up
        "stale candles: no close, STEP still buzzes and re-anchors");
  fresh();
  mockUtc = S0 + 1740 + 5400; wakeMin = 1090;       // 90 min on: still chosen
  priceObserved(100000);
  check(dayAgoUsd == 100000 && btcChange24h == 0, "90 min after the fetch: chosen again for its time");

  std::printf("price_path_test: %d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
'''

os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "price_path_test.cpp")
exe = os.path.join(work, "price_path_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", aj, "-I", sketch,
                cpp_path, "-o", exe], check=True)
r = subprocess.run([exe])
if fails:
    print("price_path_test: %d source checks failed" % len(fails))
sys.exit(1 if (fails or r.returncode) else 0)
