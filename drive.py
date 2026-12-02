# Toni's flow on a virtual iPhone, in the real iOS Safari:
#   1. the stand link opens in Safari (as an NFC tap does: from outside Safari)
#   2. sign up on that page
#   3. the stamp link opens in Safari (again from outside)
# Run once in a normal tab and once in a Private tab. Every step leaves a
# screenshot and the screen's accessibility tree in out/, and its UTC time in
# out/steps.txt, so the run can be matched against the server's own logs.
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
    d = json.loads(sh("xcrun", "simctl", "list", "devices", "available", "-j", check=True).stdout)["devices"]
    best = None
    for rt, devs in d.items():
        m = re.search(r"iOS-(\d+)-(\d+)", rt)
        if not m:
            continue
        ver = (int(m.group(1)), int(m.group(2)))
        for dev in devs:
            if re.match(r"iPhone \d+$|iPhone \d+ Pro$|iPhone 1\d", dev["name"]):
                key = (ver, dev["name"] == "iPhone 17", dev["name"])
                if not best or key > best[0]:
                    best = (key, dev)
    step(f"device {best[1]['name']} iOS {best[0][0]}")
    return best[1]["udid"]


U = pick_device()
sh("xcrun", "simctl", "boot", U)
sh("xcrun", "simctl", "bootstatus", U, "-b", check=True, timeout=600)
time.sleep(5)
step("axe check: " + sh("axe", "list-simulators", timeout=120).stdout[:300].replace("\n", " / "))
# First Safari launch (any welcome screens) before the test starts.
sh("xcrun", "simctl", "launch", U, "com.apple.mobilesafari", timeout=120)
time.sleep(10)


def axe(*a, timeout=180):
    return sh("axe", *a, "--udid", U, timeout=timeout)


def tree():
    r = axe("describe-ui", timeout=300)
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"raw": r.stdout[:20000], "err": r.stderr[:2000]}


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


def text_of(e):
    return " ".join(str(e.get(k) or "") for k in ("AXLabel", "label", "AXValue", "value", "title", "AXUniqueId", "identifier"))


def kind(e):
    return " ".join(str(e.get(k) or "") for k in ("type", "role", "role_description", "AXRole"))


def center(e):
    f = e["frame"]
    if isinstance(f, dict):
        return f["x"] + f["width"] / 2, f["y"] + f["height"] / 2
    nums = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", str(f))]
    return nums[0] + nums[2] / 2, nums[1] + nums[3] / 2


def snap(name):
    global n
    n += 1
    base = os.path.join(OUT, f"{n:02d}_{name}")
    sh("xcrun", "simctl", "io", U, "screenshot", base + ".png", timeout=300)
    t = tree()
    json.dump(t, open(base + ".json", "w"), indent=1)
    els = flat(t)
    with open(base + ".txt", "w") as f:
        for e in els:
            f.write(f"{kind(e)[:30]:30} | {text_of(e).strip()[:120]}\n")
    return els


def find(els, pattern, kinds=None):
    for e in els:
        if re.search(pattern, text_of(e), re.I) and (not kinds or re.search(kinds, kind(e), re.I)):
            return e
    return None


def tap(e, why):
    x, y = center(e)
    step(f"tap {why} at {x:.0f},{y:.0f}")
    axe("tap", "-x", str(int(x)), "-y", str(int(y)))
    time.sleep(1.5)


def open_link(path, why):
    step(f"OPEN FROM OUTSIDE ({why}): {BASE}{path}")
    sh("xcrun", "simctl", "openurl", U, BASE + path, timeout=600)
    time.sleep(WAIT)


SIGNUP = r"Nama kamu|Your name|Baru di sini|New here|Dapatkan kartu|Get my card"


def verdict(els, where):
    fields = [e for e in els if re.search(r"TextField|text field", kind(e), re.I)]
    signup = bool(find(els, SIGNUP)) and len(fields) >= 1
    step(f"RESULT {where}: {'SIGN-UP PAGE' if signup else 'not the sign-up page (card?)'}")
    return signup


