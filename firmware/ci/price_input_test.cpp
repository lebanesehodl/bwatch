// Host test for firmware/BitcoinChronograph/price_input.h, run by build.sh
// with the pinned ArduinoJson:
//   c++ -std=c++11 -I<sketch> -I<ArduinoJson>/src price_input_test.cpp
// The answers Bitcoin's boundary review fed #44 at 7c733d8 (16 cases, 12
// accepted there), and more: rates that are not numbers or not BTC prices,
// candle answers cut off, padded, out of order, stale, ahead, or without a
// day-ago close; then the false TARGET and 24H alerts those made, through
// the same functions the sketch calls. Exit status: the number of failures.
#include <stdio.h>
#include <cmath>
#include <string>
#include <vector>
#include <utility>
#include <algorithm>
#include "price_input.h"
#include "price_rates_fixture.h"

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
  const std::string number31="100000."+std::string(24,'0'), number32=number31+"0";
  double numeric=0; bool integer=false;
  check(pxJsonNumber(number31.data(),number31.size(),&numeric,&integer) &&
        !pxJsonNumber(number32.data(),number32.size(),&numeric,&integer),
        "number: ordinary conversion keeps the 31/32 boundary");
  check(pxJsonStrict(number31.data(),number31.size()) && !pxJsonStrict(number32.data(),number32.size()),
        "number: raw JSON keeps the 31/32 boundary");
  const std::string number64="100000."+std::string(57,'0');
  auto quote=[](const std::string &v){return std::string("{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"")+v+"\"}}}";};
  check(usdOf(quote(number64).c_str(),&ok)==100000 && ok,"rates: Coinbase exactly 64 accepted");
  check(usdOf(quote(number64+"0").c_str(),&ok)==0 && ok,"rates: Coinbase 65 has no usable rate");
  for(const char *suffix:{"oops","e8","e400"})
    check(usdOf(quote(number31+suffix).c_str(),&ok)==0 && ok,"rates: suffix beyond 31 is checked, never truncated");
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
  // Coinbase grew to ~22 KB by Dec 19, 2026. A valid answer of that size
  // failed on #54's 16 KiB cap, even with working Wi-Fi/HTTP. Exercise every
  // required currency through the real parser, not only a padded USD stub.
  for (size_t size : {size_t(21529), size_t(22000), size_t(PX_RATES_MAX_BYTES)}) {
    std::string body = pxRatesFixture(size); float rates[20];
    bool accepted = pxParseRates(body.data(), body.size(), PX_FIX_CODES, 20, rates);
    check(body.size() == size && accepted, "rates: valid real-size answer and exact ceiling accepted");
    for (int i=0;i<20;++i)
      check(accepted && rates[i] == (float)std::strtod(PX_FIX_VALUES[i],nullptr),
            "rates: all20 values survive a real-size answer");
  }
  { std::string body=pxRatesFixture(PX_RATES_MAX_BYTES+1);float rates[20];
    check(!pxParseRates(body.data(),body.size(),PX_FIX_CODES,20,rates), "rates: real-size fixture over cap refused");
    for(float v:rates)check(v==0,"rates: oversize answer publishes no currency"); }
  // The legacy Coinbase extractor shares the same provider-specific string
  // conversion as the atomic snapshot, without widening raw JSON numbers.
  { std::string body=pxObservedRatesFixture(27547); float rates[20];
    JsonDocument doc; std::string observed=pxObservedRates();
    bool decoded=!deserializeJson(doc,observed.data(),observed.size());
    bool accepted=pxParseRates(body.data(),body.size(),PX_FIX_CODES,20,rates);
    check(decoded && body.size()==27547 && accepted,"rates: observed long precision accepted at real size");
    for(int i=0;i<20;++i){const char *v=doc["data"]["rates"][PX_FIX_CODES[i]] | "";
      check(accepted && rates[i]==(float)std::strtod(v,nullptr),"rates: observed precision retained for every required currency");}
  }
  // strict JSON, before ArduinoJson's leniency (Bitcoin's review of 491a0f7)
  const char *notJson[] = {
    "{'data':{'currency':'BTC','rates':{'USD':'94000'}}}",
    "{data:{currency:\"BTC\",rates:{USD:\"94000\"}}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}},\"extra\":garbage}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}},}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\",}}}",
    "/* c */{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}}// c",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":NaN}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":01}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":\"a\\x\"}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":\"\\u12\"}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":\"tab\there\"}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"},\"x\":tru}}",
    "{\"data\":{\"currency\":\"BTC\" \"rates\":{\"USD\":\"94000\"}}}",
    "{\"data\"{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}}",
    "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}",
  };
  for (const char *b : notJson) {
    check(!pxJsonStrict(b, strlen(b)), "json: not strict JSON, on its own");
    check(usdOf(b, &ok) == 0 && !ok, "rates: not strict JSON is refused whole");
    uint32_t target = 95000; float fresh[3];
    pxParseRates(b, strlen(b), CODES, 3, fresh);
    check(!pxTargetStep(&target, PX_BELOW, fresh[0]) && target == 95000, "rates: not strict JSON rings no TARGET");
  }
  check(!pxJsonStrict("{\"a\":1} x", 9) && !pxJsonStrict("{\"a\":1}{}", 9) && !pxJsonStrict("[NaN]", 5) &&
        !pxJsonStrict("[Infinity]", 10) && !pxJsonStrict("['a']", 5) && !pxJsonStrict("[1,]", 4) &&
        !pxJsonStrict("{\"a\":1,}", 8) && !pxJsonStrict("", 0) && !pxJsonStrict("   ", 3),
        "json: trailing text, NaN, Infinity, single quotes, trailing commas, nothing");
  check(pxJsonStrict("{\"a\":1} \n", 9) && pxJsonStrict("[]", 2) && pxJsonStrict("\"s\"", 3) &&
        pxJsonStrict("-0.5e-3", 7) && pxJsonStrict("null", 4), "json: plain values are fine");
  { std::string raw = std::string("{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94") + '\0' + "000\"}}}";
    float f[3];
    check(!pxParseRates(raw.c_str(), raw.size(), CODES, 3, f) && f[0] == 0, "rates: a raw NUL is refused"); }
  { std::string deep;
    for (int k = 0; k < PX_JSON_DEPTH + 2; k++) deep += "[";
    for (int k = 0; k < PX_JSON_DEPTH + 2; k++) deep += "]";
    check(!pxJsonStrict(deep.c_str(), deep.size()), "json: nesting deeper than the cap is refused");
    std::string ok16;
    for (int k = 0; k < PX_JSON_DEPTH; k++) ok16 += "[";
    for (int k = 0; k < PX_JSON_DEPTH; k++) ok16 += "]";
    check(pxJsonStrict(ok16.c_str(), ok16.size()), "json: nesting at the cap is fine"); }
  { const char *fine[] = {
      "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}},\"x\":[1,-2.5e3,true,false,null,{},[],\"\\u00e9\\n\\\"\"]}",
      " {\"data\" : {\"currency\" : \"BTC\" , \"rates\" : {\"USD\" : \"94000\"}}} \r\n" };
    for (const char *b : fine) check(usdOf(b, &ok) == 94000.0f && ok, "rates: strict JSON with every kind of value is fine"); }
  // each rate on its own: a bad USD leaves a good EUR, and the other way
  ok = pxParseRates(R"({"data":{"currency":"BTC","rates":{"USD":"94000x","EUR":"88000.5","LBP":"8423456789.12"}}})",
                    strlen(R"({"data":{"currency":"BTC","rates":{"USD":"94000x","EUR":"88000.5","LBP":"8423456789.12"}}})"),
                    CODES, 3, fresh);
  check(ok && fresh[0] == 0 && fresh[1] == 88000.5f && fresh[2] > 8.4e9f, "rates: each rate stands alone");
}

