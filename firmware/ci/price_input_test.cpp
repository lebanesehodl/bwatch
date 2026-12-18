// Host test for firmware/BitcoinChronograph/price_input.h, run by build.sh
// with the pinned ArduinoJson:
//   c++ -std=c++11 -I<sketch> -I<ArduinoJson>/src price_input_test.cpp
// The answers Bitcoin's boundary review fed #44 at 7c733d8 (16 cases, 12
// accepted there), and more: rates that are not numbers or not BTC prices,
// candle answers cut off, padded, out of order, stale, ahead, or without a
// day-ago close; then the false TARGET and 24H alerts those made, through
// the same functions the sketch calls. Exit status: the number of failures.
#include <stdio.h>
#include <string>
#include "price_input.h"

static int fails = 0, checks = 0;
static void check(bool ok, const char *what) {
  checks++;
  if (!ok) { fails++; printf("FAIL %s\n", what); }
}

static const char *const CODES[3] = { "USD", "EUR", "LBP" };

static float usdOf(const char *body, bool *ok = nullptr) {
  float fresh[3];
  bool r = pxParseRates(body, strlen(body), CODES, 3, fresh);
  if (ok) *ok = r;
  return fresh[0];
}

static void testRates() {
  bool ok; float fresh[3];
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":"100000.00"}}})", &ok) == 100000.0f && ok,
        "rates: control BTC/USD");
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"EUR":"95000"}}})", &ok) == 0 && ok,
        "rates: no USD in the answer is no fresh USD");
  // what is not one whole JSON number
  const char *bad[] = { "NaN", "94000oops", "inf", "Infinity", "-94000", "0", "-0", " 94000",
                        "94000 ", "+94000", "0x1", "", "1.", ".5", "01", "1e400", "9 4000",
                        "94,000", "94000\\u0000", "1e", "--1", "1.2.3" };
  for (const char *b : bad) {
    std::string body = std::string(R"({"data":{"currency":"BTC","rates":{"USD":")") + b + "\"}}}";
    check(usdOf(body.c_str(), &ok) == 0 && ok, "rates: not a number, not a price");
  }
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":"9.4e4"}}})") == 94000.0f,
        "rates: a JSON exponent is a number");
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":94000}}})") == 0,
        "rates: a bare number is not Coinbase's string");
  // not an answer that prices BTC: refused whole
  check(usdOf(R"({"data":{"currency":"USD","rates":{"USD":"1"}}})", &ok) == 0 && !ok,
        "rates: an answer pricing USD is refused");
  check(usdOf(R"({"data":{"rates":{"USD":"94000"}}})", &ok) == 0 && !ok,
        "rates: no base currency is refused");
  check(usdOf(R"({"data":{"currency":"btc","rates":{"USD":"94000"}}})", &ok) == 0 && !ok,
        "rates: btc is not BTC");
  check(usdOf(R"({"data":{"currency":"BTC\u0000X","rates":{"USD":"94000"}}})", &ok) == 0 && !ok,
        "rates: an escaped NUL does not hide a suffix");
  check(usdOf(R"({"data":{"currency":"BTCX","rates":{"USD":"94000"}}})", &ok) == 0 && !ok,
        "rates: BTCX is not BTC");
  check(usdOf(R"({"data":{"currency":["BTC"],"rates":{"USD":"94000"}}})", &ok) == 0 && !ok,
        "rates: the currency must be a string");
  // one document and nothing after it
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":"94000"}}}garbage)", &ok) == 0 && !ok,
        "rates: something after the object is refused");
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":"94000"}}}{"data":{}})", &ok) == 0 && !ok,
        "rates: a second document is refused");
  check(usdOf("{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}}\r\n ", &ok) == 94000.0f && ok,
        "rates: whitespace after the object is fine");
  check(usdOf(R"({"data":{"currency":"BTC","rates":{"USD":"94000")", &ok) == 0 && !ok,
        "rates: cut off is refused");
  check(usdOf("not json", &ok) == 0 && !ok, "rates: not JSON");
  check(usdOf("", &ok) == 0 && !ok, "rates: empty");
  { std::string big = R"({"data":{"currency":"BTC","rates":{"USD":"94000"}}})";
    big += std::string(PX_RATES_MAX_BYTES + 1 - big.size(), ' ');   // valid, one byte over
    float f[3];
    check(!pxParseRates(big.c_str(), big.size(), CODES, 3, f) && f[0] == 0, "rates: over the byte cap"); }
  // each rate on its own: a bad USD leaves a good EUR, and the other way
  ok = pxParseRates(R"({"data":{"currency":"BTC","rates":{"USD":"94000x","EUR":"88000.5","LBP":"8423456789.12"}}})",
                    strlen(R"({"data":{"currency":"BTC","rates":{"USD":"94000x","EUR":"88000.5","LBP":"8423456789.12"}}})"),
                    CODES, 3, fresh);
  check(ok && fresh[0] == 0 && fresh[1] == 88000.5f && fresh[2] > 8.4e9f, "rates: each rate stands alone");
}

