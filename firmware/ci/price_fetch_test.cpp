// price_fetch.h on the host: Coinbase first, BitPay only after a Coinbase
// failure, nothing on both, out[] untouched unless one whole answer was taken.
// The radio is a fake (FakeNet) that serves whole HTTP answers into the
// caller's buffer exactly as the sketch's PxRadio does, through the real
// wxReadAll (bounded by the cap and the deadline) and the real framing and
// parsers, with the pinned ArduinoJson.
//   price_fetch_test           run the checks
#include <stdio.h>
#include <string>
#include <vector>
#include "price_fetch.h"

static int checks = 0, fails = 0;
static void check(bool ok, const char *label) {
  ++checks; if (!ok) ++fails;
  printf("%s %s\n", ok ? "PASS" : "FAIL", label);
}

static const char *const CODES[20] = {"USD","EUR","CAD","JPY","GBP","CHF",
  "AUD","CNY","HKD","SGD","INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"};
static const double LIVE_CB[20] = {47267.4,44330.01,68196.459372,7646967.2394,36985.15,
  41092.99534848,73152.272948,316926.656536,370361.750435,61566.827534,4754662,
  63521485.0524,268360.486112,951042.93391,79409232,2429628.580886,839066.935984,
  65122920.355733,173595.36203,4240791262.442559};
static const double LIVE_BP[20] = {46804.37,43883.82,67559.77,7570840.64,36648.94,40698.65,
  72418.95,313851.37,366726.27,60948.65,4320535.7,62945791.2,265736.48,941696.88,
  76033696.79,2405454.36,831600.36,64476294.05,171889.04,4206521966.28};

// A Coinbase answer as served: the 20 codes, padded with other assets'
// rates to `size` bytes in all (the live one was ~21,529 on Dec 19, 2026).
static std::string coinbase(size_t size, int skip = -1, const char *usd = nullptr) {
  std::string r;
  for (int i = 0; i < 20; i++) {
    if (i == skip) continue;
    char e[64];
    if (i == 0 && usd) snprintf(e, sizeof e, "\"USD\":\"%s\"", usd);
    else snprintf(e, sizeof e, "\"%s\":\"%.6f\"", CODES[i], LIVE_CB[i]);
    if (!r.empty()) r += ",";
    r += e;
  }
  std::string head = "{\"data\":{\"currency\":\"BTC\",\"rates\":{", tail = "}}}";
  for (int k = 0; head.size() + r.size() + tail.size() + 32 <= size; k++) {
    char e[48]; snprintf(e, sizeof e, ",\"X%04d\":\"1234567.12345678901\"", k);
    r += e;
  }
  std::string b = head + r + tail;
  if (b.size() < size) b += std::string(size - b.size(), ' ');
  return b;
}
static std::string bitpay(int skip = -1, const char *usdRate = nullptr, size_t pad = 0) {
  std::string r = "{\"data\":[{\"code\":\"BTC\",\"name\":\"Bitcoin\",\"rate\":1}";
  for (int i = 0; i < 20; i++) {
    if (i == skip) continue;
    char e[96];
    if (i == 0 && usdRate) snprintf(e, sizeof e, ",{\"code\":\"USD\",\"name\":\"x\",\"rate\":%s}", usdRate);
    else snprintf(e, sizeof e, ",{\"code\":\"%s\",\"name\":\"Col\xc3\xb3n\",\"rate\":%.2f}", CODES[i], LIVE_BP[i]);
    r += e;
  }
  r += ",{\"code\":\"SHIB\",\"name\":\"Shiba Inu\",\"rate\":14140292628.4}";
  for (size_t k = 0; r.size() < pad; k++) {
    char e[80]; snprintf(e, sizeof e, ",{\"code\":\"Y%04zu\",\"name\":\"Other\",\"rate\":1234.5}", k);
    r += e;
  }
  return r + "]}";
}
static std::string http200(const std::string &body, bool chunked = false) {
  if (chunked) {
    std::string out = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n";
    for (size_t i = 0; i < body.size(); i += 4000) {
      size_t n = body.size() - i < 4000 ? body.size() - i : 4000;
      char h[16]; snprintf(h, sizeof h, "%zx\r\n", n);
      out += h; out += body.substr(i, n); out += "\r\n";
    }
    return out + "0\r\n\r\n";
  }
  return "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " +
         std::to_string(body.size()) + "\r\nConnection: close\r\n\r\n" + body;
}

