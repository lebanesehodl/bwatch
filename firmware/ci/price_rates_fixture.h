// Coinbase-shaped, real-size regression fixture; not a saved market quote.
// All 20 fixture prices below were reported by Firmware from the public
// endpoint on 2026-12-19 ~14:56Z; other asset codes are synthetic. At ~22 KB
// this reproduces the size of the real response that the old 16 KiB cap
// refused. Most rows are synthetic; only the trailing whitespace padding
// is limited to less than one row, rather than 20 KB of whitespace.
#pragma once
#include <cstdio>
#include <cstring>
#include <string>
#include <fstream>
#include <iterator>
static const char *const PX_FIX_CODES[20] = {"USD","EUR","CAD","JPY","GBP","CHF",
  "AUD","CNY","HKD","SGD","INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"};
static const char *const PX_FIX_VALUES[20] = {"47267.4","44330.01","68196.45937199999527326",
  "7646967.23940000031669158","36985.15","41092.99534848","73152.27294819999842442",
  "316926.65653599999842442","370361.750435266668242241","61566.827534466668242241",
  "4754662","63521485.0524","268360.486112166668242241","951042.93390999995115702",
  "79409232","2429628.580885666602068119","839066.93598399999842442",
  "65122920.355733333334908912","173595.362029766668242241","4240791262.442559095"};
static inline std::string pxRatesFixture(size_t target) {
  std::string b="{\"data\":{\"currency\":\"BTC\",\"rates\":{";
  for(int i=0;i<20;++i){
    if(i)b+=',';
    b+=std::string("\"")+PX_FIX_CODES[i]+"\":\""+PX_FIX_VALUES[i]+"\"";
  }
  for(unsigned k=0;;++k){
    char row[64];std::snprintf(row,sizeof(row),",\"Z%04u\":\"1234567.123456789012\"",k);
    if(b.size()+std::strlen(row)+3>target)break;
    b+=row;
  }
  if(b.size()+3<target)b+=std::string(target-b.size()-3,' ');
  return b+"}}}";
}

// One shared extracted fixture for C++ and the Python live checker. The
// source path is supplied by the compiler; missing fixture data fails the
// callers' acceptance assertions, rather than silently substituting prices.
static inline std::string pxObservedRates() {
  std::string here = __FILE__;
  size_t slash = here.find_last_of("/\\");
  here = slash == std::string::npos ? "" : here.substr(0, slash + 1);
  std::ifstream in(here + "fixtures/coinbase-required-high-precision.json", std::ios::binary);
  return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

// Constructed full-size answer: observed required strings plus synthetic
// unrelated rows. It is not a captured complete provider response.
static inline std::string pxObservedRatesFixture(size_t target) {
  std::string b = pxObservedRates();
  while (!b.empty() && (b.back() == '\n' || b.back() == '\r' || b.back() == ' ')) b.pop_back();
  if (b.size() < 3 || b.substr(b.size() - 3) != "}}}") return "";
  b.resize(b.size() - 3);
  for (unsigned k = 0;; ++k) {
    char row[64]; std::snprintf(row, sizeof row, ",\"H%04u\":\"1234567.123456789012\"", k);
    if (b.size() + std::strlen(row) + 3 > target) break;
    b += row;
  }
  if (b.size() + 3 < target) b += std::string(target - b.size() - 3, ' ');
  return b + "}}}";
}
