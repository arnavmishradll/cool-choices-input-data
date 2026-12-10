"""Get the SOLWEIG input data for one city with one command.

    python get_city_data.py atlanta --test        2 x 2 km test area (about 20-40 minutes): try this first
    python get_city_data.py atlanta               the whole city (hours to a day; 50-200 GB of disk)
    python get_city_data.py atlanta --estimate    only print the grid size and lidar download size
    python get_city_data.py --list                cities you can choose

Options
    --ee-project ID   your Google Cloud project for Earth Engine (README step 3). Remembered after the first run.
    --output DIR      where city folders go (default: pipeline/output). Remembered after the first run.
                      A whole city needs a lot of space: an external drive is fine.
    --workers N       parallel downloads (default 16; use 4-8 on a slow connection)

What it does (each step is explained in docs/HOW_IT_WORKS.md):
    1. build            DEM, building footprints, lidar, DSM, 1 m land cover, Meta canopy
    2. extra buildings  add buildings Overture is missing (Microsoft footprints)
    3. flat footprints  give a height to footprints the lidar shows as flat (built after the flight)
    4. lidar canopy     tree heights from lidar, cleaned with NAIP NDVI
    5. roofs under trees  (only cities that need it, e.g. Atlanta)
    6. Dynamic World    update the land cover to 2024-25
    7. finish           QGIS overviews and styles, preview picture, FILES.txt

You can stop it at any time (Ctrl+C, closing the laptop, losing Wi-Fi). Run the same command again and it
continues where it stopped: finished steps are skipped and downloads resume.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS_DIR = os.path.join(HERE, "steps")
SETTINGS = os.path.join(HERE, "my_settings.json")  # your Earth Engine project and output folder (not in git)
RETRIES, WAIT_S = 10, 120  # a failed step is retried this often, after this many seconds (network problems)


def load_settings():
    return json.load(open(SETTINGS)) if os.path.exists(SETTINGS) else {}


def keep_awake(on):
    """Ask Windows not to go to sleep while this runs (closing the lid still sleeps; the run then resumes)."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))