// The fake peer: bytes in pieces at fake times; wxReadAll reads it as it
// reads the TLS client.
static uint32_t nowMs = 0;
struct FakePeer {
  std::string bytes; size_t at = 0; bool closes = true; size_t per = 1460;
  int available() { return at < bytes.size() ? (int)(bytes.size() - at < per ? bytes.size() - at : per) : 0; }
  int read(uint8_t *b, size_t n) {
    size_t k = bytes.size() - at < n ? bytes.size() - at : n;
    memcpy(b, bytes.data() + at, k); at += k; nowMs += 1; return (int)k;
  }
  uint8_t connected() { return at < bytes.size() || !closes; }
};

// One planned outcome per get(): a phase before any byte, or an answer.
struct Plan { int phase; std::string answer; bool closes; };
struct FakeNet {
  std::vector<Plan> plan;            // by attempt, in order
  std::vector<int> asked;            // providers asked, in order
  std::vector<int> started;          // providers announced (the sync row), in order
  void starting(int p) { started.push_back(p); }
  std::vector<size_t> caps;          // caps passed
  size_t allocFailAt = (size_t)-1;   // nth alloc returns nullptr
  size_t allocs = 0, live = 0;
  void *alloc(size_t n) { if (allocs++ == allocFailAt) return nullptr; ++live; return malloc(n); }
  void release(void *p) { if (p) { --live; free(p); } }
  int get(int p, char *buf, size_t cap, size_t *len, PxAttempt *a) {
    size_t k = asked.size();
    asked.push_back(p); caps.push_back(cap);
    if (k >= plan.size()) return PXF_DNS;
    const Plan &pl = plan[k];
    if (pl.phase != PXF_OK) { a->detail = -26880; return pl.phase; }   // e.g. an mbedTLS code
    FakePeer peer; peer.bytes = pl.answer; peer.closes = pl.closes;
    int r = wxReadAll(peer, buf, cap, len, [] { return nowMs; }, [] { nowMs += 50; }, PX_ATTEMPT_MS);
    if (r == WXR_TOO_BIG) { *len = cap; return PXF_TOO_BIG; }
    if (r == WXR_TIMEOUT) return PXF_TIMEOUT;
    return PXF_OK;
  }
};

static float out[20];
static const float SENTINEL = 12345.0f;
static void resetOut() { for (float &f : out) f = SENTINEL; }
static bool untouched() { for (float f : out) if (f != SENTINEL) return false; return true; }
static bool isBitpay() {
  for (int i = 0; i < 20; i++) if (out[i] != (float)LIVE_BP[i]) return false;
  return true;
}
static bool isCoinbase() {
  for (int i = 0; i < 20; i++) {
    char s[40]; snprintf(s, sizeof s, "%.6f", LIVE_CB[i]);
    if (out[i] != (float)atof(s)) return false;
  }
  return true;
}

static int run(FakeNet &n, PxAttempt a[2]) { resetOut(); return pxFetchSnapshot(n, CODES, 20, out, a); }

