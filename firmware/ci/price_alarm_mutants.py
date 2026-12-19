#!/usr/bin/env python3
# Deliberate breaks of price_alarm.h, price_input.h, event_queue.h and the
# sketch's price path (BitcoinChronograph.ino, through price_path_test.py). Each one must make
# its host test fail, or the test is not testing it. Not part of build.sh
# (one compile each); run it after changing a header or its test:
#   cd firmware && python3 ci/price_alarm_mutants.py
# A break whose text no longer matches stops the run (exit 2): update it
# along with the header. Exit 0: every break was caught.
import os, shutil, subprocess, sys, tempfile

SK = "BitcoinChronograph"
M = [
  # price_alarm.h
  ("price_alarm.h", "usd >= (double)*target", "usd > (double)*target", "TARGET above: >= to >"),
  ("price_alarm.h", "usd <= (double)*target", "usd < (double)*target", "TARGET below: <= to <"),
  ("price_alarm.h", "if (hit) *target = 0;", "", "TARGET: not cleared after ringing (no one-shot)"),
  ("price_alarm.h", "(dir == PX_ABOVE) ? usd >= (double)*target\n           : (dir == PX_BELOW) ? usd <= (double)*target",
                    "(dir == PX_BELOW) ? usd >= (double)*target\n           : (dir == PX_ABOVE) ? usd <= (double)*target", "TARGET: directions swapped"),
  ("price_alarm.h", "if (up >= usdStep) dir = 1;", "if (up > usdStep) dir = 1;", "STEP $: >= to >"),
  ("price_alarm.h", "else if (-up >= usdStep) dir = -1;", "else if (-up >= usdStep) dir = 1;", "STEP $: down reported as up (sign flip)"),
  ("price_alarm.h", "if (up * 1000.0 >= x) dir = 1;", "if (up * 100.0 >= x) dir = 1;", "STEP %: percent x10"),
  ("price_alarm.h", "else if (-up * 1000.0 >= x) dir = -1;", "else if (up * 1000.0 >= x) dir = -1;", "STEP %: down sign flip"),
  ("price_alarm.h", "if (dir) *anchor = (float)usd;", "", "STEP: no re-anchor after a buzz"),
  ("price_alarm.h", "if (!pxUsable(*anchor)) { *anchor = (float)usd; return 0; }",
                    "if (*anchor == 0) { *anchor = (float)usd; return 0; }", "STEP: garbage anchor not re-armed"),
  ("price_alarm.h", "if (unit == PX_STEP_USD) {", "if (usdStep >= 100) {", "STEP: unit guessed from the size of the number"),
  ("price_alarm.h", "if (unit != PX_STEP_USD && unit != PX_STEP_PCT) return 0;", "if (unit == PX_STEP_OFF) return 0;", "STEP: an unknown unit acts as %"),
  ("price_alarm.h", "bool insideUp   =  up * 2000.0 <  x;", "bool insideUp   =  up * 1000.0 <  x;", "24H: up re-arms at X, not X/2"),
  ("price_alarm.h", "bool insideDown = -up * 2000.0 <  x;", "bool insideDown = -up * 1000.0 <  x;", "24H: down re-arms at X, not X/2"),
  ("price_alarm.h", "bool insideUp   =  up * 2000.0 <  x;", "bool insideUp   =  up * 2000.0 <= x;", "24H: re-arms at exactly X/2"),
  ("price_alarm.h", "else if (beyondUp) { s |= PX24_UP; fired = 1; }", "else if (beyondUp) { fired = 1; }", "24H: up latch never set (repeats)"),
  ("price_alarm.h", "else if (beyondDown) { s |= PX24_DOWN; fired = -1; }", "else if (beyondDown) { fired = -1; }", "24H: down latch never set (repeats)"),
  ("price_alarm.h", "bool beyondDown = -up * 1000.0 >= x;", "bool beyondDown = up * 1000.0 <= -x * 2;", "24H: down threshold doubled"),
  ("price_alarm.h", "if (!(s & PX24_SEEDED)) {", "if (false) {", "24H: first reading rings instead of seeding"),
  ("price_alarm.h", "if (pct10 == 0 || !dayOk ||", "if (pct10 == 0 ||", "24H: rings on missing/stale candles"),
  ("price_alarm.h", "wakeMin - candleWake <= PX24_FRESH_MIN", "wakeMin - candleWake <= 10 * PX24_FRESH_MIN", "24H: stale candles count as fresh"),
  ("price_alarm.h", "r.d24    = px24Step(&st->p24State, st->p24Pct10, usd, dayAgo, dayOk);",
                    "r.d24    = px24Step(&st->p24State, st->p24Pct10, usd, st->anchor, dayOk);", "24H measured from STEP's anchor"),
  ("price_alarm.h", "if (target || d24) return PX_BUZZ_ALARM;\n  if (step > 0) return PX_BUZZ_UP;",
                    "if (step > 0) return PX_BUZZ_UP;\n  if (target || d24) return PX_BUZZ_ALARM;", "buzz: STEP before TARGET/24H"),
  ("price_alarm.h", "r.unit  = (uint8_t)(legacy ? PX_STEP_USD : PX_STEP_OFF);", "r.unit  = PX_STEP_USD;", "prefs: old 0 read as a $ step"),
  ("price_alarm.h", "return unit == PX_STEP_USD ? usd : 0;", "return usd;", "prefs: legacy key keeps $ for %"),
  ("price_alarm.h", "return usd > 0 && usd < 1e12;", "return usd > 0;", "pxUsable: infinity accepted"),
  ("price_alarm.h", "return usd > 0 && usd < 1e12;", "return usd != 0 && usd < 1e12;", "pxUsable: negative accepted"),
  # event_queue.h
  # price_input.h: the Coinbase answers
  ("price_input.h", "#define PX_COINBASE_RATE_MAX_CHARS 64", "#define PX_COINBASE_RATE_MAX_CHARS 31", "rates: restore the obsolete Coinbase-only 31-character limit"),
  ("price_input.h", "return pxJsonNumberBounded<31>(s, n, out, isInt);", "return pxJsonNumberBounded<PX_COINBASE_RATE_MAX_CHARS>(s, n, out, isInt);", "number: raw/candle tokens accidentally inherit 64"),
  ("price_input.h", "  return pxJsonNumberBounded<PX_COINBASE_RATE_MAX_CHARS>(s, n, out, isInt);", "  if (n > 31) n = 31;\n  return pxJsonNumberBounded<PX_COINBASE_RATE_MAX_CHARS>(s, n, out, isInt);", "rates: truncate to 31 before conversion"),
  ("price_input.h", "if (!pxJsonStr(doc[\"data\"][\"currency\"], &cur, &cn) || cn != 3 || memcmp(cur, \"BTC\", 3))\n    return false;", "", "rates: no BTC base check"),
  ("price_input.h", "cn != 3 || memcmp(cur, \"BTC\", 3)", "cn < 3 || memcmp(cur, \"BTC\", 3)", "rates: BTC as a prefix (BTCX passes)"),
  ("price_input.h", "if (!pxCoinbaseRateNumber(s, n, &v, &integer) || !pxUsable(v)) continue;", "if (!pxCoinbaseRateNumber(s, n, &v, &integer)) continue;", "rates: zero/negative rate kept"),
  ("price_input.h", "  if (i != n) return false;\n  char buf[MaxChars + 1];", "  char buf[MaxChars + 1];", "number: trailing garbage allowed"),
  ("price_input.h", "  if (s[i] == '-') i++;\n  if (i >= n) return false;", "  if (s[i] == '-' || s[i] == '+') i++;\n  if (i >= n) return false;", "number: a leading + allowed"),
  ("price_input.h", "  if (s[i] == '0') i++;\n", "  if (s[i] == '0') { while (i < n && s[i] >= '0' && s[i] <= '9') i++; }\n", "number: leading zeros allowed"),
  ("price_input.h", "    if (!pxUsable(f[4])) return false;                            // a close\n", "", "candles: a zero/negative close kept"),
  ("price_input.h", "    if (!fInt[0] || f[0] <= 0 || f[0] > 4e9) return false;        // a start time\n", "", "candles: any start time"),
  ("price_input.h", "f[0] <= 0 || f[0] > 4e9", "f[0] < 0 || f[0] > 4e9", "candles: a zero start allowed"),
  ("price_input.h", "    if (c->total > 0 && !((int64_t)f[0] < last)) return false;    // newest first,\n", "", "candles: repeats and disorder allowed"),
  ("price_input.h", "!((int64_t)f[0] < last)", "!((int64_t)f[0] <= last)", "candles: an hour twice allowed"),
  ("price_input.h", "    if (i >= n) return false;                                      // cut off", "    if (i >= n) break;                                             // cut off", "candles: cut off after a row taken"),
  ("price_input.h", "  return pxOnlySpace(b, i, n);\n}", "  return true;\n}", "candles: something after the array allowed"),
  ("price_input.h", "  if (!pxParseCandles(b, n, c) || c->rows < 2) return false;", "  pxParseCandles(b, n, c);", "candles: a refused answer still accepted"),
  ("price_input.h", "  *dayAgo = base;\n  *full = base > 0;", "  if (base > 0) *dayAgo = base;\n  *full = base > 0;", "candles: an old baseline outlives a new answer"),
  ("price_input.h", "  int64_t t = nowUtc - PX_DAY_S;", "  int64_t t = nowUtc - PX_DAY_S + 5400;", "day-ago: 22.5 h back"),
  ("price_input.h", "      if (b - a != PX_HOUR_S || !(a < t && t < b)) continue;", "      if (b - a > 2 * PX_HOUR_S || !(a < t && t < b)) continue;", "day-ago: a pair two hours apart brackets"),
  ("price_input.h", "      if (b - a != PX_HOUR_S || !(a < t && t < b)) continue;", "      if (!(a < t && t < b)) continue;", "day-ago: any pair brackets"),
  ("price_input.h", "      int pick = (da <= db) ? i : j;", "      int pick = (da < db) ? i : j;", "day-ago: ties to the later close"),
  ("price_input.h", "      int pick = (da <= db) ? i : j;", "      int pick = (da <= db) ? j : i;", "day-ago: the further close"),
  ("price_input.h", "    if ((int64_t)r->ref[i] == t && pxUsable(r->close[i])) return r->close[i];", "    if (false) return r->close[i];", "day-ago: no exact hit"),
  ("price_input.h", "    if ((int64_t)r->ref[i] == t && pxUsable(r->close[i])) return r->close[i];", "    if ((int64_t)r->ref[i] - t <= 3600 && t - (int64_t)r->ref[i] <= 3600) return r->close[i];", "day-ago: a lone close within an hour counts"),
  ("price_input.h", "  if (!pxUsableUtc(nowUtc)) return 0;\n  int64_t t = nowUtc - PX_DAY_S;", "  int64_t t = nowUtc - PX_DAY_S;", "day-ago: any clock"),
  ("price_input.h", "  r->n = 0;\n  if (!pxUsableUtc(fetchUtc)) return;", "  r->n = 0;", "day-ago: closes kept with no clock"),
  ("price_input.h", "  int64_t hi = fetchUtc - PX_DAY_S + (int64_t)PX24_FRESH_MIN * 60 + PX_HOUR_S;", "  int64_t hi = fetchUtc - PX_DAY_S + PX_HOUR_S;", "day-ago: closes kept for the fetch only"),
  ("price_input.h", "  int64_t lo = fetchUtc - PX_DAY_S - PX_HOUR_S;", "  int64_t lo = fetchUtc - PX_DAY_S;", "day-ago: the earlier close of the bracket not kept"),
  # pxJsonStrict: the rates document, strictly
  ("price_input.h", "  if (!pxJsonStrict(body, len)) return false;                     // JSON, strictly\n", "", "json: no strict check before ArduinoJson"),
  ("price_input.h", "        if (!str()) return false;                                    // keys: strings only", "        if (p[i] == '\"') { if (!str()) return false; } else { while (i < n && p[i] != ':') i++; }", "json: unquoted keys allowed"),
  ("price_input.h", ("    if (i >= n || p[i] != '\"') return false;\n    i++;\n    while (i < n) {\n      unsigned char c = (unsigned char)p[i++];\n      if (c == '\"') return true;",
                     "    if (c == '\"') return str();"),
                    ("    if (i >= n || (p[i] != '\"' && p[i] != '\\'')) return false;\n    char q = p[i]; i++;\n    while (i < n) {\n      unsigned char c = (unsigned char)p[i++];\n      if (c == (unsigned char)q) return true;",
                     "    if (c == '\"' || c == '\\'') return str();"), "json: single-quoted strings"),
  ("price_input.h", "      if (c < 0x20) return false;                                   // raw control, NUL\n", "", "json: raw control bytes in strings"),
  ("price_input.h", "          default: return false;\n        }", "          default: break;\n        }", "json: any escape"),
  ("price_input.h", "        if (i < n && p[i] == ',') { i++; continue; }\n        if (i < n && p[i] == '}') { i++; return true; }", "        if (i < n && p[i] == ',') { i++; ws(); if (i < n && p[i] == '}') { i++; return true; } continue; }\n        if (i < n && p[i] == '}') { i++; return true; }", "json: a trailing comma in an object"),
  ("price_input.h", "    if (depth > PX_JSON_DEPTH || i >= n) return false;", "    if (i >= n) return false;", "json: no depth cap"),
  ("price_input.h", "  j.ws();\n  return j.i == n;", "  return true;", "json: anything after the value"),
  ("price_input.h", "    if (c == 'n') return lit(\"null\");", "    if (c == 'n') return lit(\"null\");\n    if (c == 'N') return lit(\"NaN\");", "json: NaN as a literal"),
  # pxJsonStrict: UTF-8 and escaped surrogates
  ("price_input.h", "      if (c >= 0x80) { if (!utf8(c)) return false; continue; }      // UTF-8, whole\n", "", "utf8: any byte from 0x80 taken"),
  ("price_input.h", "    if (c >= 0xC2 && c <= 0xDF) more = 1;", "    if (c >= 0xC0 && c <= 0xDF) more = 1;", "utf8: overlong C0/C1 taken"),
  ("price_input.h", "    else if (c == 0xE0) { more = 2; lo = 0xA0; }                    // no overlong", "    else if (c == 0xE0) { more = 2; }", "utf8: overlong E0 taken"),
  ("price_input.h", "    else if (c == 0xED) { more = 2; hi = 0x9F; }                    // no surrogates", "    else if (c == 0xED) { more = 2; }", "utf8: surrogates taken"),
  ("price_input.h", "    else if (c == 0xF0) { more = 3; lo = 0x90; }                    // no overlong", "    else if (c == 0xF0) { more = 3; }", "utf8: overlong F0 taken"),
  ("price_input.h", "    else if (c == 0xF4) { more = 3; hi = 0x8F; }                    // <= U+10FFFF", "    else if (c == 0xF4) { more = 3; }", "utf8: past U+10FFFF taken"),
  ("price_input.h", "    else if (c == 0xF4) { more = 3; hi = 0x8F; }", "    else if (c >= 0xF4 && c <= 0xF7) { more = 3; hi = 0x8F; }", "utf8: F5..F7 leads taken"),
  ("price_input.h", "    else if (c >= 0xF1 && c <= 0xF3) more = 3;", "    else if (c >= 0xF1 && c <= 0xF3) more = 2;", "utf8: 4-byte read as 3"),
  ("price_input.h", "      if (b < (k ? 0x80 : lo) || b > (k ? 0xBF : hi)) return false;", "      if (b < (k ? 0x80 : lo)) return false;", "utf8: any byte from 0x80 as a continuation"),
  ("price_input.h", "            if (u >= 0xDC00 && u <= 0xDFFF) return false;           // a lone low half\n", "", "escape: a lone low surrogate taken"),
  ("price_input.h", "              if (n - i < 2 || p[i] != '\\\\' || p[i + 1] != 'u') return false;   // low", "              if (n - i < 2 || p[i] != '\\\\' || p[i + 1] != 'u') break;", "escape: a lone high surrogate taken"),
  ("price_input.h", "              if (lo < 0xDC00 || lo > 0xDFFF) return false;", "              if (lo < 0) return false;", "escape: a high surrogate with any \\u after it"),
  # px24Pair: one observation's 24H pair
  ("price_input.h", "  if (!fresh || !pxUsable(usd)) return p;", "  if (!pxUsable(usd)) return p;", "pair: stale candles still give a pair"),
  ("price_input.h", "  if (day <= 0) return p;\n", "", "pair: no close still counts"),
  ("price_input.h", "  p.pct = (float)(((double)usd - day) / day * 100.0);", "  p.pct = (float)(((double)day - usd) / usd * 100.0);", "pair: percent the wrong way round"),
  # the sketch's price path (price_path_test.py, functions taken from the .ino)
  ("BitcoinChronograph.ino", "      pair = px24Pair(&dayRefs, usd, now, px24DayOk(true, candleWake, wakeMin));",
                             "      pair = { dayAgoUsd, btcChange24h, dayAgoFull };", "path: the price reuses the cached pair"),
  ("BitcoinChronograph.ino", "    btcChange24h = pair.pct;                     // all show this one pair\n", "", "path: PRC's percent left from another moment"),
  ("BitcoinChronograph.ino", "    dayRefs = refs;\n    Serial.printf(\"[chart]", "    dayRefs = refs;\n    { Px24Pair q = px24Pair(&refs, c.close[0], now, true); dayAgoUsd = q.day; dayAgoFull = q.ok; btcChange24h = q.pct; }\n    Serial.printf(\"[chart]", "path: candles publish PRC from their newest close"),
  ("BitcoinChronograph.ino", "    dayRefs = refs;\n    Serial.printf(\"[chart]", "    Serial.printf(\"[chart]", "path: candles keep no closes"),
  ("BitcoinChronograph.ino", "    uint32_t now = rtcUtcNow();                  // the one time for this price",
                             "    uint32_t now = rtcUtcNow() ? rtcUtcNow() : 1800001740;", "path: no clock, an older time stands in"),
  ("BitcoinChronograph.ino", "    if (fetchRates(false, tierDue(goldWake, GOLD_EVERY_MIN, all), &usdNow, &prov))\n", "    if (fetchRates(false, tierDue(goldWake, GOLD_EVERY_MIN, all), &usdNow, &prov)) { if (dayAgoUsd > 0) btcChange24h = 0; }\n    if (fetchRates(false, tierDue(goldWake, GOLD_EVERY_MIN, all), &usdNow, &prov))\n", "path: fetchAll writes PRC's 24H itself"),
  ("BitcoinChronograph.ino", "    priceObserved(usdNow, prov == PXP_COINBASE);   // alerts and PRC's 24H, one\n", "", "path: the dock observes nothing"),
  ("event_queue.h", "typedef uint16_t ev_t;", "typedef uint8_t ev_t;", "events: ev_t back to uint8_t"),
  ("event_queue.h", "static inline ev_t evClear(ev_t q, ev_t ev) { return (ev_t)(q & (ev_t)~ev); }",
                    "static inline ev_t evClear(ev_t q, ev_t ev) { return (ev_t)(q & (uint8_t)~ev); }", "evClear: (uint8_t)~ev mask"),
  ("event_queue.h", "for (ev_t b = 1; b; b = (ev_t)(b << 1)) if (q & b) return b;",
                    "for (uint8_t b = 1; b; b = (uint8_t)(b << 1)) if (q & b) return b;", "evFirst: uint8_t loop"),
  ("event_queue.h", "return (shown && (q & shown)) ? shown : 0;", "return (shown && (q & shown)) ? (uint8_t)shown : 0;", "evVisible: uint8_t result"),
  ("event_queue.h", "    case EV_PRICE: return CARD_PRICE;\n", "", "evCard: TARGET has no card"),
  ("event_queue.h", "    case EV_P24:   return CARD_P24;\n    default:       return CARD_NONE;",
                    "    default:       return CARD_CONF;", "evCard: leftovers are CONF"),
  ("event_queue.h", "    case EV_P24:   return CARD_P24;", "    case EV_P24:   return CARD_PRICE;", "evCard: 24H drawn as TARGET"),
  ("event_queue.h", "return ev == EV_RETG || ev == EV_HALV || ev == EV_CURIO;", "return ev >= EV_CURIO;", "replay: price cards replay"),
  ("event_queue.h", "    case EV_PRICE:\n    case EV_P24:   return EVB_PRICE;\n    default:       return EVB_SILENT;",
                    "    default:       return EVB_CONF_TICKS;", "evBuzz: leftovers play CONF ticks"),
]

