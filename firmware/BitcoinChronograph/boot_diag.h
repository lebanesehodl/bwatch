// TEST IMAGE ONLY (fw/bootloop-diag): what reset the watch, and where.
//
// Dec 18: OP's watch looped at WIFI SEARCHING until the cell was flat, and
// nothing recorded why. Serial is no help on the wrist: this build's Serial
// is UART0 (CDC on boot is off), which the USB cable does not reach, and
// plugging the cable in changes the supply anyway. So true boots write a
// line to flash:
//   - the reset reason (esp_reset_reason());
//   - the last stage marker the run before it reached. That is where it
//     had got to, not proof that the next step caused the reset;
//   - the cell's raw voltage at boot, as vlog stores it (V * 50);
//   - how many true boots in a row this is, with no deep-sleep wake between.
// About, hold DOWN draws the newest of these on the glass.
//
// The marker is one word in RTC no-init memory, which a reset does not
// reload: magic and version, the run of true boots, the stage. After a
// power-on it holds whatever the chip woke up with, so it counts only when
// the magic and version match, and a power-on (or an unknown reset) never
// presents one: a marker can outlive a short dropout, and it would belong to
// some earlier run. Every wake overwrites it, so it is always this run's.
//
// Flash writes are bounded: a run of true boots writes its first
// DIAG_FIRST lines, then only at the 16th, 32nd, 64th, 128th and 255th boot,
// at most 13 a run, and the ring keeps DIAG_N. That count lives in the
// marker, so it holds only while the marker survives; a boot without one
// (a power-on, or a marker lost) is bounded by the ring instead: once its
// newest DIAG_FIRST lines are all marker-less, another marker-less boot is
// not written (diagWorthWriting). A trusted line ends that streak. Nothing
// here costs a write of its own. A write that fails is simply lost.
//
// Plain C++ with no Arduino in it, so firmware/ci/build.sh can test it on
// the build machine (firmware/ci/boot_diag_test.cpp).
#pragma once
#include <stdint.h>
#include <string.h>

#define DIAG_MAGIC   0xD1A00000u   // bits 31-20
#define DIAG_VERSION 2u            // bits 19-16 (2: BODY and SENT)
#define DIAG_N       14            // boots kept
#define DIAG_FIRST   8             // lines a run of true boots writes first

// The stage a run last reached. Set as it goes; read at the next true boot.
enum { DG_NONE = 0,      // no marker: power-on, unknown, or not valid
       DG_WAKE,          // setup() began (every wake)
       DG_WIFI_IN,       // inside myConnectWiFi()
       DG_WIFI_OK,       // myConnectWiFi() returned connected
       DG_WIFI_FAIL,     // myConnectWiFi() returned not connected
       DG_SYNC_SHOWN,    // fetchAll() drew the joined network on the sync
                         // screen (a refresh with the radio up)
       DG_FETCHED,       // fetchAll() returned
       DG_BODY,          // the outermost face body returned. It may have
                         // sent a refresh of its own (a full); a closing
                         // refresh after it has not been sent
       DG_SENT,          // a minute wake's closing refresh was sent (the
                         // full or the partial after the body), and the
                         // watch is going to sleep. When the body's own full
                         // made the closing one unnecessary, none is sent and
                         // BODY stays the last marker. Where the library sends
                         // the closing refresh itself (after a reset or a
                         // press), that refresh is not marked either.
       DG_N };

// esp_reset_reason_t as ESP-IDF v4.4.7 numbers it (core 2.0.17,
// tools/sdk/esp32s3/include/esp_system/include/esp_system.h:41-53)
enum { DG_RST_UNKNOWN = 0, DG_RST_POWERON = 1, DG_RST_DEEPSLEEP = 8 };

static inline uint32_t diagWord(uint8_t stage, uint8_t run) {
  return DIAG_MAGIC | (DIAG_VERSION << 16) | ((uint32_t)run << 8) | stage;
}
static inline bool diagValid(uint32_t w) {
  return (w & 0xFFFF0000u) == (DIAG_MAGIC | (DIAG_VERSION << 16)) &&
         (w & 0xFF) < DG_N;
}
static inline uint8_t diagStageOf(uint32_t w) { return diagValid(w) ? (uint8_t)(w & 0xFF) : 0; }
static inline uint8_t diagRunOf(uint32_t w)   { return diagValid(w) ? (uint8_t)(w >> 8) : 0; }

// What a wake makes of the marker the last run left. Returns the word this
// run starts with, and for a true boot the stage and run to record, and
// whether to write the line.
struct DiagBoot { uint32_t word; uint8_t prev; uint8_t run; bool write; };
static inline DiagBoot diagOnWake(uint32_t old, uint8_t reason) {
  DiagBoot b;
  if (reason == DG_RST_DEEPSLEEP) {        // a run that slept: no loop
    b.word = diagWord(DG_WAKE, 0); b.prev = 0; b.run = 0; b.write = false;
    return b;
  }
  bool trust = reason != DG_RST_POWERON && reason != DG_RST_UNKNOWN;
  b.prev = trust ? diagStageOf(old) : (uint8_t)DG_NONE;
  uint8_t run = trust ? diagRunOf(old) : 0;
  b.run = run < 255 ? (uint8_t)(run + 1) : 255;
  b.word = diagWord(DG_WAKE, b.run);
  b.write = b.run <= DIAG_FIRST || b.run == 16 || b.run == 32 || b.run == 64 ||
            b.run == 128 || (b.run == 255 && run == 254);
  return b;
}

static inline const char *diagStageName(uint8_t s) {
  static const char *N[DG_N] = { "-", "WAKE", "WIFI>", "WIFI ok", "WIFI no",
                                 "SYNC", "FETCHED", "BODY", "SENT" };
  return s < DG_N ? N[s] : "?";
}

static inline const char *diagRstName(uint8_t r) {
  static const char *N[] = { "UNKNOWN", "POWERON", "EXT", "SW", "PANIC",
                             "INT_WDT", "TASK_WDT", "WDT", "DEEPSLP",
                             "BROWNOUT", "SDIO" };
  return r < sizeof(N) / sizeof(N[0]) ? N[r] : "?";
}

// The boots, oldest overwritten first. Stored as one blob.
struct DiagRing {
  uint8_t  e[DIAG_N][4];   // reason, stage before it, volts * 50, run
  uint8_t  next;           // the slot the next boot goes in
  uint32_t count;          // lines written since this was first written
};

static inline uint8_t diagV50(float v) {
  if (!(v > 0)) return 0;
  float x = v * 50.0f + 0.5f;
  return x >= 254.0f ? 254 : (uint8_t)x;
}

static inline void diagAppend(DiagRing &g, uint8_t reason, uint8_t stage,
                              float volts, uint8_t run) {
  if (g.next >= DIAG_N) g.next = 0;           // a blob from somewhere else
  g.e[g.next][0] = reason;
  g.e[g.next][1] = stage;
  g.e[g.next][2] = diagV50(volts);
  g.e[g.next][3] = run;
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

// The ring's own bound for boots the marker cannot count (see above): false
// when this boot has no marker and the newest DIAG_FIRST lines had none
// either. Otherwise what diagOnWake() decided.
static inline bool diagWorthWriting(const DiagRing &g, const DiagBoot &b) {
  if (!b.write) return false;
  if (b.prev != DG_NONE) return true;
  const uint8_t *e;
  for (int k = 0; k < DIAG_FIRST; k++)
    if (!diagNewest(g, k, &e) || e[1] != DG_NONE) return true;
  return false;
}
