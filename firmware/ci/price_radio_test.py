#!/usr/bin/env python3
"""The price radio's one budget, on a fake clock, through the core's own write.

PxTls and PxRadio are taken out of BitcoinChronograph.ino unchanged, and
send_ssl_data() out of the pinned core 2.0.17's ssl_client.cpp unchanged.
The client is a stand-in that keeps the core's rules: connect() sets the
socket timeout to the TCP share (ssl_client.cpp:88) and takes at most the
TCP wait plus the handshake wait; the write loop is the core's; the answer
arrives in pieces at fake times, or never ends.

Every attempt must end within PX_ATTEMPT_MS (8 s) plus the core's last
tick, whatever stalls: a slow connect and then a stalled write (Bitcoin's
case: 11,902 ms at a5d1a86), an answer that never closes, a connect at its
limit, a lookup that leaves too little. DNS itself the core cannot bound:
a lookup of 7 s is followed by nothing else, not by a full attempt.

And the memory, through pxFetchSnapshot and the radio's own alloc() and
release() (malloc and free logged): Coinbase's buffer (its cap + the NUL)
and its TLS client are both gone before BitPay's buffer is taken; a buffer
that cannot be had never reaches the radio; an answer of exactly the cap is
read whole and one byte more is refused.

usage: price_radio_test.py <sketch.ino> <sketch dir> <ArduinoJson/src> <WiFiClientSecure/src> <work dir>
"""
import os
import subprocess
import sys

ino, sketch, aj, core, work = sys.argv[1:6]
cxx = os.environ.get("CXX", "c++")
src = open(ino).read()
start = src.index("  struct PxTls") if "  struct PxTls" in src else src.index("  struct PxRadio {")
radio = src[start:src.index("\n  // BTC in every currency we speak", start)]
ssl = open(os.path.join(core, "ssl_client.cpp")).read()
a = ssl.index("int send_ssl_data(")
send = ssl[a:ssl.index("\nint get_ssl_receive(", a)]

