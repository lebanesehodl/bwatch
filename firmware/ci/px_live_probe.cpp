// The watch's price requests and answer handling, on the build machine,
// against the live servers (px_live_check.sh pipes them through openssl
// s_client with the system roots: the watch itself does not verify, see
// price_fetch.h):
//   px_live_probe request coinbase|bitpay   the exact bytes the watch sends
//   px_live_probe check   coinbase|bitpay   the server's answer on stdin, read
//                                           with the watch's cap, framing and
//                                           snapshot parser; exit 0 only if
//                                           all twenty currencies are taken
// Prints the answer's size against the ceiling; the size alarms are
// rates_live_check.py's.
#include <stdio.h>
#include <string.h>
#include "price_fetch.h"

static const char *const CODES[20] = {"USD","EUR","CAD","JPY","GBP","CHF",
  "AUD","CNY","HKD","SGD","INR","KRW","BRL","MXN","ARS","TRY","ZAR","NGN","AED","LBP"};

int main(int argc, char **argv) {
  int p = argc == 3 && !strcmp(argv[2], "coinbase") ? PXP_COINBASE
        : argc == 3 && !strcmp(argv[2], "bitpay")   ? PXP_BITPAY : PXP_NONE;
  if (p != PXP_NONE && !strcmp(argv[1], "request")) {
    char q[200];
    int n = pxRequest(q, sizeof q, p);
    if (n <= 0 || n >= (int)sizeof q) return 1;
    fwrite(q, 1, (size_t)n, stdout);
    return 0;
  }
  if (p != PXP_NONE && !strcmp(argv[1], "check")) {
    size_t cap = pxRespCap(p);
    static char buf[64 * 1024 + 2];
    size_t n = fread(buf, 1, cap + 1, stdin);
    if (n > cap) { printf("px_live_probe: %s: over the watch's cap (%zu bytes)\n", pxName(p), cap); return 1; }
    const char *body = nullptr;
    if (!wxHttpBody(buf, n, &body)) {
      printf("px_live_probe: %s: not a 200 the watch can read (%zu bytes, status %d)\n",
             pxName(p), n, pxHttpStatus(buf, n));
      return 1;
    }
    size_t bn = strlen(body);
    float f[20];
    bool ok = p == PXP_COINBASE ? pxParseCoinbaseSnapshot(body, bn, CODES, 20, f)
                                : pxParseBitpaySnapshot(body, bn, CODES, 20, f);
    if (!ok) { printf("px_live_probe: %s: refused, %zu-byte body\n", pxName(p), bn); return 1; }
    printf("px_live_probe: %s: taken, %zu bytes in all, body %zu of %d; USD %.2f, LBP %.0f\n",
           pxName(p), n, bn, p == PXP_COINBASE ? PX_RATES_MAX_BYTES : PX_BITPAY_MAX_BYTES,
           f[0], f[19]);
    return 0;
  }
  fprintf(stderr, "usage: px_live_probe request|check coinbase|bitpay\n");
  return 2;
}