int main() {
  PxAttempt a[2];
  const std::string cbLive = coinbase(21529), bpLive = bitpay(-1, nullptr, 11000);   // live sizes, Dec 19
  printf("fixtures: coinbase %zu bytes, bitpay %zu bytes\n", cbLive.size(), bpLive.size());

  // ---- Coinbase answers: Coinbase, and nobody else is asked ----
  for (int chunked = 0; chunked < 2; chunked++) {
    FakeNet n; n.plan = {{PXF_OK, http200(cbLive, chunked), true}};
    int p = run(n, a);
    check(p == PXP_COINBASE && n.asked.size() == 1 && n.asked[0] == PXP_COINBASE && isCoinbase(),
          chunked ? "primary: the live-size answer, chunked: Coinbase, zero BitPay calls"
                  : "primary: the live-size answer (21,529 B): Coinbase, zero BitPay calls");
    check(a[0].phase == PXF_OK && a[1].provider == PXP_NONE && n.live == 0,
          "primary: one attempt logged, the buffer given back");
  }
  { FakeNet n; n.plan = {{PXF_OK, http200(coinbase(PX_RATES_MAX_BYTES)), true}};
    check(run(n, a) == PXP_COINBASE && n.asked.size() == 1,
          "primary: a body at Coinbase's ceiling (32,768 B) is still Coinbase"); }
  { FakeNet n; n.plan = {{PXF_OK, http200(coinbase(PX_RATES_MAX_BYTES), true), true}};
    check(run(n, a) == PXP_COINBASE && n.asked.size() == 1,
          "primary: ...and chunked, framing within the header room"); }

  // ---- every way Coinbase can fail sends the watch to BitPay, once ----
  struct Case { const char *label; Plan cb; size_t allocFail; };
  std::string big = coinbase(PX_RATES_MAX_BYTES + 1);
  std::string cut = http200(cbLive); cut.resize(cut.size() - 7);
  std::string chunkCut = http200(cbLive, true); chunkCut.resize(chunkCut.size() - 5);
  std::vector<Case> cases = {
    {"alloc: no buffer", {PXF_OK, "", true}, 0},
    {"dns", {PXF_DNS, "", true}, (size_t)-1},
    {"deadline before connect", {PXF_DEADLINE, "", true}, (size_t)-1},
    {"connect/TLS refused", {PXF_CONNECT, "", true}, (size_t)-1},
    {"send", {PXF_SEND, "", true}, (size_t)-1},
    {"answer still open at the deadline", {PXF_OK, http200(cbLive), false}, (size_t)-1},
    {"answer past the response cap", {PXF_OK, http200(coinbase(PX_RATES_MAX_BYTES + PX_HEADER_ROOM + 100)), true}, (size_t)-1},
    {"body over the body ceiling, under the cap", {PXF_OK, http200(big), true}, (size_t)-1},
    {"429", {PXF_OK, "HTTP/1.1 429 Too Many Requests\r\nContent-Length: 0\r\n\r\n", true}, (size_t)-1},
    {"503", {PXF_OK, "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 2\r\n\r\n{}", true}, (size_t)-1},
    {"301 (no redirects)", {PXF_OK, "HTTP/1.1 301 Moved\r\nLocation: https://evil.example/\r\nContent-Length: 0\r\n\r\n", true}, (size_t)-1},
    {"cut short (Content-Length)", {PXF_OK, cut, true}, (size_t)-1},
    {"cut short (chunked)", {PXF_OK, chunkCut, true}, (size_t)-1},
    {"empty body", {PXF_OK, http200(""), true}, (size_t)-1},
    {"wrong denomination", {PXF_OK, http200("{\"data\":{\"currency\":\"USD\",\"rates\":{\"USD\":\"1\"}}}"), true}, (size_t)-1},
    {"one currency missing (LBP)", {PXF_OK, http200(coinbase(21529, 19)), true}, (size_t)-1},
    {"USD not a number", {PXF_OK, http200(coinbase(21529, -1, "94000oops")), true}, (size_t)-1},
    {"USD zero", {PXF_OK, http200(coinbase(21529, -1, "0")), true}, (size_t)-1},
    {"garbage after the JSON", {PXF_OK, http200(cbLive + "x"), true}, (size_t)-1},
  };
  for (const Case &c : cases) {
    FakeNet n; n.allocFailAt = c.allocFail;
    n.plan = {c.cb, {PXF_OK, http200(bpLive), true}};
    if (c.allocFail == 0) n.plan.erase(n.plan.begin());   // Coinbase never reached the radio
    int p = run(n, a);
    char l[160]; snprintf(l, sizeof l, "fallback: Coinbase %s -> BitPay, once, all twenty", c.label);
    check(p == PXP_BITPAY && n.asked.size() == 2 - (c.allocFail == 0) && n.asked.back() == PXP_BITPAY &&
          isBitpay() && a[1].provider == PXP_BITPAY && a[1].phase == PXF_OK && n.live == 0, l);
  }
  { FakeNet n; n.plan = {{PXF_OK, "HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n", true},
                         {PXF_OK, http200(bpLive), true}};
    run(n, a);
    check(a[0].phase == PXF_HTTP && a[0].detail == 503, "diagnostics: Coinbase's 503 logged as http 503"); }
  { FakeNet n; n.plan = {{PXF_OK, http200(big), true}, {PXF_OK, http200(bpLive), true}};
    run(n, a);
    check(a[0].phase == PXF_REFUSED && a[0].bytes > PX_RATES_MAX_BYTES,
          "diagnostics: an oversize body is logged as refused, with its size"); }
  { FakeNet n; n.plan = {{PXF_CONNECT, "", true}, {PXF_OK, http200(bpLive), true}};
    run(n, a);
    check(a[0].phase == PXF_CONNECT && a[0].detail == -26880, "diagnostics: the TLS code is kept"); }

  // ---- BitPay's own answer must be whole too; both failing changes nothing ----
  std::string bpCut = http200(bpLive); bpCut.resize(bpCut.size() - 3);
  struct BCase { const char *label; Plan bp; };
  std::vector<BCase> bcases = {
    {"fails too (dns)", {PXF_DNS, "", true}},
    {"cut short", {PXF_OK, bpCut, true}},
    {"over its own 16 KiB ceiling", {PXF_OK, http200(bitpay(-1, nullptr, PX_BITPAY_MAX_BYTES + 10)), true}},
    {"one currency missing (AED)", {PXF_OK, http200(bitpay(18)), true}},
    {"USD as a string", {PXF_OK, http200(bitpay(-1, "\"46804.37\"")), true}},
    {"USD out of range", {PXF_OK, http200(bitpay(-1, "1e13")), true}},
    {"USD negative", {PXF_OK, http200(bitpay(-1, "-1")), true}},
    {"not a 200", {PXF_OK, "HTTP/1.1 500 Internal\r\nContent-Length: 0\r\n\r\n", true}},
    {"a Coinbase-shaped answer", {PXF_OK, http200(cbLive), true}},
  };
  for (const BCase &c : bcases) {
    FakeNet n; n.plan = {{PXF_CONNECT, "", true}, c.bp};
    int p = run(n, a);
    char l[160]; snprintf(l, sizeof l, "both fail: BitPay %s -> no price, out[] untouched", c.label);
    check(p == PXP_NONE && n.asked.size() == 2 && untouched() && n.live == 0, l);
  }
  { FakeNet n; n.plan = {{PXF_OK, http200(bitpay()), true}};   // BitPay's shape from Coinbase
    run(n, a);
    check(n.asked.size() == 2 && a[0].phase == PXF_REFUSED,
          "providers are not interchangeable: a BitPay-shaped answer is no Coinbase answer"); }
  { FakeNet n; n.plan = {{PXF_OK, http200(bitpay(-1, nullptr, 14000)), true}};
    n.plan.insert(n.plan.begin(), Plan{PXF_DNS, "", true});
    check(run(n, a) == PXP_BITPAY, "BitPay: a ~14 KB answer (under the 16 KiB ceiling) is taken"); }

  // ---- no latch: the next fetch starts at Coinbase again ----
  { FakeNet n; n.plan = {{PXF_CONNECT, "", true}, {PXF_OK, http200(bpLive), true},
                         {PXF_OK, http200(cbLive), true}};
    int p1 = run(n, a);
    int p2 = run(n, a);
    check(p1 == PXP_BITPAY && p2 == PXP_COINBASE && n.asked.size() == 3 && n.asked[2] == PXP_COINBASE && isCoinbase(),
          "no latch: after a BitPay fetch, the next asks Coinbase first, and takes it"); }

  // ---- the sync row: who is tried, in order; BitPay only when it really is ----
  { FakeNet n; n.plan = {{PXF_OK, http200(cbLive), true}};
    run(n, a);
    check(n.started == std::vector<int>{PXP_COINBASE}, "sync: Coinbase answers: only COINBASE announced"); }
  { FakeNet n; n.plan = {{PXF_CONNECT, "", true}, {PXF_OK, http200(bpLive), true}};
    run(n, a);
    check((n.started == std::vector<int>{PXP_COINBASE, PXP_BITPAY}), "sync: fallback: COINBASE, then BITPAY"); }
  { FakeNet n; n.plan = {{PXF_CONNECT, "", true}, {PXF_DNS, "", true}};
    run(n, a);
    check((n.started == std::vector<int>{PXP_COINBASE, PXP_BITPAY}), "sync: both fail: COINBASE, then BITPAY"); }
  { char r[24];
    pxSyncResult(r, sizeof r, PXP_COINBASE, "USD", "97,412");
    check(!strcmp(r, "COINBASE USD 97,412") && strlen(r) == 19, "sync row: 19 characters: COINBASE USD 97,412 whole");
    pxSyncResult(r, sizeof r, PXP_BITPAY, "USD", "46,804");
    check(!strcmp(r, "BITPAY USD 46,804"), "sync row: fallback success: BITPAY USD 46,804");
    pxSyncResult(r, sizeof r, PXP_COINBASE, "USD", "100,000");
    check(!strcmp(r, "COINBASE"), "sync row: 20 characters: the name alone, no clipped price");
    pxSyncResult(r, sizeof r, PXP_COINBASE, "LBP", "4,240,791,262");
    check(!strcmp(r, "COINBASE"), "sync row: LBP: the name alone");
    pxSyncResult(r, sizeof r, PXP_BITPAY, "KRW", "62,945,791");
    check(!strcmp(r, "BITPAY"), "sync row: KRW from BitPay (21): the name alone");
    char tiny[12];
    pxSyncResult(tiny, sizeof tiny, PXP_BITPAY, "USD", "46,804");
    check(!strcmp(tiny, "BITPAY"), "sync row: a short buffer never shows a clipped price");
    pxSyncResult(r, sizeof r, PXP_NONE, "USD", "");
    check(!strcmp(r, "NO ANSWER"), "sync row: both failed: NO ANSWER"); }

  // ---- caps: separate, headers on top of each body ceiling ----
  { FakeNet n; n.plan = {{PXF_DNS, "", true}, {PXF_DNS, "", true}};
    run(n, a);
    check(n.caps.size() == 2 && n.caps[0] == PX_RATES_MAX_BYTES + PX_HEADER_ROOM &&
          n.caps[1] == PX_BITPAY_MAX_BYTES + PX_HEADER_ROOM && PX_RATES_MAX_BYTES == 32768 &&
          PX_BITPAY_MAX_BYTES == 16384, "caps: 32 KiB + headers for Coinbase, 16 KiB + headers for BitPay"); }

  // ---- the budget split: never more than what is left ----
  bool splitOk = true;
  for (uint32_t left = 0; left <= PX_ATTEMPT_MS; left += 7) {
    int32_t tcp = -1; unsigned long hs = 0;
    bool ok = pxSplitBudget(left, &tcp, &hs);
    if (left < PX_MIN_LEFT_MS) { if (ok) splitOk = false; continue; }
    if (!ok || tcp <= 0 || tcp > PX_TCP_MAX_MS || hs < 1 || (uint32_t)tcp + hs * 1000 > left) splitOk = false;
  }
  int32_t t8; unsigned long h8; pxSplitBudget(PX_ATTEMPT_MS, &t8, &h8);
  check(splitOk && t8 == 4000 && h8 == 4, "budget: TCP + handshake never exceed what is left (8 s: 4 s + 4 s)");
  int32_t t3; unsigned long h3; pxSplitBudget(3000, &t3, &h3);
  int32_t t15; unsigned long h15; pxSplitBudget(1500, &t15, &h15);
  check(t3 == 1500 && h3 == 1 && t15 == 500 && h15 == 1,
        "budget: TCP takes half of a short budget (3 s: 1.5 s + 1 s), the handshake at least 1 s");

  // ---- the request: exactly this, nothing of the wearer's ----
  char q[200];
  pxRequest(q, sizeof q, PXP_COINBASE);
  check(!strcmp(q, "GET /v2/exchange-rates?currency=BTC HTTP/1.0\r\nHost: api.coinbase.com\r\n"
                   "Accept: application/json\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"),
        "request: Coinbase, HTTP/1.0, identity, close");
  pxRequest(q, sizeof q, PXP_BITPAY);
  check(!strcmp(q, "GET /rates/BTC HTTP/1.0\r\nHost: bitpay.com\r\n"
                   "Accept: application/json\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"),
        "request: BitPay, the same, its own host");
  check(pxRequest(q, sizeof q, PXP_NONE) < 0, "request: no provider, no request");

  printf("price_fetch_test: %d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
