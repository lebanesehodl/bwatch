// What the price alerts may believe (Dec 18, Bitcoin's boundary review of
// #44 at 7c733d8): the two Coinbase answers, checked whole before anything
// is kept. No Arduino in it, so firmware/ci/build.sh tests it on the build
// machine (firmware/ci/price_input_test.cpp) with the pinned ArduinoJson.
//
// Rates (api.coinbase.com/v2/exchange-rates?currency=BTC): one strict JSON
// value (pxJsonStrict: no single quotes, no unquoted keys, nothing after
// it but whitespace), saying it prices BTC, each rate a string holding one whole JSON
// number above zero. atof() took "94000oops" as 94000, and
// an answer pricing USD ("USD":"1") as a BTC price of $1.
//
// Candles (api.exchange.coinbase.com/products/BTC-USD/candles?granularity=
// 3600): an array of [start, low, high, open, close, volume] rows, newest
// first. Coinbase's times are bucket STARTS and it can leave hours out, so a
// row's close is taken as the price at start + 1 h (its reference time; an
// hourly approximation, not a trade at that second). The whole array is
// parsed: every row six JSON numbers, a start that is a positive integer
// lower than the row before, a close above zero, and nothing after the
// array. The day-ago price for a fresh price at UTC `now` (A's binding rule
// for #44, Dec 18): a close whose reference time is exactly now - 24 h, or
// the nearer of two closes one hour apart that bracket it (ties: the
// earlier), never more than 60 min off. It is chosen again for every fresh
// price, from the few closes kept near 24 h back (PxDayRefs). The old rule
// (the 24th row's close) was ~22.5 hours back, and kept an old baseline when
// that close was 0.
#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <ArduinoJson.h>
#include "price_alarm.h"

#define PX_RATES_MAX_BYTES    49152    // ~28 KB with longer decimals on Dec 19, 2026;
                                       // CI alarms at 40 KiB; bench heap is a gate
#define PX_COINBASE_RATE_MAX_CHARS 64 // decoded rate strings only; JSON tokens stay 31
#define PX_CANDLES_MAX_BYTES  65536    // 300 rows is ~18 KB
#define PX_CANDLE_KEEP        30       // rows kept, newest first: with a
                                       // current newest row the day-ago
                                       // pair is rows 24-26
#define PX_SPARK_ROWS         24       // what the chart draws, as before
#define PX_DAY_S              86400L
#define PX_HOUR_S             3600L
#define PX_DAY_MAX_S          3600L    // the chosen close is never further
                                       // from now - 24 h than this. With a
                                       // bracket an hour wide it is at most
                                       // 30 min: a guard, not the rule
#define PX_REF_N              6        // closes kept near 24 h back: enough
                                       // for any price in the PX24_FRESH_MIN
                                       // after the fetch (4 hourly)
#define PX_UTC_MIN            1700000000LL   // Nov 2023: an RTC that has
#define PX_UTC_MAX            4000000000LL   // never been set is no clock

// One JSON number and nothing else: -?(0|[1-9][0-9]*)(.[0-9]+)?([eE][+-]?[0-9]+)?
// The grammar is checked first, so strtod() never sees what JSON would not
// allow ("94000oops", " 1", "+1", "NaN", "inf", "0x10"). isInt: no fraction
// and no exponent. Finite only. One grammar, with compile-time bounded
// conversion storage. The normal JSON/candle/BitPay entry point below stays
// at 31; only Coinbase's quoted rate strings use the larger specialization.
template <size_t MaxChars>
static inline bool pxJsonNumberBounded(const char *s, size_t n, double *out, bool *isInt) {
  static_assert(MaxChars > 0 && MaxChars <= PX_COINBASE_RATE_MAX_CHARS,
                "numeric conversion must have bounded storage");
  if (!s || n == 0 || n > MaxChars) return false;
  size_t i = 0;
  bool integer = true;
  if (s[i] == '-') i++;
  if (i >= n) return false;
  if (s[i] == '0') i++;
  else if (s[i] >= '1' && s[i] <= '9') { while (i < n && s[i] >= '0' && s[i] <= '9') i++; }
  else return false;
  if (i < n && s[i] == '.') {
    integer = false; i++;
    size_t d = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') i++;
    if (i == d) return false;
  }
  if (i < n && (s[i] == 'e' || s[i] == 'E')) {
    integer = false; i++;
    if (i < n && (s[i] == '+' || s[i] == '-')) i++;
    size_t d = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') i++;
    if (i == d) return false;
  }
  if (i != n) return false;
  char buf[MaxChars + 1];
  memcpy(buf, s, n); buf[n] = 0;
  char *end = nullptr;
  double v = strtod(buf, &end);
  if (end != buf + n || !(v == v) || v > 1e300 || v < -1e300) return false;
  *out = v;
  if (isInt) *isInt = integer;
  return true;
}

