#!/usr/bin/env bash
# Compile firmware/BitcoinChronograph with the build settings from
# docs/ASSEMBLY.md and the libraries pinned in firmware/ci/libraries.txt.
# CI runs this on every firmware PR (.github/workflows/firmware.yml); it
# runs the same way on a desktop with arduino-cli and curl on the PATH.
#
#   firmware/ci/build.sh [output-dir]       default: firmware/ci/.build/out
#
# Besides the IDE's build files, output-dir/flash/ gets images that flash
# without the IDE; its FLASH.txt says which commit they are and where each
# one goes. IMAGE_REF names them (CI: pr<N> or main; default: the branch).
#
# BUILD_DEFINES adds compiler defines for a bench build, for example
#   BUILD_DEFINES="-DDISPLAY_LAB=1" firmware/ci/build.sh
# Left empty, the result is the customer firmware. A bench build's images
# end in -bench.
#
# Your own Arduino setup is left alone. The core and its tools go into a
# private data folder (firmware/ci/.build/arduino) and the libraries into a
# private sketchbook that is emptied and refilled every run, so neither the
# libraries in your Arduino folder nor your IDE's core can leak into the
# result. To reuse a core you already downloaded, point
# ARDUINO_DIRECTORIES_DATA at it; if that folder holds another esp32
# version, 2.0.17 replaces it.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
sketch="$root/firmware/BitcoinChronograph"
out="${1:-$here/.build/out}"

# docs/ASSEMBLY.md, "Known-good build settings": ESP32S3 Dev Module,
# Flash 8MB, Partition "8M with spiffs", core 2.0.17. Every other menu
# option is left at the board's default, as the IDE leaves it.
CORE="esp32:esp32"
CORE_VERSION="2.0.17"
CORE_INDEX="https://espressif.github.io/arduino-esp32/package_esp32_index.json"
FQBN="esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB"

export ARDUINO_DIRECTORIES_DATA="${ARDUINO_DIRECTORIES_DATA:-$here/.build/arduino}"
export ARDUINO_DIRECTORIES_USER="$here/.build/sketchbook"   # emptied below
export ARDUINO_BOARD_MANAGER_ADDITIONAL_URLS="${ARDUINO_BOARD_MANAGER_ADDITIONAL_URLS:-$CORE_INDEX}"

installed="$(arduino-cli core list)"
if grep -Eq "^$CORE +$CORE_VERSION( |$)" <<<"$installed"; then
  echo "core $CORE@$CORE_VERSION already installed"
else
  arduino-cli core update-index
  arduino-cli core install "$CORE@$CORE_VERSION"
fi

