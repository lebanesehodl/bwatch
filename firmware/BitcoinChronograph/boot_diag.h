// TEST IMAGE ONLY (fw/bootloop-diag): what reset the watch, and where.
//
// Dec 18: OP's watch looped at WIFI SEARCHING until the cell was flat, and
// nothing recorded why. Serial is no help on the wrist: this build's Serial
// is UART0 (CDC on boot is off), which the USB cable does not reach, and
// plugging the cable in changes the supply anyway. So every true boot
// writes one line to flash:
//   - the reset reason (esp_reset_reason());
//   - the last stage the run before it reached, from a marker in RTC no-init
//     memory, which a reset does not reload. After a power-on it is
//     garbage: a magic word tells which;
//   - the cell's raw voltage at boot, as vlog stores it (V * 50).
// About, hold DOWN draws the newest of these on the glass.
//
// Plain C++ with no Arduino in it, so firmware/ci/build.sh can test it on
// the build machine (firmware/ci/boot_diag_test.cpp).
#pragma once
#include <stdint.h>
#include <string.h>

#define DIAG_MAGIC 0xD1A60000u   // marker word: magic | stage
#define DIAG_N     12            // boots kept

// The stage a run last reached. Set as it goes; read at the next true boot.
enum { DG_NONE = 0,      // no marker: power-on, or the marker was lost
       DG_WAKE,          // setup() began (every wake)
       DG_WIFI_IN,       // inside myConnectWiFi()
       DG_WIFI_OK,       // myConnectWiFi() returned connected
       DG_WIFI_FAIL,     // myConnectWiFi() returned not connected
       DG_SYNC_SHOWN,    // fetchAll() drew the joined network on the sync
                         // screen (a refresh with the radio up)
       DG_FETCHED,       // fetchAll() returned
       DG_DRAWN,         // the outermost face draw finished
       DG_N };

static inline uint32_t diagWord(uint8_t stage) { return DIAG_MAGIC | stage; }

static inline uint8_t diagPrevStage(uint32_t word) {
  if ((word & 0xFFFFFF00u) != DIAG_MAGIC) return DG_NONE;
  uint8_t s = (uint8_t)(word & 0xFF);
  return s < DG_N ? s : (uint8_t)DG_NONE;
}

static inline const char *diagStageName(uint8_t s) {
  static const char *N[DG_N] = { "-", "WAKE", "WIFI>", "WIFI ok", "WIFI no",
                                 "SYNC", "FETCHED", "DRAWN" };
  return s < DG_N ? N[s] : "?";
}

// esp_reset_reason_t as ESP-IDF v4.4.7 numbers it (core 2.0.17,
// tools/sdk/esp32s3/include/esp_system/include/esp_system.h:41-53)
static inline const char *diagRstName(uint8_t r) {
  static const char *N[] = { "UNKNOWN", "POWERON", "EXT", "SW", "PANIC",
                             "INT_WDT", "TASK_WDT", "WDT", "DEEPSLP",
                             "BROWNOUT", "SDIO" };
  return r < sizeof(N) / sizeof(N[0]) ? N[r] : "?";
}

// The boots, oldest overwritten first. Stored as one blob.
struct DiagRing {
  uint8_t  e[DIAG_N][3];   // reason, stage before it, volts * 50
  uint8_t  next;           // the slot the next boot goes in
  uint32_t count;          // true boots since this was first written
};

static inline uint8_t diagV50(float v) {
  if (!(v > 0)) return 0;
  float x = v * 50.0f + 0.5f;
  return x >= 254.0f ? 254 : (uint8_t)x;
}

static inline void diagAppend(DiagRing &g, uint8_t reason, uint8_t stage,
                              float volts) {
  if (g.next >= DIAG_N) g.next = 0;           // a blob from somewhere else
  g.e[g.next][0] = reason;
  g.e[g.next][1] = stage;
  g.e[g.next][2] = diagV50(volts);
  g.next = (uint8_t)((g.next + 1) % DIAG_N);
  g.count++;
}

// The k-th newest boot (0 = the newest). False past what has been written.
static inline bool diagNewest(const DiagRing &g, int k, const uint8_t **out) {
  uint32_t have = g.count < DIAG_N ? g.count : DIAG_N;
  if (k < 0 || (uint32_t)k >= have || g.next >= DIAG_N) return false;
  *out = g.e[(g.next + DIAG_N - 1 - k) % DIAG_N];
  return true;
}
