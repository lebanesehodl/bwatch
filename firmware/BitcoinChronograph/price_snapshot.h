// Complete spot-rate snapshots for the price fallback. Nothing is published
// until every required currency from ONE answer has passed. No cached value
// can make a failed/missing rate successful. This needs no per-currency RTC age.
//
// Contracts:
// Coinbase: https://docs.cdp.coinbase.com/coinbase-business/track-apis/exchange-rates
//   data.currency == "BTC", data.rates[code] is a string containing a number.
// BitPay: https://developer.bitpay.com/reference/c-lite-sdk-get-exchange-rates
//   data[] contains code and numeric rate, currency units per requested BTC.
//   The public facade needs no key. BTC must occur once, with numeric rate 1.
// BitPay's rate is a payment/conversion quote, not the same market observation
// as Coinbase. A provider switch can cross an alert threshold. Neither answer
// provides a source observation timestamp here: the caller records receipt.
#pragma once
#include "price_input.h"

#define PX_SNAPSHOT_MAX_CODES 20
#define PX_BITPAY_MAX_BYTES 16384  // measured ~11 KiB; independent of Coinbase's ceiling

// Decode a small JSON string without allocating. The whole document has
// already passed pxJsonStrict, so escapes/UTF-8 are well formed. Required
// codes/identity and Coinbase's numeric strings are ASCII. Lengths matter:
// an escaped NUL or a suffix must not turn into a match through strcmp.
static inline bool pxSnapString(const char *p, size_t n, char *out, size_t cap,
                                size_t *written) {
  if (!p || n < 2 || p[0] != '"' || p[n - 1] != '"') return false;
  size_t used = 0;
  for (size_t i = 1; i + 1 < n; ++i) {
    unsigned char c = (unsigned char)p[i];
    if (c == '\\') {
      if (++i + 1 >= n) return false;
      switch (p[i]) {
        case '"': c = '"'; break;
        case '\\': c = '\\'; break;
        case '/': c = '/'; break;
        case 'b': c = '\b'; break;
        case 'f': c = '\f'; break;
        case 'n': c = '\n'; break;
        case 'r': c = '\r'; break;
        case 't': c = '\t'; break;
        case 'u': {
          if (n - i < 6) return false;
          unsigned value = 0;
          for (int k = 0; k < 4; ++k) {
            char h = p[++i];
            unsigned digit;
            if (h >= '0' && h <= '9') digit = (unsigned)(h - '0');
            else if (h >= 'a' && h <= 'f') digit = (unsigned)(h - 'a' + 10);
            else if (h >= 'A' && h <= 'F') digit = (unsigned)(h - 'A' + 10);
            else return false;
            value = value * 16 + digit;
          }
          if (value > 0x7f) return false;
          c = (unsigned char)value;
          break;
        }
        default: return false;
      }
    }
    if (c >= 0x80 || used >= cap) return false;
    out[used++] = (char)c;
  }
  *written = used;
  return true;
}

static inline bool pxSnapEquals(const char *p, size_t n, const char *want) {
  char value[16]; size_t len = 0;
  return pxSnapString(p, n, value, sizeof value, &len) &&
         len == strlen(want) && !memcmp(value, want, len);
}

struct PxSnapField {
  const char *key, *value;
  size_t keyLen, valueLen;
};

// Iterate a previously validated JSON object by raw spans. Unlike a parsed
// map, this retains duplicate keys (including escaped aliases) so they can be
// refused rather than silently taking the first/last price or currency.
struct PxSnapObject {
  PxJsonCheck j;
  bool valid;
  PxSnapObject(const char *p, size_t n) : j{p, n, 0}, valid(false) {
    j.ws();
    valid = j.i < n && p[j.i] == '{';
    if (valid) { ++j.i; j.ws(); }
  }
  bool next(PxSnapField &f) {
    if (!valid || j.i >= j.n || j.p[j.i] == '}') return false;
    j.ws();
    size_t key = j.i;
    if (!j.str()) { valid = false; return false; }
    f.key = j.p + key; f.keyLen = j.i - key;
    j.ws();
    if (j.i >= j.n || j.p[j.i++] != ':') { valid = false; return false; }
    j.ws();
    size_t value = j.i;
    if (!j.value(0)) { valid = false; return false; }
    f.value = j.p + value; f.valueLen = j.i - value;
    j.ws();
    if (j.i < j.n && j.p[j.i] == ',') { ++j.i; j.ws(); }
    return true;
  }
};

static inline bool pxSnapArgs(const char *body, size_t n,
                              const char *const *codes, int count, float *out, size_t cap) {
  if (!body || !out || !codes || count <= 0 || count > PX_SNAPSHOT_MAX_CODES ||
      n == 0 || n > cap) return false;
  for (int i = 0; i < count; ++i) {
    if (!codes[i] || strlen(codes[i]) != 3 || !strcmp(codes[i], "BTC")) return false;
    for (int c = 0; c < 3; ++c)
      if (codes[i][c] < 'A' || codes[i][c] > 'Z') return false;
    for (int k = 0; k < i; ++k) if (!strcmp(codes[k], codes[i])) return false;
  }
  return pxJsonStrict(body, n);
}