# Fresh library set every run: exactly the pinned tags, nothing else.
libs="$ARDUINO_DIRECTORIES_USER/libraries"
rm -rf "$libs"
mkdir -p "$libs"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
while read -r repo tag _name; do
  case "$repo" in ''|'#'*) continue ;; esac
  dir="${repo#*/}"
  echo "library $repo@$tag"
  curl -fsSL --retry 3 -o "$tmp/$dir.zip" \
    "https://github.com/$repo/archive/refs/tags/$tag.zip"
  unzip -q "$tmp/$dir.zip" -d "$tmp/$dir"
  mv "$tmp/$dir"/* "$libs/$dir"
done < "$here/libraries.txt"

# Host test first: the case temperature read (case_temp.h) through the pinned
# Watchy driver's own conversion, built for this machine. A failure stops the
# build before the long compile.
cxx="${CXX:-c++}"
watchy="$libs/Watchy/src"
"$cxx" -std=c++11 -x c++ -w -I"$watchy" -c "$watchy/bma4.c" -o "$tmp/bma4.o"
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$watchy" \
  -c "$here/case_temp_test.cpp" -o "$tmp/case_temp_test.o"
"$cxx" -o "$tmp/case_temp_test" "$tmp/case_temp_test.o" "$tmp/bma4.o"
"$tmp/case_temp_test"
# The price alerts (price_alarm.h) and the event queue they put their cards
# on (event_queue.h): plain C++, no Arduino, no driver.
for t in price_alarm event_queue; do
  "$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
    "$here/${t}_test.cpp" -o "$tmp/${t}_test"
  "$tmp/${t}_test"
done
# What the price alerts may believe: the Coinbase answers, through the
# pinned ArduinoJson (price_input.h), hostile and cut-off ones included.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  "$here/price_input_test.cpp" -o "$tmp/price_input_test"
"$tmp/price_input_test"
# Complete Coinbase/BitPay rate snapshots: all currencies from one answer,
# no partial publication or cached-success path, and strict provider types.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  "$here/price_snapshot_test.cpp" -o "$tmp/price_snapshot_test"
"$tmp/price_snapshot_test"
# Provider ordering, complete HTTP framing, separate body ceilings and
# atomic failure/recovery through the same bounded fetch helper as the watch.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  "$here/price_fetch_test.cpp" -o "$tmp/price_fetch_test"
"$tmp/price_fetch_test"
# The sketch's own price path (PxRadio, fetchPrice, fetchCandles,
# priceObserved and dockPricePoll), extracted unchanged. A BitPay price
# never publishes a 24H pair from Coinbase candles.
CXX="$cxx" python3 "$here/price_path_test.py" "$sketch/BitcoinChronograph.ino" \
  "$libs/ArduinoJson/src" "$sketch" "$tmp/price_path"
# The dock's local price-age clock must not move either full-feed scheduler.
CXX="$cxx" python3 "$here/price_dock_test.py" "$sketch/BitcoinChronograph.ino" \
  "$sketch" "$tmp/price_dock"
# Include the pinned core's actual write retry loop: a slow connect must not
# leave the request write with its original, longer socket timeout.
CXX="$cxx" python3 "$here/price_radio_test.py" "$sketch/BitcoinChronograph.ino" \
  "$sketch" "$libs/ArduinoJson/src" \
  "$ARDUINO_DIRECTORIES_DATA/packages/esp32/hardware/esp32/$CORE_VERSION/libraries/WiFiClientSecure/src" \
  "$tmp/price_radio"
# Send the watch's exact request bytes, then check the live response with its
# own framing and snapshot parser. This complements (not duplicates) the
# workflow's body-size/headroom alarms. Network failure must fail CI,
# not become a passing skip; local skips are explicitly labelled by the script.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  "$here/px_live_probe.cpp" -o "$tmp/px_live_probe"
# Identical fixtures through the real framing/parser and the live schema
# alarm, including Coinbase-only 64-character strings and unchanged raw31.
python3 "$here/price_schema_parity_test.py" --probe "$tmp/px_live_probe"
# Offline command stubs supply their own required/optional cases. Do not let
# a caller's live requirement change those fixtures; the real probe below
# still receives that requirement (always enabled in GitHub Actions).
PX_PROBE="$tmp/px_live_probe" PX_LIVE_REQUIRED= "$here/px_live_check_test.sh"
PX_PROBE="$tmp/px_live_probe" PX_LIVE_REQUIRED="${PX_LIVE_REQUIRED:-${GITHUB_ACTIONS:+1}}" \
  "$here/px_live_check.sh"

# And JOE's steps (steps_today.h): a fake BMA423 read through the pinned
# driver, then the day arithmetic. The driver goes in as C here, as it does
# on the watch, because steps_today.h reaches it through bma423.h's
# extern "C".
cc="${CC:-cc}"
"$cc" -w -I"$watchy" -c "$watchy/bma4.c" -o "$tmp/bma4_c.o"
"$cc" -w -I"$watchy" -c "$watchy/bma423.c" -o "$tmp/bma423_c.o"
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$watchy" \
  -c "$here/steps_today_test.cpp" -o "$tmp/steps_today_test.o"
"$cxx" -o "$tmp/steps_today_test" "$tmp/steps_today_test.o" \
  "$tmp/bma4_c.o" "$tmp/bma423_c.o"
"$tmp/steps_today_test"

# And the moon on JOE (moon.h): its age against real new and full moons.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  -o "$tmp/moon_test" "$here/moon_test.cpp"
"$tmp/moon_test"

# And the battery on a V3 (battery_gauge.h): the raw bars at every boundary,
# LOW's three wakes each way and the reset rule, and the corner's words.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  -o "$tmp/battery_gauge_test" "$here/battery_gauge_test.cpp"
"$tmp/battery_gauge_test"

# And JOE's weather (weather.h): Open-Meteo's own answer read through the
# pinned ArduinoJson, the answers it must refuse, the HTTP framing, the
# bounded read, the place, the request, when it may try. Then the roots its
# TLS trusts (weather_roots.h), against the live server too; in CI an
# unreachable server is a failure, not a skip.
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  -o "$tmp/weather_test" "$here/weather_test.cpp"
"$tmp/weather_test"
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" -I"$libs/ArduinoJson/src" \
  -o "$tmp/wx_live_probe" "$here/wx_live_probe.cpp"
WX_PROBE="$tmp/wx_live_probe" WX_LIVE_REQUIRED="${WX_LIVE_REQUIRED:-${GITHUB_ACTIONS:+1}}" \
  "$here/wx_roots_check.sh"

# and the out-of-charge check (rest_guard.h): the old check's cases, every
# rest held until USB, flash, COLD, and where the sketch calls it
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  "$here/rest_guard_test.cpp" -o "$tmp/rest_guard_test"
"$tmp/rest_guard_test" "$sketch/BitcoinChronograph.ino"
# and the same hold on the button path: the sketch's own handleButtonPress()
# and menu code, extracted and run against stubs
python3 "$here/rest_path_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/rest_path" "$cxx"
# a rest that begins in the middle of the handler's fast loop (Bitcoin's
# regression), and charger transitions there
python3 "$here/fast_loop_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/fast_loop" "$cxx"
# the check through the pinned library's own reset and wake paths: what each
# run draws, buzzes, writes and starts, and that a rest ends it asleep
python3 "$here/rest_boot_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$watchy" "$tmp/rest_boot" "$cxx"
# and a press through the library's own EXT1 dispatch into the real handler:
# after a reset, and forced onto a run that began with one
python3 "$here/rest_ext1_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$watchy" "$tmp/rest_ext1" "$cxx"

# and the charge state (charge_state.h): full only from the charge IC, never
# from the charger rail's voltage or time on the cable; then the sketch's own
# battery code, extracted and run against stubs, OP's Dec 18 sequence included
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  "$here/charge_state_test.cpp" -o "$tmp/charge_state_test"
"$tmp/charge_state_test"
python3 "$here/charge_path_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/charge_path" "$cxx"

"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  "$here/offline_mode_test.cpp" -o "$tmp/offline_mode_test"
"$tmp/offline_mode_test"
python3 "$here/offline_path_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/offline_path" "$cxx"
python3 "$here/offline_dock_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/offline_dock" "$cxx"

# diagnostics (diag_record.h): the last reset and rest, for About; the record's
# rules, then the sketch's own check writing it, with its writes failing
"$cxx" -std=c++11 -Wall -Wextra -Werror -I"$sketch" \
  "$here/diag_record_test.cpp" -o "$tmp/diag_record_test"
"$tmp/diag_record_test"
python3 "$here/diag_path_test.py" "$sketch/BitcoinChronograph.ino" "$sketch" \
  "$tmp/diag_path" "$cxx"

# The commit this builds, stamped into the firmware for About (FW_ID in the
# sketch) and into the images' names below: the same seven characters.
commit="$(git -C "$root" rev-parse HEAD 2>/dev/null || echo unknown)"
dirty=""
if [ -n "$(git -C "$root" status --porcelain -- firmware 2>/dev/null)" ]; then
  dirty="-dirty"
fi
stamp=""                       # outside git: no stamp, About says FW DEV
stamp_text="FW DEV"
if [ "$commit" != unknown ]; then
  stamp="-DFW_COMMIT=${commit:0:7}"
  stamp_text="FW ${commit:0:7}"
  if [ -n "$dirty" ]; then stamp="$stamp -DFW_DIRTY=1"; stamp_text="DEV ${commit:0:7}"; fi
fi

arduino-cli compile \
  --fqbn "$FQBN" \
  --build-property "compiler.cpp.extra_flags=${BUILD_DEFINES:-} $stamp" \
  --warnings default \
  --output-dir "$out" \
  "$sketch"

# Flashable images, named bwatch-bw1-<ref>-<commit>[-dirty][-bench]:
#   -full.bin    at 0x0, for a new watch or a clean start. It ERASES the
#                settings: merge_bin fills the gaps between its parts with
#                0xFF, and NVS (0x9000-0xDFFF) is one of those gaps.
#   -update.bin  at 0xe000: boot_app0 + app, what an IDE upload writes after
#                the partition table. NVS isn't touched, so settings stay.
#   -sketch.zip  the sketch folder this compiled.
# Addresses and flash settings come from the core (platform.txt's upload
# command, boards.txt), as the IDE would use them.
props="$(arduino-cli compile --fqbn "$FQBN" --show-properties "$sketch")"
prop() { sed -n "s/^$1=//p" <<<"$props" | head -n 1; }
platform="$(prop runtime.platform.path)"
mcu="$(prop build.mcu)"
esptool_bin="$(prop runtime.tools.esptool_py.path)/$(prop tools.esptool_py.cmd)"
case "$esptool_bin" in
  *.py) esptool=(python3 "$esptool_bin") ;;
  *)    esptool=("$esptool_bin") ;;
esac
app="$out/BitcoinChronograph.ino"
boot_app0="$platform/tools/partitions/boot_app0.bin"

# The fixed addresses below must match this build's partition table, or the
# image wouldn't boot. Fail here instead.
table="$(python3 "$platform/tools/gen_esp32part.py" -q "$app.partitions.bin")"
if ! grep -q '^otadata,data,ota,0xe000,' <<<"$table" ||
   ! grep -q '^app0,app,ota_0,0x10000,' <<<"$table"; then
  echo "partition table doesn't match the image addresses:" >&2
  echo "$table" >&2
  exit 1
fi

ref="${IMAGE_REF:-$(git -C "$root" rev-parse --abbrev-ref HEAD 2>/dev/null || echo local)}"
ref="${ref//[^A-Za-z0-9._-]/-}"
bench=""
if [ -n "${BUILD_DEFINES:-}" ]; then bench="-bench"; fi
name="bwatch-bw1-$ref-${commit:0:7}$dirty$bench"

flash="$out/flash"
rm -rf "$flash"
mkdir -p "$flash"
flash="$(cd "$flash" && pwd)"
"${esptool[@]}" --chip "$mcu" merge_bin -o "$flash/$name-full.bin" \
  --flash_mode "$(prop build.flash_mode)" \
  --flash_freq "$(prop build.flash_freq)" \
  --flash_size "$(prop build.flash_size)" \
  "$(prop build.bootloader_addr)" "$app.bootloader.bin" \
  0x8000 "$app.partitions.bin" \
  0xe000 "$boot_app0" \
  0x10000 "$app.bin"
"${esptool[@]}" --chip "$mcu" merge_bin -o "$flash/$name-update.bin" \
  --target-offset 0xe000 \
  0xe000 "$boot_app0" \
  0x10000 "$app.bin"
(cd "$root/firmware" && python3 -m zipfile -c "$flash/$name-sketch.zip" BitcoinChronograph)

# The stamp is in what gets flashed: both images hold "$stamp_text" once, and
# no other build stamp. A check that can't fail proves nothing, so it also
# runs against a copy of the update image whose stamp names another commit,
# and that has to fail.
check="$here/check_stamp.py"
for img in "$flash/$name-update.bin" "$flash/$name-full.bin"; do
  python3 "$check" "$img" "$stamp_text"
done
if [ -n "$stamp" ]; then
  python3 "$check" --mismatch-control "$flash/$name-update.bin" "$stamp_text"
fi

full_end="$(printf '0x%x' "$(( $(wc -c < "$flash/$name-full.bin") ))")"

if command -v sha256sum >/dev/null; then sha256=(sha256sum); else sha256=(shasum -a 256); fi
(cd "$flash" && "${sha256[@]}" "$name"-* > SHA256SUMS)
{
  echo "$name"
  echo "Built from commit $commit ($ref)${dirty:+, plus uncommitted changes in firmware/}."
  echo "About shows: $stamp_text"
  echo "esp32 core $CORE_VERSION, $FQBN, libraries from firmware/ci/libraries.txt."
  if [ -n "$bench" ]; then
    echo "BENCH BUILD ($BUILD_DEFINES), not customer firmware."
  fi
  echo
  echo "Update a watch that already runs BWATCH firmware, keeping its settings"
  echo "(Wi-Fi, wallet, Lightning address, time zone):"
  echo "  esptool.py --chip $mcu write_flash 0xe000 $name-update.bin"
  echo "New watch, or starting over. This ERASES all of those settings:"
  echo "  esptool.py --chip $mcu write_flash 0x0 $name-full.bin"
  echo "It writes 0x0 up to $full_end, the end of the app. The other app slot,"
  echo "spiffs and coredump keep what they held; nothing here uses them."
  echo "For a blank chip, run esptool.py --chip $mcu erase_flash first"
  echo "(that erases the settings too)."
  echo
  echo "esptool finds the watch's port itself. With more than one ESP32 plugged"
  echo "in, add --port: /dev/ttyACM0 on Linux, /dev/cu.usbmodem... on macOS,"
  echo "COM5 (or whichever) on Windows."
  echo
  echo "SHA-256:"
  cat "$flash/SHA256SUMS"
} > "$flash/FLASH.txt"
cat "$flash/FLASH.txt"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "image=$name" >> "$GITHUB_OUTPUT"
fi
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  { echo '```'; cat "$flash/FLASH.txt"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"
fi
