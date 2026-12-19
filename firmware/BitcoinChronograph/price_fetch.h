// One price, from one provider, whole. Coinbase first on every fetch; BitPay
// once, only when Coinbase's answer did not come or came and was refused;
// nothing at all when both fail. No latch: the next fetch starts at Coinbase.
//
// The radio is the caller's (Net, below): the sketch's WiFiClientSecure, the
// tests' fake. Everything after the bytes arrive is here and runs on the host:
// the request, the bounded read (weather.h's wxReadAll, #27), the HTTP framing
// (wxHttpBody: a 200 only, so no redirect, chunked or Content-Length checked to
// the last byte), and the snapshot parsers (price_snapshot.h: all twenty
// currencies from one answer or nothing).
//
// Each provider attempt has ONE budget, PX_ATTEMPT_MS, for the TCP connect,
// the TLS handshake, the request and the whole answer. DNS comes first and is
// timed against the same budget, but the core cannot cut it short (lwIP: up to
// 15 s, WiFiGeneric.cpp); a lookup that eats the budget ends the attempt.
// The TLS limitation is unchanged: like the sketch's other price and chain
// requests, these use setInsecure() (docs/security/tls.md). Nothing here
// makes a claim about who answered.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "weather.h"          // wxReadAll, wxHttpBody
#include "price_snapshot.h"   // pxParseCoinbaseSnapshot, pxParseBitpaySnapshot

enum { PXP_NONE = 0, PXP_COINBASE = 1, PXP_BITPAY = 2 };

// Where an attempt ended. Serial only (bench and bring-up): customer images
// have no reachable serial port, and no attempt is stored.
enum {
  PXF_OK = 0,
  PXF_ALLOC,      // no room for the answer: the buffer is taken per attempt
  PXF_DNS,        // the name did not resolve
  PXF_DEADLINE,   // the budget ran out before the next phase could start
  PXF_CONNECT,    // TCP or TLS: detail is mbedTLS's code, when it has one
  PXF_SEND,       // the request did not all go
  PXF_TOO_BIG,    // more than the provider's cap
  PXF_TIMEOUT,    // still open at the deadline
  PXF_HTTP,       // not a 200 we can read: detail is the status, or -1
  PXF_REFUSED,    // a 200, but not a whole snapshot (price_snapshot.h)
};

#define PX_ATTEMPT_MS   8000   // per provider: connect + handshake + request + answer
#define PX_TCP_MAX_MS   4000   // the TCP connect's share, at most
#define PX_MIN_LEFT_MS  1500   // less than this left after DNS: do not start
#define PX_HEADER_ROOM  4096   // response headers, on top of the body's ceiling

struct PxAttempt {
  uint8_t  provider;   // PXP_*
  uint8_t  phase;      // PXF_*
  int32_t  detail;     // HTTP status, mbedTLS code, or 0
  uint32_t bytes;      // bytes read, headers included
  uint32_t ms;         // the attempt, DNS included
};

static inline const char *pxHost(int p) {
  return p == PXP_COINBASE ? "api.coinbase.com" : p == PXP_BITPAY ? "bitpay.com" : "";
}
static inline const char *pxPath(int p) {
  return p == PXP_COINBASE ? "/v2/exchange-rates?currency=BTC"
       : p == PXP_BITPAY   ? "/rates/BTC" : "";
}
static inline const char *pxName(int p) {
  return p == PXP_COINBASE ? "coinbase" : p == PXP_BITPAY ? "bitpay" : "none";
}
static inline const char *pxPhaseName(int f) {
  static const char *const N[] = {"ok", "alloc", "dns", "deadline", "connect",
                                  "send", "too big", "too slow", "http", "refused"};
  return f >= 0 && f <= PXF_REFUSED ? N[f] : "?";
}
// The most an answer may be, headers and all: the body's own ceiling, which
// the parser enforces again, plus room for the headers. Separate per provider.
static inline size_t pxRespCap(int p) {
  return (size_t)(p == PXP_COINBASE ? PX_RATES_MAX_BYTES : PX_BITPAY_MAX_BYTES) + PX_HEADER_ROOM;
}

// The exact request: HTTP/1.0, so the answer ends when the server closes and
// may not be chunked (wxHttpBody still de-chunks a server that does it anyway);
// identity, so no compressed body; nothing about the wearer in it.
static inline int pxRequest(char *out, int n, int p) {
  if (p != PXP_COINBASE && p != PXP_BITPAY) return -1;
  return snprintf(out, n, "GET %s HTTP/1.0\r\nHost: %s\r\n"
                  "Accept: application/json\r\nAccept-Encoding: identity\r\n"
                  "Connection: close\r\n\r\n", pxPath(p), pxHost(p));
}

