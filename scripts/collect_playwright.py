#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Playwright-based ZYCG list collector (no 60-page cap, supports ZYCG_START / ZYCG_END)."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, timedelta

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DATA_DIR, DB_PATH, PAGES_DIR, ensure_dirs

SITE = "6f5243ee-d4d9-4b69-abbd-1e40576ccd7d"
CHAN = "d0e7c5f4-b93e-4478-b7fe-61110bb47fd5"
PAGE_URL = "https://www.zycg.gov.cn/freecms/site/zygjjgzfcgzx/cggg/index.html"
CATEGORIES = [
    ("zhaobiao", "1", "招标采购公告"),
    ("zhongbiao", "2", "中标成交公告"),
    ("gengzheng", "31,32,3", "更正公告"),
    ("zhongzhi", "61", "终止公告"),
    ("zhengqiu", "57", "征求意见公告"),
]


def _find_node():
    base = "/Users/waterfly/.workbuddy/binaries/node/versions"
    if os.path.isdir(base):
        for name in sorted(os.listdir(base), reverse=True):
            p = os.path.join(base, name, "bin", "node")
            if os.path.exists(p):
                return p
    return shutil.which("node")


def main():
    ensure_dirs()
    start = os.environ.get("ZYCG_START", "2026-01-01+00:00:00").replace(" ", "+")
    default_end = (date.today() + timedelta(days=1)).strftime("%Y-%m-%d+00:00:00")
    end = os.environ.get("ZYCG_END", default_end).replace(" ", "+")
    full = os.environ.get("ZYCG_FULL") == "1"

    known = set()
    if not full and os.path.exists(DB_PATH):
        con = sqlite3.connect(DB_PATH)
        known = {r[0] for r in con.execute("SELECT id FROM notices").fetchall()}
        con.close()

    js_tpl = """const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-core');

async function fetchPage(page, noticeType, pageNum) {
  const url = `/freecms/rest/v1/notice/selectInfoMore.do?siteId=__SITE__&channel=__CHAN__&currPage=${pageNum}&pageSize=12&noticeType=${noticeType}&implementWay=1&operationStartTime=__START__&operationEndTime=__END__&title=`;
  for (let retry = 0; retry < 4; retry++) {
    try {
      const resp = await page.evaluate(async (u) => {
        const r = await fetch(u);
        return { status: r.status, text: await r.text() };
      }, url);
      const data = JSON.parse(resp.text);
      if (data.code === '200') return data;
    } catch (e) {}
    await page.waitForTimeout(6000);
  }
  return null;
}

(async () => {
  const cats = __CATS__;
  const knownIds = new Set(__KNOWN__);
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const context = await browser.newContext({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36' });
  const page = await context.newPage();
  await page.goto('__PAGE_URL__', { waitUntil: 'networkidle', timeout: 30000 });
  await page.waitForTimeout(2000);

  const collected = {};
  for (const [catKey, noticeType, catName] of cats) {
    let pageNum = 1;
    while (true) {
      if (pageNum > 1 && (pageNum - 1) % 6 === 0) await page.waitForTimeout(2500);
      const data = await fetchPage(page, noticeType, pageNum);
      if (!data) { console.log(catKey, 'failed at page', pageNum); break; }
      const rows = data.data || [];
      const total = data.total || 0;
      console.log(`${catKey} p${pageNum}/${Math.max(1, Math.ceil(total / 12))}: ${rows.length} (total=${total})`);
      for (const it of rows) {
        it.category = catName;
        collected[it.id] = it;
      }
      if (knownIds.size > 0 && rows.some(it => knownIds.has(it.id))) break;
      if (rows.length < 12 || pageNum >= Math.ceil(total / 12)) break;
      pageNum++;
      await page.waitForTimeout(1200);
    }
  }
  await browser.close();
  fs.writeFileSync('__OUT_JSON__', JSON.stringify(Object.values(collected), null, 2), 'utf-8');
  console.log('Total collected:', Object.keys(collected).length);
})();
"""
    out_json = os.path.join(DATA_DIR, "notices_range_fetch.json")
    js_code = (
        js_tpl.replace("__SITE__", SITE)
        .replace("__CHAN__", CHAN)
        .replace("__START__", start)
        .replace("__END__", end)
        .replace("__PAGE_URL__", PAGE_URL)
        .replace("__CATS__", json.dumps(CATEGORIES))
        .replace("__KNOWN__", json.dumps(sorted(known)) if known else "[]")
        .replace("__OUT_JSON__", out_json)
    )
    js_file = os.path.join(tempfile.gettempdir(), "zycg_v2_pw.js")
    with open(js_file, "w", encoding="utf-8") as f:
        f.write(js_code)

    node_bin = _find_node()
    node_path = "/Users/waterfly/.workbuddy/binaries/node/workspace/node_modules"
    env = {**os.environ, "NODE_PATH": node_path}
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env.pop(k, None)

    res = subprocess.run([node_bin, js_file], env=env, capture_output=True, text=True, timeout=600)
    print(res.stdout)
    if res.stderr:
        print("STDERR:", res.stderr[-500:])
    if not os.path.exists(out_json):
        return 1

    fetched = json.load(open(out_json, encoding="utf-8"))
    all_path = os.path.join(DATA_DIR, "notices_all.json")
    merged = {}
    if os.path.exists(all_path):
        for it in json.load(open(all_path, encoding="utf-8")):
            merged[it["id"]] = it
    before = len(merged)
    for it in fetched:
        merged[it["id"]] = it
    with open(all_path, "w", encoding="utf-8") as f:
        json.dump(list(merged.values()), f, ensure_ascii=False, indent=2)
    print(f"Merged into notices_all.json: {before} -> {len(merged)} (+{len(merged) - before})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