// A candle answer: n rows newest first from start s0, an hour apart, every
// close `close` unless `odd` gives row k its own token. Text exactly as built.
struct Rows {
  int n = 30; int64_t s0 = 1800000000LL;
  std::string close = "100000";
  int odd = -1; std::string oddClose;           // one row's close token
  int dup = -1;                                 // row k repeats row k-1's start
  int skip = -1;                                // row k and after: one hour more
  int swap = -1;                                // rows k and k+1 change places
  bool distinct = false;                        // close = 100000 + k
};
static std::string candles(const Rows &r) {
  std::vector<std::string> rows;
  for (int k = 0; k < r.n; k++) {
    int64_t t = r.s0 - 3600LL * k;
    if (k == r.dup) t += 3600;
    if (r.skip >= 0 && k >= r.skip) t -= 3600;
    std::string c = r.distinct ? std::to_string(100000 + k) : r.close;
    if (k == r.odd) c = r.oddClose;
    rows.push_back("[" + std::to_string((long long)t) + ",90000,110000,100000," + c + ",1.5]");
  }
  if (r.swap >= 0 && r.swap + 1 < r.n) std::swap(rows[r.swap], rows[r.swap + 1]);
  std::string b = "[";
  for (size_t k = 0; k < rows.size(); k++) { if (k) b += ","; b += rows[k]; }
  return b + "]";
}

struct Got { bool ok; float base; bool full; PxCandles c; PxDayRefs refs; };
static Got accept(const std::string &b, int64_t now) {
  Got g; g.base = -1; g.full = true; g.refs.n = 99;
  g.ok = pxAcceptCandles(b.c_str(), b.size(), now, &g.c, &g.refs, &g.base, &g.full);
  return g;
}