def check_setup(ee_project):
    """Fail in seconds, not hours, if something is missing."""
    if sys.version_info < (3, 11):
        sys.exit(f"Python 3.11 or newer is needed (this is {sys.version.split()[0]}). See README step 1.")
    missing = []
    for mod in ("numpy", "scipy", "rasterio", "laspy", "lazrs", "shapely", "pyproj", "duckdb", "requests",
                "matplotlib", "ee"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        sys.exit(f"Missing Python packages: {', '.join(missing)}.\n"
                 "Run this with the project's Python:  .venv\\Scripts\\python get_city_data.py ...   (Mac: .venv/bin/python)\n"
                 "If that's what you did, install the packages:  .venv\\Scripts\\python -m pip install -r requirements.txt")
    if not ee_project:
        sys.exit("No Earth Engine project given. Run once with --ee-project YOUR-PROJECT-ID (README step 3).")
    import ee
    try:
        ee.Initialize(project=ee_project)
        ee.Number(1).getInfo()
    except Exception as e:
        sys.exit(f"Earth Engine is not working with project '{ee_project}':\n  {e}\n"
                 "Run  .venv\\Scripts\\earthengine authenticate  and check the project is registered for Earth "
                 "Engine (README step 3; docs/TROUBLESHOOTING.md, 'Earth Engine').")


def run_step(city, name, args, log_path):
    """Run one step as its own process, retrying on failure. Returns when it succeeds."""
    cmd = [sys.executable, "-u", *args]
    for attempt in range(1, RETRIES + 1):
        with open(log_path, "a", encoding="utf-8") as log:
            def say(msg):
                line = f"##### {datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
                print(line, flush=True)
                log.write(line + "\n")
            say(f"{city}: {name}" + (f" (attempt {attempt})" if attempt > 1 else ""))
            p = subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace", bufsize=1,
                                 env={**os.environ, "PYTHONUTF8": "1"})
            for line in p.stdout:
                print(line, end="", flush=True)
                log.write(line); log.flush()
            code = p.wait()
            if code == 0:
                return
            if attempt == RETRIES:
                say(f"{name} failed {RETRIES} times. The error is just above and in {log_path}. "
                    "See docs/TROUBLESHOOTING.md; run the same command again to continue.")
                sys.exit(1)
            say(f"{name} stopped (exit code {code}); trying again in {WAIT_S // 60} min. Progress is kept.")
        time.sleep(WAIT_S)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city", nargs="?", help="city name, e.g. atlanta (see --list)")
    ap.add_argument("--test", action="store_true", help="only a 2 x 2 km test area around the city center")
    ap.add_argument("--ee-project", help="Google Cloud project registered for Earth Engine")
    ap.add_argument("--output", help="folder for the city folders (default pipeline/output)")
    ap.add_argument("--workers", type=int, default=16, help="parallel downloads (default 16)")
    ap.add_argument("--estimate", action="store_true", help="only print the grid size and lidar download size")
    ap.add_argument("--list", action="store_true", help="list the cities you can choose")
    a = ap.parse_args()

    settings = load_settings()
    if a.ee_project:
        settings["ee_project"] = a.ee_project
    if a.output:
        settings["output"] = os.path.abspath(a.output)
    output = settings.get("output") or os.path.join(HERE, "output")
    os.environ["SOLWEIG_OUTPUT"] = output  # every step reads this
    sys.path.insert(0, HERE)
    from cities import ALIASES, CITIES

    if a.list or not a.city:
        print("Cities (add one with docs/ADD_A_CITY.md):")
        for c, cfg in CITIES.items():
            if not cfg.get("test_of"):
                print(f"  {c:15s} {cfg['boundary']}")
        print("\nExample:  python get_city_data.py atlanta --test")
        return
    city = ALIASES.get(a.city.lower(), a.city.lower())
    if city not in CITIES or CITIES[city].get("test_of"):
        sys.exit(f"Unknown city '{a.city}'. Choose one of: {', '.join(c for c in CITIES if not c.endswith('_test'))}")
    if a.test:
        city = f"{city}_test"

    build = os.path.join(STEPS_DIR, "build_solweig_inputs.py")
    if a.estimate:
        subprocess.call([sys.executable, "-u", build, city, "--estimate", "--workers", str(a.workers)], cwd=HERE)
        return

    check_setup(settings.get("ee_project"))
    os.makedirs(output, exist_ok=True)
    with open(SETTINGS, "w") as f:
        json.dump(settings, f, indent=2)

    d = os.path.join(output, city)
    progress = os.path.join(d, "progress")
    os.makedirs(progress, exist_ok=True)
    log_path = os.path.join(d, "log.txt")
    w = ["--workers", str(a.workers)]
    steps = [
        ("1 build", [build, city, "--steps", "dem,buildings,lidar,dsm,landcover,canopy", *w]),
        ("2 extra buildings", [os.path.join(STEPS_DIR, "extra_buildings.py"), city]),
        ("3 flat footprints", [os.path.join(STEPS_DIR, "fix_flat_footprints.py"), city]),
        ("4 lidar canopy", [build, city, "--steps", "canopylidar", *w]),
    ]
    if CITIES[city].get("roofs_under_canopy"):
        steps.append(("5 roofs under trees", [os.path.join(STEPS_DIR, "roofs_under_canopy.py"), city,
                                              f"--workers={min(a.workers, 12)}"]))
    steps += [
        ("6 Dynamic World", [os.path.join(STEPS_DIR, "dynamic_world.py"), city,
                             "--ee-project", settings["ee_project"]]),
        ("7 finish", [os.path.join(STEPS_DIR, "finish.py"), city]),
    ]

    print(f"Output folder: {d}\nLog: {log_path}\n")
    keep_awake(True)
    t0 = time.time()
    try:
        for name, args in steps:
            marker = os.path.join(progress, name.replace(" ", "_") + ".done")
            if os.path.exists(marker):
                print(f"##### {city}: {name} already done, skipping")
                continue
            run_step(city, name, args, log_path)
            with open(marker, "w") as f:
                f.write(datetime.now().isoformat())
    finally:
        keep_awake(False)
    h, m = divmod(int(time.time() - t0) // 60, 60)
    print(f"\nDone in {h} h {m} min. {city} is ready in {d}\n"
          f"Open {city}_preview.png first, then read FILES.txt for which files to give SOLWEIG.")


if __name__ == "__main__":
    main()
