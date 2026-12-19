#!/usr/bin/env python3
"""Host test: a rest that begins in the middle of handleButtonPress(), run
by build.sh.

Bitcoin's regression of PR #45 (fast_loop_regression.py, Dec 19): a draw
inside the handler (the first dispatch, or a step of the five-second fast
loop) can be the one that starts a rest, and the handler then carried on to
MENU > Settings > Sync NTP, a long UP's fetch or the wallet dwell. The
production handleButtonPress(), restStopsPress(), openMenu(), dispatchMenu()
and mySyncNTP() are extracted unchanged; the scaffold is rest_path_test.py's,
with Bitcoin's replacements: a render stub that starts a FLAT rest, scripted
presses, and UP counted as a radio start. Their four scenarios and the
negative control are kept as they wrote them; charger cases are added.

  fast_loop_test.py <BitcoinChronograph.ino> <sketch dir> <work dir> [c++]

Exit status: the number of failed checks (at most 125).
"""
import ast
import pathlib
import subprocess
import sys

ino, sketch, work = (pathlib.Path(a) for a in sys.argv[1:4])
cxx = sys.argv[4] if len(sys.argv) > 4 else "c++"
here = pathlib.Path(__file__).resolve().parent
fixture = (here / "rest_path_test.py").read_text()
pre = next(ast.literal_eval(n.value) for n in ast.parse(fixture).body
           if isinstance(n, ast.Assign) and
           any(isinstance(t, ast.Name) and t.id == "pre" for t in n.targets))


def rep(s, old, new):
    assert s.count(old) == 1, (old, s.count(old))
    return s.replace(old, new)


pre = rep(pre, 'unsigned long millis() { return timeMs += 1000; }',
          'unsigned long millis() { return timeMs += 100; }')
pre = rep(pre, 'int digitalRead(int) { return 1; }', r'''
static int inputMode=0, inputIndex=0, initialDraws=0;
static bool flatOnDraw=false;
static int drawCount=0;
static int chargerValue=0;
static int plugOnFlat=0;            // added: 1 plug in as the rest begins
static bool unplugOnRead=false;     // added: pull it out at the next poll
int digitalRead(int pin) {
  if (unplugOnRead) { chargerValue=0; unplugOnRead=false; }
  // 1 MENU chain, 2 UP then MENU chain, 3 no-press wallet dwell,
  // 4 first BACK redraw enters FLAT, then MENU chain.
  static const int menu[]={1,1,1};
  static const int up[]={3,1,1,1};
  static const int back[]={2,1,1,1};
  const int *seq = inputMode==2 ? up : inputMode==4 ? back : menu;
  int n=inputMode==2 || inputMode==4 ? 4 : inputMode==3 ? 0 : 3;
  if (inputIndex<n && pin==seq[inputIndex]) { ++inputIndex; return 0; }
  return 1;
}
''')
pre = rep(pre, 'int chargeState() { return charger; }',
          'int chargeState() { return chargerValue; }')
pre = rep(pre, 'void shipSleep(){} void leaveShipMode(const char*){} void waitAllRelease(){}',
          '''void shipSleep(){} void leaveShipMode(const char*){} void waitAllRelease(){}
  void drawHook() {
    ++drawCount;
    if (flatOnDraw && drawCount>=initialDraws) {
      resting=RESTING_FLAT; flash=RESTING_FLAT; flatOnDraw=false;
      if (plugOnFlat) chargerValue=1;
    }
  }
''')
pre = rep(pre, 'void bootGenesis(){} void firstStartWifi(){} void showFaceFull(){ ++faces; }',
          'void bootGenesis(){} void firstStartWifi(){} void showFaceFull(){ ++faces; drawHook(); }')
pre = rep(pre, 'void showWatchFace(bool){ ++faces; } void dismissEvent(){}',
          'void showWatchFace(bool){ ++faces; drawHook(); } void dismissEvent(){}')
pre = rep(pre, 'bool menuHoldClean(){ return false; } void backPressed(){} void upPressed(){} void downPressed(){}',
          'bool menuHoldClean(){ return false; } void backPressed(){} void upPressed(){ ++radioStarts; } void downPressed(){}')
pre = rep(pre, 'int levelPos(){ return 4; } int bg(){ return 0; } int fg(){ return 1; }',
          'int levelPos(){ return menuLevel==2 ? 2 : 4; } int bg(){ return 0; } int fg(){ return 1; }')
pre = rep(pre, 'void myShowMenu(int, bool){ ++menus; guiState = MAIN_MENU_STATE; }',
          'void myShowMenu(int, bool){ ++menus; guiState = MAIN_MENU_STATE; menuIndex=(menuLevel==2 ? 2 : 4); }')

src = ino.read_text()


