// Atomic provider answers. Real schema, synthetic prices (never market data).
// BitPay: https://developer.bitpay.com/reference/c-lite-sdk-get-exchange-rates
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "price_snapshot.h"
#include "price_rates_fixture.h"

static const char *const CODES[] = {"USD","EUR","CAD","JPY","GBP","CHF",
  "AUD","CNY","HKD","SGD","INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"};
static const int N = sizeof CODES / sizeof *CODES;
static int checks = 0, failures = 0;
static void check(bool yes, const std::string &label) {
  ++checks;
  if (!yes) { ++failures; std::printf("FAIL %s\n", label.c_str()); }
}
using Parser = bool (*)(const char *, size_t, const char *const *, int, float *);
static std::string price(int i) {
  if (i == 3) return "15000000.25";
  if (i == 19) return "9000000000";
  return std::to_string(100000 + i * 100);
}
static std::string coinbase(int omit = -1, int bad = -1, const char *value = nullptr,
                            int duplicate = -1) {
  std::string b = "{\"data\":{\"currency\":\"BTC\",\"rates\":{";
  bool comma = false;
  for (int i = 0; i < N; ++i) {
    if (i == omit) continue;
    if (comma) b += ',';
    comma = true;
    std::string row = std::string("\"") + CODES[i] + "\":" +
      (i == bad ? value : ("\"" + price(i) + "\""));
    b += row;
    if (i == duplicate) b += "," + row;
  }
  return b + "}}}";
}
static std::string bitpay(int omit = -1, int bad = -1, const char *value = nullptr,
                          int duplicate = -1, const char *self = "1") {
  std::string b = std::string("{\"data\":[{\"code\":\"BTC\",\"rate\":") + self + "}";
  for (int i = 0; i < N; ++i) {
    if (i == omit) continue;
    std::string row = std::string("{\"name\":\"fixture\",\"code\":\"") + CODES[i] +
      "\",\"rate\":" + (i == bad ? value : price(i)) + "}";
    b += "," + row;
    if (i == duplicate) b += "," + row;
  }
  // Deliberately outside pxUsable, but not a currency the watch requests.
  return b + ",{\"code\":\"OOKI\",\"rate\":2600000000000000},"
             "{\"code\":\"USDC_arb\",\"rate\":100000,\"name\":\"Crème\"}]}";
}
static std::string replaceOne(std::string s, const std::string &from, const std::string &to) {
  size_t p = s.find(from);
  check(p != std::string::npos, "fixture replacement exists: " + from);
  if (p != std::string::npos) s.replace(p, from.size(), to);
  return s;
}
static void refused(Parser parse, const std::string &body, const std::string &label) {
  float out[N], before[N];
  for (int i = 0; i < N; ++i) out[i] = before[i] = 12345.0f + i;
  bool got = parse(body.data(), body.size(), CODES, N, out);
  check(!got && !memcmp(out, before, sizeof out), label + " refuses atomically");
}
static void accepted(Parser parse, const std::string &body, const std::string &label) {
  float out[N] = {};
  bool got = parse(body.data(), body.size(), CODES, N, out);
  check(got, label + " accepts");
  for (int i = 0; i < N; ++i)
    check(out[i] == (float)std::strtod(price(i).c_str(), nullptr), label + " " + CODES[i]);
}
int main() {
  const std::string cb = coinbase(), bp = bitpay();
  accepted(pxParseCoinbaseSnapshot, cb, "Coinbase all20, no BTC rates key needed");
  accepted(pxParseBitpaySnapshot, bp, "BitPay all20, self BTC=1, unrelated rate > 1e12");
  accepted(pxParseCoinbaseSnapshot, replaceOne(cb,"\"USD\":\"100000\"",
           "\"USD\":\"100000\",\"OOKI\":\"2600000000000000.123456789012345678\""),
           "Coinbase ignores an unrelated >1e12, >31-character rate string");
  accepted(pxParseCoinbaseSnapshot, " \r\n\t" + cb + " \n", "Coinbase whitespace");
  accepted(pxParseBitpaySnapshot, " \r\n\t" + bp + " \n", "BitPay whitespace");
  accepted(pxParseBitpaySnapshot, bitpay(-1,-1,nullptr,-1,"1e0"), "numeric self-rate exponent");
  refused(pxParseBitpaySnapshot, bp + std::string(22000-bp.size(),' '),
          "Coinbase-sized body is still too large for BitPay");
  // The fallback must not mask a still-broken Coinbase ceiling. All real-size
  // primary fixtures pass the new snapshot path, including every fiat rate.
  for(size_t size:{size_t(21529),size_t(22000),size_t(PX_RATES_MAX_BYTES)}) {
    std::string body=pxRatesFixture(size);float out[N]={};
    bool ok=pxParseCoinbaseSnapshot(body.data(),body.size(),PX_FIX_CODES,N,out);
    check(ok,"real-size Coinbase snapshot accepted");
    for(int i=0;i<N;++i)check(ok&&out[i]==(float)std::strtod(PX_FIX_VALUES[i],nullptr),"real-size snapshot all20");
  }

  // Exact required strings extracted from a public response that 9ce25a6
  // refused. The padded full-size fixtures are CONSTRUCTED, not captures.
  const std::string observed = pxObservedRates();
  JsonDocument observedDoc;
  bool observedJson = !deserializeJson(observedDoc, observed.data(), observed.size());
  check(observedJson && !observed.empty(), "observed fixture is present and parses");
  int longer = 0;
  for (int i=0;i<N;++i) {
    const char *v = observedDoc["data"]["rates"][CODES[i]] | "";
    if (strlen(v)>31) ++longer;
  }
  check(longer==12, "observed fixture retains all 12 rates over the old limit");
  for (size_t size : {size_t(27547), size_t(28242), size_t(PX_RATES_MAX_BYTES)}) {
    std::string b=pxObservedRatesFixture(size); float out[N]={};
    bool ok=pxParseCoinbaseSnapshot(b.data(),b.size(),CODES,N,out);
    check(b.size()==size && ok, "constructed high-precision full-size answer accepted");
    for (int i=0;i<N;++i) {
      const char *v=observedDoc["data"]["rates"][CODES[i]] | "";
      check(ok && out[i]==(float)std::strtod(v,nullptr), "observed high-precision rate kept whole");
    }
  }
  refused(pxParseCoinbaseSnapshot, pxObservedRatesFixture(PX_RATES_MAX_BYTES+1),
          "high-precision answer over body ceiling");

  const char *badCB[] = {"null", "true", "100000", "\"\"", "\"0\"", "\"-1\"",
    "\"1e12\"", "\"NaN\"", "\"inf\"", "\"100000oops\"",
    "\" 100000\"", "\"+100000\"", "\"0x10\"", "\"1e-100\"", "\"100000\\u0000x\""};
  const char *badBP[] = {"null", "true", "false", "\"100000\"", "{}", "[]", "0", "-1",
    "1e12", "1e-100", "NaN", "Infinity", "+100000", "0x10"};
  for (int i = 0; i < N; ++i) {
    refused(pxParseCoinbaseSnapshot, coinbase(i), std::string("Coinbase missing ") + CODES[i]);
    refused(pxParseBitpaySnapshot, bitpay(i), std::string("BitPay missing ") + CODES[i]);
    refused(pxParseCoinbaseSnapshot, coinbase(-1,-1,nullptr,i), std::string("Coinbase duplicate ") + CODES[i]);
    refused(pxParseBitpaySnapshot, bitpay(-1,-1,nullptr,i), std::string("BitPay duplicate ") + CODES[i]);
    for (const char *v : badCB) refused(pxParseCoinbaseSnapshot, coinbase(-1,i,v), std::string("Coinbase ") + CODES[i] + " " + v);
    for (const char *v : badBP) refused(pxParseBitpaySnapshot, bitpay(-1,i,v), std::string("BitPay ") + CODES[i] + " " + v);
  }
  for (const char *v : {"0", "2", "0.999999999999", "\"1\"", "true", "null"})
    refused(pxParseBitpaySnapshot, bitpay(-1,-1,nullptr,-1,v), std::string("bad BTC self-rate ") + v);
  refused(pxParseBitpaySnapshot, replaceOne(bp,"{\"code\":\"BTC\",\"rate\":1},",""), "no self entry");
  refused(pxParseBitpaySnapshot, replaceOne(bp,"{\"code\":\"BTC\",\"rate\":1}","{\"code\":\"BTC\",\"rate\":1},{\"code\":\"BTC\",\"rate\":1}"), "duplicate self entry");
  refused(pxParseBitpaySnapshot, replaceOne(bp,"\"rate\":1}","\"rate\":1,\"rate\":1}"), "duplicate self rate field");
  refused(pxParseBitpaySnapshot, replaceOne(bp,"\"code\":\"BTC\"","\"code\":\"BTC\",\"code\":\"BTC\""), "duplicate code field");
  refused(pxParseBitpaySnapshot, replaceOne(bp,"\"rate\":100000}","\"rate\":100000,\"rate\":100000}"), "duplicate required rate field");
  refused(pxParseCoinbaseSnapshot, replaceOne(cb,"\"currency\":\"BTC\"","\"currency\":\"USD\""), "wrong Coinbase denomination");
  refused(pxParseCoinbaseSnapshot, replaceOne(cb,"\"currency\":\"BTC\",",""), "no Coinbase denomination");
  refused(pxParseCoinbaseSnapshot, replaceOne(cb,"\"currency\":\"BTC\"","\"currency\":\"BTC\",\"currency\":\"BTC\""), "duplicate Coinbase denomination");
  refused(pxParseCoinbaseSnapshot, replaceOne(cb,"\"rates\":{","\"rates\":{},\"rates\":{"), "duplicate Coinbase rates");
  for (int provider = 0; provider < 2; ++provider) {
    Parser p = provider ? pxParseBitpaySnapshot : pxParseCoinbaseSnapshot;
    const std::string &b = provider ? bp : cb;
    const std::string label = provider ? "BitPay" : "Coinbase";
    const size_t cap = provider ? PX_BITPAY_MAX_BYTES : PX_RATES_MAX_BYTES;
    refused(p, replaceOne(b,"\"data\":","\"data\":{},\"data\":"), label + " duplicate root data");
    refused(p, b + "{}", label + " trailing JSON");
    refused(p, b + std::string(1,'\0'), label + " embedded NUL suffix");
    refused(p, std::string("[") + b + "]", label + " wrong root type");
    refused(p, "{\"data\":null}", label + " missing data");
    refused(p, replaceOne(b,"\"data\"","'data'"), label + " single quotes");
    refused(p, replaceOne(b,"\"data\"","data"), label + " bare key");
    // Every cut, including after all required values but before final framing.
    for (size_t cut = 0; cut < b.size(); ++cut)
      refused(p, b.substr(0,cut), label + " truncation " + std::to_string(cut));
    accepted(p, b + std::string(cap-b.size(),' '), label + " exact byte bound");
    refused(p, b + std::string(cap-b.size()+1,' '), label + " over byte bound");
    accepted(p, replaceOne(b,"USD","U\\u0053D"), label + " escaped required code");
    refused(p, replaceOne(b,"USD","USD\\u0000"), label + " NUL suffixed required code");
    refused(p, replaceOne(b,"USD","usd"), label + " case-sensitive required code");
  }
  accepted(pxParseCoinbaseSnapshot, replaceOne(cb,"\"100000\"","\"1\\u0030\\u0030\\u0030\\u0030\\u0030\""), "escaped Coinbase numeric string");
  refused(pxParseCoinbaseSnapshot, replaceOne(cb,"\"USD\":\"100000\"","\"USD\":\"100000\",\"U\\u0053D\":\"100000\""), "escaped duplicate Coinbase code");
  refused(pxParseBitpaySnapshot, replaceOne(bp,"{\"code\":\"BTC\",\"rate\":1}","{\"code\":\"BTC\",\"rate\":1},{\"code\":\"B\\u0054C\",\"rate\":1}"), "escaped duplicate BitPay self");
  // Match the live CI alarm at the exact pxJsonNumber lexical limit.
  const std::string rate31 = "100000." + std::string(24, '0');
  const std::string rate32 = rate31 + "0";
  const std::string self31 = "1." + std::string(29, '0');
  const std::string self32 = self31 + "0";
  check(rate31.size()==31 && rate32.size()==32 && self31.size()==31 && self32.size()==32,
        "exact 31/32 numeric fixtures");
  std::string quoted31="\""+rate31+"\"", quoted32="\""+rate32+"\"";
  accepted(pxParseCoinbaseSnapshot,coinbase(-1,0,quoted31.c_str()),"31-char Coinbase rate");
  accepted(pxParseCoinbaseSnapshot,coinbase(-1,0,quoted32.c_str()),"32-char Coinbase string now supported");
  accepted(pxParseBitpaySnapshot,bitpay(-1,0,rate31.c_str()),"31-char BitPay rate");
  refused(pxParseBitpaySnapshot,bitpay(-1,0,rate32.c_str()),"32-char BitPay rate");
  accepted(pxParseBitpaySnapshot,bitpay(-1,-1,nullptr,-1,self31.c_str()),"31-char BTC self-rate");
  refused(pxParseBitpaySnapshot,bitpay(-1,-1,nullptr,-1,self32.c_str()),"32-char BTC self-rate");
  refused(pxParseCoinbaseSnapshot,coinbase(-1,0,"\"999999999999.999999999\""),"Coinbase binary64 rounds up to excluded ceiling");
  refused(pxParseBitpaySnapshot,bitpay(-1,0,"999999999999.999999999"),"BitPay binary64 rounds up to excluded ceiling");
  const std::string rate64="100000."+std::string(57,'0'), rate65=rate64+"0";
  check(rate64.size()==64 && rate65.size()==65 && PX_COINBASE_RATE_MAX_CHARS==64,
        "Coinbase-only decoded limit is exactly 64");
  std::string quoted64="\""+rate64+"\"", quoted65="\""+rate65+"\"";
  accepted(pxParseCoinbaseSnapshot,coinbase(-1,0,quoted64.c_str()),"64-char Coinbase rate");
  refused(pxParseCoinbaseSnapshot,coinbase(-1,0,quoted65.c_str()),"65-char Coinbase rate");
  for (const char *suffix : {"oops", "e8", "e400", "\\u0000", "+1"}) {
    std::string bad="\""+rate31+suffix+"\"";
    refused(pxParseCoinbaseSnapshot,coinbase(-1,0,bad.c_str()),"junk/range/overflow beyond character 31");
  }
  // Escapes count as decoded characters, not their longer wire spelling.
  std::string escaped64="\"100000.";
  for(int i=0;i<57;++i) escaped64 += "\\u0030";
  escaped64 += "\"";
  accepted(pxParseCoinbaseSnapshot,coinbase(-1,0,escaped64.c_str()),"64 decoded characters with escapes");
  double numeric=0; bool integer=false;
  check(pxJsonNumber(rate31.data(),rate31.size(),&numeric,&integer) &&
        !pxJsonNumber(rate32.data(),rate32.size(),&numeric,&integer),
        "general numeric entry point remains 31 accepted / 32 refused");
  check(pxJsonStrict(rate31.data(),rate31.size()) && !pxJsonStrict(rate32.data(),rate32.size()),
        "whole-JSON raw numeric tokens do not inherit Coinbase's 64");
  PxCandles cand;
  std::string candle31="[[1800000000,90000,110000,100000,"+rate31+",1]]";
  std::string candle32="[[1800000000,90000,110000,100000,"+rate32+",1]]";
  check(pxParseCandles(candle31.data(),candle31.size(),&cand) &&
        !pxParseCandles(candle32.data(),candle32.size(),&cand), "candles retain 31/32 numeric boundary");
  // 999999999999 is BELOW the bound, including after float rounding (the
  // nearest float to 1e12 is slightly below it). Do not reject valid rates
  // merely because they print as 1e12 at limited precision.
  for (int provider=0;provider<2;++provider) {
    Parser p=provider?pxParseBitpaySnapshot:pxParseCoinbaseSnapshot;
    std::string near=provider?bitpay(-1,0,"999999999999"):coinbase(-1,0,"\"999999999999\"");
    float out[N]={};
    check(p(near.data(),near.size(),CODES,N,out)&&out[0]==(float)999999999999.0,
          "just below exclusive numeric bound accepted");
  }
  // No merging of fragments from two providers is possible.
  float held[N]; for (int i=0;i<N;++i) held[i]=42;
  std::string partA=coinbase(1),partB=bitpay(0);
  bool a=pxParseCoinbaseSnapshot(partA.data(),partA.size(),CODES,N,held);
  bool b=pxParseBitpaySnapshot(partB.data(),partB.size(),CODES,N,held);
  check(!a&&!b, "two incomplete snapshots cannot repair each other");
  for(float v:held) check(v==42,"both failed snapshots leave held price alone");
  for (Parser p : {pxParseCoinbaseSnapshot, pxParseBitpaySnapshot}) {
    const std::string &body=p==pxParseCoinbaseSnapshot?cb:bp;
    const char *dup[]={"USD","USD"};
    check(!p(body.data(),body.size(),dup,2,held),"duplicate configured code refused");
    check(!p(nullptr,body.size(),CODES,N,held),"null body refused");
    check(!p(body.data(),body.size(),CODES,N,nullptr),"null output refused");
    check(!p(body.data(),body.size(),CODES,0,held),"zero configured currencies refused");
    check(!p(body.data(),body.size(),CODES,N+1,held),"too many currencies refused");
  }
  std::printf("price_snapshot_test: %d checks, %d failed\n", checks, failures);
  return failures ? 1 : 0;
}
