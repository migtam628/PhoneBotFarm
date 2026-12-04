# ~/pf/run_all.py : run a job on all phones in parallel (guide 10.1)
# This neutral example wakes each phone, opens Settings, saves a screenshot
# and returns to the home screen. Replace job() with your own workload.
# Run it with: pf-run
import csv, os, time
from concurrent.futures import ThreadPoolExecutor
import uiautomator2 as u2

PHONES = list(csv.DictReader(open(os.path.expanduser("~/pf/phones.csv"))))
# The dashboard passes the phones you picked in PF_SERIALS (comma-separated).
ONLY = [s for s in os.environ.get("PF_SERIALS", "").split(",") if s]
if ONLY:
    PHONES = [p for p in PHONES if p["serial"] in ONLY]
os.makedirs("shots", exist_ok=True)

def job(p):
    d = u2.connect(p["serial"])
    d.screen_on()
    d.app_start("com.android.settings")
    time.sleep(2)
    d.screenshot(f"shots/{p['label']}.png")
    d.app_stop("com.android.settings")
    d.press("home")
    return p["label"], "ok"

def safe(p):
    try:
        return job(p)
    except Exception as e:            # one bad phone must not stop the rest
        return p["label"], f"FAILED: {e}"

if not PHONES:
    raise SystemExit("No phones to run on. Run pf-map first, or pick phones in the dashboard.")

with ThreadPoolExecutor(max_workers=len(PHONES)) as pool:
    for label, result in pool.map(safe, PHONES):
        print(label, result)