// A candle answer: n rows newest first from start s0, an hour apart, every
// close `close` unless closeAt gives row k its own. Text exactly as built.
struct Rows {
  int n = 30; int64_t s0 = 1800000000LL;
  std::string close = "100000";
  int odd = -1; std::string oddClose;           // one row's close token
  int dup = -1;                                 // row k takes row k-1's start
  int skip = -1;                                // row k and after: one hour more
  bool distinct = false;                        // close = 100000 + k
};
static std::string candles(const Rows &r) {
  std::string b = "[";
  for (int k = 0; k < r.n; k++) {
    int64_t t = r.s0 - 3600LL * k;
    if (k == r.dup) t += 3600;
    if (r.skip >= 0 && k >= r.skip) t -= 3600;
    std::string c = r.distinct ? std::to_string(100000 + k) : r.close;
    if (k == r.odd) c = r.oddClose;
    if (k) b += ",";
    b += "[" + std::to_string((long long)t) + ",90000,110000,100000," + c + ",1.5]";
  }
  return b + "]";
}

static bool accept(const std::string &b, int64_t now, float *base, bool *full, PxCandles *c = nullptr) {
  PxCandles tmp;
  return pxAcceptCandles(b.c_str(), b.size(), now, c ? c : &tmp, base, full);
}