COMPILE_FAIL_EXPECTED = {"events: ev_t back to uint8_t"}

# price_input.h needs the pinned ArduinoJson: build.sh's copy, or $ARDUINOJSON
AJ = os.environ.get("ARDUINOJSON", "ci/.build/sketchbook/libraries/ArduinoJson/src")

def run(tmp, test):
  exe = os.path.join(tmp, test)
  if test == "price_path_test":      # the sketch's own functions, taken out
    r = subprocess.run(["python3", "ci/price_path_test.py", os.path.join(tmp, "BitcoinChronograph.ino"),
                        AJ, tmp, os.path.join(tmp, "work")], capture_output=True, text=True)
    if "CalledProcessError" in r.stderr: return "compile error"
    out = [l for l in r.stdout.strip().splitlines() if "checks" in l or l.startswith("FAIL")]
    return f"exit {r.returncode}: {out[-1] if out else ''}"
  c = subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-I", tmp, "-I", AJ,
                      f"ci/{test}.cpp", "-o", exe], capture_output=True, text=True)
  if c.returncode: return "compile error"
  r = subprocess.run([exe], capture_output=True, text=True)
  last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
  return f"exit {r.returncode}: {last}"

killed = 0
for f, old, new, label in M:
  tmp = tempfile.mkdtemp()
  for h in ("price_alarm.h", "event_queue.h", "price_input.h", "price_snapshot.h", "price_fetch.h",
            "weather.h", "BitcoinChronograph.ino"): shutil.copy(os.path.join(SK, h), tmp)
  src = open(os.path.join(tmp, f)).read()
  olds, news = (old, new) if isinstance(old, tuple) else ((old,), (new,))
  for o, nw in zip(olds, news):
    n = src.count(o)
    if n != 1:
      print(f"SKIP ({n} matches) {label}"); sys.exit(2)
    src = src.replace(o, nw)
  open(os.path.join(tmp, f), "w").write(src)
  test = {"price_alarm.h": "price_alarm_test", "event_queue.h": "event_queue_test",
          "price_input.h": "price_input_test", "BitcoinChronograph.ino": "price_path_test"}[f]
  res = run(tmp, test)
  # a break that does not compile proves nothing, unless that is the point
  # (ev_t as uint8_t trips event_queue.h's static_assert)
  if res == "compile error" and label not in COMPILE_FAIL_EXPECTED:
    print(f"BROKEN  {label}  [the mutant does not compile]"); sys.exit(3)
  dead = not res.startswith("exit 0")
  killed += dead
  print(f"{'KILLED' if dead else 'SURVIVED'}  {label}  [{res}]")
  shutil.rmtree(tmp)
print(f"{killed}/{len(M)} mutants killed")
sys.exit(0 if killed == len(M) else 1)
