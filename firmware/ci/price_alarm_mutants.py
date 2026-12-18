#!/usr/bin/env python3
# Deliberate breaks of price_alarm.h and event_queue.h. Each one must make
# its host test fail, or the test is not testing it. Not part of build.sh
# (37 compiles); run it after changing either header or its test:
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
  ("price_alarm.h", "return rows == 24 && newestT - oldestT == 23L * 3600L;", "return rows >= 2;", "24H: a short candle answer counts as a day"),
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

def run(tmp, test):
  exe = os.path.join(tmp, test)
  c = subprocess.run(["c++", "-std=c++11", "-Wall", "-Wextra", "-I", tmp,
                      f"ci/{test}.cpp", "-o", exe], capture_output=True, text=True)
  if c.returncode: return "compile error"
  r = subprocess.run([exe], capture_output=True, text=True)
  last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
  return f"exit {r.returncode}: {last}"

killed = 0
for f, old, new, label in M:
  tmp = tempfile.mkdtemp()
  for h in ("price_alarm.h", "event_queue.h"): shutil.copy(os.path.join(SK, h), tmp)
  src = open(os.path.join(tmp, f)).read()
  n = src.count(old)
  if n != 1:
    print(f"SKIP ({n} matches) {label}"); sys.exit(2)
  open(os.path.join(tmp, f), "w").write(src.replace(old, new))
  test = "price_alarm_test" if f == "price_alarm.h" else "event_queue_test"
  res = run(tmp, test)
  dead = not res.startswith("exit 0")
  killed += dead
  print(f"{'KILLED' if dead else 'SURVIVED'}  {label}  [{res}]")
  shutil.rmtree(tmp)
print(f"{killed}/{len(M)} mutants killed")
sys.exit(0 if killed == len(M) else 1)