static void testCandles() {
  const int64_t S0 = 1800000000LL, NOW = S0 + 1800;   // half way through the newest hour
  float base; bool full; PxCandles c;
  Rows r;
  check(accept(candles(r), NOW, &base, &full, &c) && full && base == 100000.0f && c.rows == 30 && c.total == 30,
        "candles: control, 30 rows");
  // which row: the close nearest now - 24 h, ties to the later
  r.distinct = true;
  check(accept(candles(r), NOW, &base, &full) && base == 100024.0f,
        "candles: at :30, row 24's close (24 h back exactly half an hour either way: the later)");
  check(accept(candles(r), S0 + 600, &base, &full) && base == 100025.0f,
        "candles: at :10, row 25's close (23 h 50 m... 24 h 10 m: the nearer)");
  check(accept(candles(r), S0 + 3000, &base, &full) && base == 100024.0f,
        "candles: at :50, row 24's close");
  check(accept(candles(r), S0, &base, &full) && base == 100025.0f,
        "candles: on the hour, row 25 closes exactly 24 h back");
  // Bitcoin's 26 rows: row 23 (22.5 h back) dipped to 95,000; 24 h back it was 100,000
  { Rows b; b.n = 26; b.odd = 23; b.oddClose = "95000";
    check(accept(candles(b), NOW, &base, &full) && base == 100000.0f,
          "candles: the day-ago close, not the 24th row's (Bitcoin's 26 rows)"); }
  // only 24 rows: no row closes near 24 h back, so no baseline (and no stale one)
  { Rows b; b.n = 24;
    check(accept(candles(b), NOW, &base, &full) && !full && base == 0,
          "candles: 24 rows cannot reach 24 h back at :30"); }
  // the tolerance edge: rows 0..23 then a gap, so the only candidate is row 24 shifted
  { Rows b; b.n = 30; b.skip = 24;               // row 24 closes 1 h earlier: 25 h back
    check(accept(candles(b), NOW, &base, &full) && !full, "candles: a gap before the day-ago row"); }
  { Rows b; b.n = 30; b.dup = 10;
    check(accept(candles(b), NOW, &base, &full) && !full && base == 0, "candles: a repeated hour breaks the run"); }
  { Rows b; b.n = 30; b.skip = 10;
    check(accept(candles(b), NOW, &base, &full) && !full, "candles: a missing hour breaks the run"); }
  // exactly 30 min off is in, 30 min and 1 s is out. With rows 0..24 only,
  // row 24 is the one candidate, and it closes 3600 - (now - s0) s late
  { Rows b; b.distinct = true; b.n = 25;
    check(accept(candles(b), S0 + 1800, &base, &full) && full && base == 100024.0f,
          "candles: half an hour off is in");
    check(accept(candles(b), S0 + 1799, &base, &full) && !full,
          "candles: half an hour and a second is out"); }
  // the newest row must be current
  { Rows b; b.s0 = NOW - 7L * 86400;
    check(accept(candles(b), NOW, &base, &full) && !full && base == 0, "candles: a week-old window"); }
  { Rows b; b.s0 = NOW + 7L * 86400;
    check(accept(candles(b), NOW, &base, &full) && !full, "candles: a window a week ahead"); }
  { Rows b; b.s0 = NOW - PX_NEWEST_AGE_S - 1;
    check(accept(candles(b), NOW, &base, &full) && !full, "candles: newest row 2 h 0 m 1 s old"); }
  { Rows b; b.s0 = NOW - PX_NEWEST_AGE_S + 1800;
    check(accept(candles(b), NOW, &base, &full) && full, "candles: newest row 1 h 30 m old is fine"); }
  { Rows b; b.s0 = NOW + PX_NEWEST_AHEAD_S + 1;
    check(accept(candles(b), NOW, &base, &full) && !full, "candles: newest row 15 m 1 s ahead"); }
  { Rows b; b.s0 = NOW + PX_NEWEST_AHEAD_S;
    check(accept(candles(b), NOW, &base, &full) && full, "candles: newest row 15 m ahead (a clock off)"); }
  check(accept(candles(r), 0, &base, &full) && !full, "candles: no clock, no baseline");
  // closes that are not prices: the whole answer is refused
  const char *badClose[] = { "0", "-1", "-0", "\"100000oops\"", "\"100000\"", "null", "true",
                             "1e400", "NaN", "100000oops", "", "1.", ".5", "01", "+1" };
  for (const char *bc : badClose) {
    for (int at : { 0, 23, 24, 29 }) {
      Rows b; b.odd = at; b.oddClose = bc;
      base = -1; full = true;
      check(!accept(candles(b), NOW, &base, &full) && base == -1 && full,
            "candles: a bad close anywhere refuses the answer, and changes nothing");
    }
  }
  { Rows b; b.odd = 24; b.oddClose = "1e5";
    check(accept(candles(b), NOW, &base, &full) && base == 100000.0f, "candles: 1e5 is 100000, not 15"); }
  // the start time: a non-negative integer
  check(!accept("[[1800000000.5,1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW, &base, &full), "candles: a fractional start");
  check(!accept("[[1.8e9,1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW, &base, &full), "candles: an exponent start");
  check(!accept("[[-1,1,2,3,4,5],[-3601,1,2,3,4,5]]", NOW, &base, &full), "candles: a negative start");
  check(!accept("[[\"1800000000\",1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW, &base, &full), "candles: a quoted start");
  // the shape
  check(!accept("[[1800000000,1,2,3,4],[1799996400,1,2,3,4]]", NOW, &base, &full), "candles: five fields");
  check(!accept("[[1800000000,1,2,3,4,5,6],[1799996400,1,2,3,4,5,6]]", NOW, &base, &full), "candles: seven fields");
  check(!accept("[]", NOW, &base, &full), "candles: no rows");
  check(!accept("[[1800000000,1,2,3,4,5]]", NOW, &base, &full), "candles: one row is no chart");
  check(!accept("{\"message\":\"rate limited\"}", NOW, &base, &full), "candles: an error object");
  check(!accept("[[[1800000000,1,2,3,4,5]]]", NOW, &base, &full), "candles: nested arrays");
  check(!accept("[[1800000000,1,2,3,4,5],,[1799996400,1,2,3,4,5]]", NOW, &base, &full), "candles: an empty element");
  check(!accept("[[1800000000,1,2,3,4,5],[1799996400,1,2,3,4,5],]", NOW, &base, &full), "candles: a trailing comma");
  check(accept(" \r\n[ [1800000000 , 1,2,3,4,5] ,\n[1799996400,1,2,3,4,5] ] \n", NOW, &base, &full),
        "candles: whitespace between tokens is fine");
  check(!accept(candles(r) + "x", NOW, &base, &full), "candles: something after the array");
  check(!accept(candles(r) + "[]", NOW, &base, &full), "candles: a second array");
  check(accept(candles(r) + " \r\n", NOW, &base, &full), "candles: whitespace after the array is fine");
  // cut off anywhere: every proper prefix is refused, and changes nothing
  { std::string whole = candles(r);
    int accepted = 0;
    for (size_t k = 0; k < whole.size(); k++) {
      base = -1; full = true;
      if (accept(whole.substr(0, k), NOW, &base, &full) || base != -1 || !full) accepted++;
    }
    check(accepted == 0, "candles: no cut-off answer is taken, at any of its bytes"); }
  // Bitcoin's cut: after the 24th close's comma
  { Rows b; b.n = 24; std::string t = candles(b); t.resize(t.size() - 3);
    check(!accept(t, NOW, &base, &full), "candles: cut after the 24th close"); }
  // 300 rows, as Coinbase sends: all checked, 30 kept
  { Rows b; b.n = 300;
    check(accept(candles(b), NOW, &base, &full, &c) && c.total == 300 && c.rows == PX_CANDLE_KEEP && full,
          "candles: 300 rows"); 
    b.odd = 250; b.oddClose = "0";
    check(!accept(candles(b), NOW, &base, &full), "candles: a bad close in row 250 still refuses it"); }
  { std::string big = candles(r); big += std::string(PX_CANDLES_MAX_BYTES, ' ');
    check(!accept(big, NOW, &base, &full), "candles: over the byte cap"); }
}

// The alerts Bitcoin showed firing at 7c733d8, through what the sketch runs:
// pxParseRates -> priceObserved's pxObserve, and pxAcceptCandles ->
// candleWake -> px24DayOk -> px24Step.
static void testFalseAlerts() {
  // TARGET BELOW 95,000 must not ring on these
  const char *bodies[] = {
    R"({"data":{"currency":"BTC","rates":{"USD":"94000oops"}}})",
    R"({"data":{"currency":"USD","rates":{"USD":"1"}}})",
    R"({"data":{"rates":{"USD":"94000"}}})",
    R"({"data":{"currency":"BTC","rates":{"USD":"NaN"}}})",
    R"({"data":{"currency":"BTC","rates":{"EUR":"90000"}}})",
  };
  for (const char *b : bodies) {
    float fresh[3];
    pxParseRates(b, strlen(b), CODES, 3, fresh);
    uint32_t target = 95000;
    check(!pxTargetStep(&target, PX_BELOW, fresh[0]) && target == 95000, "false alert: TARGET BELOW stays set");
  }
  { float fresh[3];
    const char *b = R"({"data":{"currency":"BTC","rates":{"USD":"94000.00"}}})";
    pxParseRates(b, strlen(b), CODES, 3, fresh);
    uint32_t target = 95000;
    check(pxTargetStep(&target, PX_BELOW, fresh[0]), "control: a real 94,000 rings TARGET BELOW 95,000"); }

  // 24H: an old $80,000 baseline, then an answer with a bad close, then $100,000
  const int64_t S0 = 1800000000LL, NOW = S0 + 1800;
  const uint32_t WAKE = 1000;
  struct Case { const char *what; std::string body; };
  Rows zero; zero.odd = 24; zero.oddClose = "0";
  Rows neg;  neg.odd = 24;  neg.oddClose = "-1";
  Rows dup;  dup.dup = 10;
  Rows week; week.s0 = NOW - 7L * 86400;
  Rows ahead; ahead.s0 = NOW + 7L * 86400;
  Rows quoted; quoted.odd = 24; quoted.oddClose = "\"100000oops\"";
  Rows short24; short24.n = 24;
  std::string cut = candles(short24); cut.resize(cut.size() - 3);
  Case cases[] = {
    { "zero close", candles(zero) }, { "negative close", candles(neg) },
    { "repeated hour", candles(dup) }, { "week-old", candles(week) },
    { "a week ahead", candles(ahead) }, { "cut off", cut },
    { "quoted close", candles(quoted) }, { "24 rows only", candles(short24) },
  };
  for (const Case &k : cases) {
    float dayAgo = 80000; bool full = true;          // accepted 999 min ago
    uint32_t candleWake = 1;
    PxCandles c;
    if (pxAcceptCandles(k.body.c_str(), k.body.size(), NOW, &c, &dayAgo, &full))
      candleWake = WAKE;                             // fetchAll's stamp, on success only
    bool ok = px24DayOk(full, candleWake, WAKE);
    uint8_t s = PX24_SEEDED;
    int rang = px24Step(&s, 50, 100000, dayAgo, ok);
    char what[96]; snprintf(what, sizeof what, "false alert: no 24H on %s (dayAgo %.0f)", k.what, dayAgo);
    check(rang == 0 && !ok, what);
    check(dayAgo != 80000 || candleWake == 1, "false alert: the old baseline is never renewed");
  }
  { Rows b; b.n = 26; b.odd = 23; b.oddClose = "95000";   // Bitcoin's 26 rows
    float dayAgo = 0; bool full = false; PxCandles c;
    bool acc = pxAcceptCandles(candles(b).c_str(), candles(b).size(), NOW, &c, &dayAgo, &full);
    uint8_t s = PX24_SEEDED;
    int rang = px24Step(&s, 50, 100000, dayAgo, acc && px24DayOk(full, WAKE, WAKE));
    check(acc && full && dayAgo == 100000.0f && rang == 0, "false alert: no +5.26% from the 22.5 h row"); }
  { Rows b; b.odd = 24; b.oddClose = "95000";               // a real 5.26 % day
    float dayAgo = 0; bool full = false; PxCandles c;
    bool acc = pxAcceptCandles(candles(b).c_str(), candles(b).size(), NOW, &c, &dayAgo, &full);
    uint8_t s = PX24_SEEDED;
    int rang = px24Step(&s, 50, 100000, dayAgo, acc && px24DayOk(full, WAKE, WAKE));
    check(acc && full && dayAgo == 95000.0f && rang == 1, "control: a real +5.26 % day rings 24H"); }
}

int main() {
  testRates();
  testCandles();
  testFalseAlerts();
  printf("price_input_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