static const int64_t S0 = 1800000000LL;          // newest bucket's start
static const int64_t NOW = S0 + 1800;            // half way through it

static void testCandleShape() {
  Rows r;
  Got g = accept(candles(r), NOW);
  check(g.ok && g.full && g.base == 100000.0f && g.c.rows == 30 && g.c.total == 30, "candles: control, 30 rows");
  // closes that are not prices: the whole answer is refused, and nothing changes
  const char *badClose[] = { "0", "-1", "-0", "\"100000oops\"", "\"100000\"", "null", "true",
                             "1e400", "NaN", "100000oops", "", "1.", ".5", "01", "+1" };
  for (const char *bc : badClose) {
    for (int at : { 0, 23, 24, 25, 29 }) {
      Rows b; b.odd = at; b.oddClose = bc;
      Got x = accept(candles(b), NOW);
      check(!x.ok && x.base == -1 && x.full && x.refs.n == 99,
            "candles: a bad close anywhere refuses the answer, and changes nothing");
    }
  }
  { Rows b; b.odd = 25; b.oddClose = "1e5";
    Got x = accept(candles(b), NOW);
    check(x.ok && x.base == 100000.0f, "candles: 1e5 is 100000, not 15"); }
  // the start time: a positive integer, lower than the row before
  check(!accept("[[1800000000.5,1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW).ok, "candles: a fractional start");
  check(!accept("[[1.8e9,1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW).ok, "candles: an exponent start");
  check(!accept("[[-1,1,2,3,4,5],[-3601,1,2,3,4,5]]", NOW).ok, "candles: a negative start");
  check(!accept("[[3600,1,2,3,4,5],[0,1,2,3,4,5]]", NOW).ok, "candles: a zero start");
  check(!accept("[[\"1800000000\",1,2,3,4,5],[1799996400,1,2,3,4,5]]", NOW).ok, "candles: a quoted start");
  { Rows b; b.dup = 10; check(!accept(candles(b), NOW).ok, "candles: an hour twice is refused"); }
  { Rows b; b.swap = 12; check(!accept(candles(b), NOW).ok, "candles: rows out of order are refused"); }
  { Rows b; b.skip = 10; Got x = accept(candles(b), NOW);
    check(x.ok, "candles: a missing hour is still an answer (Coinbase leaves empty hours out)"); }
  // the shape
  check(!accept("[[1800000000,1,2,3,4],[1799996400,1,2,3,4]]", NOW).ok, "candles: five fields");
  check(!accept("[[1800000000,1,2,3,4,5,6],[1799996400,1,2,3,4,5,6]]", NOW).ok, "candles: seven fields");
  check(!accept("[]", NOW).ok, "candles: no rows");
  check(!accept("[[1800000000,1,2,3,4,5]]", NOW).ok, "candles: one row is no chart");
  check(!accept("{\"message\":\"rate limited\"}", NOW).ok, "candles: an error object");
  check(!accept("[[[1800000000,1,2,3,4,5]]]", NOW).ok, "candles: nested arrays");
  check(!accept("[[1800000000,1,2,3,4,5],,[1799996400,1,2,3,4,5]]", NOW).ok, "candles: an empty element");
  check(!accept("[[1800000000,1,2,3,4,5],[1799996400,1,2,3,4,5],]", NOW).ok, "candles: a trailing comma");
  check(accept(" \r\n[ [1800000000 , 1,2,3,4,5] ,\n[1799996400,1,2,3,4,5] ] \n", NOW).ok,
        "candles: whitespace between tokens is fine");
  check(!accept(candles(r) + "x", NOW).ok, "candles: something after the array");
  check(!accept(candles(r) + "[]", NOW).ok, "candles: a second array");
  check(accept(candles(r) + " \r\n", NOW).ok, "candles: whitespace after the array is fine");
  // cut off anywhere: every proper prefix is refused, and changes nothing
  { std::string whole = candles(r);
    int taken = 0;
    for (size_t k = 0; k < whole.size(); k++) {
      Got x = accept(whole.substr(0, k), NOW);
      if (x.ok || x.base != -1 || !x.full || x.refs.n != 99) taken++;
    }
    check(taken == 0, "candles: no cut-off answer is taken, at any of its bytes"); }
  // 300 rows, as Coinbase sends: all checked, 30 kept
  { Rows b; b.n = 300; Got x = accept(candles(b), NOW);
    check(x.ok && x.c.total == 300 && x.c.rows == PX_CANDLE_KEEP && x.full, "candles: 300 rows");
    b.odd = 250; b.oddClose = "0";
    check(!accept(candles(b), NOW).ok, "candles: a bad close in row 250 still refuses it"); }
  { std::string big = candles(r); big += std::string(PX_CANDLES_MAX_BYTES, ' ');
    check(!accept(big, NOW).ok, "candles: over the byte cap"); }
}

// The day-ago close: exact at now - 24 h, or the nearer of a consecutive
// pair around it, ties to the earlier, chosen again at every price. Row k's
// close is at s0 + 3600 - 3600 k: row 25's at s0 - 86400, row 24's an hour on.
static void testDayAgo() {
  Rows d; d.distinct = true;                  // row k closes at 100000 + k
  // which close, by where now falls in the newest hour
  check(accept(candles(d), S0).base == 100025.0f, "day-ago: on the hour, row 25's close is exactly 24 h back");
  check(accept(candles(d), S0 + 600).base == 100025.0f, "day-ago: at :10, the nearer is row 25 (10 min)");
  check(accept(candles(d), S0 + 1799).base == 100025.0f, "day-ago: at :29:59, still row 25");
  check(accept(candles(d), S0 + 1800).base == 100025.0f, "day-ago: at :30, a tie: the earlier, row 25");
  check(accept(candles(d), S0 + 1801).base == 100024.0f, "day-ago: at :30:01, row 24");
  check(accept(candles(d), S0 + 3000).base == 100024.0f, "day-ago: at :50, row 24 (10 min)");
  check(accept(candles(d), S0 + 3600).base == 100024.0f, "day-ago: at the next hour, row 24 exactly");
  // Bitcoin's 26 rows: the 24th row (22.5 h back) dipped to 95,000; 24 h back it was 100,000
  { Rows b; b.n = 26; b.odd = 23; b.oddClose = "95000";
    Got x = accept(candles(b), NOW);
    check(x.ok && x.full && x.base == 100000.0f, "day-ago: 26 rows bracket 24 h back, not the 22.5 h row"); }
  // a short window has no close near 24 h back: no baseline, and no old one either
  { Rows b; b.n = 24; Got x = accept(candles(b), NOW);
    check(x.ok && !x.full && x.base == 0, "day-ago: 24 rows cannot reach 24 h back at :30"); }
  { Rows b; b.n = 25; Got x = accept(candles(b), S0 + 1800);
    check(x.ok && !x.full, "day-ago: rows 0-24 only at :30: one side of the bracket, refused");
    x = accept(candles(b), S0 + 3600);
    check(x.ok && x.full, "day-ago: rows 0-24 only at the next hour: row 24 is exact"); }
  // a missing hour at the bracket fails closed: 04:00 and 06:00 do not make 04:30
  { Rows b; b.skip = 25; b.distinct = true;     // row 25 closes 2 h before row 24
    Got x = accept(candles(b), NOW);
    check(x.ok && !x.full && x.base == 0, "day-ago: a pair two hours apart is no bracket");
    x = accept(candles(b), S0 + 3600);
    check(x.ok && x.full && x.base == 100024.0f, "day-ago: an exact close still stands beside a gap"); }
  // a lone close near the point is not enough, however near: 60 min, 59 min, 1 s
  { const char *lone = "[[1800000000,1,2,3,100000,1],[1799996400,1,2,3,100000,1],[1799917200,1,2,3,95000,1]]";
    // the last row closes at 1799920800 = S0 - 79200
    check(accept(lone, S0 - 79200 + 86400).base == 95000.0f, "day-ago: a lone close exactly on time");
    check(accept(lone, S0 - 79200 + 86400 + 3600).base == 0, "day-ago: a lone close 60 min off, no bracket");
    check(accept(lone, S0 - 79200 + 86400 + 3601).base == 0, "day-ago: a lone close 60 min 1 s off");
    check(accept(lone, S0 - 79200 + 86400 + 1).base == 0, "day-ago: a lone close 1 s off"); }
  // the clock: none, unset (2000-01-01), or nonsense
  for (int64_t bad : { (int64_t)0, (int64_t)946684800, (int64_t)-5, (int64_t)PX_UTC_MAX }) {
    Got x = accept(candles(d), bad);
    check(x.ok && !x.full && x.base == 0 && x.refs.n == 0, "day-ago: no usable clock, no baseline");
  }
  // an unset clock with candles that agree with it (both in 2000): still none
  { Rows b; b.s0 = 946684800LL; Got x = accept(candles(b), b.s0 + 1800);
    check(x.ok && !x.full && x.refs.n == 0, "day-ago: an unset clock keeps no closes, even matching ones");
    PxDayRefs r; r.n = 2;                     // as RTC memory could hold them
    r.ref[0] = (uint32_t)(b.s0 + 1800 - 86400 + 600); r.close[0] = 90000;
    r.ref[1] = (uint32_t)(b.s0 + 1800 - 86400 - 3000); r.close[1] = 91000;
    check(pxSelectDayAgo(&r, b.s0 + 1800) == 0, "day-ago: an unset clock chooses nothing, whatever is kept"); }
  // a window from another week has nothing near 24 h back
  { Rows b; b.s0 = NOW - 7L * 86400; check(!accept(candles(b), NOW).full, "day-ago: a week-old window"); }
  { Rows b; b.s0 = NOW + 7L * 86400; check(!accept(candles(b), NOW).full, "day-ago: a window a week ahead"); }
  // chosen again at every price, from the closes kept at the fetch
  { Got x = accept(candles(d), NOW);           // fetched at :30 of the newest hour
    check(x.refs.n >= 4 && x.refs.n <= PX_REF_N, "day-ago: a handful of closes kept");
    check(pxSelectDayAgo(&x.refs, NOW) == 100025.0f, "day-ago again: at the fetch, row 25 (tie: earlier)");
    check(pxSelectDayAgo(&x.refs, NOW + 600) == 100024.0f, "day-ago again: 10 min on, row 24 is nearer");
    check(pxSelectDayAgo(&x.refs, NOW + 3600) == 100024.0f, "day-ago again: an hour on, tie: row 24, the earlier");
    check(pxSelectDayAgo(&x.refs, NOW + 3601) == 100023.0f, "day-ago again: an hour and 1 s on, row 23");
    check(pxSelectDayAgo(&x.refs, NOW + 5400) == 100023.0f, "day-ago again: 90 min on, row 23 exactly");
    check(pxSelectDayAgo(&x.refs, NOW + 5400 + 3600 + 1) == 0, "day-ago again: beyond the closes kept, none");
    check(pxSelectDayAgo(&x.refs, NOW - 3600 - 1) == 0, "day-ago again: before them, none");
    check(pxSelectDayAgo(&x.refs, 0) == 0, "day-ago again: no clock, none"); }
}

// Bitcoin's boundary cases (boundary_review.py at 7c733d8: 16 checks, 12
// failed there), kept here through the functions the sketch calls. Its
// 24-row positive control belonged to the old 24th-row rule: under the
// day-ago rule a current 24-row answer has no close near 24 h back, so it
// is a negative here, and the positive control is 26 rows that bracket it.
static void testBitcoinCases() {
  auto run = [](const std::string &body, float *dayAgoOut) {
    float dayAgo = 80000; bool full = true;      // a baseline accepted 999 min ago
    uint32_t candleWake = 1, wakeMin = 1000;
    PxCandles c; PxDayRefs refs; refs.n = 0;
    if (pxAcceptCandles(body.c_str(), body.size(), NOW, &c, &refs, &dayAgo, &full))
      candleWake = wakeMin;                      // fetchAll stamps only an accepted answer
    bool eligible = px24DayOk(full, candleWake, wakeMin);
    uint8_t s = PX24_SEEDED;
    int alarm = px24Step(&s, 50, 100000, dayAgo, eligible);
    if (dayAgoOut) *dayAgoOut = dayAgo;
    return std::make_pair(eligible, alarm);
  };
  auto bc = [](long shift, int dup, const char *oldest) {     // boundary_review's candles()
    std::string b = "[";
    for (int i = 0; i < 24; ++i) {
      if (i) b += ",";
      long t = 1800000000L + shift - 3600L * (i == dup ? i - 1 : i);
      b += "[" + std::to_string(t) + ",90000,110000,100000," + (i == 23 ? oldest : "100000") + ",1]";
    }
    return b + "]";
  };
  float d;
  std::string full26 = bc(0, -1, "95000"); full26.pop_back();
  full26 += ",[1799913600,100000,100000,100000,100000,1],[1799910000,100000,100000,100000,100000,1]]";
  auto r = run(full26, &d);
  check(r.first && r.second == 0 && d == 100000.0f, "bitcoin: valid 26 bracketing rows eligible, no alarm (was: 24 rows)");
  check(!run(bc(0, -1, "100000"), nullptr).first, "bitcoin: a current 24-row window is a short window, not eligible");
  r = run(bc(0, -1, "0"), &d);     check(!r.first && r.second == 0, "bitcoin: zero oldest must not revive stale baseline");
  r = run(bc(0, -1, "-1"), &d);    check(!r.first && r.second == 0, "bitcoin: negative oldest must not revive stale baseline");
  r = run(bc(0, 10, "100000"), &d); check(!r.first && r.second == 0, "bitcoin: duplicate interior hour is not a full day");
  r = run(bc(-7L * 86400, -1, "100000"), &d); check(!r.first && r.second == 0, "bitcoin: week-old response is not fresh data");
  r = run(bc(7L * 86400, -1, "100000"), &d);  check(!r.first && r.second == 0, "bitcoin: future window is not a current day");
  { std::string t = bc(0, -1, "100000"); t.resize(t.size() - 3);
    r = run(t, &d); check(!r.first && r.second == 0, "bitcoin: incomplete response must not be accepted"); }
  r = run(bc(0, -1, "\"100000oops\""), &d); check(!r.first && r.second == 0, "bitcoin: invalid close token must be rejected");
  { std::string e = full26; size_t at = e.find("[1799910000,100000,100000,100000,100000,1]");
    e.replace(at, std::string("[1799910000,100000,100000,100000,100000,1]").size(),
              "[1799910000,100000,100000,100000,1e5,1]");
    run(e, &d); check(d == 100000.0f, "bitcoin: JSON exponent 1e5 must not become 15"); }
  run(full26, &d); check(d == 100000.0f, "bitcoin: 24H baseline near NOW-24h, not the 22.5h-old row 23 close");
  // rates: TARGET BELOW 95,000 against each answer
  auto rate = [](const char *body) {
    float fresh[3];
    pxParseRates(body, strlen(body), CODES, 3, fresh);
    uint32_t target = 95000;
    bool fired = pxTargetStep(&target, PX_BELOW, fresh[0]);
    return std::make_pair(fresh[0], fired);
  };
  check(rate(R"({"data":{"currency":"BTC","rates":{"USD":"100000.00"}}})").first == 100000.0f, "bitcoin: control valid BTC/USD");
  check(rate(R"({"data":{"currency":"BTC","rates":{"EUR":"95000"}}})").first == 0, "bitcoin: missing USD does not reuse cached USD");
  check(rate(R"({"data":{"currency":"BTC","rates":{"USD":"NaN"}}})").first == 0, "bitcoin: NaN does not become fresh USD");
  { auto x = rate(R"({"data":{"currency":"BTC","rates":{"USD":"94000oops"}}})");
    check(x.first == 0 && !x.second, "bitcoin: malformed USD string must not ring TARGET"); }
  { auto x = rate(R"({"data":{"currency":"USD","rates":{"USD":"1"}}})");
    check(x.first == 0 && !x.second, "bitcoin: non-BTC base must not ring TARGET"); }
  { auto x = rate(R"({"data":{"rates":{"USD":"94000"}}})");
    check(x.first == 0 && !x.second, "bitcoin: missing base currency is not proven BTC/USD"); }
}

// Bitcoin's selection contract (selection_review.py at 491a0f7: 19 checks,
// 10 failed there), through the functions the sketch calls. Its fixture:
// 30 rows from s0, row 25 (closing exactly 24 h before s0) at 95,000.
static void testBitcoinSelection() {
  auto bs = [](int n, int omit, int duplicate, bool distinct) {
    std::string b = "["; bool first = true;
    for (int k = 0; k < n; ++k) {
      if (k == omit) continue;
      if (!first) b += ",";
      first = false;
      long long t = 1800000000LL - 3600LL * (k == duplicate ? k - 1 : k);
      int p = distinct ? 100000 + k : (k == 25 ? 95000 : 100000);
      b += "[" + std::to_string(t) + ",90000,110000,100000," + std::to_string(p) + ",1]";
    }
    return b + "]";
  };
  check(accept(bs(30, -1, -1, true), S0).base == 100025.0f, "bitcoin sel: exact hit");
  check(accept(bs(30, -1, -1, true), S0 + 1740).base == 100025.0f, "bitcoin sel: :29 selects earlier");
  check(accept(bs(30, -1, -1, true), S0 + 1860).base == 100024.0f, "bitcoin sel: :31 selects later");
  check(accept(bs(30, -1, -1, true), S0 + 1800).base == 100025.0f, "bitcoin sel: midpoint chooses the EARLIER close");
  { Got x = accept(bs(30, 25, -1, false), S0 + 2700); check(x.ok && !x.full && x.base == 0, "bitcoin sel: a missing older bracket invalidates the baseline"); }
  { Got x = accept(bs(25, -1, -1, false), S0 + 2700); check(x.ok && !x.full && x.base == 0, "bitcoin sel: one near close without a bracket is not enough"); }
  { Got x = accept(bs(30, -1, 27, false), S0 + 2700); check(!x.ok, "bitcoin sel: a duplicate row after the candidate refuses the answer, so no baseline"); }
  check(px24DayOk(true, 1000, 1090) && !px24DayOk(true, 1000, 1091), "bitcoin sel: the 90-min receipt guard, 91 stale");
  // one fetch at :29, prices at :29 and :31: the close is chosen again
  Got f = accept(bs(30, -1, -1, false), S0 + 1740);
  float at29 = pxSelectDayAgo(&f.refs, S0 + 1740), at31 = pxSelectDayAgo(&f.refs, S0 + 1860);
  check(f.ok && at29 == 95000.0f && at31 == 100000.0f, "bitcoin sel: :29 uses 95,000, :31 chooses 100,000 again");
  uint8_t s = PX24_SEEDED;
  check(px24Step(&s, 50, 99000, at29, true) == 0, "bitcoin sel: at :29, 99,000 on 95,000 is under 5 %");
  check(px24Step(&s, 50, 100000, at31, true) == 0 && s == PX24_SEEDED, "bitcoin sel: at :31, 100,000 on 100,000 rings nothing");
  // a previously valid selection, then a price with no usable UTC: frozen
  float atBad = pxSelectDayAgo(&f.refs, 0);
  uint8_t s2 = PX24_SEEDED;
  check(atBad == 0 && px24Step(&s2, 50, 110000, atBad, px24DayOk(atBad > 0, 1000, 1000)) == 0 && s2 == PX24_SEEDED,
        "bitcoin sel: an unusable observation UTC freezes 24H");
  // a formerly valid selection expires: the closes kept run out
  check(pxSelectDayAgo(&f.refs, S0 + 1740 + 5400) > 0, "bitcoin sel: still chosen 90 min after the fetch");
  check(pxSelectDayAgo(&f.refs, S0 + 1740 + 5400 + 3601 + 60) == 0, "bitcoin sel: past the closes kept, none");
}

// The rates body's bytes: well-formed UTF-8 only (RFC 8259 8.1, RFC 3629),
// in any field, ignored ones included, and escaped surrogates only as whole
// pairs. Bitcoin's utf8_review.cpp (0767a7d: 6 checks, 4 failed), plus the
// table's edges.
static void testUtf8() {
  struct C { const char *label; std::string bytes; bool valid; };
  const C cases[] = {
    { "ASCII", "hello", true },
    { "U+00E9 C3 A9", "\xC3\xA9", true },
    { "U+0080 C2 80, the first 2-byte", "\xC2\x80", true },
    { "U+07FF DF BF", "\xDF\xBF", true },
    { "U+0800 E0 A0 80, the first 3-byte", "\xE0\xA0\x80", true },
    { "U+20AC E2 82 AC", "\xE2\x82\xAC", true },
    { "U+D7FF ED 9F BF, below the surrogates", "\xED\x9F\xBF", true },
    { "U+E000 EE 80 80, above them", "\xEE\x80\x80", true },
    { "U+FFFF EF BF BF", "\xEF\xBF\xBF", true },
    { "U+10000 F0 90 80 80, the first 4-byte", "\xF0\x90\x80\x80", true },
    { "U+1F600 F0 9F 98 80", "\xF0\x9F\x98\x80", true },
    { "U+E0000 F3 A0 80 80", "\xF3\xA0\x80\x80", true },
    { "U+10FFFF F4 8F BF BF, the last", "\xF4\x8F\xBF\xBF", true },
    { "escaped pair \\uD83D\\uDE00", "\\uD83D\\uDE00", true },
    { "escaped \\u00e9 and \\uFFFF", "\\u00e9\\uFFFF", true },
    { "stray continuation 80", "\x80", false },
    { "stray continuation BF", "\xBF", false },
    { "invalid FF", "\xFF", false },
    { "invalid FE", "\xFE", false },
    { "overlong C0 AF", "\xC0\xAF", false },
    { "overlong C1 BF", "\xC1\xBF", false },
    { "overlong E0 80 AF", "\xE0\x80\xAF", false },
    { "overlong E0 9F BF", "\xE0\x9F\xBF", false },
    { "overlong F0 80 80 80", "\xF0\x80\x80\x80", false },
    { "overlong F0 8F BF BF", "\xF0\x8F\xBF\xBF", false },
    { "surrogate ED A0 80", "\xED\xA0\x80", false },
    { "surrogate ED BF BF", "\xED\xBF\xBF", false },
    { "past U+10FFFF F4 90 80 80", "\xF4\x90\x80\x80", false },
    { "past U+10FFFF F5 80 80 80", "\xF5\x80\x80\x80", false },
    { "truncated E2 82", "\xE2\x82", false },
    { "truncated F0 9F 98", "\xF0\x9F\x98", false },
    { "lead then ASCII C3 41", "\xC3\x41", false },
    { "lead then lead C3 C3", "\xC3\xC3", false },
    { "3-byte with a lead inside E2 C3 AC", "\xE2\xC3\xAC", false },
    { "escaped lone high \\uD800", "\\uD800", false },
    { "escaped lone low \\uDC00", "\\uDC00", false },
    { "escaped high, then \\u0041", "\\uD800\\u0041", false },
    { "escaped high, then x", "\\uD800x", false },
    { "escaped high, high", "\\uDBFF\\uDBFF", false },
  };
  for (const C &c : cases) {
    std::string body = "{\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}},\"note\":\"";
    body += c.bytes; body += "\"}";
    float fresh[3] = { -1, -1, -1 };
    bool strict = pxJsonStrict(body.data(), body.size());
    bool took = pxParseRates(body.data(), body.size(), CODES, 3, fresh);
    uint32_t target = 95000;
    bool rang = pxTargetStep(&target, PX_BELOW, fresh[0]);
    bool ok = c.valid ? (strict && took && fresh[0] == 94000.0f)
                      : (!strict && !took && fresh[0] == 0 && !rang && target == 95000);
    check(ok, (std::string("utf8: ") + c.label + (c.valid ? " passes" : " is refused, no TARGET")).c_str());
    // the same bytes in a key, and raw outside any string
    std::string key = "{\"" + c.bytes + "\":1,\"data\":{\"currency\":\"BTC\",\"rates\":{\"USD\":\"94000\"}}}";
    check(pxJsonStrict(key.data(), key.size()) == c.valid, (std::string("utf8 key: ") + c.label).c_str());
  }
  const char raw[] = "{\"a\":\xC3\xA9}";
  check(!pxJsonStrict(raw, sizeof raw - 1), "utf8: raw UTF-8 outside a string is refused");
}

// One observation's 24H pair (px24Pair): the close chosen for its time and
// the percent from its price on that close, or nothing at all.
static void testPair() {
  auto bs = [](int n) {
    std::string b = "[";
    for (int k = 0; k < n; ++k) {
      if (k) b += ",";
      b += "[" + std::to_string(1800000000LL - 3600LL * k) + ",90000,110000,100000," +
           (k == 25 ? "95000" : "100000") + ",1]";
    }
    return b + "]";
  };
  Got f = accept(bs(30), S0 + 1740);
  Px24Pair a = px24Pair(&f.refs, 100000, S0 + 1740, true);
  check(a.ok && a.day == 95000.0f && fabsf(a.pct - 5.263158f) < 1e-4f, "pair: :29, 100,000 on 95,000 is +5.2632 %");
  Px24Pair b = px24Pair(&f.refs, 100000, S0 + 1860, true);
  check(b.ok && b.day == 100000.0f && b.pct == 0.0f, "pair: :31, the same price on its own close is 0 %");
  Px24Pair m = px24Pair(&f.refs, 90250, S0 + 1800, true);
  check(m.ok && m.day == 95000.0f && fabsf(m.pct + 5.0f) < 1e-4f, "pair: :30 takes the earlier close, -5 %");
  Px24Pair n1 = px24Pair(&f.refs, 100000, S0 + 1860, false);
  Px24Pair n2 = px24Pair(&f.refs, 0, S0 + 1860, true);
  Px24Pair n3 = px24Pair(&f.refs, NAN, S0 + 1860, true);
  Px24Pair n4 = px24Pair(&f.refs, 100000, 0, true);
  Px24Pair n5 = px24Pair(&f.refs, 100000, S0 + 1740 + 5400 + 3601 + 60, true);
  bool none = true;
  for (const Px24Pair &q : { n1, n2, n3, n4, n5 }) none = none && !q.ok && q.day == 0 && q.pct == 0;
  check(none, "pair: stale candles, no price, NaN, no clock, past the closes kept: nothing");
  PxDayRefs empty = {};
  Px24Pair e = px24Pair(&empty, 100000, S0, true);
  check(!e.ok && e.day == 0 && e.pct == 0, "pair: no closes kept, nothing");
}

// The alerts through what the sketch runs: a real day rings, a real BTC
// price rings TARGET, and a refused answer leaves the old state's clock alone.
static void testAlerts() {
  { float fresh[3];
    const char *b = R"({"data":{"currency":"BTC","rates":{"USD":"94000.00"}}})";
    pxParseRates(b, strlen(b), CODES, 3, fresh);
    uint32_t target = 95000;
    check(pxTargetStep(&target, PX_BELOW, fresh[0]), "control: a real 94,000 rings TARGET BELOW 95,000"); }
  { Rows b; b.odd = 25; b.oddClose = "95000";      // 24 h back it was 95,000
    Got x = accept(candles(b), NOW);
    uint8_t s = PX24_SEEDED;
    int rang = px24Step(&s, 50, 100000, x.base, x.ok && px24DayOk(x.full, 1000, 1000));
    check(x.ok && x.base == 95000.0f && rang == 1, "control: a real +5.26 % day rings 24H"); }
  { Rows b; b.odd = 23; b.oddClose = "95000";      // 22.5 h back, not 24
    Got x = accept(candles(b), NOW);
    uint8_t s = PX24_SEEDED;
    int rang = px24Step(&s, 50, 100000, x.base, x.ok && px24DayOk(x.full, 1000, 1000));
    check(x.ok && x.base == 100000.0f && rang == 0, "no false +5.26 % from the 22.5 h row"); }
}

int main() {
  testRates();
  testCandleShape();
  testDayAgo();
  testBitcoinCases();
  testBitcoinSelection();
  testPair();
  testUtf8();
  testAlerts();
  printf("price_input_test: %d checks, %d failed\n", checks, fails);
  return fails;
}
