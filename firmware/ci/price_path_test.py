#!/usr/bin/env python3
"""The price path as the sketch runs it, on the host.

PxRadio and fetchPrice() (the price: Coinbase, else BitPay, price_fetch.h),
fetchCandles(), priceObserved() and the dock's dockPricePoll() are taken out
of BitcoinChronograph.ino unchanged and built against the pinned ArduinoJson
with stand-ins for the TLS client, the RTC and the motor. The periodic fetch
(fetchAll: candles, other network work, then priceObserved) and the dock's
poll (fetchPrice, then priceObserved) are both run in their real order, and
so is a BitPay answer: no 24H pair from it, ever (Lead, Dec 19).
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
static(fa.count("priceObserved(") == 1 and "readRates" not in code,
       "source: fetchAll makes one observation, after its network work")
OBS = "priceObserved(usdNow, prov == PXP_COINBASE)"
static(code.count("priceObserved(") - code.count("void priceObserved(") == 2 and code.count(OBS) == 2,
       "source: two observations in all, fetchAll's and the dock's, each told its source")
dock = code[code.index("  bool dockPricePoll() {"):]
dock = dock[:dock.index("\n  }\n")]
static(dock.count(OBS) == 1 and dock.count("fetchPrice(") == 1,
       "source: the dock's poll observes its own fresh price once")
static(code.count("fetchPrice(&usdNow)") == 1 and code.count("fetchPrice(usdNow,") == 1 and
       code.count("fetchPrice(") == 3,
       "source: one price path, fetchRates' and the dock poll's")
static(not re.search(r"\b(lastFetchMin|failCount|nextTryWake)\s*=(?!=)", dock),
       "source: the dock's poll writes none of the full fetch's schedule")
i_cb = fa.find('syncStep(SY_PRICE, "COINBASE", 0);'); i_fr = fa.find("fetchRates(")
static(0 <= i_cb < i_fr and "pxSyncResult(t, sizeof t, prov, CUR_CODES[curIdx], g);" in fa,
       "source: the sync row says COINBASE before the radio, then pxSyncResult for who answered")
ss = code[code.index("  static void pxSyncStart("):]
ss = ss[:ss.index("\n  }\n")]
static("if (p == PXP_BITPAY)" in ss and "fetchPrice(usdNow, syncOn ? pxSyncStart : nullptr, this)" in code,
       "source: BITPAY replaces it only when the fallback is tried, and only on the sync screen")

funcs = "\n".join([
    extract("  struct PxTls", "\n  // BTC in every currency we speak"),
    extract("  int fetchPrice(float *usdNow,", "\n  // The sync screen's price row while"),
    extract("  bool fetchCandles(WiFiClientSecure &client)", "\n  // ---------------- data ----------------"),
    extract("  void priceObserved(float usd, bool sameSource)", "\n  // Unix time now,"),
    extract("  uint32_t dockPriceMin = 0;", "\n  bool dockPricePoll() {"),
    extract("  bool dockPricePoll() {", "\n  // "),
])
a = src.index("const char *CUR_CODES[NUM_CUR]")
codes = src[a:src.index(";", a) + 1]

cpp = r'''
#include <cstdio>
#include <cstdint>
#include <cmath>
#include <string>
#include <cstring>
#include <map>
#include <vector>
using String = std::string;
static String response;                    // the candles' answer (fetchCandles)
// The price providers' whole HTTP answers, by host; none: no connection.
static std::map<std::string, std::string> served;
static std::vector<std::string> asked;     // hosts connected, in order
static uint32_t ms = 0;
static uint32_t millis() { return ms; }
static void delay(int d) { ms += (uint32_t)d; }
struct IPAddress {};
struct WiFiStub { bool hostByName(const char *, IPAddress &) { return true; } } WiFi;
struct EspStub { unsigned getFreeHeap() { return 150000; } unsigned getMinFreeHeap() { return 120000; }
                 unsigned getMaxAllocHeap() { return 90000; } } ESP;
static unsigned uxTaskGetStackHighWaterMark(void *) { return 4000; }   // the bench's line only
struct sslclient_context { unsigned long socket_timeout = 0; };
struct WiFiClientSecure {
 protected:
  sslclient_context ctx, *sslclient = &ctx;  // the core's: PxTls bounds the write by it
 public:
  std::string bytes; size_t at = 0;
  void setInsecure() {}
  void setHandshakeTimeout(unsigned long) {}
  int connect(const char *host, int, int32_t) {
    asked.push_back(host);
    auto it = served.find(host);
    if (it == served.end()) return 0;
    bytes = it->second; at = 0; return 1;
  }
  int lastError(char *b, size_t n) { if (n) b[0] = 0; return -1; }
  size_t print(const char *q) { return strlen(q); }
  int available() { return at < bytes.size() ? (int)(bytes.size() - at) : 0; }
  int read(uint8_t *b, size_t n) {
    size_t k = bytes.size() - at < n ? bytes.size() - at : n;
    memcpy(b, bytes.data() + at, k); at += k; return (int)k;
  }
  uint8_t connected() { return at < bytes.size(); }
  void stop() {}
};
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
#include "price_fetch.h"
#include "event_queue.h"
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
bool haveData = false, inDocked = false; float btcPrice = 0; int curIdx = 0;
void applyCurrency() { if (fxRate[curIdx] > 0) btcPrice = fxRate[curIdx]; }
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
// Coinbase's answer, all twenty, USD as given; the others are fixed
static String rates(const char *usd) {
  String b = std::string("{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"") + usd + "\"";
  for (int i = 1; i < NUM_CUR; i++) b += std::string(",\"") + CUR_CODES[i] + "\":\"" + std::to_string(1000 + i) + "\"";
  return b + "}}}";
}
static String bitpayRates(const char *usd) {
  String b = "{\"data\":[{\"code\":\"BTC\",\"name\":\"Bitcoin\",\"rate\":1}";
  b += std::string(",{\"code\":\"USD\",\"name\":\"US Dollar\",\"rate\":") + usd + "}";
  for (int i = 1; i < NUM_CUR; i++) b += std::string(",{\"code\":\"") + CUR_CODES[i] + "\",\"rate\":" + std::to_string(2000 + i) + "}";
  return b + "]}";
}
static String http(const String &body) {
  return "HTTP/1.1 200 OK\r\nContent-Length: " + std::to_string(body.size()) + "\r\n\r\n" + body;
}
// what the providers answer this time: "" for no answer at all
static void serve(const String &coinbase, const String &bitpay) {
  served.clear(); asked.clear();
  if (!coinbase.empty()) served["api.coinbase.com"] = http(coinbase);
  if (!bitpay.empty()) served["bitpay.com"] = http(bitpay);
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
  priceObserved(100000, true);                            // a fresh price at :29
  check(pair(95000, 100000.0f / 95000 * 100 - 100),
        "periodic: a :29 price publishes 95,000 and +5.2632 %");
  fired = 0; px24State = PX24_SEEDED;
  mockUtc = S0 + 1860; wakeMin = 1002;              // the other work crosses :30
  priceObserved(100000, true);
  std::printf("periodic :31: base=%.0f PRC=%.4f event=%u\n", dayAgoUsd, btcChange24h, fired);
  check(pair(100000, 0) && !(fired & EV_P24),
        "periodic: the :31 price publishes its own close and 0 %, no 24H card");
  fresh();
  priceObserved(99000, true);                             // same time as the candles
  check(pair(95000, 99000.0f / 95000 * 100 - 100) && !(fired & EV_P24),
        "periodic: before :30, 99,000 on 95,000 is +4.2 %, under 5 %");
  fresh();
  mockUtc = S0 + 1800;                              // the midpoint: earlier close
  priceObserved(100000, true);
  check(pair(95000, 100000.0f / 95000 * 100 - 100) && (fired & EV_P24) && ev24From == 95000,
        "periodic: at :30 the earlier close, +5.26 % rings 24H from it");

  // ---- the dock: fetchPrice, then priceObserved, at its own time ----
  fresh();
  mockUtc = S0 + 1860; wakeMin = 1001;
  serve(rates("100000"), "");
  float usdNow = -1;
  if (fetchPrice(&usdNow)) priceObserved(usdNow, true);
  check(usdNow == 100000 && fxRate[0] == 100000 && pair(100000, 0) && !(fired & EV_P24),
        "dock: a :31 poll publishes its own close and 0 %");
  float before = btcChange24h; uint32_t was = pxTgtUsd;
  pxTgtUsd = 95000; pxTgtDir = PX_BELOW;
  serve("{'data':{'currency':'BTC','rates':{'USD':'94000'}}}", "");
  usdNow = -1;
  bool took = fetchPrice(&usdNow) != PXP_NONE;
  if (took) priceObserved(usdNow, true);
  check(!took && usdNow == 0 && fxRate[0] == 100000 && pxTgtUsd == 95000 && btcChange24h == before,
        "dock: a single-quoted answer is no price: TARGET kept, PRC unchanged");
  serve("{data:{currency:\"BTC\",rates:{USD:\"94000\"}}}", "");
  usdNow = -1;
  took = fetchPrice(&usdNow) != PXP_NONE;
  if (took) priceObserved(usdNow, true);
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
    serve(rates("100000"), ""); usdNow = -1;
    if (fetchPrice(&usdNow)) priceObserved(usdNow, true);
    check(fxRate[0] == 100000 && pair(100000, 0), "candles+rates: 100,000 shown with 0 %");
    PxDayRefs was1 = dayRefs;
    mockUtc = S0 + 3660; wakeMin = 1030;            // the next fetch
    response = flat(110000);
    bool tookC = fetchCandles(c);
    if (tookC) candleWake = wakeMin;
    serve("{\"error\":\"rates unavailable\"}", ""); usdNow = -1;
    int provR = fetchPrice(&usdNow);
    bool tookR = provR != PXP_NONE;
    priceObserved(usdNow, provR == PXP_COINBASE);   // fetchAll calls it anyway
    std::printf("candle-only: shown=%.0f fresh=%.0f base=%.0f PRC=%.4f\n", fxRate[0], usdNow, dayAgoUsd, btcChange24h);
    check(tookC && !tookR && usdNow == 0 && fxRate[0] == 100000 && pair(100000, 0),
          "candles, then failed rates: PRC keeps the shown price's 0 %, not +10 %");
    check(memcmp(&was1, &dayRefs, sizeof dayRefs) != 0, "candles, then failed rates: the new closes are kept");
    serve(rates("110000"), ""); usdNow = -1;
    if (fetchPrice(&usdNow)) priceObserved(usdNow, true);
    check(pair(100000, 10), "the next fresh price, 110,000, publishes +10 % from the new closes");
  }

  // ---- no day-ago close: PRC says --, 24H waits, TARGET and STEP still work ----
  fresh();
  mockUtc = 0; wakeMin = 1003;                      // no usable clock
  pxTgtUsd = 105000; pxTgtDir = PX_ABOVE;
  priceObserved(110000, true);
  check(dayAgoUsd == 0 && !dayAgoFull && !(fired & EV_P24) && px24State == PX24_SEEDED,
        "no clock: no close, PRC says --, 24H frozen");
  check((fired & EV_PRICE) && pxTgtUsd == 0 && buzzes == 1, "no clock: TARGET still rings once");
  fresh();
  mockUtc = S0 + 1860; wakeMin = 1000 + 91;         // candles 91 min old
  pxStepUnit = PX_STEP_USD; priceStep = 1000; priceAnchor = 100000;
  priceObserved(101500, true);
  check(dayAgoUsd == 0 && !(fired & EV_P24) && buzzes == 2 && priceAnchor == 101500,   // two quick: up
        "stale candles: no close, STEP still buzzes and re-anchors");
  fresh();
  mockUtc = S0 + 1740 + 5400; wakeMin = 1090;       // 90 min on: still chosen
  priceObserved(100000, true);
  check(dayAgoUsd == 100000 && btcChange24h == 0, "90 min after the fetch: chosen again for its time");

  // ---- an answer with no fresh USD is no price, whatever is cached ----
  fresh();
  fxRate[0] = 100000; fxRate[1] = 90000;           // an older answer's
  {
    String noUsd = "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"EUR\":\"91000\"}}}";
    serve(noUsd, ""); usdNow = -1;
    int p0 = fetchPrice(&usdNow);
    check(p0 == PXP_NONE && usdNow == 0 && fxRate[0] == 100000 && fxRate[1] == 90000,
          "cached USD: an answer without a fresh USD is no success, nothing half-updated");
    serve(rates("21529-size"), ""); usdNow = -1;   // not a number: refused, cache kept
    check(fetchPrice(&usdNow) == PXP_NONE && fxRate[0] == 100000, "cached USD: a bad USD is no success either");
  }

  // ---- BitPay: a different quote, so no 24H pair from it, ever (Lead) ----
  fresh();                                         // fresh Coinbase candles: the tempting case
  mockUtc = S0 + 1860; wakeMin = 1001;
  serve(rates("100000"), bitpayRates("99000"));
  usdNow = -1;
  int prov = fetchPrice(&usdNow);
  priceObserved(usdNow, prov == PXP_COINBASE);
  check(prov == PXP_COINBASE && asked.size() == 1 && pair(100000, 0),
        "Coinbase answers: BitPay is never asked; the pair is from its candles");
  pxTgtUsd = 99500; pxTgtDir = PX_BELOW; fired = 0;
  pxStepUnit = PX_STEP_USD; priceStep = 100; priceAnchor = 100000; buzzes = 0;
  serve("", bitpayRates("99000"));                 // Coinbase gone, fresh candles still held
  usdNow = -1;
  prov = fetchPrice(&usdNow);
  priceObserved(usdNow, prov == PXP_COINBASE);
  check(prov == PXP_BITPAY && asked.size() == 2 && usdNow == 99000 && fxRate[0] == 99000 && fxRate[1] == 2001,
        "BitPay: Coinbase first, then all twenty from BitPay's answer");
  check(dayAgoUsd == 0 && !dayAgoFull && btcChange24h == 0 && !(fired & EV_P24),
        "BitPay beside fresh Coinbase candles: no pair published, 24H waits");
  check((fired & EV_PRICE) && pxTgtUsd == 0 && priceAnchor == 99000,
        "BitPay: TARGET rings on its fresh USD, STEP re-anchors on it");
  wakeMin = 1016; mockUtc = S0 + 2760;             // a later wake, nothing new yet
  check(dayAgoUsd == 0 && !dayAgoFull && btcChange24h == 0,
        "the unavailable pair stays across wakes (it is RTC state)");
  serve("", bitpayRates("99100")); usdNow = -1; fired = 0;
  prov = fetchPrice(&usdNow); priceObserved(usdNow, prov == PXP_COINBASE);
  check(prov == PXP_BITPAY && dayAgoUsd == 0 && btcChange24h == 0 && !(fired & EV_P24),
        "a second BitPay price: still no baseline, stale or new");
  serve(rates("100500"), ""); usdNow = -1;
  prov = fetchPrice(&usdNow); priceObserved(usdNow, prov == PXP_COINBASE);
  check(prov == PXP_COINBASE && dayAgoUsd == 100000 && dayAgoFull && fabsf(btcChange24h - 0.5f) < 0.001f,
        "Coinbase again: a pair from its own fresh closes, +0.5 %");
  serve("", ""); usdNow = -1; float was0 = fxRate[0];
  prov = fetchPrice(&usdNow); priceObserved(usdNow, prov == PXP_COINBASE);
  check(prov == PXP_NONE && asked.size() == 2 && usdNow == 0 && fxRate[0] == was0 && dayAgoUsd == 100000,
        "both fail: no price, the last one and its pair stay as they were");

  // ---- the dock's light poll: a price the watch has, and its own stamp ----
  fresh();
  haveData = false; inDocked = true; dockPriceMin = 0; wakeMin = 2000;
  serve("", bitpayRates("98000"));
  check(dockPricePoll() && haveData && dockPriceMin == 2000 && fxRate[0] == 98000 &&
        btcPrice == 98000 && dayAgoUsd == 0,
        "dock: a BitPay light poll: a price (haveData), its own stamp, no 24H pair");
  serve(rates("98500"), ""); wakeMin = 2001;
  check(dockPricePoll() && dockPriceMin == 2001 && fxRate[0] == 98500 && asked.size() == 1,
        "dock: Coinbase back on the next poll: no latch");
  haveData = false; dockPriceMin = 0; serve("", ""); float was1 = fxRate[0];
  check(!dockPricePoll() && !haveData && dockPriceMin == 0 && fxRate[0] == was1,
        "dock: both fail: no price, no stamp, nothing changed");
  inDocked = false;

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