// Preserve the original contract for every raw JSON number, candles and
// BitPay (including its BTC self-rate). A Coinbase string is not a raw token.
static inline bool pxJsonNumber(const char *s, size_t n, double *out, bool *isInt) {
  return pxJsonNumberBounded<31>(s, n, out, isInt);
}
static inline bool pxCoinbaseRateNumber(const char *s, size_t n, double *out, bool *isInt) {
  return pxJsonNumberBounded<PX_COINBASE_RATE_MAX_CHARS>(s, n, out, isInt);
}

static inline bool pxOnlySpace(const char *p, size_t from, size_t n) {
  for (size_t i = from; i < n; i++)
    if (p[i] != ' ' && p[i] != '\t' && p[i] != '\r' && p[i] != '\n') return false;
  return true;
}

// The text is exactly one JSON value (RFC 8259) and whitespace, nothing
// else. ArduinoJson is lenient: it takes 'single quotes', unquoted keys and
// more, which Coinbase never sends; an answer that is not JSON is not an
// answer. Strings: no raw control bytes, only JSON's escapes, and well-formed
// UTF-8 (RFC 8259 8.1; RFC 3629: no stray continuation bytes, no overlong
// forms, no surrogates, nothing past U+10FFFF, nothing cut short), and an
// escaped surrogate only as a whole high-low pair. Numbers:
// pxJsonNumber (so at most 31 characters, stricter than JSON; the rates
// answer has none outside its strings). Nesting at most PX_JSON_DEPTH deep.
#define PX_JSON_DEPTH 16
struct PxJsonCheck {
  const char *p; size_t n, i;
  void ws() { while (i < n && (p[i] == ' ' || p[i] == '\t' || p[i] == '\r' || p[i] == '\n')) i++; }
  bool lit(const char *w) {
    size_t k = strlen(w);
    if (n - i < k || memcmp(p + i, w, k)) return false;
    i += k; return true;
  }
  // one UTF-8 sequence whose lead byte c was just read (RFC 3629 table)
  bool utf8(unsigned char c) {
    int more; unsigned char lo = 0x80, hi = 0xBF;
    if (c >= 0xC2 && c <= 0xDF) more = 1;
    else if (c == 0xE0) { more = 2; lo = 0xA0; }                    // no overlong
    else if (c >= 0xE1 && c <= 0xEC) more = 2;
    else if (c == 0xED) { more = 2; hi = 0x9F; }                    // no surrogates
    else if (c >= 0xEE && c <= 0xEF) more = 2;
    else if (c == 0xF0) { more = 3; lo = 0x90; }                    // no overlong
    else if (c >= 0xF1 && c <= 0xF3) more = 3;
    else if (c == 0xF4) { more = 3; hi = 0x8F; }                    // <= U+10FFFF
    else return false;               // 80..C1 (stray, overlong 2-byte), F5..FF
    for (int k = 0; k < more; k++, i++) {
      if (i >= n) return false;                                     // cut short
      unsigned char b = (unsigned char)p[i];
      if (b < (k ? 0x80 : lo) || b > (k ? 0xBF : hi)) return false;
    }
    return true;
  }
  // four hex digits after \u, as a number; -1 if they are not
  long hex4() {
    if (n - i < 4) return -1;
    long v = 0;
    for (int k = 0; k < 4; k++, i++) {
      char h = p[i];
      int d = (h >= '0' && h <= '9') ? h - '0' : (h >= 'a' && h <= 'f') ? h - 'a' + 10
            : (h >= 'A' && h <= 'F') ? h - 'A' + 10 : -1;
      if (d < 0) return -1;
      v = v * 16 + d;
    }
    return v;
  }
  bool str() {
    if (i >= n || p[i] != '"') return false;
    i++;
    while (i < n) {
      unsigned char c = (unsigned char)p[i++];
      if (c == '"') return true;
      if (c < 0x20) return false;                                   // raw control, NUL
      if (c >= 0x80) { if (!utf8(c)) return false; continue; }      // UTF-8, whole
      if (c == '\\') {
        if (i >= n) return false;
        char e = p[i++];
        switch (e) {
          case '"': case '\\': case '/': case 'b': case 'f': case 'n': case 'r': case 't': break;
          case 'u': {
            long u = hex4();
            if (u < 0) return false;
            if (u >= 0xDC00 && u <= 0xDFFF) return false;           // a lone low half
            if (u >= 0xD800 && u <= 0xDBFF) {                       // a high half: its
              if (n - i < 2 || p[i] != '\\' || p[i + 1] != 'u') return false;   // low
              i += 2;                                               // half next
              long lo = hex4();
              if (lo < 0xDC00 || lo > 0xDFFF) return false;
            }
            break;
          }
          default: return false;
        }
      }
    }
    return false;                                                    // unterminated
  }
  bool num() {
    size_t s = i;
    while (i < n && ((p[i] >= '0' && p[i] <= '9') || p[i] == '-' || p[i] == '+' ||
                     p[i] == '.' || p[i] == 'e' || p[i] == 'E')) i++;
    double v; bool integer;
    return pxJsonNumber(p + s, i - s, &v, &integer);
  }
  bool value(int depth) {
    if (depth > PX_JSON_DEPTH || i >= n) return false;
    char c = p[i];
    if (c == '{') {
      i++; ws();
      if (i < n && p[i] == '}') { i++; return true; }
      while (true) {
        ws();
        if (!str()) return false;                                    // keys: strings only
        ws();
        if (i >= n || p[i] != ':') return false;
        i++; ws();
        if (!value(depth + 1)) return false;
        ws();
        if (i < n && p[i] == ',') { i++; continue; }
        if (i < n && p[i] == '}') { i++; return true; }
        return false;
      }
    }
    if (c == '[') {
      i++; ws();
      if (i < n && p[i] == ']') { i++; return true; }
      while (true) {
        ws();
        if (!value(depth + 1)) return false;
        ws();
        if (i < n && p[i] == ',') { i++; continue; }
        if (i < n && p[i] == ']') { i++; return true; }
        return false;
      }
    }
    if (c == '"') return str();
    if (c == 't') return lit("true");
    if (c == 'f') return lit("false");
    if (c == 'n') return lit("null");
    return num();
  }
};
static inline bool pxJsonStrict(const char *p, size_t n) {
  if (!p) return false;
  PxJsonCheck j = { p, n, 0 };
  j.ws();
  if (!j.value(0)) return false;
  j.ws();
  return j.i == n;
}

