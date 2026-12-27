# BWATCH bw–1

A wristwatch that keeps Bitcoin's time. No app, no account, no custodian.

Inspired by the digital watches of my youth, bwatch shows the height of the Bitcoin timechain, difficulty epochs, halvings, derives
issued supply on-device from the block height. It also carries a watch-only wallet that holds
no key, and buzzes once when it sees the chain advance. The Bitcoin price is available in twenty currencies along with sats per unit of fiat,
six of them on the currency dial out of the box. Twelve instruments are built in; ten are in
the face cycle out of the box.

**Site:** [bwatch.xyz](https://bwatch.xyz) · **Manual:** [bwatch.xyz/bwatch-manual.html](https://bwatch.xyz/bwatch-manual.html)

---

## What's here

```
index.html              the site's front door
bwatch.html             the long document: claims, the edition, specs, field log
bwatch-manual.html      the manual: every mode, every button
img/                    photographs and schematics
fonts/                  Archivo, self-hosted
favicon.svg
404.html  robots.txt  sitemap.xml  CNAME

firmware/
  BitcoinChronograph/   the Arduino sketch and its fonts
hardware/
  case/                 the case split into parts, with drawings
```

The site is served from the repository root by GitHub Pages. The firmware sits
alongside it because they are the same project. The page makes claims and the code
is where you check them.

The case is the **Armadillonium**, SQFMI's official CNC anodized aluminium case for
Watchy. Buy it from them unless you need a colour they do not sell — `hardware/case`
holds the assembly split into its three parts and the manufacturing drawings that go
with it, which are there for a colour SQFMI does not sell.
The geometry is theirs, under MIT; the drawings are ours.

- Case: [shop.sqfmi.com](https://shop.sqfmi.com/products/watchy-cnc-anodized-aluminum-case)
  — top and bottom, four buttons, four M2×6 hex socket screws and a hex wrench, 30 g
- Files and other designs: [sqfmi/watchy-cases](https://github.com/sqfmi/watchy-cases)
- Watchy itself is MIT licensed and OSHWA certified

---

## Firmware

Built on [Watchy](https://watchy.sqfmi.com) hardware (**v3**, ESP32-S3, 200×200 e-paper).
The sketch subclasses the Watchy library rather than patching it, so it survives a
library update.

### Building

1. Arduino IDE with the ESP32 board package, core **2.0.17**
2. Board: **ESP32S3 Dev Module** · Flash **8MB** · Partition **8M with spiffs**
3. Upload speed **115200** — 921600 drops the connection on this board
4. Install the Watchy library, then open `firmware/BitcoinChronograph/BitcoinChronograph.ino`

The DSEG7 font headers and a local copy of `qrcodegen` are included; nothing else is
vendored.

### First run

| Step | Where |
|---|---|
| Charge | Plug in. The watch sleeps so the cell fills. The Watchy V3 cannot tell the watch whether it is charging or finished, so the corner reads USB, the glyph shows a bolt, About reads USB CABLE, and there is no level on the cable: go by the clock, then unplug to read the bars. DOCK does not open on its own; to open it, plug in and hold a button until the face has redrawn. |
| Out of charge | CHARGE TO RESUME holds until USB through voltage rebound and ordinary restarts with intact, readable settings. Update flash preserves the marker; full flash erases settings. See the manual, chapter 06. |
| Restarts | About's last line records the last restart and the last CHARGE TO RESUME, e.g. `BOOT PANIC x3  REST 2WAKE 3.28V`. Diagnostic only. See the manual, chapter 06. |
| WiFi | MENU → Setup WiFi. Holds three networks — add a phone hotspot as one if you'd like. |
| Wallet | MENU → Setup Wallet. Paste a **zpub**, never a seed. |
| Timezone | MENU → Set Timezone. |
| Battery | Nothing to calibrate. The glyph shows up to three bars from the watch's reading of the cell, with no percentage and no hours. LOW runs the watch as Battery Saver without changing your saved choice. See the manual, chapter 06. |

iPhone hotspots default to 5 GHz; the watch is 2.4 GHz only, so turn on *Maximize
Compatibility* or it will never see the network.

---

## Design notes

Two rules run through the firmware and are worth knowing before changing it.

**Never show a number you cannot defend.** Block height is the fetched height
until that data has gone stale. Then the face can switch to
dead reckoning and says so — `EST +36 BLK +/-6` — rather than presenting a guess as a
reading. The corner tag carries the age of everything on screen, so individual
readouts do not each need their own disclaimer.

**One fact, one place.** Most bugs in this build came from the same quantity living in
two places: the dial stop count, the DOWN handler, the LIVE/OLD threshold, the width
arithmetic, the label corner conventions. Where you see a helper that looks like
overkill for one caller — `cellStops()`, `backPressed()`, `battVoltsTrue()`,
`supplyCapBTC()` — it exists because the duplicated version shipped a bug.

Supply is measured against **20,999,999.9769 BTC**, not a round 21 million: each
subsidy is an integer number of satoshis and halving truncates.

---

## Building one yourself

| Part | Where |
|---|---|
| Watchy v3 | [SQFMI](https://shop.sqfmi.com) · Mouser · The Pi Hut |
| Armadillonium aluminium case | [SQFMI](https://shop.sqfmi.com/products/watchy-cnc-anodized-aluminum-case) |
| 20 mm strap | any |
| This firmware | `firmware/BitcoinChronograph` |

The case ships with its own screws and hex wrench, so nothing else is needed. Flash,
set WiFi, paste a zpub, and it is the same watch.

## The mark

The lockup as SVG and PDF is not in this repository yet; `favicon.svg` carries the mark.
The field is not a generic rounded square: it is the bw-1 case at its true
proportion — 40.40 × 50.36, corner radius 5.4 — traced from the same STEP file the
shop machines from, so the mark and the object cannot drift apart.

Orange `#FF3B12` · ink `#14120F` · paper `#F2EFE6` · Archivo SemiBold.

## Licence

MIT for the firmware. Build your own — the sketch is here, free, forever, and runs
on stock Watchy hardware. The watch exists for people who would rather have one made.

Photographs are © BTC Technologies and not covered by the MIT licence.
