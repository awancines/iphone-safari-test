# Toni's flow on a virtual iPhone, in the real iOS Safari.
#   TEST=cookie: a tiny cookie test (httpbin.org), no heavy page.
#   TEST=flow:   stand link -> sign up -> stamp link on tapstik.app.
# Links are opened "from outside" Safari (simctl openurl), as an NFC tap does.
# Each step: screenshot, the text read off it (Apple Vision), and which Safari
# tab is showing (its id, and IsPrivate) in out/, with UTC times in steps.txt.
import datetime
import json
import os
import random
import re
import subprocess
import time

OUT = "out"
os.makedirs(OUT, exist_ok=True)
BASE = "https://tapstik.app"
SLUG = os.environ.get("SLUG", "my-cafe-473245")
MODES = [m for m in os.environ.get("MODES", "normal,private").split(",") if m]
TEST = os.environ.get("TEST", "flow")
WAIT = int(os.environ.get("WAIT", "20"))
logf = open(os.path.join(OUT, "steps.txt"), "a")
n = 0


def step(msg):
    line = datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S") + "Z " + msg
    print(line, flush=True)
    logf.write(line + "\n")
    logf.flush()


def sh(*a, check=False, timeout=120):
    try:
        r = subprocess.run(a, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        step("TIMEOUT: " + " ".join(a)[:120])
        if check:
            raise
        return subprocess.CompletedProcess(a, 124, "", "timeout")
    if r.returncode and check:
        raise RuntimeError(" ".join(a) + "\n" + r.stdout + r.stderr)
    return r


def pick_device():
    want, ios = os.environ.get("DEVICE", ""), os.environ.get("IOS", "")
    def runtimes():
        rts = json.loads(sh("xcrun", "simctl", "list", "runtimes", "-j", check=True).stdout)["runtimes"]
        return [r for r in rts if r.get("platform") == "iOS" and r.get("isAvailable")]
    rts = runtimes()
    if os.environ.get("DOWNLOAD") and not any(r["version"].startswith(ios) for r in rts):
        # An older iOS that the runner doesn't carry (iPhone X tops out at iOS 16).
        step(f"downloading iOS {os.environ['DOWNLOAD']} for the simulator (slow)")
        sh("xcodebuild", "-runFirstLaunch", timeout=900)
        r = sh("xcodebuild", "-downloadPlatform", "iOS", "-buildVersion", os.environ["DOWNLOAD"], timeout=3600)
        step(f"download exit {r.returncode}: {(r.stdout + r.stderr)[-300:]}")
        rts = runtimes()
    step("iOS runtimes here: " + ", ".join(r["version"] for r in rts))
    if not want:
        d = json.loads(sh("xcrun", "simctl", "list", "devices", "available", "-j", check=True).stdout)["devices"]
        best = None
        for rt, devs in d.items():
            m = re.search(r"iOS-(\d+)-(\d+)", rt)
            if not m:
                continue
            ver = (int(m.group(1)), int(m.group(2)))
            for dev in devs:
                if re.match(r"iPhone \d+$", dev["name"]):
                    key = (ver, dev["name"] == "iPhone 17", dev["name"])
                    if not best or key > best[0]:
                        best = (key, dev)
        step(f"device {best[1]['name']} iOS {best[0][0]}")
        return best[1]["udid"]
    cands = [r for r in rts if r["version"].startswith(ios)] if ios else rts
    if not cands:
        step(f"RESULT device: no iOS {ios} runtime on this machine; cannot test {want}")
        raise SystemExit(0)
    rt = sorted(cands, key=lambda r: [int(x) for x in r["version"].split(".")])[-1]
    types = json.loads(sh("xcrun", "simctl", "list", "devicetypes", "-j", check=True).stdout)["devicetypes"]
    key = lambda x: re.sub(r"[^a-z0-9]", "", x.lower().replace("ʀ", "r"))
    dt = next((t for t in types if key(t["name"]) == key(want)
               or key(t["identifier"].rsplit(".", 1)[-1]) == key(want)), None)
    if not dt:
        step(f"RESULT device: no device type '{want}' in this Xcode; cannot test it")
        raise SystemExit(0)
    r = sh("xcrun", "simctl", "create", "tapstik-" + re.sub(r"\W+", "-", want), dt["identifier"], rt["identifier"])
    udid = r.stdout.strip()
    if r.returncode or not udid:
        step(f"RESULT device: {want} cannot run iOS {rt['version']}: {r.stderr.strip()[:200]}")
        raise SystemExit(0)
    step(f"device {want} iOS {rt['version']} (created)")
    return udid


sh("swiftc", "-O", "-o", "ocr", "ocr.swift", timeout=600)
U = pick_device()
sh("xcrun", "simctl", "boot", U)
sh("xcrun", "simctl", "bootstatus", U, "-b", check=True, timeout=900)
time.sleep(5)
sh("axe", "list-simulators", timeout=120)
sh("xcrun", "simctl", "launch", U, "com.apple.mobilesafari", timeout=120)
time.sleep(15)


def axe(*a, timeout=600):
    return sh("axe", *a, "--udid", U, timeout=timeout)


def tree():
    r = axe("describe-ui", timeout=300)
    try:
        return json.loads(r.stdout)
    except Exception:
        return {}


def flat(t):
    out = []

    def walk(x):
        if isinstance(x, dict):
            if "frame" in x:
                out.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(t)
    return out


def center(e):
    f = e["frame"]
    return f["x"] + f["width"] / 2, f["y"] + f["height"] / 2


def ax_find(els, pattern):
    for e in els:
        s = f"{e.get('AXLabel') or ''} | {e.get('AXUniqueId') or ''}"
        if re.search(pattern, s, re.I):
            return e
    return None


SCREEN = (402.0, 874.0)


class Snap:
    def __init__(self, name, light=False):
        global n, SCREEN
        n += 1
        self.base = os.path.join(OUT, f"{n:02d}_{name}")
        sh("xcrun", "simctl", "io", U, "screenshot", self.base + ".png", timeout=300)
        self.els = [] if light else flat(tree())
        app = ax_find(self.els, r"^Safari \|")
        if app:
            SCREEN = (app["frame"]["width"], app["frame"]["height"])
        doc = ax_find(self.els, r"TabDocument\?")
        tabid = (doc or {}).get("AXUniqueId") or ""
        self.tab = (re.search(r"UUID=([0-9A-F]{8})", tabid) or [None, "?"])[1]
        self.private = (re.search(r"IsPrivate=(\w+)", tabid) or [None, "?"])[1]
        r = sh("./ocr", self.base + ".png", timeout=420)
        if not (r.stdout or "").strip():
            r = sh("./ocr", self.base + ".png", timeout=420)
        try:
            self.ocr = json.loads(r.stdout or "[]")
        except Exception:
            self.ocr = []
        self.text = " / ".join(o["t"] for o in self.ocr)
        open(self.base + ".txt", "w").write(
            f"tab={self.tab} private={self.private}\n" + "\n".join(o["t"] for o in self.ocr) + "\n"
        )
        step(f"[{name}] tab {self.tab} private={self.private} | {self.text[:220]}")

    def find(self, pattern):
        for o in self.ocr:
            if re.search(pattern, o["t"], re.I):
                return o["x"] * SCREEN[0], o["y"] * SCREEN[1]
        return None


def tap_xy(x, y, why):
    step(f"tap {why} at {x:.0f},{y:.0f}")
    axe("tap", "-x", str(int(x)), "-y", str(int(y)))
    time.sleep(2)


def close_tips():
    for _ in range(2):
        els = flat(tree())
        if not ax_find(els, r"TipView|dismiss popup"):
            return
        b = ax_find(els, r"xmark\.circle\.fill|^Close \|")
        if b:
            tap_xy(*center(b), "close Safari tip")
        else:
            tap_xy(SCREEN[0] / 2, 120, "dismiss Safari tip")
        time.sleep(3)


def open_link(url, why):
    step(f"OPEN FROM OUTSIDE ({why}): {url}")
    sh("xcrun", "simctl", "openurl", U, url, timeout=600)
    time.sleep(WAIT)
    close_tips()


def go_private():
    s = Snap("before_private")
    more = ax_find(s.els, r"MoreMenuButton|^More \|")
    if not more:
        step("toolbar hidden; opening a short page so Safari shows it again")
        open_link(f"{BASE}/privacy", "reset toolbar")
        time.sleep(10)
        s = Snap("before_private_2")
        more = ax_find(s.els, r"MoreMenuButton|^More \|")
    if not more:
        return go_private_tabs(s)
    tap_xy(*center(more), "More (⋯)")
    s = Snap("more_menu")
    xy = s.find(r"New Private Tab")
    if not xy:
        step("no New Private Tab in the menu")
        return False
    tap_xy(*xy, "New Private Tab (from screen text)")
    time.sleep(5)
    s = Snap("private_tab")
    return s.private == "true"


def go_private_tabs(s):
    # iOS 18 and older: Tabs button -> tab view -> "N Tabs" group menu -> Private -> New tab.
    def dump(s, name):
        open(os.path.join(OUT, f"labels_{name}.txt"), "w").write(chr(10).join(sorted(
            {f"{e.get('AXLabel')}|{e.get('AXUniqueId')}" for e in s.els if e.get("AXLabel") or e.get("AXUniqueId")})))
    dump(s, "before_private")
    for attempt in range(3):
        tabs = ax_find(s.els, r"TabOverviewButton|^Tabs \|")
        if tabs:
            tap_xy(*center(tabs), f"Tabs button (try {attempt + 1})")
        else:
            tap_xy(SCREEN[0] * 0.92, SCREEN[1] * 0.94, "Tabs button (by position)")
        time.sleep(15)
        s = Snap("tab_overview")
        dump(s, "tab_overview")
        if ax_find(s.els, r"TabGroupsButton|AddTabButton|TabViewDoneButton"):
            break
    else:
        step("tab view did not open")
        return False
    groups = ax_find(s.els, r"TabGroupsButton")
    if groups:
        tap_xy(*center(groups), "tab groups menu")
        time.sleep(8)
        s = Snap("groups_menu")
        dump(s, "groups_menu")
    priv = ax_find(s.els, r"^Private \||PrivateBrowsing")
    xy = center(priv) if priv else s.find(r"^Private$|^Private\b")
    if not xy:
        step("no Private choice in the tab groups menu")
        return False
    tap_xy(*xy, "Private group")
    time.sleep(8)
    s = Snap("private_group")
    dump(s, "private_group")
    new = ax_find(s.els, r"AddTabButton|New tab|NewTab")
    if new:
        tap_xy(*center(new), "new Private tab (+)")
    else:
        tap_xy(SCREEN[0] * 0.08, SCREEN[1] * 0.94, "new Private tab (+) by position")
    time.sleep(8)
    s = Snap("private_tab")
    return s.private == "true" or bool(s.find(r"Private Browsing"))


SIGNUP = r"Your name|Nama kamu|New here|Baru di sini|Get my card|Dapatkan kartu"


def is_signup(s):
    return bool(s.find(SIGNUP))


def sign_up(tag):
    close_tips()
    s = Snap(f"{tag}_stand_opened")
    name = s.find(r"^(Your name|Nama kamu)")
    if not name:
        step(f"{tag}: sign-up form not on screen")
        return False
    phone = "0819" + "".join(random.choice("0123456789") for _ in range(8))
    step(f"{tag}: waiting for the page to finish loading before typing")
    time.sleep(40)
    target = (name[0], name[1] + 30)
    for attempt in range(4):
        close_tips()
        tap_xy(target[0], target[1], f"{tag} name field (try {attempt + 1})")
        time.sleep(8)
        axe("type", f"iPhone Test {tag}")
        time.sleep(4)
        s = Snap(f"{tag}_name_typed")
        if s.find(r"iPhone Test"):
            break
        # The page may have scrolled: find the name field again (by its label,
        # or just above the "Phone number" label).
        lab = s.find(r"^(Your name|Nama kamu)")
        ph = s.find(r"^(Phone number|Nomor HP)")
        if lab:
            target = (lab[0], lab[1] + 30)
        elif ph:
            target = (SCREEN[0] / 2, ph[1] - 50)
        step(f"{tag}: name not typed yet; next try at {target[0]:.0f},{target[1]:.0f}")
    ph = s.find(r"0812 ?3456") or s.find(r"^(Phone number|Nomor HP)")
    if not ph:
        step(f"{tag}: phone field not on screen")
        return False
    py = ph[1] if s.find(r"0812 ?3456") else ph[1] + 30
    time.sleep(10)
    for attempt in range(3):
        tap_xy(SCREEN[0] * 0.66, py, f"{tag} phone field (try {attempt + 1})")
        time.sleep(10)
        axe("type", phone)
        time.sleep(4)
        s = Snap(f"{tag}_phone_typed")
        if s.find(r"^iPhone Test \w+\d"):
            step(f"{tag}: the number went into the name field; fixing the name")
            nm = s.find(r"^iPhone Test")
            tap_xy(nm[0], nm[1], f"{tag} name field")
            time.sleep(6)
            axe("key-combo", "--modifiers", "227", "--key", "4")  # Cmd+A
            time.sleep(2)
            axe("type", f"iPhone Test {tag}")
            time.sleep(4)
            s = Snap(f"{tag}_name_fixed")
            ph2 = s.find(r"0812 ?3456")
            if ph2:
                py = ph2[1]
            continue
        if s.find(phone[-4:]):
            break
    step(f"{tag}: submit sign-up (Return) with test number ending {phone[-4:]}")
    axe("key", "40")
    time.sleep(WAIT)
    s = Snap(f"{tag}_after_signup")
    if is_signup(s):
        btn = s.find(r"Get my card|Dapatkan kartu")
        if btn:
            tap_xy(*btn, f"{tag} Get my card")
            time.sleep(WAIT)
            s = Snap(f"{tag}_after_signup_2")
    ok = not is_signup(s)
    step(f"{tag}: after sign-up the screen is {'the CARD' if ok else 'still the sign-up form'}")
    time.sleep(10)  # the card checks in with the server meanwhile
    return ok


if TEST == "cookie":
    for mode in MODES:
        step(f"===== COOKIE TEST, MODE {mode} =====")
        if mode == "private" and not go_private():
            step("could not open a Private tab; skipping")
            continue
        val = mode + str(random.randint(100, 999))
        open_link(f"https://httpbin.org/cookies/set/tapstik_test/{val}", f"{mode}, tab 1 saves tapstik_test={val}")
        s1 = Snap(f"{mode}_tab1_saved")
        open_link("https://httpbin.org/cookies", f"{mode}, tab 2 reads cookies")
        s2 = Snap(f"{mode}_tab2_reads")
        step(
            f"RESULT {mode}: tab1 {s1.tab} (private={s1.private}) saved {val}; "
            f"tab2 {s2.tab} (private={s2.private}) {'SEES IT' if val in s2.text else 'DOES NOT SEE IT'}"
            f"{' (same tab reused)' if s1.tab == s2.tab else ' (new tab)'}"
        )
    step("done")
    raise SystemExit(0)

def tap_text(pattern, why, scrolls=8, x=None):
    """Find text on screen (scrolling down the list if needed) and tap it."""
    for i in range(scrolls):
        s = Snap("settings_" + re.sub(r"\W+", "_", why), light=True)
        xy = s.find(pattern)
        if xy and 100 < xy[1] < SCREEN[1] - 70:
            tap_xy(x if x is not None else xy[0], xy[1], why)
            time.sleep(8)
            return True
        axe("gesture", "scroll-up", "--distance", "0.3")
        time.sleep(4)
    step(f"Settings: '{why}' not found on screen")
    return False


def block_all_cookies():
    # Settings > Apps > Safari > Advanced > Block All Cookies.
    step("turning on Safari's Block All Cookies in Settings")
    sh("xcrun", "simctl", "terminate", U, "com.apple.mobilesafari")
    sh("xcrun", "simctl", "launch", U, "com.apple.Preferences", timeout=300)
    time.sleep(WAIT)
    if not tap_text(r"^Apps$", "Apps"):
        return False
    if not tap_text(r"^Safari$", "Safari"):
        return False
    if not tap_text(r"^Advanced$", "Advanced"):
        return False
    if not tap_text(r"^Block All Cookies$", "Block All Cookies switch", x=SCREEN[0] - 55):
        return False
    s = Snap("block_confirm", light=True)
    xy = s.find(r"^Block All$")
    if xy:
        tap_xy(*xy, "confirm Block All")
        time.sleep(6)
    Snap("block_all_cookies_after", light=True)
    sh("xcrun", "simctl", "terminate", U, "com.apple.Preferences")
    sh("xcrun", "simctl", "launch", U, "com.apple.mobilesafari", timeout=300)
    time.sleep(WAIT)
    return True


if TEST == "privonly":
    # Only the Private-tab rule (sign-up and stamp already passed on this model).
    open_link(f"{BASE}/privacy", "normal: a short page")
    close_tips()
    priv = None
    if go_private():
        open_link(f"{BASE}/open/{SLUG}", "private: stand tap")
        s = Snap("private_join")
        priv = bool(s.find(r"can.t be made|tidak bisa dibuat|private tab|tab pribadi"))
        step(f"RESULT private: {'the no-card message shows' if priv else 'NO message (form shown?)'} (tab private={s.private})")
    else:
        step("RESULT private: could not open a Private tab")
    step(f"SUMMARY private_rule={priv}")
    step("done")
    raise SystemExit(0)

if TEST == "device":
    # Everything a customer does, on this iPhone: sign up, card, stamp tap, and the
    # Private-tab rule (no form in a Private tab).
    open_link(f"{BASE}/open/{SLUG}", "normal: stand tap")
    signed = sign_up("normal")
    open_link(f"{BASE}/stamp/{SLUG}", "normal: stamp tap")
    s = Snap("normal_after_stamp")
    time.sleep(WAIT)
    s2 = Snap("normal_after_stamp_later")
    stamped = not is_signup(s2)
    step(f"RESULT normal: signed up={signed}; stamp tap {'found the card' if stamped else 'went to SIGN-UP'}")
    priv = None
    if go_private():
        open_link(f"{BASE}/open/{SLUG}", "private: stand tap")
        s = Snap("private_join")
        priv = bool(s.find(r"can.t be made|tidak bisa dibuat|private tab|tab pribadi"))
        step(f"RESULT private: {'the no-card message shows' if priv else 'NO message (form shown?)'}")
    else:
        step("RESULT private: could not open a Private tab")
    step(f"SUMMARY signup={signed} stamp={stamped} private_rule={priv}")
    step("done")
    raise SystemExit(0)

if TEST == "detect":
    # Does the Private-tab check give the right answer in each kind of tab?
    srv = subprocess.Popen(["python3", "-m", "http.server", "8765"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)
    for mode in ["normal", "private"]:
        step(f"===== DETECT, MODE {mode} =====")
        if mode == "private" and not go_private():
            step("could not open a Private tab; skipping")
            continue
        open_link("http://localhost:8765/detect.html", f"{mode}: check page")
        s = Snap(f"detect_{mode}")
        res = "PRIVATE" if s.find(r"RESULT PRIVATE") else "NORMAL" if s.find(r"RESULT NORMAL") else "unreadable"
        step(f"RESULT detect {mode}: page says {res}; Safari says private={s.private}")
    srv.terminate()
    step("done")
    raise SystemExit(0)

if TEST == "dark":
    # Only the look: is a NORMAL tab's address bar dark in Dark Mode?
    sh("xcrun", "simctl", "ui", U, "appearance", "dark")
    time.sleep(10)
    open_link(f"{BASE}/open/{SLUG}", "dark mode, normal tab: stand tap")
    time.sleep(WAIT)
    s = Snap("dark_mode_normal_tab")
    step(f"RESULT dark: normal tab in Dark Mode, tab {s.tab} private={s.private}")
    step("done")
    raise SystemExit(0)

if TEST == "block":
    if not block_all_cookies():
        step("could not turn on Block All Cookies; stopping")
        raise SystemExit(0)

for mode in MODES:
    step(f"===== TONI FLOW, MODE {mode}{' + BLOCK ALL COOKIES' if TEST == 'block' else ''} =====")
    if mode == "private" and not go_private():
        step("could not open a Private tab; skipping")
        continue
    open_link(f"{BASE}/open/{SLUG}", f"{mode}: stand tap")
    signed = sign_up(mode)
    open_link(f"{BASE}/stamp/{SLUG}", f"{mode}: stamp tap")
    s = Snap(f"{mode}_after_stamp")
    time.sleep(WAIT)
    s2 = Snap(f"{mode}_after_stamp_later")
    step(
        f"RESULT {mode}: signed up={signed}; after the stamp the screen is "
        f"{'the SIGN-UP PAGE (bug)' if is_signup(s2) else 'NOT the sign-up page (card/sticker)'}; "
        f"tab {s2.tab} private={s2.private}"
    )
step("done")
