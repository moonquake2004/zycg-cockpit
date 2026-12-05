#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Enhanced ZYCG notice detail parser (v2).

Fixes v1 bugs:
1. Unit detection handles parentheses/whitespace like `（万元）` and checks `元` vs `万元` accurately.
2. `extract_correction` checks whether amount is in 万元 or 元 instead of dividing by 10000 blindly.
3. Extracts separate `预算金额`, `最高限价`, `中标金额` for savings-rate analysis.
4. Extracts `采购方式`, `开标时间`, `终止原因`, `供应商地址`, and experts for both 中标 and 终止.
"""
import html as _html
import re


def clean_html(raw_html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", raw_html, flags=re.S)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _parse_amount_with_unit(text: str, start: int, end: int, raw_num: str):
    """Convert extracted numeric string to 万元 using surrounding unit context."""
    try:
        val = float(raw_num.replace(",", ""))
    except ValueError:
        return None, False

    immediate = text[end : end + 30]
    # Skip unit prices like 40000元/台
    if re.search(r"元\s*/\s*[个台套件批人项次年]", immediate):
        return None, False

    # Check exact unit immediately following the number first (never look backwards before `start`)
    imm_unit = text[end : min(len(text), end + 15)]
    if re.match(r"^\s*(?:[（(]\s*)?亿(?:\s*元)?", imm_unit):
        return round(val * 10000.0, 4), True
    if re.match(r"^\s*(?:[（(]\s*)?万(?:\s*元)?", imm_unit):
        return round(val, 4), True
    if re.match(r"^\s*(?:[（(]\s*)?元", imm_unit):
        if val < 100:
            return None, False
        return round(val / 10000.0, 4), False

    ctx = text[start : min(len(text), end + 50)]
    is_wan = bool(re.search(r"万(?:\s*元)?|（\s*万\s*元\s*）|\(\s*万\s*元\s*\)", ctx))
    is_yi = bool(re.search(r"亿(?:\s*元)?", ctx))

    if is_yi:
        return round(val * 10000.0, 4), True
    if is_wan:
        return round(val, 4), True

    # Filter small integers that are likely item/lot numbers (e.g. "第2包")
    if val == int(val) and val <= 20:
        return None, False
    if val < 100:
        # Unlikely to be in 元 if < 100 without unit
        return None, False
    return round(val / 10000.0, 4), False


def _find_amount(text: str, patterns):
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            wan, is_wan = _parse_amount_with_unit(text, m.start(), m.end(), m.group(1))
            if wan is not None:
                return wan, is_wan
    return None, False


def _sum_all_amounts(text: str, patterns):
    """Sum all lot/package winning amounts when a notice has multiple packages."""
    for pat in patterns:
        vals = []
        for m in re.finditer(pat, text):
            wan, _ = _parse_amount_with_unit(text, m.start(), m.end(), m.group(1))
            if wan is not None:
                vals.append(wan)
        if vals:
            return round(sum(vals), 4), True
    return None, False


def split_expert_names(raw: str):
    if not raw:
        return []
    bad = {
        "评审专家", "评标委员会", "磋商小组", "谈判小组", "评标小组", "询价小组",
        "评审小组", "评委", "名单", "成员", "委员会", "采购人", "供应商", "中标",
        "成交", "公告", "项目", "招标", "姓名", "代表", "小组", "初审情况",
        "序号", "响应人名称", "被拒绝原因", "报价等情况", "其他补充说明",
        "评审意见", "备注", "说明", "指标项",
    }
    parts = re.split(r"[，,、;；：:\s]+", raw)
    result = []
    seen = set()
    for p in parts:
        p = p.strip()
        if not p:
            continue
        leader = bool(re.search(r"[（(]组\s*长\s*[）)]", p))
        p = re.sub(r"[（(][^）)]*[）)]$", "", p).strip()
        p = re.sub(r"^[（(][^）)]*[）)]", "", p).strip()
        if not re.fullmatch(r"[一-龥·]{2,6}", p):
            continue
        if any(b in p for b in bad) or p in seen:
            continue
        seen.add(p)
        result.append({"name": p, "leader": leader})
    return result


def extract_experts(raw_html: str):
    head_kw = [
        "评审专家", "评标委员会", "评审委员会", "磋商小组",
        "谈判小组", "评标小组", "询价小组", "评审小组", "评委",
    ]
    paras = re.findall(r"<p[^>]*>(.*?)</p>", raw_html, re.S)
    if not paras:
        paras = re.findall(r"<div[^>]*>(.*?)</div>", raw_html, re.S)
    if not paras:
        return []

    heading_idx = -1
    for i, p in enumerate(paras):
        txt = _html.unescape(re.sub(r"<[^>]+>", "", p)).strip()
        if len(txt) <= 50 and any(k in txt for k in head_kw) and ("名单" in txt or "成员" in txt):
            heading_idx = i
            break
    if heading_idx < 0:
        return []

    head_txt = _html.unescape(re.sub(r"<[^>]+>", "", paras[heading_idx])).strip()
    chunks = [head_txt]
    for j in range(heading_idx + 1, min(heading_idx + 6, len(paras))):
        t = _html.unescape(re.sub(r"<[^>]+>", "", paras[j])).strip()
        if not t:
            continue
        if re.match(r"^[一二三四五六七八九十]+[、.．]", t) and len(t) < 30:
            break
        chunks.append(t)

    names = split_expert_names(" ".join(chunks))
    if not names and "：" in head_txt:
        names = split_expert_names(head_txt.split("：")[-1])
    return names


def extract_correction(raw_html: str):
    text = clean_html(raw_html)
    winner = None
    for pat in [
        r"中标人变更[为本]?\s*([^\s，,。]{2,40}?(?:有限责任公司|股份有限公司|有限公司|股份公司|集团公司|公司|中心|研究所|大学|局))",
        r"中标人[由][^，,。]{0,40}?变更为\s*([^\s，,。]{2,40}?(?:公司|中心|研究所|大学|局))",
        r"成交供应商变更[为本]?\s*([^\s，,。]{2,40}?(?:公司|中心|研究所|大学|局))",
    ]:
        m = re.search(pat, text)
        if m:
            winner = m.group(1).strip()
            break

    amount, _ = _find_amount(text, [
        r"中标(?:（成交）)?金额(?:变更)?[为:：]\s*(?:人民币)?\s*([0-9,]+\.?[0-9]*)",
    ])
    return winner, amount


def classify_project_type(code: str, title: str) -> str:
    c = (code or "").upper()
    if any(k in c for k in ("HGX", "HZX", "-H")):
        return "货物类"
    if any(k in c for k in ("FGX", "FZX", "-F")):
        return "服务类"
    if any(k in c for k in ("GCG", "GCZ", "-G")):
        return "工程类"
    t = title or ""
    if any(k in t for k in ("工程", "施工", "修缮", "改造", "装修", "加固")):
        return "工程类"
    if any(k in t for k in ("采购", "设备", "系统", "服务器", "软件", "平台")):
        return "货物类"
    if any(k in t for k in ("服务", "运维", "物业", "保安", "保洁", "咨询", "审计")):
        return "服务类"
    return "其他"


def extract_detail(raw_html: str, category: str) -> dict:
    text = clean_html(raw_html)
    out = {
        "项目编号": "",
        "项目名称": "",
        "采购人": "",
        "中标人": "",
        "金额类型": "",
        "金额": None,
        "金额说明": "",
        "预算金额": None,
        "中标金额": None,
        "采购方式": "",
        "开标时间": "",
        "终止原因": "",
        "供应商地址": "",
        "特定资格要求": "",
        "是否接受联合体": "",
        "采购需求": "",
        "合同履行期限": "",
        "代理服务费": "",
        "团队人数": None,
        "折合人工费": None,
        "项目经理": "",
        "初审否决": [],
        "是否暗标": 0,
        "更正摘要": "",
        "评委专家": [],
    }

    m = re.search(r"项目编号[：:]\s*([A-Za-z0-9\-]+)", text)
    if m:
        out["项目编号"] = m.group(1).strip()

    stop_inner = (
        r"\s+\d+[．.、]|\s*二[、.．]|\s*三[、.．]|\s*四[、.．]|\s*五[、.．]"
        r"|\s*采购方式|\s*项目编号|\s*预算金额|\s*合同估算价|\s*首次公告"
        r"|\s*征集人|\s*采购人|\s*地址|\s*联系人|\s*电话|\s*邮箱"
    )
    m = re.search(r"项目名称[：:]\s*(.+?)(?=" + stop_inner + r")", text)
    if m:
        name = re.split(r"(?=征集人|采购人|地址|联系人|电话|邮箱|采购代理机构|二[、.．])", m.group(1).strip())[0].strip()
        out["项目名称"] = re.sub(r"\s{2,}\d+[．.、]\s*.*$", "", name).strip()[:100]

    if not out["项目名称"]:
        mt = re.search(r'json\.noticeTitle\s*=\s*"([^"]+)"', raw_html)
        if mt:
            t = re.split(r"(征集公告|入围公告|中标结果公示|中标公告|招标公告|更正公告|终止公告|结果公告|采购公告)", mt.group(1).strip())[0].strip()
            out["项目名称"] = t[:100]

    for pat in [
        r"采购人信息.*?名\s*称[：:]\s*([^\s，,。]{2,40})",
        r"招标人为\s*([^\s，,。]{2,40})\s*[，,]",
        r"采购人[：:]\s*([^\s，,。]{2,40})",
        r"建设单位名称\s+([^\s，,。]{2,40})",
    ]:
        m = re.search(pat, text)
        if m:
            out["采购人"] = m.group(1).strip()
            break

    for pat in [
        r"二、中标（成交）信息.*?供应商名称[：:]\s*([^\s，,。]{2,40})",
        r"供应商名称[：:]\s*([^\s，,。]{2,40})",
        r"中标供应商[：:]\s*([^\s，,。]{2,40})",
        r"成交供应商[：:]\s*([^\s，,。]{2,40})",
        r"中标人\s+([^\s，,。]{2,60}?(?:有限责任公司|股份有限公司|有限公司|股份公司|集团公司|公司))",
        r"中标人\s+([^\s，,。]{2,40})",
    ]:
        m = re.search(pat, text)
        if m:
            out["中标人"] = m.group(1).strip()
            break

    # 采购方式
    pm = re.search(r"采购方式[：:]\s*(公开招标|竞争性磋商|竞争性谈判|单一来源|询价|邀请招标)", text)
    if pm:
        out["采购方式"] = pm.group(1)

    # 供应商地址
    am = re.search(r"供应商地址[：:]\s*([^\s，,。]{4,60})", text)
    if am:
        out["供应商地址"] = am.group(1).strip()

    # 投标截止/开标时间
    km = re.search(
        r"(?:投标文件截止时间|开标时间|1\.时间)[：:]\s*(\d{4}年\d{1,2}月\d{1,2}日\s*\d{1,2}[：:时]\d{2}分?|\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})",
        text,
    )
    if km:
        raw_dt = (
            km.group(1)
            .replace("年", "-")
            .replace("月", "-")
            .replace("日", " ")
            .replace("时", ":")
            .replace("分", "")
            .replace("：", ":")
        )
        out["开标时间"] = re.sub(r"\s+", " ", raw_dt).strip()

    # 终止原因
    if category == "终止公告":
        zm = re.search(r"项目终止的原因\s+(.{4,120}?)(?=\s*1\.|\s*三[、.．]|\s*四[、.．]|\s*凡对本次)", text)
        if zm:
            out["终止原因"] = zm.group(1).strip()

    # 联合体 / 特定资格要求 / 采购需求 / 履约期限 / 代理服务费
    lm = re.search(r"是否接受联合体(?:投标)?[：:]\s*(是|否)", text)
    if lm:
        out["是否接受联合体"] = lm.group(1)

    qm = re.search(r"特定资格要求[：:]\s*(.{1,220}?)(?=\s*三[、.．]|\s*获取招标|\s*提交|\s*\d+[．.])", text)
    if qm:
        qtxt = qm.group(1).strip()
        if qtxt not in ("无", "无。", "不适用"):
            out["特定资格要求"] = qtxt[:200]

    dm = re.search(r"采购需求[：:]\s*(.{2,240}?)(?=\s*\d+[．.、]\s*合同履行|\s*合同履行期限|\s*二[、.．])", text)
    if dm:
        out["采购需求"] = dm.group(1).strip()[:220]

    tm = re.search(r"合同履行期限[：:]\s*(.{2,120}?)(?=\s*\d+[．.、]\s*(?:本项目)?是否接受|\s*二[、.．])", text)
    if tm:
        out["合同履行期限"] = tm.group(1).strip()[:120]

    fm = re.search(r"代理服务收费标准及金额[：:]\s*(.{1,100}?)(?=\s*六[、.．]|\s*公告期限|\s*七[、.．])", text)
    if fm:
        out["代理服务费"] = fm.group(1).strip()[:100]

    # 服务团队人数 / 折合人工费 / 项目经理 (表格行提取)
    if "服务团队人数" in raw_html or "拟派项目经理" in raw_html:
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", raw_html, re.S)
        for tr in trs:
            cells = [re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", c))).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) >= 5 and re.fullmatch(r"\d+", cells[0]):
                for c in cells:
                    if re.fullmatch(r"\d{1,4}", c) and int(c) > 0 and out["团队人数"] is None and c != cells[0]:
                        out["团队人数"] = int(c)
                    elif re.fullmatch(r"\d{4,7}(?:\.\d+)?", c) and out["折合人工费"] is None:
                        out["折合人工费"] = float(c)
                if len(cells) >= 4 and re.fullmatch(r"[一-龥·]{2,5}", cells[3]):
                    out["项目经理"] = cells[3]

    # 初审未通过/被拒绝原因 (从表格行抽取)
    if any(k in raw_html for k in ("被拒绝原因", "未通过初审", "符合性审查未通过", "资格审查未通过")):
        rejs = []
        trs = re.findall(r"<tr[^>]*>(.*?)</tr>", raw_html, re.S)
        for tr in trs:
            cells = [re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", c))).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) >= 3 and re.fullmatch(r"\d+", cells[0]) and any(k in "".join(cells) for k in ("未通过", "未提供", "拒绝", "不符合", "无效", "废标", "不足", "★")):
                rejs.append({
                    "bidder": cells[1][:60],
                    "reason": cells[2][:180],
                    "clause": cells[3][:160] if len(cells) > 3 else "",
                })
        out["初审否决"] = rejs[:10]

    if "暗标" in text:
        out["是否暗标"] = 1

    if category == "更正公告":
        cm = re.search(r"更正内容[：:]\s*(.{4,260}?)(?=\s*\d+\.\s*更正日期|\s*三[、.．])", text)
        if cm:
            out["更正摘要"] = cm.group(1).strip()[:240]

    # 金额提取（支持多包/分包合计中标金额）
    win_amt, _ = _sum_all_amounts(text, [
        r"中标（成交）金额[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"中标金额[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"成交金额[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"中标价[（(]元[）)]\s*([0-9,]+\.?[0-9]*)",
    ])
    budget_amt, _ = _find_amount(text, [
        r"预算金额[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"采购预算[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"项目预算[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
    ])
    est_amt, _ = _find_amount(text, [
        r"合同估算价[：:]*[^0-9]*?([0-9,]+\.?[0-9]*)",
        r"最高限价[：:][^0-9]*?([0-9,]+\.?[0-9]*)",
        r"√\s*[^\s\d√][^0-9]{0,15}?\s+([0-9,]+\.?[0-9]*)\s*[（(]万元[）)]",
    ])

    out["预算金额"] = budget_amt or est_amt
    out["中标金额"] = win_amt

    if category == "中标成交公告":
        if win_amt is not None:
            out["金额"] = win_amt
            out["金额类型"] = "中标/成交金额"
        elif budget_amt is not None:
            out["金额"] = budget_amt
            out["金额类型"] = "预算金额"
    elif category == "招标采购公告":
        if est_amt is not None:
            out["金额"] = est_amt
            out["金额类型"] = "合同估算价/限价"
        elif budget_amt is not None:
            out["金额"] = budget_amt
            out["金额类型"] = "预算金额"
    else:
        chosen = win_amt or budget_amt or est_amt
        if chosen is not None:
            out["金额"] = chosen
            out["金额类型"] = "关联金额"

    if out["金额"] is not None:
        out["金额说明"] = f"{out['金额类型']} {out['金额']} 万元"

    if category in ("中标成交公告", "终止公告"):
        out["评委专家"] = extract_experts(raw_html)

    return out
