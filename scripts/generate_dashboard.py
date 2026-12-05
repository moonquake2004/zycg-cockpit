#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate ZYCG v2 Procurement Intelligence Cockpit (self-contained HTML)."""
import json
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from config import DB_PATH, OUT_DIR, VENDOR_DIR, WEB_DIR, ensure_dirs

CATS = ["招标采购", "中标成交", "更正", "终止", "征求意见"]
FIELDS = [
    "id", "category", "category_display", "项目编号", "项目名称", "招标人", "中标人",
    "金额", "金额类型", "金额说明", "预算金额", "中标金额", "节资率", "采购方式",
    "项目类型", "开标时间", "终止原因", "供应商地址", "招标日期", "发布时间",
    "原标题", "url", "评委专家",
    "特定资格要求", "是否接受联合体", "采购需求", "合同履行期限", "代理服务费",
    "团队人数", "折合人工费", "项目经理", "初审否决", "是否暗标", "更正摘要",
]

_IT_STRONG = [
    "信息化", "信息系统", "软件", "服务器", "数字", "云计算", "大数据", "人工智能",
    "机房", "数据库", "区块链", "物联网", "智慧", "系统集成", "电子化", "网络安全",
    "云服务", "算力", "容灾", "云平台", "操作系统", "可视化", "数据中心", "业务系统",
    "管理平台", "应用系统", "服务平台", "GIS", "安全设备", "管理系统", "监管", "监控",
    "运维", "协同", "办公", "业务平台",
]
_IT_MID = ["平台", "网络", "智能", "存储", "芯片", "硬件", "终端", "5G", "无线", "接入", "设备", "数据", "信息", "通信"]
_IT_EXCLUDE = [
    "学院楼", "宿舍楼", "体育馆", "创新港", "大厦", "工程楼", "楼项目", "楼工程", "楼建设",
    "组团", "园区", "游泳馆", "加固", "整治", "装修", "改造", "翻修", "修缮", "食堂", "公寓",
    "综合楼", "实验楼", "教学楼", "办公楼", "宿舍", "车库", "锅炉房", "锅炉", "供暖",
    "供水", "配电室", "运维车辆", "家具", "基地建设", "物业", "保安", "保洁",
]


def is_it(r: dict) -> bool:
    name = r.get("项目名称") or ""
    # Fix v1 bug: check exclusions BEFORE strong keywords so building/facility projects aren't misclassified
    if any(k in name for k in _IT_EXCLUDE):
        return False
    if any(k in name for k in _IT_STRONG):
        return True
    return sum(1 for k in _IT_MID if k in name) >= 3


def _get_experts(r: dict):
    v = r.get("评委专家")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            return []
    return v or []


def _rdate(r: dict) -> str:
    return (r.get("发布时间") or r.get("招标日期") or "")[:10]


