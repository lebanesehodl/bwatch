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
#include "price_fetch.h"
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
struct EspStub { unsigned getFreeHeap() { return 150000; } unsigned getMaxAllocHeap() { return 90000; } } ESP;
struct SerialStub { template <typename... A> void printf(const char *, A...) {} } Serial;
// what this attempt does
static uint32_t connectMs = 0;       // how long the TCP + TLS would take
static std::string answer;           // what arrives, 1460 bytes per 20 ms
static bool closes = true;           // does the peer close after it
struct WiFiClientSecure {
 protected:
  sslclient_context *sslclient;
 public:
  unsigned long hsMs = 120000; size_t at = 0; uint32_t t0 = 0;
  WiFiClientSecure() { sslclient = new sslclient_context; }
  ~WiFiClientSecure() { delete sslclient; }
  void setInsecure() {}
  void setHandshakeTimeout(unsigned long s) { hsMs = s * 1000; }
  int connect(const char *, int, int32_t tcp) {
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
    if (due > answer.size()) due = answer.size();
    return due > at ? (int)(due - at) : 0;
  }
  int read(uint8_t *b, size_t n) {
    size_t k = (size_t)available(); if (k > n) k = n;
    memcpy(b, answer.data() + at, k); at += k; return (int)k;
  }
  uint8_t connected() { return at < answer.size() || !closes; }
  void stop() {}
};
''' + radio + r'''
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
int main() {
  const uint32_t LIMIT = PX_ATTEMPT_MS + 20;   // the core's last 2 ms tick, the read's 10 ms idle
  std::string body = "HTTP/1.1 200 OK\r\nContent-Length: 21529\r\n\r\n" + std::string(21529, 'x');
  PxAttempt a; size_t len;
  char l[160];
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