// What is left of the budget, split between the two waits the core takes
// before connect() returns: the TCP connect (ms, at most half of what is left
// and at most PX_TCP_MAX_MS) and the TLS handshake (the rest, in WHOLE
// SECONDS, rounded down, because setHandshakeTimeout() takes seconds). The
// two can never add up to more than what is left. False: too little left
// (under PX_MIN_LEFT_MS, so the TCP connect would get under half a second).
static inline bool pxSplitBudget(uint32_t leftMs, int32_t *tcpMs, unsigned long *hsS) {
  if (leftMs < PX_MIN_LEFT_MS) return false;
  uint32_t tcp = leftMs / 2;
  if (tcp > PX_TCP_MAX_MS) tcp = PX_TCP_MAX_MS;
  unsigned long hs = (leftMs - tcp) / 1000;
  if (hs < 1) { hs = 1; tcp = leftMs - 1000; }   // the core's least: 1 s
  *tcpMs = (int32_t)tcp;
  *hsS = hs;
  return true;
}

// The status of an answer that wxHttpBody did not take, for the log: the
// three digits after "HTTP/1.x ", or -1.
static inline int pxHttpStatus(const char *b, size_t n) {
  if (n < 12 || strncmp(b, "HTTP/1.", 7) || b[8] != ' ') return -1;
  int s = 0;
  for (int i = 9; i < 12; i++) {
    if (b[i] < '0' || b[i] > '9') return -1;
    s = s * 10 + (b[i] - '0');
  }
  return s;
}

// The sync screen's price row (Voice's rule, Lead-approved): the provider's
// name while it is tried; on success the name, the currency and the price
// only if the WHOLE string fits the row's PX_SYNC_COLS characters (measured
// untruncated, by snprintf's return), else the name alone, never a clipped
// number; NO ANSWER when both failed.
#define PX_SYNC_COLS 19
static inline const char *pxSyncName(int p) {
  return p == PXP_COINBASE ? "COINBASE" : p == PXP_BITPAY ? "BITPAY" : "NO ANSWER";
}
static inline void pxSyncResult(char *out, size_t n, int p, const char *cur, const char *price) {
  if (p != PXP_COINBASE && p != PXP_BITPAY) { snprintf(out, n, "%s", pxSyncName(p)); return; }
  int k = snprintf(out, n, "%s %s %s", pxSyncName(p), cur, price);
  if (k < 0 || k > PX_SYNC_COLS || (size_t)k >= n) snprintf(out, n, "%s", pxSyncName(p));
}

// One provider, once. Net gives the radio and the memory:
//   void  starting(int provider)   about to try it (the sync screen's row)
//   void *alloc(size_t)            the answer's buffer (nullptr: none)
//   void  release(void *)
//   int   get(int provider, char *buf, size_t cap, size_t *len, PxAttempt *a)
//                                  DNS, connect, request, bounded read;
//                                  returns a PXF_ phase, PXF_OK with *len
// fresh[] is written only when the whole snapshot is taken.
template <class Net>
static inline bool pxTry(Net &net, int p, const char *const *codes, int count,
                         float *fresh, PxAttempt *a) {
  a->provider = (uint8_t)p; a->phase = PXF_OK; a->detail = 0; a->bytes = 0; a->ms = 0;
  size_t cap = pxRespCap(p);
  char *buf = (char *)net.alloc(cap + 1);       // +1: wxHttpBody's NUL
  if (!buf) { a->phase = PXF_ALLOC; return false; }
  size_t len = 0;
  int phase = net.get(p, buf, cap, &len, a);
  bool ok = false;
  if (phase == PXF_OK) {
    a->bytes = (uint32_t)len;
    const char *body = nullptr;
    if (!wxHttpBody(buf, len, &body)) {
      phase = PXF_HTTP;
      a->detail = pxHttpStatus(buf, len);
    } else {
      size_t bn = strlen(body);                   // wxHttpBody refused raw NULs
      ok = p == PXP_COINBASE ? pxParseCoinbaseSnapshot(body, bn, codes, count, fresh)
                             : pxParseBitpaySnapshot(body, bn, codes, count, fresh);
      if (!ok) phase = PXF_REFUSED;
    }
  }
  a->phase = (uint8_t)phase;
  net.release(buf);
  return ok;
}

// Coinbase, then BitPay only if Coinbase gave no snapshot. out[] is written
// only on success, from one answer; a[0] is Coinbase's attempt, a[1] BitPay's
// (provider PXP_NONE when it was not needed). Returns the provider, or
// PXP_NONE.
template <class Net>
static inline int pxFetchSnapshot(Net &net, const char *const *codes, int count,
                                  float *out, PxAttempt a[2]) {
  float fresh[PX_SNAPSHOT_MAX_CODES];
  memset(&a[1], 0, sizeof a[1]);
  if (count <= 0 || count > PX_SNAPSHOT_MAX_CODES) {
    memset(&a[0], 0, sizeof a[0]);
    return PXP_NONE;
  }
  net.starting(PXP_COINBASE);
  if (pxTry(net, PXP_COINBASE, codes, count, fresh, &a[0])) {
    memcpy(out, fresh, (size_t)count * sizeof *out);
    return PXP_COINBASE;
  }
  net.starting(PXP_BITPAY);                       // only when it is really tried
  if (pxTry(net, PXP_BITPAY, codes, count, fresh, &a[1])) {
    memcpy(out, fresh, (size_t)count * sizeof *out);
    return PXP_BITPAY;
  }
  return PXP_NONE;
}
