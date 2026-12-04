#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-parse cached detail HTMLs into enriched SQLite columns and fix correction backfills."""
import json
import os
import sqlite3
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DATA_DIR, DB_PATH, DETAIL_DIR
from scripts.parse_detail import classify_project_type, extract_correction, extract_detail

DISPLAY_MAP = {
    "招标采购公告": "招标采购",
    "中标成交公告": "中标成交",
    "更正公告": "更正",
    "终止公告": "终止",
    "征求意见公告": "征求意见",
}

NEW_COLS = {
    "预算金额": "REAL",
    "中标金额": "REAL",
    "节资率": "REAL",
    "采购方式": "TEXT",
    "项目类型": "TEXT",
    "开标时间": "TEXT",
    "终止原因": "TEXT",
    "供应商地址": "TEXT",
    "特定资格要求": "TEXT",
    "是否接受联合体": "TEXT",
    "采购需求": "TEXT",
    "合同履行期限": "TEXT",
    "代理服务费": "TEXT",
    "团队人数": "INTEGER",
    "折合人工费": "REAL",
    "项目经理": "TEXT",
    "初审否决": "TEXT",
    "是否暗标": "INTEGER",
    "更正摘要": "TEXT",
}


def ensure_columns(conn: sqlite3.Connection):
    existing = {r[1] for r in conn.execute("PRAGMA table_info(notices)").fetchall()}
    for col, col_type in NEW_COLS.items():
        if col not in existing:
            conn.execute(f"ALTER TABLE notices ADD COLUMN {col} {col_type}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_code ON notices(项目编号)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_cat ON notices(category_display)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_date ON notices(发布时间)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_notices_buyer ON notices(招标人)")
    conn.execute(
        """CREATE VIEW IF NOT EXISTS v_project_lifecycle AS
           SELECT
             COALESCE(NULLIF(项目编号, ''), id) AS project_key,
             MAX(项目名称) AS project_name,
             MAX(招标人) AS buyer,
             MAX(CASE WHEN category_display='中标成交' THEN 中标人 END) AS winner,
             MAX(预算金额) AS budget_wan,
             MAX(CASE WHEN category_display='中标成交' THEN 金额 END) AS win_wan,
             MAX(节资率) AS savings_pct,
             COUNT(*) AS notice_count,
             MIN(发布时间) AS first_pub,
             MAX(发布时间) AS last_pub
           FROM notices
           GROUP BY project_key"""
    )
    conn.commit()


def import_missing_from_index(conn: sqlite3.Connection) -> int:
    idx_path = os.path.join(DATA_DIR, "notices_all.json")
    if not os.path.exists(idx_path):
        return 0
    items = json.load(open(idx_path, encoding="utf-8"))
    inserted = 0
    for it in items:
        uid = it.get("id")
        if not uid:
            continue
        cat = it.get("category", "")
        disp = DISPLAY_MAP.get(cat, it.get("category_display", cat))
        title = (it.get("title") or "").strip()
        pub = it.get("addtimeStr") or ""
        url = "https://www.zycg.gov.cn" + (it.get("pageurl") or "") + "?id=" + uid
        ptype = classify_project_type("", title)
        cur = conn.execute(
            """INSERT OR IGNORE INTO notices
               (id, category, category_display, 项目编号, 项目名称, 招标人, 中标人,
                金额, 金额类型, 金额说明, 招标日期, 发布时间, 原标题, url, 评委专家, 项目类型)
               VALUES (?, ?, ?, '', ?, '', '', NULL, '', '-', ?, ?, ?, ?, '[]', ?)""",
            (uid, cat, disp, title[:100], pub[:10], pub, title, url, ptype),
        )
        inserted += cur.rowcount
    conn.commit()
    return inserted