// A JSON string as (pointer, length), or false: not a string. Lengths, not
// strcmp: an escaped NUL would hide a suffix from a C-string compare.
static inline bool pxJsonStr(JsonVariantConst v, const char **s, size_t *n) {
  if (!v.is<const char *>()) return false;
  JsonString js = v.as<JsonString>();
  if (js.isNull()) return false;
  *s = js.c_str(); *n = js.size();
  return true;
}

// The rates answer. fresh[i] is the rate it gave for codes[i], or 0 when it
// gave none or one that is not a number. False: not one JSON object, or not
// an answer that prices BTC; then every fresh[i] is 0.
static inline bool pxParseRates(const char *body, size_t len, const char *const *codes,
                                int nCodes, float *fresh) {
  for (int i = 0; i < nCodes; i++) fresh[i] = 0;
  if (!body || len == 0 || len > PX_RATES_MAX_BYTES) return false;
  if (!pxJsonStrict(body, len)) return false;                     // JSON, strictly
  JsonDocument filter;
  filter["data"]["currency"] = true;
  for (int i = 0; i < nCodes; i++) filter["data"]["rates"][codes[i]] = true;
  JsonDocument doc;                                               // one document,
  if (deserializeJson(doc, body, len, DeserializationOption::Filter(filter)))   // nothing
    return false;                                                 // after (pxJsonStrict)
  const char *cur; size_t cn;
  if (!pxJsonStr(doc["data"]["currency"], &cur, &cn) || cn != 3 || memcmp(cur, "BTC", 3))
    return false;                                                  // it prices BTC
  for (int i = 0; i < nCodes; i++) {
    const char *s; size_t n; double v; bool integer;
    if (!pxJsonStr(doc["data"]["rates"][codes[i]], &s, &n)) continue;
    if (!pxCoinbaseRateNumber(s, n, &v, &integer) || !pxUsable(v)) continue;
    fresh[i] = (float)v;
  }
  return true;
}