static inline int pxSnapCode(const char *key, size_t n,
                             const char *const *codes, int count) {
  for (int i = 0; i < count; ++i) if (pxSnapEquals(key, n, codes[i])) return i;
  return -1;
}

static inline bool pxSnapRate(const char *p, size_t n, bool stringRate, float *out) {
  double value;
  if (stringRate) { // Coinbase only: measured 33–37 decoded characters
    char decoded[PX_COINBASE_RATE_MAX_CHARS]; size_t len = 0;
    if (!pxSnapString(p, n, decoded, sizeof decoded, &len) ||
        !pxCoinbaseRateNumber(decoded, len, &value, nullptr)) return false;
  } else if (!pxJsonNumber(p, n, &value, nullptr)) return false;
  if (!pxUsable(value)) return false;
  float v = (float)value;
  if (!pxUsable(v)) return false; // narrowing must not cross the exclusive bound
  *out = v;
  return true;
}

static inline bool pxParseCoinbaseSnapshot(const char *body, size_t n,
                                           const char *const *codes, int count,
                                           float *out) {
  if (!pxSnapArgs(body, n, codes, count, out, PX_RATES_MAX_BYTES)) return false;
  PxSnapObject root(body, n); PxSnapField f;
  if (!root.valid) return false;
  const char *data = nullptr; size_t dataLen = 0;
  while (root.next(f)) if (pxSnapEquals(f.key, f.keyLen, "data")) {
    if (data) return false;
    data = f.value; dataLen = f.valueLen;
  }
  if (!data) return false;
  PxSnapObject d(data, dataLen);
  if (!d.valid) return false;
  bool currency = false; const char *rates = nullptr; size_t ratesLen = 0;
  while (d.next(f)) {
    if (pxSnapEquals(f.key, f.keyLen, "currency")) {
      if (currency || !pxSnapEquals(f.value, f.valueLen, "BTC")) return false;
      currency = true;
    } else if (pxSnapEquals(f.key, f.keyLen, "rates")) {
      if (rates) return false;
      rates = f.value; ratesLen = f.valueLen;
    }
  }
  if (!currency || !rates) return false;
  PxSnapObject r(rates, ratesLen);
  if (!r.valid) return false;
  float fresh[PX_SNAPSHOT_MAX_CODES] = {};
  uint32_t seen = 0;
  while (r.next(f)) {
    int i = pxSnapCode(f.key, f.keyLen, codes, count);
    if (i < 0) continue;
    uint32_t bit = 1UL << i;
    if ((seen & bit) || !pxSnapRate(f.value, f.valueLen, true, &fresh[i])) return false;
    seen |= bit;
  }
  if (seen != (1UL << count) - 1) return false;
  memcpy(out, fresh, count * sizeof(*out));
  return true;
}

static inline bool pxParseBitpaySnapshot(const char *body, size_t n,
                                         const char *const *codes, int count,
                                         float *out) {
  if (!pxSnapArgs(body, n, codes, count, out, PX_BITPAY_MAX_BYTES)) return false;
  PxSnapObject root(body, n); PxSnapField f;
  if (!root.valid) return false;
  const char *data = nullptr; size_t dataLen = 0;
  while (root.next(f)) if (pxSnapEquals(f.key, f.keyLen, "data")) {
    if (data) return false;
    data = f.value; dataLen = f.valueLen;
  }
  if (!data || dataLen < 2 || data[0] != '[') return false;
  PxJsonCheck array{data, dataLen, 1};
  float fresh[PX_SNAPSHOT_MAX_CODES] = {};
  uint32_t seen = 0;
  bool btc = false;
  array.ws();
  while (array.i < array.n && array.p[array.i] != ']') {
    size_t start = array.i;
    if (!array.value(0)) return false;
    PxSnapObject item(array.p + start, array.i - start);
    if (!item.valid) return false;
    const char *code = nullptr, *rate = nullptr;
    size_t codeLen = 0, rateLen = 0; unsigned rateCount = 0;
    while (item.next(f)) {
      if (pxSnapEquals(f.key, f.keyLen, "code")) {
        if (code) return false;
        code = f.value; codeLen = f.valueLen;
      } else if (pxSnapEquals(f.key, f.keyLen, "rate")) {
        rate = f.value; rateLen = f.valueLen; ++rateCount;
      }
    }
    // Every row must identify itself as a code. Unknown codes need not have
    // a usable rate: unrelated small-token denominations can exceed our bound.
    if (!code || codeLen < 2 || code[0] != '"') return false;
    bool self = pxSnapEquals(code, codeLen, "BTC");
    int i = pxSnapCode(code, codeLen, codes, count);
    if (self || i >= 0) {
      if (rateCount != 1) return false;
      if (self) {
        double v;
        if (btc || !pxJsonNumber(rate, rateLen, &v, nullptr) || v != 1) return false;
        btc = true;
      } else {
        uint32_t bit = 1UL << i;
        if ((seen & bit) || !pxSnapRate(rate, rateLen, false, &fresh[i])) return false;
        seen |= bit;
      }
    }
    array.ws();
    if (array.i < array.n && array.p[array.i] == ',') { ++array.i; array.ws(); }
  }
  if (!btc || seen != (1UL << count) - 1) return false;
  memcpy(out, fresh, count * sizeof(*out));
  return true;
}