def main():
    if not os.path.exists(DB_PATH):
        print(f"DB not found: {DB_PATH}")
        return 1

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    ensure_columns(conn)
    newly_imported = import_missing_from_index(conn)
    if newly_imported:
        print(f"Imported {newly_imported} missing notices from notices_all.json (including 征求意见公告)")

    rows = conn.execute("SELECT * FROM notices").fetchall()
    has_cache = os.path.isdir(DETAIL_DIR)
    print(f"Loaded {len(rows)} rows from DB. DETAIL_DIR={DETAIL_DIR} (exists={has_cache})")

    reparsed = 0
    corr_by_code = {}
    corr_by_name = {}

    for row in rows:
        uid = row["id"]
        cat = row["category"]
        pno = row["项目编号"] or ""
        pname = row["项目名称"] or ""

        fp = os.path.join(DETAIL_DIR, f"{uid}.html") if has_cache else ""
        if fp and os.path.exists(fp) and os.path.getsize(fp) > 2000:
            raw_html = open(fp, encoding="utf-8", errors="ignore").read()
            d = extract_detail(raw_html, cat)
            reparsed += 1

            pno = d["项目编号"] or pno
            pname = d["项目名称"] or pname
            buyer = d["采购人"] or row["招标人"] or ""
            if buyer.startswith("zycgr") or buyer.isdigit():
                buyer = ""
            winner = d["中标人"] or row["中标人"] or ""
            amt = d["金额"]
            amt_type = d["金额类型"]
            amt_desc = d["金额说明"] or "-"
            budget = d["预算金额"]
            win_amt = d["中标金额"]
            experts = d["评委专家"] or []

            if cat == "更正公告":
                cw, ca = extract_correction(raw_html)
                if cw:
                    winner = cw
                if ca is not None:
                    amt = ca
                    win_amt = ca
                    amt_desc = "（更正后）"
                if winner or ca is not None:
                    if pno:
                        corr_by_code[pno] = (winner, ca)
                    if pname:
                        corr_by_name[pname] = (winner, ca)

            savings = None
            if budget and win_amt and budget > 0 and win_amt <= budget * 1.5:
                savings = round((budget - win_amt) / budget * 100, 2)

            ptype = classify_project_type(pno, pname)
            conn.execute(
                """UPDATE notices SET
                    项目编号=?, 项目名称=?, 招标人=?, 中标人=?,
                    金额=?, 金额类型=?, 金额说明=?, 评委专家=?,
                    预算金额=?, 中标金额=?, 节资率=?, 采购方式=?,
                    项目类型=?, 开标时间=?, 终止原因=?, 供应商地址=?,
                    特定资格要求=?, 是否接受联合体=?, 采购需求=?, 合同履行期限=?,
                    代理服务费=?, 团队人数=?, 折合人工费=?, 项目经理=?,
                    初审否决=?, 是否暗标=?, 更正摘要=?
                   WHERE id=?""",
                (
                    pno, pname, buyer, winner,
                    amt, amt_type, amt_desc, json.dumps(experts, ensure_ascii=False),
                    budget, win_amt, savings, d["采购方式"],
                    ptype, d["开标时间"], d["终止原因"], d["供应商地址"],
                    d["特定资格要求"], d["是否接受联合体"], d["采购需求"], d["合同履行期限"],
                    d["代理服务费"], d["团队人数"], d["折合人工费"], d["项目经理"],
                    json.dumps(d["初审否决"], ensure_ascii=False), d["是否暗标"], d["更正摘要"],
                    uid,
                ),
            )
        else:
            ptype = classify_project_type(pno, pname)
            conn.execute("UPDATE notices SET 项目类型=? WHERE id=?", (ptype, uid))

    conn.commit()

    # Backfill corrections to 中标成交公告 (prefer 项目编号, fallback 项目名称)
    backfilled = 0
    for code, (cw, ca) in corr_by_code.items():
        if cw:
            cur = conn.execute(
                "UPDATE notices SET 中标人=? WHERE category='中标成交公告' AND 项目编号=?",
                (cw, code),
            )
            backfilled += cur.rowcount
        if ca is not None:
            cur = conn.execute(
                "UPDATE notices SET 金额=?, 中标金额=?, 金额说明='（更正后）' WHERE category='中标成交公告' AND 项目编号=?",
                (ca, ca, code),
            )
            backfilled += cur.rowcount

    for name, (cw, ca) in corr_by_name.items():
        if cw:
            cur = conn.execute(
                "UPDATE notices SET 中标人=? WHERE category='中标成交公告' AND 项目名称=? AND (中标人 IS NULL OR 中标人='')",
                (cw, name),
            )
            backfilled += cur.rowcount
    conn.commit()

    tiny = conn.execute("SELECT COUNT(*) FROM notices WHERE 金额 IS NOT NULL AND 金额 < 1").fetchone()[0]
    with_savings = conn.execute("SELECT COUNT(*) FROM notices WHERE 节资率 IS NOT NULL").fetchone()[0]
    with_open_dt = conn.execute("SELECT COUNT(*) FROM notices WHERE 开标时间 IS NOT NULL AND 开标时间 != ''").fetchone()[0]
    with_reason = conn.execute("SELECT COUNT(*) FROM notices WHERE 终止原因 IS NOT NULL AND 终止原因 != ''").fetchone()[0]
    conn.close()

    print(f"Reparsed HTMLs: {reparsed}, Correction backfills: {backfilled}")
    print(f"Tiny amounts (<1万): {tiny}, Savings rate rows: {with_savings}, Open-bid time rows: {with_open_dt}, Termination reasons: {with_reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