// The candles, newest first: up to PX_CANDLE_KEEP rows kept; every row of
// the answer checked.
struct PxCandles {
  int     rows;                    // rows kept
  int     total;                   // rows in the answer
  int64_t start[PX_CANDLE_KEEP];   // bucket start, unix seconds
  float   close[PX_CANDLE_KEEP];
};

// The candle answer, whole: '[' rows ']' and nothing after but whitespace.
// Each row is exactly six JSON numbers; the start is a positive integer,
// lower than the row before it (newest first, no hour twice), and the close
// is a usable price. False on anything else, truncation included: then
// nothing in *c is to be used.
static inline bool pxParseCandles(const char *b, size_t n, PxCandles *c) {
  c->rows = 0; c->total = 0;
  if (!b || n == 0 || n > PX_CANDLES_MAX_BYTES) return false;
  size_t i = 0;
  int64_t last = 0;
  auto ws = [&]() { while (i < n && (b[i] == ' ' || b[i] == '\t' || b[i] == '\r' || b[i] == '\n')) i++; };
  ws();
  if (i >= n || b[i] != '[') return false;
  i++; ws();
  if (i < n && b[i] == ']') return false;                          // no rows
  while (true) {
    ws();
    if (i >= n || b[i] != '[') return false;
    i++;
    double f[6];
    bool fInt[6];
    for (int k = 0; k < 6; k++) {
      ws();
      size_t s = i;
      while (i < n && ((b[i] >= '0' && b[i] <= '9') || b[i] == '-' || b[i] == '+' ||
                       b[i] == '.' || b[i] == 'e' || b[i] == 'E')) i++;
      if (!pxJsonNumber(b + s, i - s, &f[k], &fInt[k])) return false;
      ws();
      if (i >= n) return false;
      if (k < 5) { if (b[i] != ',') return false; i++; }
      else       { if (b[i] != ']') return false; i++; }
    }
    if (!fInt[0] || f[0] <= 0 || f[0] > 4e9) return false;        // a start time
    if (c->total > 0 && !((int64_t)f[0] < last)) return false;    // newest first,
    last = (int64_t)f[0];                                          // no repeats
    if (!pxUsable(f[4])) return false;                            // a close
    if (c->rows < PX_CANDLE_KEEP) {
      c->start[c->rows] = (int64_t)f[0];
      c->close[c->rows] = (float)f[4];
      c->rows++;
    }
    c->total++;
    ws();
    if (i >= n) return false;                                      // cut off
    if (b[i] == ',') { i++; continue; }
    if (b[i] == ']') { i++; break; }
    return false;
  }
  return pxOnlySpace(b, i, n);
}

// A UTC time a 24H check can stand on: an RTC that has been set.
static inline bool pxUsableUtc(int64_t t) { return t >= PX_UTC_MIN && t < PX_UTC_MAX; }