cpp = r'''
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include "price_fetch.h"
static std::vector<std::string> ev;  // what happened to the memory and the clients, in order
static size_t failAlloc = 0;         // a malloc of exactly this size returns nullptr
static void *tMalloc(size_t n) {
  ev.push_back("alloc " + std::to_string(n) + (n == failAlloc ? " none" : ""));
  return n == failAlloc ? nullptr : std::malloc(n);
}
static void tFree(void *p) { if (p) ev.push_back("free"); std::free(p); }
static uint32_t nowMs = 0;
static uint32_t millis() { return nowMs; }
static void delay(int n) { nowMs += (uint32_t)n; }
static void vTaskDelay(int n) { nowMs += (uint32_t)n; }   // one tick, as the core's
#define log_v(...) ((void)0)
#define MBEDTLS_ERR_SSL_WANT_READ  -0x6900
#define MBEDTLS_ERR_SSL_WANT_WRITE -0x6880
struct SslCtx {};
struct sslclient_context { SslCtx ssl_ctx; unsigned long socket_timeout = 0; };
static bool writeStalls = false;
static int mbedtls_ssl_write(SslCtx *, const uint8_t *, size_t n) {
  return writeStalls ? MBEDTLS_ERR_SSL_WANT_WRITE : (int)n;
}
static int handle_error(int e) { return e; }
''' + send + r'''
struct IPAddress {};
static uint32_t dnsMs = 0;
struct WiFiStub { bool hostByName(const char *, IPAddress &) { nowMs += dnsMs; return true; } } WiFi;
struct EspStub { unsigned getFreeHeap() { return 150000; } unsigned getMinFreeHeap() { return 120000; }
                 unsigned getMaxAllocHeap() { return 90000; } } ESP;
static unsigned uxTaskGetStackHighWaterMark(void *) { return 4000; }   // the bench's line only
struct SerialStub { template <typename... A> void printf(const char *, A...) {} } Serial;
// what this attempt does
static uint32_t connectMs = 0;       // how long the TCP + TLS would take
static std::string answer;           // what arrives, 1460 bytes per 20 ms
static bool closes = true;           // does the peer close after it
static bool perHost = false;         // or: each host its own answer
static std::string answerCb, answerBp;
struct WiFiClientSecure {
 protected:
  sslclient_context *sslclient;
 public:
  unsigned long hsMs = 120000; size_t at = 0; uint32_t t0 = 0;
  const std::string *ans = &answer; bool open = false;
  WiFiClientSecure() { sslclient = new sslclient_context; }
  ~WiFiClientSecure() { if (open) ev.push_back("tls gone"); delete sslclient; }
  void setInsecure() {}
  void setHandshakeTimeout(unsigned long s) { hsMs = s * 1000; }
  int connect(const char *host, int, int32_t tcp) {
    if (perHost) ans = strcmp(host, "bitpay.com") ? &answerCb : &answerBp;
    ev.push_back(std::string("tls ") + host); open = true;
    sslclient->socket_timeout = (unsigned long)tcp;        // ssl_client.cpp:88
    unsigned long most = (unsigned long)tcp + hsMs;        // the core's two waits
    if (connectMs > most) { nowMs += (uint32_t)most; return 0; }
    nowMs += connectMs; t0 = nowMs; return 1;
  }
  int lastError(char *b, size_t n) { if (n) b[0] = 0; return -1; }
  size_t print(const char *q) {
    int n = send_ssl_data(sslclient, (const uint8_t *)q, strlen(q));
    return n > 0 ? (size_t)n : 0;
  }
  int available() {
    size_t due = (size_t)((nowMs - t0) / 20 + 1) * 1460;
    if (due > ans->size()) due = ans->size();
    return due > at ? (int)(due - at) : 0;
  }
  int read(uint8_t *b, size_t n) {
    size_t k = (size_t)available(); if (k > n) k = n;
    memcpy(b, ans->data() + at, k); at += k; nowMs += 1; return (int)k;   // a read takes time
  }
  uint8_t connected() { return at < ans->size() || !closes; }
  void stop() { if (open) ev.push_back("stop"); }
};
#define malloc(n) tMalloc(n)
#define free(p) tFree(p)
''' + radio + r'''
#undef malloc
#undef free
static int checks = 0, fails = 0;
static void check(bool ok, const char *label) {
  ++checks; if (!ok) ++fails;
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", label);
}
static int run(uint32_t dns, uint32_t conn, bool stall, const std::string &ans, bool close,
               PxAttempt *a, size_t *len) {
  nowMs = 1000000; dnsMs = dns; connectMs = conn; writeStalls = stall; answer = ans; closes = close;
  static char buf[64 * 1024];
  *len = 0; *a = PxAttempt();
  PxRadio radio;
  return radio.get(PXP_COINBASE, buf, sizeof buf - 1, len, a);
}
static const char *const CODES[20] = {"USD","EUR","CAD","JPY","GBP","CHF","AUD","CNY","HKD","SGD",
  "INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"};
// A Coinbase body of exactly `size` bytes (rates, other assets, spaces), and
// an answer whose header block is exactly `head` bytes.
static std::string cbBody(size_t size) {
  std::string r = "{\"data\":{\"currency\":\"BTC\",\"rates\":{";
  for (int i = 0; i < 20; i++) r += std::string(i ? "," : "") + "\"" + CODES[i] + "\":\"" + std::to_string(1000 + i) + ".5\"";
  for (int k = 0; r.size() + 40 <= size; k++) { char e[40]; snprintf(e, sizeof e, ",\"X%04d\":\"1234567.123456\"", k); r += e; }
  r += "}}}";
  return r + std::string(size - r.size(), ' ');
}
static std::string bpBody() {
  std::string r = "{\"data\":[{\"code\":\"BTC\",\"name\":\"Bitcoin\",\"rate\":1}";
  for (int i = 0; i < 20; i++) r += std::string(",{\"code\":\"") + CODES[i] + "\",\"name\":\"x\",\"rate\":" + std::to_string(2000 + i) + "}";
  return r + "]}";
}
static std::string answerOf(const std::string &body, size_t head) {
  std::string h = "HTTP/1.1 200 OK\r\nContent-Length: " + std::to_string(body.size()) + "\r\nX-Pad: ";
  return h + std::string(head - h.size() - 4, 'p') + "\r\n\r\n" + body;
}
static int fetch(const std::string &cb, const std::string &bp, size_t fail, float *out, PxAttempt at[2]) {
  nowMs = 1000000; dnsMs = 100; connectMs = 400; writeStalls = false; closes = true;
  perHost = true; answerCb = cb; answerBp = bp; failAlloc = fail; ev.clear();
  PxRadio radio;
  int p = pxFetchSnapshot(radio, CODES, 20, out, at);
  perHost = false; failAlloc = 0;
  return p;
}
static std::string joined() {
  std::string s;
  for (const std::string &e : ev) s += (s.empty() ? "" : ", ") + e;
  return s;
}
int main() {
  const uint32_t LIMIT = PX_ATTEMPT_MS + 20;   // the core's last 2 ms tick, the read's 10 ms idle
  std::string body = "HTTP/1.1 200 OK\r\nContent-Length: 21529\r\n\r\n" + std::string(21529, 'x');
  PxAttempt a; size_t len;
  char l[320];
  int p = run(0, 7900, true, "", true, &a, &len);
  snprintf(l, sizeof l, "slow connect (7.9 s), then a stalled write: ends at %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms <= LIMIT && p == PXF_SEND, l);
  p = run(0, 300, true, "", true, &a, &len);
  snprintf(l, sizeof l, "fast connect, then a write that never goes: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms <= LIMIT && p == PXF_SEND, l);
  p = run(0, 300, false, body.substr(0, 9000), false, &a, &len);
  snprintf(l, sizeof l, "an answer that never closes: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms <= LIMIT && p == PXF_TIMEOUT, l);
  p = run(0, 7990, false, body, true, &a, &len);
  snprintf(l, sizeof l, "connect leaves 10 ms: the answer cannot come in time: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms <= LIMIT && p == PXF_TIMEOUT, l);
  p = run(1000, 60000, false, "", true, &a, &len);
  snprintf(l, sizeof l, "a connect that would take a minute: cut at its two waits: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms <= LIMIT && p == PXF_CONNECT, l);
  p = run(7000, 300, false, body, true, &a, &len);
  snprintf(l, sizeof l, "a 7 s lookup leaves too little: nothing more is tried: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms == 7000 && p == PXF_DEADLINE, l);
  p = run(9000, 300, false, body, true, &a, &len);
  snprintf(l, sizeof l, "a 9 s lookup (the core cannot cut it): nothing after it: %u ms, %s", a.ms, pxPhaseName(p));
  check(a.ms == 9000 && p == PXF_DEADLINE, l);
  p = run(150, 600, false, body, true, &a, &len);
  snprintf(l, sizeof l, "the live-size answer in time: %u ms, %s, %zu bytes", a.ms, pxPhaseName(p), len);
  check(p == PXF_OK && len == body.size() && a.ms < 1500, l);

  // ---- the memory and the clients, through pxFetchSnapshot ----
  const size_t C = PX_RATES_MAX_BYTES, R = PX_HEADER_ROOM;
  const std::string cbN = std::to_string(pxRespCap(PXP_COINBASE) + 1), bpN = std::to_string(pxRespCap(PXP_BITPAY) + 1);
  const std::string bp = answerOf(bpBody(), 200);
  float out[20]; PxAttempt at[2];
  p = fetch(answerOf(cbBody(C + 1), 200), bp, 0, out, at);
  const std::string order = "alloc " + cbN + ", tls api.coinbase.com, stop, tls gone, free, alloc " + bpN +
                            ", tls bitpay.com, stop, tls gone, free";
  snprintf(l, sizeof l, "Coinbase refused (body over the ceiling): its buffer and client gone before BitPay's: %s",
           joined().c_str());
  check(p == PXP_BITPAY && at[0].phase == PXF_REFUSED && joined() == order && out[0] == 2000.0f, l);
  p = fetch(answerOf(cbBody(C), R + 1), bp, 0, out, at);
  snprintf(l, sizeof l, "Coinbase one byte over the cap: too big, then the same order: %s", pxPhaseName(at[0].phase));
  check(p == PXP_BITPAY && at[0].phase == PXF_TOO_BIG && joined() == order, l);
  p = fetch(answerOf(cbBody(C), R), bp, 0, out, at);
  snprintf(l, sizeof l, "Coinbase exactly the cap (%zu + %zu B): read whole and taken, %u bytes, %u ms",
           C, R, (unsigned)at[0].bytes, (unsigned)at[0].ms);
  check(p == PXP_COINBASE && at[0].bytes == C + R && at[0].ms < PX_ATTEMPT_MS && out[0] == 1000.5f &&
        joined() == "alloc " + cbN + ", tls api.coinbase.com, stop, tls gone, free", l);
  p = fetch(answerOf(cbBody(21529), 200), bp, pxRespCap(PXP_COINBASE) + 1, out, at);
  snprintf(l, sizeof l, "no memory for Coinbase's buffer: no Coinbase client at all, BitPay answers: %s", joined().c_str());
  check(p == PXP_BITPAY && at[0].phase == PXF_ALLOC && out[0] == 2000.0f &&
        joined() == "alloc " + cbN + " none, alloc " + bpN + ", tls bitpay.com, stop, tls gone, free", l);
  for (float &f : out) f = -1;
  p = fetch(answerOf(cbBody(C + 1), 200), bp, pxRespCap(PXP_BITPAY) + 1, out, at);
  snprintf(l, sizeof l, "Coinbase refused, no memory for BitPay's: no price, nothing held: %s", joined().c_str());
  check(p == PXP_NONE && at[1].phase == PXF_ALLOC && out[0] == -1 &&
        joined() == "alloc " + cbN + ", tls api.coinbase.com, stop, tls gone, free, alloc " + bpN + " none", l);
  std::printf("price_radio_test: %d checks, %d failed\n", checks, fails);
  return fails ? 1 : 0;
}
'''

os.makedirs(work, exist_ok=True)
cpp_path = os.path.join(work, "price_radio_test.cpp")
exe = os.path.join(work, "price_radio_test")
open(cpp_path, "w").write(cpp)
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
                "-I", sketch, "-I", aj, cpp_path, "-o", exe], check=True)
sys.exit(subprocess.run([exe]).returncode)
