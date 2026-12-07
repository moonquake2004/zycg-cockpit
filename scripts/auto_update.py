#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Daily ZYCG pipeline: collect list -> download missing details -> enrich DB -> build cockpit -> optional sync."""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DATA_DIR, DETAIL_DIR, OUT_DIR, ensure_dirs

LOG_FILE = os.path.join(DATA_DIR, "auto_update.log")
PY = sys.executable


def log(msg: str):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_step(cmd: list, env=None, timeout=600) -> bool:
    log(f"RUN: {' '.join(cmd)}")
    try:
        r = subprocess.run(cmd, cwd=ROOT_DIR, env=env, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            log(f"ERR ({r.returncode}): {r.stderr[-400:]}")
            return False
        if r.stdout:
            log(f"OK: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''}")
        return True
    except Exception as e:
        log(f"EXC: {e}")
        return False


def download_missing_details():
    idx_path = os.path.join(DATA_DIR, "notices_all.json")
    if not os.path.exists(idx_path):
        return
    os.makedirs(DETAIL_DIR, exist_ok=True)
    items = json.load(open(idx_path, encoding="utf-8"))
    todo = [
        it for it in items
        if not (os.path.exists(os.path.join(DETAIL_DIR, f"{it['id']}.html"))
                and os.path.getsize(os.path.join(DETAIL_DIR, f"{it['id']}.html")) > 2000)
    ]
    # Prioritize newest notices first, and core 4 categories ahead of 征求意见公告
    todo.sort(
        key=lambda it: (
            0 if it.get("category") != "征求意见公告" else 1,
            it.get("addtimeStr") or "",
        ),
        reverse=False,
    )
    # Sort newest date descending within each priority tier
    todo.sort(key=lambda it: it.get("addtimeStr") or "", reverse=True)
    todo.sort(key=lambda it: 0 if it.get("category") != "征求意见公告" else 1)

    log(f"Details missing: {len(todo)}")
    if not todo:
        return
    # Use curl for speed & system cert compatibility
    cookie = "/tmp/zycg_auto_cookie.txt"
    ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
    subprocess.run(["curl", "-s", "-c", cookie, "-A", ua, "https://www.zycg.gov.cn/freecms/site/zygjjgzfcgzx/ddwtxm/index.html?choosedli=1", "-o", "/dev/null"], check=False)
    ok = 0
    for i, it in enumerate(todo, 1):
        fp = os.path.join(DETAIL_DIR, f"{it['id']}.html")
        url = f"https://www.zycg.gov.cn{it['pageurl']}?id={it['id']}"
        for attempt in range(2):
            subprocess.run(["curl", "-s", "-b", cookie, "-A", ua, "--max-time", "20", url, "-o", fp], check=False)
            if os.path.exists(fp) and os.path.getsize(fp) > 2000:
                ok += 1
                break
            time.sleep(2)
            subprocess.run(["curl", "-s", "-c", cookie, "-A", ua, "https://www.zycg.gov.cn/freecms/site/zygjjgzfcgzx/ddwtxm/index.html?choosedli=1", "-o", "/dev/null"], check=False)
        if i % 30 == 0:
            subprocess.run(["curl", "-s", "-c", cookie, "-A", ua, "https://www.zycg.gov.cn/freecms/site/zygjjgzfcgzx/ddwtxm/index.html?choosedli=1", "-o", "/dev/null"], check=False)
        time.sleep(0.4)
    log(f"Details downloaded: {ok}/{len(todo)}")


def main():
    ensure_dirs()
    log("=== Daily ZYCG auto-update started ===")
    env = os.environ.copy()
    # Weekly full scan on Sundays (weekday == 6)
    if datetime.now().weekday() == 6:
        env["ZYCG_FULL"] = "1"

    if not run_step([PY, "scripts/collect_playwright.py"], env=env, timeout=600):
        log("Collection failed, aborting update.")
        return 1

    download_missing_details()

    if not run_step([PY, "scripts/enrich_db.py"], env=env, timeout=300):
        return 1
    if not run_step([PY, "scripts/generate_dashboard.py"], env=env, timeout=120):
        return 1

    src = os.path.join(OUT_DIR, "zycg_cockpit.html")
    dst = os.path.join(ROOT_DIR, "docs", "index.html")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    log(f"Copied cockpit to {dst}")

    if os.environ.get("ZYCG_AUTO_SYNC") == "1":
        run_step(["git", "add", "data/notices_all.json", "data/zycg.db", "outputs/zycg_cockpit.html", "docs/index.html"])
        subprocess.run(["git", "commit", "-m", f"chore: daily auto-update {datetime.now().strftime('%Y-%m-%d')}"], cwd=ROOT_DIR, check=False)
        run_step(["git", "push"], timeout=120)
        run_step(["gcloud", "compute", "scp", dst, "instance-20261129-140558:/tmp/index.html", "--zone=us-west1-b"], timeout=120)
        run_step(["gcloud", "compute", "ssh", "instance-20261129-140558", "--zone=us-west1-b", "--command=sudo mv /tmp/index.html /var/www/html/index.html && sudo chmod 644 /var/www/html/index.html"], timeout=60)

    log("=== Daily ZYCG auto-update finished ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