// The closes kept for 24H: those whose reference time (start + 1 h) any
// price in the next PX24_FRESH_MIN minutes could need, newest first. Kept in
// RTC memory by the sketch, so the day-ago price is chosen again at every
// fresh price rather than once at the fetch.
struct PxDayRefs {
  uint8_t  n;
  uint32_t ref[PX_REF_N];          // bucket start + 1 h, unix seconds
  float    close[PX_REF_N];
};

static inline void pxDayRefsFrom(const PxCandles *c, int64_t fetchUtc, PxDayRefs *r) {
  r->n = 0;
  if (!pxUsableUtc(fetchUtc)) return;
  int64_t lo = fetchUtc - PX_DAY_S - PX_HOUR_S;
  int64_t hi = fetchUtc - PX_DAY_S + (int64_t)PX24_FRESH_MIN * 60 + PX_HOUR_S;
  for (int k = 0; k < c->rows && r->n < PX_REF_N; k++) {
    int64_t ref = c->start[k] + PX_HOUR_S;
    if (ref < lo || ref > hi) continue;
    r->ref[r->n] = (uint32_t)ref;
    r->close[r->n] = c->close[k];
    r->n++;
  }
}

// The day-ago price for a fresh price at UTC now, or 0: a close whose
// reference time is exactly now - 24 h, or the nearer of two closes exactly
// an hour apart that bracket it (ties: the earlier). Not more than
// PX_DAY_MAX_S off. A missing hour fails: closes at 04:00 and 06:00 do not
// make 04:30. So does a clock that has never been set.
static inline float pxSelectDayAgo(const PxDayRefs *r, int64_t nowUtc) {
  if (!pxUsableUtc(nowUtc)) return 0;
  int64_t t = nowUtc - PX_DAY_S;
  for (int i = 0; i < r->n; i++)
    if ((int64_t)r->ref[i] == t && pxUsable(r->close[i])) return r->close[i];
  for (int i = 0; i < r->n; i++) {             // i: the earlier, j: an hour on
    for (int j = 0; j < r->n; j++) {
      int64_t a = r->ref[i], b = r->ref[j];
      if (b - a != PX_HOUR_S || !(a < t && t < b)) continue;
      int64_t da = t - a, db = b - t;
      int pick = (da <= db) ? i : j;
      if ((da <= db ? da : db) > PX_DAY_MAX_S || !pxUsable(r->close[pick])) return 0;
      return r->close[pick];
    }
  }
  return 0;
}

// What fetchCandles keeps from one answer. False: refused, and nothing
// changes (the caller does not stamp candleWake either). True: *c holds the
// rows for the chart, *refs the closes near 24 h back, and *dayAgo / *full
// the day-ago price at nowUtc: 0 / false when there is none, so an older
// baseline never outlives the answer that replaced it.
static inline bool pxAcceptCandles(const char *b, size_t n, int64_t nowUtc, PxCandles *c,
                                   PxDayRefs *refs, float *dayAgo, bool *full) {
  if (!pxParseCandles(b, n, c) || c->rows < 2) return false;
  pxDayRefsFrom(c, nowUtc, refs);
  float base = pxSelectDayAgo(refs, nowUtc);
  *dayAgo = base;
  *full = base > 0;
  return true;
}

// One price observation's 24H pair, published together: the day-ago close
// chosen for this observation's own UTC time, and the change from this
// observation's own USD price on it. PRC's 24H, the screens' NOW lines and
// the 24H alert all take this one pair, so none can show a close chosen for
// one moment beside a percent worked out at another (Bitcoin's fetch-order
// review of e16b299). ok false: no close (not fresh, unusable price or
// clock, no exact close or consecutive bracket): day 0, pct 0, PRC says --.
struct Px24Pair { float day, pct; bool ok; };
static inline Px24Pair px24Pair(const PxDayRefs *refs, float usd, int64_t nowUtc, bool fresh) {
  Px24Pair p = { 0, 0, false };
  if (!fresh || !pxUsable(usd)) return p;
  float day = pxSelectDayAgo(refs, nowUtc);
  if (day <= 0) return p;
  p.day = day;
  p.pct = (float)(((double)usd - day) / day * 100.0);
  p.ok = true;
  return p;
}