def extract(sig):
    p = src.index(sig)
    q = src.index("\n  }", p) + len("\n  }")
    return src[p:q].replace(" override", "")


sigs = ["  bool restStopsPress() {", "  void openMenu() {", "  void dispatchMenu() {",
        "  void mySyncNTP() {", "  void handleButtonPress() override {"]
if sigs[0] not in src:          # an older head (a861396, ac716f6), to show it fail
    sigs = sigs[1:]
    pre = pre.replace("void waitAllRelease(){}", "void waitAllRelease(){} void saveRest(){}", 1)
methods = "\n".join(extract(s) for s in sigs)

post = r'''
};
static int fails=0, checks=0;
static void check(bool b,const char *s){++checks; if(!b){++fails;printf("FAIL %s\n",s);}}
static void reset(int mode,int enterDraw) {
 timeMs=0; inputMode=mode; inputIndex=0; initialDraws=enterDraw;
 drawCount=0;flatOnDraw=enterDraw>0;chargerValue=0;wakeMask=BACK_BTN_MASK;
 plugOnFlat=0; unplugOnRead=false;
}
int main(){
 // Bitcoin's four: FLAT during the first dispatch's draw (1-3) or a fast-loop
 // redraw (4), then MENU > Sync NTP, UP's fetch, or the wallet dwell
 for (int mode: {1,2,3,4}) {
  reset(mode, mode==4 ? 2 : 1);
  Watch w; if(mode==3) w.dispMode=M_WALT;
  w.handleButtonPress();
  printf("entered=%s followup=%d menus=%d radio=%d draws=%d rest=%u\n",
         mode==4?"fast-loop":"initial-dispatch",mode,w.menus,w.radioStarts,drawCount,w.resting);
  check(w.resting==RESTING_FLAT,"fixture: FLAT was entered during draw");
  check(w.menus==0,"once FLAT: no later MENU work");
  check(w.radioStarts==0,"once FLAT: no later Sync NTP / UP radio");
  check(drawCount==(mode==4?2:1),"once FLAT: no later redraw / WAL dwell");
 }
 reset(1,0); { Watch w;w.handleButtonPress();
  printf("negative control menus=%d radio=%d inputs=%d\n",w.menus,w.radioStarts,inputIndex);
  check(inputIndex==3,"control: all MENU presses delivered");
  check(w.menus>=2 && w.radioStarts==1,"control: normal MENU -> Settings -> Sync NTP works");
 }
 // added: the charger arrives as the rest begins; the next step clears it
 // (flash first) and the presses go on
 reset(1,1); plugOnFlat=1; { Watch w; w.handleButtonPress();
  printf("charger mid-handler menus=%d radio=%d rest=%u flash=%u\n",w.menus,w.radioStarts,w.resting,w.flash);
  check(w.resting==RESTING_NO && w.flash==RESTING_NO,"charger mid-handler: the rest ends, in flash too");
  check(w.menus>=2 && w.radioStarts==1,"charger mid-handler: then MENU > Sync NTP works");
 }
 // added: the same, but the clear does not reach flash: still held, nothing more
 reset(1,1); plugOnFlat=1; { Watch w; w.flashFails=true; w.handleButtonPress();
  check(w.resting==RESTING_FLAT && w.menus==0 && w.radioStarts==0 && drawCount==1,
        "charger mid-handler, the clear fails: still held, no menu, radio or draw");
 }
 // added: plugged in as the rest begins, cleared, then pulled out before the
 // next press: no stale hold, the press goes on
 reset(1,1); plugOnFlat=1; unplugOnRead=true; { Watch w; w.handleButtonPress();
  printf("charger then unplug menus=%d radio=%d rest=%u\n",w.menus,w.radioStarts,w.resting);
  check(w.resting==RESTING_NO && w.flash==RESTING_NO,"charger then unplugged: the rest stays over");
  check(w.menus>=2 && w.radioStarts==1,"charger then unplugged: the presses go on");
 }
 // added: FLAT in a fast-loop redraw, with the long UP after it
 reset(2,2); { Watch w; w.handleButtonPress();
  check(w.resting==RESTING_FLAT && drawCount==2 && w.menus==0 && w.radioStarts==1,
        "FLAT in the redraw after a long UP: the MENU presses after it do nothing");
 }
 printf("fast_loop_test: %d checks, %d failed\n",checks,fails);return fails;
}
'''

work.mkdir(parents=True, exist_ok=True)
cpp = work / "fast_loop.cpp"
cpp.write_text(pre.replace("#include <cstdint>", "#include <cstdint>\n#include <initializer_list>")
               + methods + post)
exe = work / "fast_loop"
subprocess.run([cxx, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter",
                "-I", str(sketch), str(cpp), "-o", str(exe)], check=True)
sys.exit(min(subprocess.run([str(exe)]).returncode, 125))
