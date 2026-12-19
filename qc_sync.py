#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WPS 多表汇总同步器（自查自纠 / 巡查场景 · 通用版）
=================================================
每 10 分钟跑一轮：

  1. 读「源表」——大家日常填的那张表（巡视/巡查/隐患登记）
  2. 按「登记人 + 登记时间」统计每人每天提交条数
  3. 写进「汇总表」——对应日期列，自动认出表头日期、人员行
  4. 补公式：S(本周上传)=SUM(7个数量列)、T(本周缺少)=MAX(0,R-S)
  5. 给 T 列上色：0 浅绿 / 不足一半 黄 / 一半及以上 粉红
  6. 标题写「实时更新 · 上次 HH:MM · 下次 HH:MM」

用法：
    python3 qc_sync.py            # 跑一轮
    python3 qc_sync.py --dry      # 只算不写，先看对不对
"""

import os
import re
import sys
import json
import ssl
import time
import datetime
import collections
import urllib.request
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
DRY = "--dry" in sys.argv

with open(os.path.join(HERE, "config.json"), encoding="utf-8") as _f:
    CFG = json.load(_f)

TOKEN = CFG["airscript_token"]
SRC = CFG["source"]
TGT = CFG["target"]
PROJECT = CFG.get("project_name", "示例项目")
LOG_FILE = CFG.get("log_file") or os.path.join(HERE, "logs", "qc_sync.log")

# 源表列位置：从 B 列起算的 0 基下标，按你自己的表单改
_C = SRC.get("columns", {})
C_GRID = _C.get("grid", 1)      # 网格
C_PLACE = _C.get("place", 2)    # 部位全称
C_DONE = _C.get("done", 9)      # 是否整改（已完成/未完成）
C_ROLE = _C.get("role", 10)     # 职务
C_WHO = _C.get("who", 11)       # 登记人
C_TIME = _C.get("time", 12)     # 登记时间

# 部位 -> 网格 归属规则（可选，评比分网格时才用）
GRID_RULES = CFG.get("grid_rules", [])

# 三色（AirScript 传的是 BGR 十六进制整数的十进制）
CLR_GREEN = int(CFG["colors"]["green"], 16)
CLR_YELLOW = int(CFG["colors"]["yellow"], 16)
CLR_PINK = int(CFG["colors"]["pink"], 16)

BASE = datetime.date.fromisoformat(CFG["period"]["base_date"])
PERIOD = int(CFG["period"].get("days", 14))

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


def _check_cfg():
    """配置没填就直接给句人话，别抛一堆 traceback"""
    bad = []
    if not TOKEN or "填" in TOKEN or "令牌" in TOKEN:
        bad.append("airscript_token")
    for tag, sec in (("source", SRC), ("target", TGT)):
        for f in ("file_id", "script_id"):
            v = str(sec.get(f, "") or "").strip()
            if not v or "填" in v or v.endswith("ID"):
                bad.append("%s.%s" % (tag, f))
    if bad:
        raise SystemExit("配置还没填：%s\n照着 config_配置示例.json 填好 config.json 再跑。" % "、".join(bad))


# ---- AirScript 通道 ----

def air(file_id, script_id, fn="", retry=3, **kw):
    """调 WPS AirScript 脚本里的一个函数，返回 data.result"""
    argv = {"function": fn} if fn else {}
    argv.update(kw)
    body = json.dumps({"Context": {"argv": argv}}, ensure_ascii=False).encode()
    url = "https://www.kdocs.cn/api/v3/ide/file/%s/script/%s/sync_task" % (
        quote(str(file_id), safe=""), quote(str(script_id), safe=""))
    last = None
    for i in range(retry):
        try:
            req = urllib.request.Request(
                url, data=body,
                headers={"AirScript-Token": TOKEN, "Content-Type": "application/json"},
                method="POST")
            with urllib.request.urlopen(req, timeout=180, context=_CTX) as r:
                return json.loads(r.read().decode())["data"]["result"]
        except Exception as e:                      # 接口偶发 500，退避重试
            last = e
            if i < retry - 1:
                time.sleep(2 * (i + 1))
    raise last


def src(fn="", **kw):
    return air(SRC["file_id"], SRC["script_id"], fn, **kw)


def tgt(fn="", **kw):
    return air(TGT["file_id"], TGT["script_id"], fn, **kw)


def values(res):
    """把 AirScript 返回值统一摊平成二维数组"""
    if isinstance(res, list):
        res = res[0] if res else {}
    return (res or {}).get("values") or []


# ---- 读源表 ----

EPOCH = datetime.date(1899, 12, 30)


def to_date(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        try:
            return EPOCH + datetime.timedelta(days=int(v))   # WPS 日期序列号
        except Exception:
            return None
    m = re.match(r"(\d{4})[.\-/年](\d{1,2})[.\-/月](\d{1,2})", str(v).strip())
    return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def read_src_rows(log):
    """读源表全部有效行 -> [{date, role, who, place, done, grid}]"""
    rows = values(src("getRangeValues", sheetName=SRC.get("sheet", "Sheet1"),
                      address=SRC.get("range", "B1:P5000")))
    out = []
    for r in rows:
        if len(r) <= max(C_WHO, C_TIME):
            continue
        nm = str(r[C_WHO] or "").strip()
        dt = to_date(r[C_TIME])
        if not nm or not dt:
            continue
        out.append({
            "date": dt,
            "who": nm,
            "role": str(r[C_ROLE] or "").strip() if C_ROLE is not None else "",
            "place": str(r[C_PLACE] or "").strip(),
            "done": str(r[C_DONE] or "").strip(),
            "grid": str(r[C_GRID] or "").strip(),
        })
    log("源表读到 %d 条有效记录" % len(out))
    return out


# ---- 认表：表头行 / 人员行 ----

def find_blocks(log):
    """在汇总表里动态找人区块：C 列写「姓名」的是表头行，
    往下到「合计」前是人员行。返回 [(表头行, 首行, 末行)]"""
    rows = values(tgt("getRangeValues", sheetName=TGT["sheet"], address="B1:C400"))
    blocks = []
    i = 0
    while i < len(rows):
        c = str((rows[i][1] if len(rows[i]) > 1 else "") or "").strip()
        if c == "姓名":
            hdr = i + 1
            j = i + 1
            while j < len(rows) and not str(rows[j][1] or "").strip():
                j += 1                       # 跳过表头下空行
            first = j + 1
            last = first
            while last - 1 < len(rows):
                nm = str(rows[last - 1][1] or "").strip()
                if not nm or nm.endswith("计"):
                    break
                last += 1
            last -= 1
            if last >= first:
                blocks.append((hdr, first, last))
            i = max(j, last)
        i += 1
    if not blocks:
        log("!! 没认到人员区块，检查 C 列表头是否写「姓名」")
    return blocks


def match_week(day_nums, today=None):
    """表头日号 -> 本期的两个 7 天周段，跨月也稳"""
    today = today or datetime.date.today()
    pid = (today - BASE).days // PERIOD + 1
    target = sorted(day_nums)
    for k in (-1, 0, 1):
        s = BASE + datetime.timedelta(days=(pid - 1 + k) * PERIOD)
        weeks = [[s + datetime.timedelta(days=d) for d in range(7)],
                 [s + datetime.timedelta(days=7 + d) for d in range(7)]]
        for wk in weeks:
            if sorted(d.day for d in wk) == target:
                return wk
    return None


# ---- ① 写每周数量 ----

def sync_weekly(rows, log):
    per_day = collections.Counter()
    for r in rows:
        per_day[(r["date"], r["who"])] += 1

    today = datetime.date.today()
    for hdr, first, last in find_blocks(log):
        head = values(tgt("getRangeValues", sheetName=TGT["sheet"],
                          address="B%d:T%d" % (hdr, hdr)))[0]
        day_cols = []
        for j, h in enumerate(head):
            m = re.match(r"^(\d{1,2})\s*日$", str(h or "").strip())
            if m:
                day_cols.append((int(m.group(1)), j))
        if not day_cols:
            log("表%d: 没认到「N日」日期列，跳过" % hdr)
            continue

        wk = match_week([d for d, _ in day_cols])
        if not wk:
            log("表%d: 日期列跟周期对不上，跳过" % hdr)
            continue
        dates = [(d, j) for (day, j), d in zip(day_cols, wk)]

        names = [str((n[0] if n else "") or "").strip()
                 for n in values(tgt("getRangeValues", sheetName=TGT["sheet"],
                                     address="C%d:C%d" % (first, last)))]
        block = values(tgt("getRangeValues", sheetName=TGT["sheet"],
                           address="B%d:T%d" % (first, last)))

        writes = 0
        for i, nm in enumerate(names):
            if not nm or nm.endswith("计"):
                continue
            er = first + i
            cur = block[i] if i < len(block) else []
            for d, j in dates:
                if d > today:
                    continue                     # 未来日期一律不写
                col = chr(ord("B") + j)
                want = per_day.get((d, nm), 0)
                cell = cur[j] if j < len(cur) else None
                if isinstance(cell, str) and cell.strip() and \
                        not re.fullmatch(r"-?\d+(\.\d+)?", cell.strip()):
                    continue                     # 文字格（休假/材料验收）不动
                try:
                    have = int(float(cell)) if cell not in (None, "") else 0
                except Exception:
                    continue
                if have == want:
                    continue
                if not DRY:
                    tgt("setRangeValues", sheetName=TGT["sheet"],
                        address="%s%d" % (col, er), values=[[want if want else ""]])
                writes += 1
        log("表%d: %d 列 × %d 人，改 %d 格" % (hdr, len(dates), len(names), writes))


# ---- ② 公式自检 ----

def ensure_formulas(log):
    """S 必须是 SUM(D,F,H,J,L,N,P)，T 必须是 MAX(0,R-S)。
    偶尔被人手改成固定数字，这里按值比对补回公式。"""
    fixed = 0
    for hdr, first, last in find_blocks(log):
        names = [str((n[0] if n else "") or "").strip()
                 for n in values(tgt("getRangeValues", sheetName=TGT["sheet"],
                                     address="C%d:C%d" % (first, last)))]
        for i, nm in enumerate(names):
            if not nm or nm.endswith("计"):
                continue
            er = first + i
            row = values(tgt("getRangeValues", sheetName=TGT["sheet"], address="D%d:T%d" % (er, er)))[0]
            s_should = sum(x for j, x in enumerate(row[:13]) if j % 2 == 0 and isinstance(x, (int, float)))
            R, S, T = row[14], row[15], row[16]
            if (S or 0) != s_should:
                if not DRY:
                    tgt("setRangeValues", sheetName=TGT["sheet"], address="S%d" % er,
                        values=[["=SUM(D{0},F{0},H{0},J{0},L{0},N{0},P{0})".format(er)]])
                fixed += 1
            if T is not None and (T or 0) != max(0, float(R or 0) - float(S or 0)):
                if not DRY:
                    tgt("setRangeValues", sheetName=TGT["sheet"], address="T%d" % er,
                        values=[["=MAX(0,R{0}-S{0})".format(er)]])
                fixed += 1
    log("公式自检：补 %d 格" % fixed)


# ---- ③ 三色上色 ----

def color_for(t, need):
    try:
        t = float(t or 0)
    except Exception:
        return None
    if t <= 0:
        return CLR_GREEN
    if not need:
        return None
    try:
        need = float(need)
    except Exception:
        return None
    return CLR_YELLOW if t < need / 2.0 else CLR_PINK


def paint_weekly(log):
    """只刷 T 列（本周缺少数量），合计行一起刷；连续同色合并成区间，少发请求"""
    for hdr, first, last in find_blocks(log):
        rows = values(tgt("getRangeValues", sheetName=TGT["sheet"],
                          address="R%d:T%d" % (first, last + 1)))
        plan = []
        for i, row in enumerate(rows):
            if len(row) < 3:
                continue
            need, t = row[0], row[2]
            c = color_for(t, need)
            if c is not None:
                plan.append((first + i, c))

        runs = []
        for r, c in plan:
            if runs and runs[-1][1] == c and runs[-1][2] == r - 1:
                runs[-1][2] = r
            else:
                runs.append([r, c, r])
        for r0, c, r1 in runs:
            if DRY:
                continue
            addr = "T%d" % r0 if r0 == r1 else "T%d:T%d" % (r0, r1)
            try:
                tgt("setCellBackgroundColor", sheetName=TGT["sheet"], address=addr, color=c)
            except Exception as e:
                log("   上色失败 %s: %s" % (addr, e))
        log("T 列上色 %d 格 / %d 段" % (len(plan), len(runs)))


# ---- ④ 标题时间戳 ----

def stamp_title(log):
    cell = TGT.get("title_cell")
    if not cell:
        return
    now = datetime.datetime.now()
    title = "%s  实时更新 · 上次 %s · 下次 %s" % (
        PROJECT, now.strftime("%Y-%m-%d %H:%M"),
        (now + datetime.timedelta(minutes=10)).strftime("%H:%M"))
    if not DRY:
        tgt("setRangeValues", sheetName=TGT["sheet"], address=cell, values=[[title]])
    log("标题: %s" % title)


# ---- main ----

def main():
    _check_cfg()
    t0 = time.time()
    lines = []

    def log(s):
        lines.append(s)
        print(s, flush=True)

    try:
        rows = read_src_rows(log)
        log("── ① 写每周数量 ──")
        sync_weekly(rows, log)
        log("── ② 公式自检 ──")
        ensure_formulas(log)
        log("── ③ 三色上色 ──")
        paint_weekly(log)
        log("── ④ 标题时间戳 ──")
        stamp_title(log)
        log("耗时 %.1f 秒" % (time.time() - t0))
        _append_log("OK %s" % " | ".join(lines[1:4]))
    except Exception as e:
        msg = "FAIL %s: %s" % (type(e).__name__, e)
        print(msg, flush=True)
        _append_log(msg)
        raise


def _append_log(msg):
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


if __name__ == "__main__":
    main()