def sign_up(tag):
    els = snap(f"{tag}_stand_opened")
    fields = [e for e in els if re.search(r"TextField|text field", kind(e), re.I)]
    step(f"{tag}: {len(fields)} text fields on the stand page")
    if len(fields) < 2:
        step(f"{tag}: sign-up form not found, see screenshot")
        return False
    fields.sort(key=lambda e: center(e)[1])
    phone = "0819" + "".join(random.choice("0123456789") for _ in range(8))
    tap(fields[0], f"{tag} name field")
    axe("type", f"iPhone Test {tag}")
    els = snap(f"{tag}_name_typed")
    fields = sorted([e for e in els if re.search(r"TextField|text field", kind(e), re.I)], key=lambda e: center(e)[1])
    tap(fields[1], f"{tag} phone field")
    axe("type", phone)
    snap(f"{tag}_phone_typed")
    step(f"{tag}: submit sign-up (Return) with test number ending {phone[-4:]}")
    axe("key", "40")
    time.sleep(WAIT)
    els = snap(f"{tag}_after_signup")
    ok = not verdict(els, f"{tag} after sign-up")
    time.sleep(8)  # the card polls the server meanwhile (proves the card is saved in this tab)
    return ok


def go_private():
    els = snap("before_private")
    b = find(els, r"^\s*(Tabs|Show Tabs|Tab Overview|TabOverviewButton)\b", r"Button") or find(els, r"\bTabs\b", r"Button")
    if not b:
        step("tabs button not found")
        return False
    tap(b, "tabs button")
    els = snap("tab_overview")
    p = find(els, r"\bPrivate\b")
    if not p:
        step("Private not found in tab overview")
        return False
    tap(p, "Private")
    els = snap("private_group")
    plus = find(els, r"New Tab|New Private Tab|^\s*Add\b", r"Button")
    if plus:
        tap(plus, "new private tab")
        snap("private_new_tab")
    return True


TEST = os.environ.get("TEST", "flow")
WAIT = int(os.environ.get("WAIT", "12"))

if TEST == "cookie":
    # The same question without our heavy page: a tab opened from outside
    # Safari saves a cookie; does the NEXT tab opened from outside see it?
    for mode in MODES:
        step(f"===== COOKIE TEST, MODE {mode} =====")
        if mode == "private" and not go_private():
            step("could not switch to Private; skipping")
            continue
        val = mode + str(random.randint(100, 999))
        step(f"OPEN FROM OUTSIDE ({mode}, tab 1 saves cookie tapstik_test={val})")
        sh("xcrun", "simctl", "openurl", U, f"https://httpbin.org/cookies/set/tapstik_test/{val}", timeout=300)
        time.sleep(WAIT)
        els = snap(f"{mode}_tab1_saved")
        step(f"{mode} tab 1 shows its cookie: {bool(find(els, val))}")
        step(f"OPEN FROM OUTSIDE ({mode}, tab 2 reads cookies)")
        sh("xcrun", "simctl", "openurl", U, "https://httpbin.org/cookies", timeout=300)
        time.sleep(WAIT)
        els = snap(f"{mode}_tab2_reads")
        seen = bool(find(els, val))
        step(f"RESULT {mode}: tab 2 {'SEES' if seen else 'DOES NOT SEE'} the cookie tab 1 saved")
    step("done")
    raise SystemExit(0)

for mode in MODES:
    step(f"===== MODE {mode} =====")
    if mode == "private" and not go_private():
        step("could not switch to Private; skipping")
        continue
    open_link(f"/open/{SLUG}", f"{mode}: stand tap")
    if not sign_up(mode):
        step(f"{mode}: sign-up did not reach the card; stamp test still runs")
    open_link(f"/stamp/{SLUG}", f"{mode}: stamp tap")
    els = snap(f"{mode}_after_stamp")
    verdict(els, f"{mode} after STAMP")
    time.sleep(4)
    snap(f"{mode}_after_stamp_later")

step("done")