def load_records():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(f"SELECT {', '.join(FIELDS)} FROM notices ORDER BY 发布时间 DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def inline_g2(html: str) -> str:
    p = os.path.join(VENDOR_DIR, "g2.min.js")
    tag = '<script src="https://unpkg.com/@antv/g2@5/dist/g2.min.js"></script>'
    if not os.path.exists(p):
        return html
    js = open(p, encoding="utf-8").read().replace("</script", "<\\/script")
    return html.replace(tag, f"<script>{js}</script>")


def build_payload(records):
    by_cat = defaultdict(list)
    for r in records:
        by_cat[r["category_display"]].append(r)

    # Category KPIs
    kpi = {}
    for c in CATS:
        items = by_cat[c]
        amts = [r["金额"] for r in items if r["金额"] is not None]
        kpi[c] = {
            "count": len(items),
            "amount_total": round(sum(amts), 2) if amts else 0,
            "amount_avg": round(sum(amts) / len(amts), 2) if amts else 0,
            "amount_max": round(max(amts), 2) if amts else 0,
            "has_amount": len(amts),
        }

    # Deduplicated winning amount (fixes v1 double-counting across 招标+中标)
    zb_amts = [r["金额"] for r in by_cat["中标成交"] if r.get("金额") is not None]
    winning_total = round(sum(zb_amts), 2)

    savings_vals = [r["节资率"] for r in by_cat["中标成交"] if r.get("节资率") is not None and 0 <= r["节资率"] <= 80]
    avg_savings = round(sum(savings_vals) / len(savings_vals), 2) if savings_vals else 0.0

    # Unique projects by 项目编号
    proj_map = defaultdict(list)
    for r in records:
        key = (r.get("项目编号") or "").strip() or r["id"]
        proj_map[key].append(r)

    lifecycles = []
    for code, items in proj_map.items():
        items_sorted = sorted(items, key=lambda x: x.get("发布时间") or "")
        cats_present = {x["category_display"] for x in items_sorted}
        if "终止" in cats_present:
            status = "已终止"
        elif "中标成交" in cats_present:
            status = "已中标"
        elif "更正" in cats_present:
            status = "已更正"
        else:
            status = "招标中"

        latest = items_sorted[-1]
        zb_item = next((x for x in reversed(items_sorted) if x["category_display"] == "中标成交"), None)
        bid_item = next((x for x in items_sorted if x["category_display"] == "招标采购"), None)
        budget = (zb_item and zb_item.get("预算金额")) or (bid_item and bid_item.get("金额"))
        win_amt = zb_item.get("金额") if zb_item else None
        sav = zb_item.get("节资率") if zb_item else None

        lifecycles.append({
            "code": code if code != latest["id"] else "—",
            "name": latest.get("项目名称") or "",
            "buyer": latest.get("招标人") or "—",
            "winner": (zb_item.get("中标人") if zb_item else "") or "—",
            "ptype": latest.get("项目类型") or "其他",
            "status": status,
            "budget": budget,
            "win_amt": win_amt,
            "savings": sav,
            "latest_date": _rdate(latest),
            "events": [
                {
                    "cat": x["category_display"],
                    "date": _rdate(x),
                    "amt": x.get("金额"),
                    "winner": x.get("中标人") or "",
                    "reason": x.get("终止原因") or "",
                    "open_dt": x.get("开标时间") or "",
                    "url": x.get("url") or "",
                }
                for x in items_sorted
            ],
        })
    lifecycles.sort(key=lambda x: x["latest_date"], reverse=True)

    all_dates = sorted({_rdate(r) for r in records if _rdate(r)})
    data_start, data_end = (all_dates[0], all_dates[-1]) if all_dates else ("未知", "未知")
    end_dt = datetime.strptime(data_end, "%Y-%m-%d") if all_dates else datetime.now()
    today_str = datetime.now().strftime("%Y-%m-%d")

    # Active bidding radar
    upcoming_bids = []
    for r in by_cat["招标采购"]:
        odt = r.get("开标时间") or ""
        if odt and odt[:10] >= today_str:
            upcoming_bids.append({
                "name": r.get("项目名称") or "",
                "code": r.get("项目编号") or "",
                "buyer": r.get("招标人") or "—",
                "amt": r.get("金额"),
                "ptype": r.get("项目类型") or "其他",
                "open_dt": odt,
                "pub_date": _rdate(r),
                "qual": r.get("特定资格要求") or "",
                "consortium": r.get("是否接受联合体") or "",
                "req": r.get("采购需求") or "",
                "period": r.get("合同履行期限") or "",
                "fee": r.get("代理服务费") or "",
                "dark": bool(r.get("是否暗标")),
                "url": r.get("url") or "",
            })
    upcoming_bids.sort(key=lambda x: x["open_dt"])

    # 30-day trend
    days = [(end_dt - timedelta(days=29 - i)).strftime("%Y-%m-%d") for i in range(30)]
    didx = {d: i for i, d in enumerate(days)}
    day_trend = {c: [0] * 30 for c in CATS}
    for r in records:
        d = _rdate(r)
        c = r["category_display"]
        if d in didx and c in day_trend:
            day_trend[c][didx[d]] += 1

    # Monthly trend (count + winning amount)
    months = sorted({_rdate(r)[:7] for r in records if _rdate(r)})
    midx = {m: i for i, m in enumerate(months)}
    month_count = [0] * len(months)
    month_win_amt = [0.0] * len(months)
    for r in records:
        m = _rdate(r)[:7]
        if m in midx:
            i = midx[m]
            month_count[i] += 1
            if r["category_display"] == "中标成交" and r.get("金额") is not None:
                month_win_amt[i] += r["金额"]
    month_win_amt = [round(v, 2) for v in month_win_amt]

    # Project type breakdown
    ptype_counter = Counter(r.get("项目类型") or "其他" for r in records)
    ptype_pie = [{"name": k, "value": v} for k, v in ptype_counter.most_common()]

    # Sankey flow: 项目类型 -> 项目最终状态
    flow_counter = Counter((lc["ptype"], lc["status"]) for lc in lifecycles)
    flow_links = [
        {"source": s, "target": t, "value": v}
        for (s, t), v in flow_counter.most_common()
        if v > 0
    ]

    # IT ratio
    it_cnt = sum(1 for r in records if is_it(r))
    it_ratio = round(it_cnt / len(records) * 100, 1) if records else 0.0

    # Top Buyers (by winning amount or budget, deduplicated by 项目编号)
    buyers = defaultdict(dict)
    for r in records:
        b = (r.get("招标人") or "").strip()
        if not b or b in ("未识别", "—"):
            continue
        pno = r.get("项目编号") or r["id"]
        val = r.get("金额") or 0.0
        if pno not in buyers[b] or val > buyers[b][pno]:
            buyers[b][pno] = val
    buyer_top = sorted(
        [{"name": b, "count": len(d), "amount": round(sum(d.values()), 2)} for b, d in buyers.items()],
        key=lambda x: -x["amount"],
    )[:10]

    # Top IT Winners
    it_win = defaultdict(lambda: {"amount": 0.0, "pnos": set()})
    for r in by_cat["中标成交"]:
        if not is_it(r):
            continue
        w = (r.get("中标人") or "").strip()
        if not w or w in ("未识别", "—") or r.get("金额") is None:
            continue
        if any(k in w for k in ("保安", "物业", "保洁", "餐饮", "食堂")):
            continue
        it_win[w]["amount"] += r["金额"]
        it_win[w]["pnos"].add(r.get("项目编号") or r["id"])
    winner_top = [
        {"name": w, "amount": round(v["amount"], 2), "count": len(v["pnos"])}
        for w, v in sorted(it_win.items(), key=lambda x: -x[1]["amount"])[:12]
    ]

    # Top 12 big IT winning projects (deduplicated by 项目编号)
    seen_pno = set()
    big_projects = []
    for r in sorted([x for x in by_cat["中标成交"] if x.get("金额") is not None and is_it(x)], key=lambda x: -x["金额"]):
        pno = r.get("项目编号") or ""
        if pno and pno in seen_pno:
            continue
        if pno:
            seen_pno.add(pno)
        big_projects.append({
            "name": r.get("项目名称") or "",
            "buyer": r.get("招标人") or "—",
            "winner": r.get("中标人") or "—",
            "amt": r.get("金额"),
            "date": _rdate(r),
            "url": r.get("url") or "",
        })
        if len(big_projects) >= 12:
            break

    # Termination list (废标/终止明细)
    term_list = [
        {
            "date": _rdate(r),
            "ptype": r.get("项目类型") or "其他",
            "name": r.get("项目名称") or "",
            "code": r.get("项目编号") or "",
            "buyer": r.get("招标人") or "—",
            "amt": r.get("金额"),
            "reason": r.get("终止原因") or "未提取/请看原文",
            "url": r.get("url") or "",
        }
        for r in by_cat["终止"]
    ]

    # Termination reason breakdown
    reason_buckets = Counter()
    for r in by_cat["终止"]:
        rs = r.get("终止原因") or ""
        if "不足3家" in rs or "不足三家" in rs:
            reason_buckets["有效投标不足3家"] += 1
        elif "变更" in rs or "调整" in rs or "取消" in rs:
            reason_buckets["采购任务变更/取消"] += 1
        elif rs:
            reason_buckets["其他明确原因"] += 1
        else:
            reason_buckets["未提取/未披露"] += 1
    term_pie = [{"name": k, "value": v} for k, v in reason_buckets.most_common()]

    # Procurement method breakdown
    method_counter = Counter((r.get("采购方式") or "").strip() for r in records if (r.get("采购方式") or "").strip())
    method_pie = [{"name": k, "value": v} for k, v in method_counter.most_common()]

    # Pre-tender (征求意见公告)
    pre_tenders = [
        {
            "name": r.get("项目名称") or r.get("原标题") or "",
            "ptype": r.get("项目类型") or "其他",
            "date": _rdate(r),
            "url": r.get("url") or "",
        }
        for r in by_cat["征求意见"]
    ]

    # 1. Disqualification / Rejection library (废标避坑库)
    rejections = []
    for r in records:
        raw_rej = r.get("初审否决")
        if not raw_rej or raw_rej == "[]":
            continue
        try:
            items = json.loads(raw_rej) if isinstance(raw_rej, str) else raw_rej
        except Exception:
            items = []
        for it in items:
            rejections.append({
                "date": _rdate(r),
                "cat": r["category_display"],
                "ptype": r.get("项目类型") or "其他",
                "name": r.get("项目名称") or "",
                "code": r.get("项目编号") or "",
                "bidder": it.get("bidder") or "",
                "reason": it.get("reason") or "",
                "clause": it.get("clause") or "",
                "url": r.get("url") or "",
            })

    # 2. Correction & Dark-bid alerts (更正与暗标预警)
    correction_alerts = []
    for r in by_cat["更正"]:
        if r.get("更正摘要") or r.get("是否暗标"):
            correction_alerts.append({
                "date": _rdate(r),
                "name": r.get("项目名称") or "",
                "code": r.get("项目编号") or "",
                "dark": bool(r.get("是否暗标")),
                "summary": r.get("更正摘要") or "",
                "url": r.get("url") or "",
            })

    # 3. Pricing / Discount stats by 项目类型 (报价测算参考)
    def _pctile(arr, q):
        if not arr:
            return None
        s = sorted(arr)
        idx = int(round((len(s) - 1) * q))
        return round(s[idx], 2)

    disc_by_type = defaultdict(list)
    for r in by_cat["中标成交"]:
        sv = r.get("节资率")
        if sv is not None and 0 <= sv <= 80:
            disc = round(100.0 - sv, 2)
            disc_by_type[r.get("项目类型") or "其他"].append(disc)
            disc_by_type["全部"].append(disc)
    pricing_stats = {}
    for k, arr in disc_by_type.items():
        pricing_stats[k] = {
            "count": len(arr),
            "p25": _pctile(arr, 0.25),
            "median": _pctile(arr, 0.50),
            "p75": _pctile(arr, 0.75),
            "avg": round(sum(arr) / len(arr), 2),
        }

    # 4. Competitor profiles (竞争对手画像)
    comp_map = defaultdict(lambda: {"wins": 0, "amt": 0.0, "discs": [], "buyers": set(), "teams": [], "labors": [], "ptypes": Counter(), "samples": []})
    for r in by_cat["中标成交"]:
        w = (r.get("中标人") or "").strip()
        if not w or w in ("未识别", "—"):
            continue
        c = comp_map[w]
        c["wins"] += 1
        if r.get("金额") is not None:
            c["amt"] += r["金额"]
        if r.get("节资率") is not None and 0 <= r["节资率"] <= 80:
            c["discs"].append(100.0 - r["节资率"])
        if r.get("招标人"):
            c["buyers"].add(r["招标人"])
        if r.get("团队人数"):
            c["teams"].append(r["团队人数"])
        if r.get("折合人工费"):
            c["labors"].append(r["折合人工费"])
        c["ptypes"][r.get("项目类型") or "其他"] += 1
        if len(c["samples"]) < 8:
            c["samples"].append({"name": r.get("项目名称") or "", "amt": r.get("金额"), "date": _rdate(r), "url": r.get("url") or ""})
    competitors = sorted(
        [
            {
                "name": w,
                "wins": v["wins"],
                "amt": round(v["amt"], 2),
                "avg_disc": round(sum(v["discs"]) / len(v["discs"]), 1) if v["discs"] else None,
                "buyers_cnt": len(v["buyers"]),
                "team_avg": round(sum(v["teams"]) / len(v["teams"]), 1) if v["teams"] else None,
                "labor_avg": round(sum(v["labors"]) / len(v["labors"]), 0) if v["labors"] else None,
                "main_ptype": v["ptypes"].most_common(1)[0][0] if v["ptypes"] else "其他",
                "samples": v["samples"],
            }
            for w, v in comp_map.items()
        ],
        key=lambda x: (-x["wins"], -x["amt"]),
    )[:150]

    # 5. Buyer profiles (采购人偏好与粘性画像)
    bp_map = defaultdict(lambda: {"projs": set(), "wins": 0, "terms": 0, "discs": [], "winners": Counter(), "cycles": []})
    for lc in lifecycles:
        b = (lc["buyer"] or "").strip()
        if not b or b == "—":
            continue
        bp = bp_map[b]
        bp["projs"].add(lc["code"] if lc["code"] != "—" else lc["name"])
        if lc["status"] == "已中标":
            bp["wins"] += 1
            if lc["winner"] and lc["winner"] != "—":
                bp["winners"][lc["winner"]] += 1
            if lc["savings"] is not None and 0 <= lc["savings"] <= 80:
                bp["discs"].append(100.0 - lc["savings"])
            ev_bid = next((e["date"] for e in lc["events"] if e["cat"] == "招标采购"), None)
            ev_win = next((e["date"] for e in lc["events"] if e["cat"] == "中标成交"), None)
            if ev_bid and ev_win:
                try:
                    d_diff = (datetime.strptime(ev_win, "%Y-%m-%d") - datetime.strptime(ev_bid, "%Y-%m-%d")).days
                    if 0 <= d_diff <= 365:
                        bp["cycles"].append(d_diff)
                except Exception:
                    pass
        elif lc["status"] == "已终止":
            bp["terms"] += 1
    buyers_profile = sorted(
        [
            {
                "name": b,
                "total": len(v["projs"]),
                "wins": v["wins"],
                "terms": v["terms"],
                "term_rate": round(v["terms"] / max(1, v["wins"] + v["terms"]) * 100, 1),
                "avg_disc": round(sum(v["discs"]) / len(v["discs"]), 1) if v["discs"] else None,
                "avg_cycle": round(sum(v["cycles"]) / len(v["cycles"]), 1) if v["cycles"] else None,
                "top_winner": v["winners"].most_common(1)[0][0] if v["winners"] else "—",
                "top_share": round(v["winners"].most_common(1)[0][1] / max(1, v["wins"]) * 100, 0) if v["winners"] else 0,
            }
            for b, v in bp_map.items()
            if len(v["projs"]) >= 2
        ],
        key=lambda x: (-x["total"], -x["wins"]),
    )[:150]

    # Experts (from both 中标成交 and 终止)
    expert_counter = Counter()
    leader_counter = Counter()
    expert_projs = defaultdict(list)
    exp_meta = defaultdict(lambda: {
        "term": 0, "rej": 0, "strict_proj": 0, "amts": [], "ptypes": Counter(),
        "peers": Counter(), "buyers": Counter(), "winners": Counter(), "it_winners": Counter(),
    })
    buyer_exp_map = defaultdict(lambda: Counter())
    buyer_exp_leader = defaultdict(lambda: Counter())
    notice_pool = []
    for r in records:
        if r["category_display"] not in ("中标成交", "终止"):
            continue
        ex = _get_experts(r)
        if not ex:
            continue
        idx = len(notice_pool)
        notice_pool.append({
            "cat": r["category_display"],
            "name": r.get("项目名称") or "",
            "buyer": r.get("招标人") or "—",
            "winner": r.get("中标人") or "—",
            "amt": r.get("金额"),
            "date": _rdate(r),
            "url": r.get("url") or "",
        })
        is_term = r["category_display"] == "终止"
        has_rej = bool(r.get("初审否决") and r.get("初审否决") != "[]")
        b = (r.get("招标人") or "").strip()
        w = (r.get("中标人") or "").strip()
        pt = r.get("项目类型") or "其他"
        panel_names = [(it.get("name", "") if isinstance(it, dict) else str(it)) for it in ex]
        panel_names = [x for x in panel_names if x]

        for item in ex:
            n = item.get("name", "") if isinstance(item, dict) else str(item)
            ld = bool(item.get("leader")) if isinstance(item, dict) else False
            if not n:
                continue
            expert_counter[n] += 1
            if ld:
                leader_counter[n] += 1
            expert_projs[n].append([idx, 1 if ld else 0])

            em = exp_meta[n]
            if is_term:
                em["term"] += 1
            if has_rej:
                em["rej"] += 1
            if is_term or has_rej:
                em["strict_proj"] += 1
            if r.get("金额") is not None:
                em["amts"].append(r["金额"])
            em["ptypes"][pt] += 1
            if b and b not in ("—", "未识别"):
                em["buyers"][b] += 1
                buyer_exp_map[b][n] += 1
                if ld:
                    buyer_exp_leader[b][n] += 1
            if w and w not in ("—", "未识别"):
                em["winners"][w] += 1
                if is_it(r) and not any(k in w for k in ("保安", "物业", "保洁", "餐饮", "食堂", "家具", "空调")):
                    em["it_winners"][w] += 1
            for pn in panel_names:
                if pn != n:
                    em["peers"][pn] += 1

    expert_top = [{"name": n, "count": c} for n, c in expert_counter.most_common(15)]
    expert_all = []
    for n, c in expert_counter.most_common():
        em = exp_meta[n]
        strict_cnt = em["strict_proj"]
        expert_all.append({
            "name": n,
            "count": c,
            "leader": leader_counter[n],
            "term_cnt": em["term"],
            "rej_cnt": em["rej"],
            "strict_cnt": strict_cnt,
            "strict_rate": round(strict_cnt / c * 100, 1) if c else 0.0,
            "main_ptype": em["ptypes"].most_common(1)[0][0] if em["ptypes"] else "其他",
            "avg_amt": round(sum(em["amts"]) / len(em["amts"]), 1) if em["amts"] else None,
            "peers": [{"name": k, "cnt": v} for k, v in em["peers"].most_common(5) if v >= 2],
            "buyers": [{"name": k, "cnt": v} for k, v in em["buyers"].most_common(5) if v >= 2],
            "winners": [{"name": k, "cnt": v} for k, v in em["winners"].most_common(5) if v >= 2],
            "projects": expert_projs[n],
        })

    expert_strict_top = sorted(
        [e for e in expert_all if e["count"] >= 3 and (e["term_cnt"] + e["rej_cnt"]) > 0],
        key=lambda x: (-x["strict_rate"], -(x["term_cnt"] + x["rej_cnt"])),
    )[:15]

    buyer_experts = {
        b: [
            {"name": n, "cnt": c, "leader": buyer_exp_leader[b][n]}
            for n, c in cntr.most_common(6) if c >= 2
        ]
        for b, cntr in buyer_exp_map.items()
        if any(c >= 2 for _, c in cntr.items())
    }

    # Expert Relationship Network Graph (expert-expert >=2, expert-buyer >=3, expert-winner >=3)
    g_nodes = {}
    g_links = []
    seen_edges = set()

    def _add_node(nid, ntype, val=1):
        if nid not in g_nodes:
            g_nodes[nid] = {"id": nid, "type": ntype, "val": val}
        else:
            g_nodes[nid]["val"] = max(g_nodes[nid]["val"], val)

    # 1. Expert-Expert co-panels
    ee_edges = []
    for n, em in exp_meta.items():
        for peer, cnt in em["peers"].items():
            if cnt >= 2 and n < peer:
                ee_edges.append((n, peer, cnt))
    for n, peer, cnt in sorted(ee_edges, key=lambda x: -x[2])[:35]:
        _add_node(n, "expert", expert_counter[n])
        _add_node(peer, "expert", expert_counter[peer])
        g_links.append({"source": n, "target": peer, "weight": cnt, "kind": "搭档"})

    # 2. Expert-Buyer bindings
    eb_edges = []
    for n, em in exp_meta.items():
        for b, cnt in em["buyers"].items():
            if cnt >= 3:
                eb_edges.append((n, b, cnt))
    for n, b, cnt in sorted(eb_edges, key=lambda x: -x[2])[:25]:
        _add_node(n, "expert", expert_counter[n])
        _add_node(b, "buyer", cnt)
        g_links.append({"source": n, "target": b, "weight": cnt, "kind": "采购人"})

    # 3. Expert-IT-Winner co-occurrences (only IT projects)
    ew_edges = []
    for n, em in exp_meta.items():
        for w, cnt in em["it_winners"].items():
            if cnt >= 2:
                ew_edges.append((n, w, cnt))
    for n, w, cnt in sorted(ew_edges, key=lambda x: -x[2])[:12]:
        _add_node(n, "expert", expert_counter[n])
        _add_node(w, "winner", cnt)
        g_links.append({"source": n, "target": w, "weight": cnt, "kind": "中标人"})

    expert_graph = {"nodes": list(g_nodes.values()), "links": g_links}

    # Table data
    table_data = {}
    for c in CATS:
        table_data[c] = [
            {
                "id": r["id"],
                "code": r.get("项目编号") or "",
                "name": r.get("项目名称") or "",
                "buyer": r.get("招标人") or "—",
                "winner": r.get("中标人") or "—",
                "amt": r.get("金额"),
                "budget": r.get("预算金额"),
                "savings": r.get("节资率"),
                "ptype": r.get("项目类型") or "其他",
                "method": r.get("采购方式") or "",
                "open_dt": r.get("开标时间") or "",
                "reason": r.get("终止原因") or "",
                "date": _rdate(r),
                "url": r.get("url") or "",
                "experts": _get_experts(r),
            }
            for r in by_cat[c]
        ]

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "stat_range": f"{data_start} 至 {data_end}",
            "total_notices": len(records),
            "unique_projects": len(lifecycles),
            "winning_total": winning_total,
            "avg_savings": avg_savings,
            "savings_count": len(savings_vals),
            "upcoming_count": len(upcoming_bids),
            "it_ratio": it_ratio,
            "total_experts": len(expert_counter),
        },
        "kpi": kpi,
        "days": days,
        "day_trend": day_trend,
        "months": months,
        "month_count": month_count,
        "month_win_amt": month_win_amt,
        "ptype_pie": ptype_pie,
        "flow_links": flow_links,
        "buyer_top": buyer_top,
        "winner_top": winner_top,
        "big_projects": big_projects,
        "term_list": term_list,
        "term_pie": term_pie,
        "method_pie": method_pie,
        "pre_tenders": pre_tenders,
        "rejections": rejections,
        "correction_alerts": correction_alerts,
        "pricing_stats": pricing_stats,
        "competitors": competitors,
        "buyers_profile": buyers_profile,
        "upcoming_bids": upcoming_bids,
        "lifecycles": lifecycles[:600],
        "expert_top": expert_top,
        "expert_strict_top": expert_strict_top,
        "expert_all": expert_all,
        "expert_pool": notice_pool,
        "expert_graph": expert_graph,
        "buyer_experts": buyer_experts,
        "table_data": table_data,
    }


def main():
    ensure_dirs()
    records = load_records()
    payload = build_payload(records)
    tpl_path = os.path.join(WEB_DIR, "template.html")
    html = open(tpl_path, encoding="utf-8").read()
    json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = html.replace("__PAYLOAD__", json_str)
    html = inline_g2(html)
    out_path = os.path.join(OUT_DIR, "zycg_cockpit.html")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Generated cockpit: {out_path} ({os.path.getsize(out_path)/1024:.0f} KB)")


if __name__ == "__main__":
    main()
