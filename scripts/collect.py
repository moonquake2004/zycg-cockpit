#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unrestricted ZYCG notice collector (v2).

Removes the 60-page cap from v1 by iterating until `pages_needed = ceil(total / 12)`.
Supports incremental stop when hitting known IDs in SQLite, or full scan via ZYCG_FULL=1.
"""
import json
import math
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from http.cookiejar import CookieJar

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DATA_DIR, DB_PATH, DETAIL_DIR, ensure_dirs

BASE = "https://www.zycg.gov.cn"
SITE = "6f5243ee-d4d9-4b69-abbd-1e40576ccd7d"
CHAN = "d0e7c5f4-b93e-4478-b7fe-61110bb47fd5"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

CATEGORIES = [
    ("zhaobiao", "1", "招标采购公告"),
    ("zhongbiao", "2", "中标成交公告"),
    ("gengzheng", "31,32,3", "更正公告"),
    ("zhongzhi", "61", "终止公告"),
    ("zhengqiu", "57", "征求意见公告"),
]


def make_opener():
    cj = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [
        ("User-Agent", UA),
        ("Referer", f"{BASE}/freecms/site/zygjjgzfcgzx/ddwtxm/index.html"),
    ]
    return opener


def refresh_cookie(opener):
    req = urllib.request.Request(f"{BASE}/freecms/site/zygjjgzfcgzx/ddwtxm/index.html?choosedli=1")
    with opener.open(req, timeout=20) as resp:
        resp.read()


def fetch_page(opener, notice_type: str, page: int, start_str: str, end_str: str):
    params = urllib.parse.urlencode({
        "siteId": SITE,
        "channel": CHAN,
        "currPage": page,
        "pageSize": 12,
        "noticeType": notice_type,
        "implementWay": 1,
        "operationStartTime": start_str,
        "operationEndTime": end_str,
        "title": "",
    })
    url = f"{BASE}/freecms/rest/v1/notice/selectInfoMore.do?{params}"
    for retry in range(4):
        try:
            req = urllib.request.Request(url, headers={"X-Requested-With": "XMLHttpRequest"})
            with opener.open(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if str(data.get("code")) == "200":
                return data
        except Exception as e:
            print(f"  page {page} retry {retry + 1} err: {e}")
        time.sleep(6)
        try:
            refresh_cookie(opener)
        except Exception:
            pass
    return None


def main():
    ensure_dirs()
    full = os.environ.get("ZYCG_FULL") == "1"
    start_str = os.environ.get("ZYCG_START", "2026-01-01 00:00:00")
    end_str = os.environ.get("ZYCG_END", (date.today() + timedelta(days=1)).strftime("%Y-%m-%d 00:00:00"))

    known = set()
    if not full and os.path.exists(DB_PATH):
        con = sqlite3.connect(DB_PATH)
        known = {r[0] for r in con.execute("SELECT id FROM notices").fetchall()}
        con.close()

    opener = make_opener()
    refresh_cookie(opener)

    all_items = {}
    for key, ntype, cname in CATEGORIES:
        print(f">>> Collecting {cname} (known={len(known)}, full={full})")
        page = 1
        while True:
            if page > 1 and (page - 1) % 6 == 0:
                refresh_cookie(opener)
                time.sleep(2.5)
            res = fetch_page(opener, ntype, page, start_str, end_str)
            if not res:
                print(f"  {cname} page {page} failed, stopping category.")
                break
            rows = res.get("data") or []
            total = int(res.get("total") or 0)
            for it in rows:
                it["category"] = cname
                all_items[it["id"]] = it
            print(f"  {key} p{page}/{max(1, math.ceil(total / 12))}: {len(rows)} items")
            if known and any(it.get("id") in known for it in rows):
                print("  Hit known ID boundary, stopping category.")
                break
            if len(rows) < 12 or page >= math.ceil(total / 12):
                break
            page += 1
            time.sleep(1.2)

    if all_items:
        out_path = os.path.join(DATA_DIR, "notices_all.json")
        existing = {}
        if os.path.exists(out_path):
            for it in json.load(open(out_path, encoding="utf-8")):
                existing[it["id"]] = it
        existing.update(all_items)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(list(existing.values()), f, ensure_ascii=False, indent=2)
        print(f"Saved {len(existing)} total notices to {out_path}")

    # Download missing details (including 征求意见公告!)
    idx_items = json.load(open(os.path.join(DATA_DIR, "notices_all.json"), encoding="utf-8"))
    todo = [
        it for it in idx_items
        if not (os.path.exists(os.path.join(DETAIL_DIR, f"{it['id']}.html"))
                and os.path.getsize(os.path.join(DETAIL_DIR, f"{it['id']}.html")) > 2000)
    ]
    print(f"Details missing: {len(todo)}")
    for i, it in enumerate(todo, 1):
        fp = os.path.join(DETAIL_DIR, f"{it['id']}.html")
        url = f"{BASE}{it['pageurl']}?id={it['id']}"
        try:
            with opener.open(url, timeout=20) as resp:
                html = resp.read()
            if len(html) > 2000:
                with open(fp, "wb") as f:
                    f.write(html)
        except Exception:
            pass
        if i % 30 == 0:
            refresh_cookie(opener)
            time.sleep(2)
        else:
            time.sleep(0.6)


if __name__ == "__main__":
    main()
