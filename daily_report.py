#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一天（或全部）出的卡读回来，回答一个问题：**这批卡现在能不能发？**

为什么要有这个
--------------
`card_build.py` 给每张卡写了一份 `<name>.card.json`：数字、来源时间、风格、三个文件的 sha256、
能不能发。但从 11-26 上线到昨天，**这份档案只有人写、没人读** —— 于是「这批卡能不能发」
仍然靠人一张张点开看。出卡的人一多（这几天 daily/ 里已经有 5 天、20 多张卡），漏看就是必然。

它查四件事，每件都对应一种「发出去会出事」：
  · **被闸门拦下**（`publishable: false`）—— 版面或文案有错，本来就不该发；
  · **出卡后又改过 payload**（sha256 对不上）—— 图上的字和 payload 已经不是一回事了；
  · **没走闸门**（没有 card.json）—— 可能漏跑了 card_build，或者图是手搓的；
  · **数字没有来源时间 / 太旧**（`stats_provenance` / `fetched_at`）—— 这才是最安静的一种。

用法
----
    python daily_report.py                      # 最新的 daily/<date>
    python daily_report.py daily/2026-12-05     # 指定
    python daily_report.py daily/ --all         # 全部日期
    python daily_report.py daily/2026-12-05 --json
    python daily_report.py --selftest

退出码：0 这批可以发；1 有问题（被拦 / 改过 / 没走闸门）；2 用法问题。
「数字旧了」只提醒，不算错 —— 它是取舍，不是缺陷。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent

PROVENANCE_WARN_DAYS = 4          # 数字超过这么多天就提醒（默认；--max-age 可改）
RECENT_DAYS = 3                   # 只对这个天数以内的批次下「能不能发」的结论
NOT_PAYLOADS = ("candidates.json",)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _age_days(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - dt).days


def payloads_in(folder: Path) -> list[Path]:
    out = []
    for p in sorted(folder.glob("*.json")):
        if p.name in NOT_PAYLOADS or p.name.startswith("_") or p.name.endswith(".card.json"):
            continue
        out.append(p)
    return out


def inspect(payload: Path, now: datetime, max_age: int, actionable: bool = True) -> dict:
    """一张卡的全部事实：状态、数字、来源、问题。

    `actionable=False`（历史批次）时，问题一律降级成「历史」说明：那张卡已经发过了，
    现在再判它「不能发」没有任何用处，只会让人不再看这份报告。
    """
    stem = payload.stem
    folder = payload.parent
    manifest_path = folder / f"{stem}.card.json"
    png = folder / f"{stem}.png"

    row = {
        "dir": str(folder), "stem": stem, "payload": payload.name,
        "payload_sha256": _sha(payload),
        "has_png": png.exists(), "has_manifest": manifest_path.exists(),
        "stars": None, "style": None, "rendered_at": None,
        "fetched_at": None, "fetched_age_days": None,
        "provenance": None, "problems": [], "warnings": [], "notes": [], "ok": False,
    }

    def finish() -> dict:
        """把问题按「这批还来不来得及处理」降级，并给出 ok。"""
        if not actionable and row["problems"]:
            row["notes"] += [f"历史：{p}" for p in row["problems"]]
            row["problems"] = []
        if not actionable:
            row["warnings"] = []
        row["ok"] = not row["problems"]
        return row

    if not manifest_path.exists():
        if row["has_png"]:
            # 有图没档案：图可能没经过自检，或者手搓过
            row["problems"].append("有图但没有 .card.json：这张图没经过闸门（漏跑 card_build？）")
        else:
            # 只有 payload：通常是「刚写完、还没出卡」，属于正常中间状态
            row["notes"].append("还没出卡")
        return finish()

    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError:
        row["problems"].append("card.json 不是合法 JSON")
        return finish()

    row["stars"] = (m.get("stats") or {}).get("stars")
    row["style"] = (m.get("style") or {}).get("id")
    row["rendered_at"] = m.get("rendered_at")
    row["fetched_at"] = (m.get("stats") or {}).get("fetched_at")
    row["provenance"] = m.get("stats_provenance")
    row["fetched_age_days"] = _age_days(row["fetched_at"], now)

    if not m.get("publishable"):
        codes = m.get("blocked_by") or []
        row["problems"].append(f"被闸门拦下：{', '.join(codes) or m.get('reason') or '未知'}")

    if m.get("payload_sha256") and m["payload_sha256"] != row["payload_sha256"]:
        row["problems"].append("payload 在出卡之后被改过，图已过期（要重出）")

    if row["provenance"] != "fetched":
        row["warnings"].append("数字没有来源时间，事后复核不了")

    if row["fetched_age_days"] is not None and row["fetched_age_days"] > max_age:
        row["warnings"].append(f"数字是 {row['fetched_age_days']} 天前抓的（超过 {max_age} 天）")

    if not row["has_png"]:
        row["warnings"].append("没有 png（档案说渲染过，但文件不在）")

    return finish()


def dir_day(folder: Path) -> datetime | None:
    try:
        return datetime.strptime(folder.name, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def report_dir(folder: Path, now: datetime, max_age: int, recent_days: int = RECENT_DAYS) -> dict:
    day = dir_day(folder)
    actionable = day is None or (now - day).days <= recent_days
    rows = [inspect(p, now, max_age, actionable) for p in payloads_in(folder)]
    rows.sort(key=lambda r: -(r["stars"] or 0))
    return {
        "dir": str(folder), "count": len(rows), "rows": rows,
        "actionable": actionable, "age_days": None if day is None else (now - day).days,
        "ok": all(r["ok"] for r in rows) if rows else True,
        "blocked": [r["stem"] for r in rows if r["problems"]],
        "warnings": [r["stem"] for r in rows if r["warnings"]],
        "no_manifest": sum(1 for r in rows if not r["has_manifest"]),
    }


def staleness_summary(now: datetime, max_age: int, root: Path | None = None) -> dict:
    """全部已出卡的「数字有多旧」汇总。

    为什么单独一个函数：`--all` 时逐张看年龄太累，真正要回答的是
    「这批卡整体还新吗、最旧的是哪些」。实测（2026-12-15）：44 张有档案的卡里
    34 张（77%）数字超过 4 天，最旧 13 天 —— 这种「整批都旧了」的结论，
    不汇总就看不见。
    """
    base = root or HERE
    stale: list[tuple[str, int]] = []
    fresh = unknown = total = 0
    for m in sorted(base.rglob("*.card.json")):
        try:
            d = json.loads(m.read_text(encoding="utf-8"))
        except ValueError:
            continue
        total += 1
        fa = (d.get("stats") or {}).get("fetched_at")
        age = _age_days(fa, now)
        stem = m.name[: -len(".card.json")]
        if age is None:
            unknown += 1
        elif age > max_age:
            stale.append((stem, age))
        else:
            fresh += 1
    stale.sort(key=lambda x: -x[1])
    return {"total": total, "fresh": fresh, "stale": len(stale), "unknown": unknown,
            "worst": stale[:8]}


def fmt_num(n) -> str:
    if n is None:
        return "—"
    n = int(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 100_000:
        return f"{n / 1000:.0f}k"
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def print_dir(rep: dict) -> None:
    rows = rep["rows"]
    age = "" if rep.get("age_days") is None else f"（{rep['age_days']} 天前）"
    print(f"{rep['dir']} · {rep['count']} 份 payload{age}")
    if not rows:
        print("  （这个目录里没有 payload）")
        return
    if not rep["actionable"]:
        nm = rep["no_manifest"]
        print(f"  历史批次：不判「能不能发」（作业早就发过了）。"
              f"其中 {nm} 张没有档案")
        return
    good = sum(1 for r in rows if r["ok"])
    prov = sum(1 for r in rows if r["provenance"] == "fetched")
    print(f"  可以发 {good} / {len(rows)} · 数字有来源 {prov} / {len(rows)}")
    for r in rows:
        if r["problems"]:
            mark = "✗"
        elif r["notes"]:
            mark = "·"
        else:
            mark = "✓"
        star = fmt_num(r["stars"]).rjust(5)
        style = (r["style"] or "?").ljust(18)[:18]
        age_s = "—" if r["fetched_age_days"] is None else f"{r['fetched_age_days']}天"
        print(f"  {mark} {r['stem'][:38]:38} ★{star}  {style} 数字 {age_s:>4}")
        for p in r["problems"]:
            print(f"      [问题] {p}")
        for w in r["warnings"]:
            print(f"      [提醒] {w}")
        for n in r["notes"]:
            print(f"      [说明] {n}")
    if rep["ok"]:
        print("  结论：这批可以发。")
    else:
        print(f"  结论：不能整批发 —— {len(rep['blocked'])} 张有问题"
              f"（{', '.join(rep['blocked'][:4])}{'…' if len(rep['blocked']) > 4 else ''}）")


# ---------------------------------------------------------------- 自检
def selftest() -> int:
    import tempfile

    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:44} {'✓' if cond else '✗'}  {'' if cond else detail}")

    now = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
    print("daily_report 自检")
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        # 1) 正常：payload + 匹配的哈希 + 可发 + 有来源
        good = folder / "good.json"
        good.write_text(json.dumps({"owner": "a", "repo": "b", "stars": 10}), encoding="utf-8")
        (folder / "good.png").write_bytes(b"png")
        (folder / "good.card.json").write_text(json.dumps({
            "publishable": True, "blocked_by": [], "payload_sha256": _sha(good),
            "stats": {"stars": 10, "fetched_at": "2026-12-06T00:00:00Z"},
            "stats_provenance": "fetched", "style": {"id": "obsidian"},
            "rendered_at": "2026-12-06T00:00:00Z",
        }, ensure_ascii=False), encoding="utf-8")

        # 2) 出卡之后 payload 被改过
        edited = folder / "edited.json"
        edited.write_text(json.dumps({"owner": "a", "repo": "c", "stars": 20}), encoding="utf-8")
        (folder / "edited.png").write_bytes(b"png")
        (folder / "edited.card.json").write_text(json.dumps({
            "publishable": True, "blocked_by": [], "payload_sha256": "deadbeef",
            "stats": {"stars": 20}, "stats_provenance": "fetched",
        }), encoding="utf-8")

        # 3) 被闸门拦下
        blocked = folder / "blocked.json"
        blocked.write_text(json.dumps({"owner": "a", "repo": "d"}), encoding="utf-8")
        (folder / "blocked.card.json").write_text(json.dumps({
            "publishable": False, "blocked_by": ["E_FIELD_MISSING"],
            "payload_sha256": _sha(blocked), "stats": {},
            "stats_provenance": "unknown",
        }), encoding="utf-8")

        # 4) 只有 payload（刚写完、还没出卡）→ 正常中间状态，不算问题
        (folder / "naked.json").write_text(json.dumps({"owner": "a", "repo": "e"}), encoding="utf-8")

        # 4b) 有图但没有档案 → 图没经过闸门，算问题
        half = folder / "half.json"
        half.write_text(json.dumps({"owner": "a", "repo": "g"}), encoding="utf-8")
        (folder / "half.png").write_bytes(b"png")

        # 5) 数字很旧
        old = folder / "old.json"
        old.write_text(json.dumps({"owner": "a", "repo": "f", "stars": 5}), encoding="utf-8")
        (folder / "old.png").write_bytes(b"png")
        (folder / "old.card.json").write_text(json.dumps({
            "publishable": True, "blocked_by": [], "payload_sha256": _sha(old),
            "stats": {"stars": 5, "fetched_at": "2026-11-01T00:00:00Z"},
            "stats_provenance": "fetched",
        }), encoding="utf-8")
        (folder / "candidates.json").write_text("{}", encoding="utf-8")

        rep = report_dir(folder, now, max_age=3)
        by = {r["stem"]: r for r in rep["rows"]}
        check("candidates.json 不算 payload", "candidates" not in by)
        check("正常卡：ok 且无问题无提醒", by["good"]["ok"] and not by["good"]["warnings"],
              str(by["good"]))
        check("改过的 payload 被抓到", any("改过" in p for p in by["edited"]["problems"]))
        check("被拦的卡被抓到", any("闸门" in p for p in by["blocked"]["problems"]))
        check("只有 payload（还没出卡）算说明，不算问题",
              by["naked"]["ok"] and any("还没出卡" in n for n in by["naked"]["notes"]),
              str(by["naked"]))
        check("有图没档案 -> 问题", any("没有 .card.json" in p for p in by["half"]["problems"]))
        check("数字旧了算提醒、不算问题",
              by["old"]["ok"] and any("天前" in w for w in by["old"]["warnings"]))
        check("整批结论：不能发", not rep["ok"] and len(rep["blocked"]) == 3, str(rep["blocked"]))

        # 6) 空目录 / 历史卡
        empty = folder / "empty"
        empty.mkdir()
        rep2 = report_dir(empty, now, 3)
        check("空目录不崩且 ok", rep2["ok"] and rep2["count"] == 0)

        legacy_dir = folder / "2026-11-20"
        legacy_dir.mkdir()
        lp = legacy_dir / "oldie.json"
        lp.write_text(json.dumps({"owner": "a", "repo": "z"}), encoding="utf-8")
        (legacy_dir / "oldie.png").write_bytes(b"png")
        rep3 = report_dir(legacy_dir, now, 3)
        check("更早的批次：不判能不能发，也不算问题",
              rep3["actionable"] is False and rep3["ok"], str(rep3["rows"]))
        check("更早的批次：缺档案的数量仍被记下来", rep3["no_manifest"] == 1)

        recent_dir = folder / "2026-12-06"
        recent_dir.mkdir()
        rp = recent_dir / "newie.json"
        rp.write_text(json.dumps({"owner": "a", "repo": "y"}), encoding="utf-8")
        (recent_dir / "newie.png").write_bytes(b"png")
        rep4 = report_dir(recent_dir, now, 3)
        check("最近批次里「有图没档案」仍然算问题",
              rep4["actionable"] and not rep4["ok"], str(rep4["rows"]))

        # 7) 档案不是合法 JSON
        bad = folder / "badjson.json"
        bad.write_text("{}", encoding="utf-8")
        (folder / "badjson.card.json").write_text("{not json", encoding="utf-8")
        r = inspect(bad, now, 3)
        check("坏档案被当成问题，不崩", not r["ok"] and any("JSON" in p for p in r["problems"]))

        # 8) 数字时效汇总（单独一个干净的子目录，别被前面的用例污染）
        st_root = Path(td) / "staletest"
        st_root.mkdir()
        for name, stars, fetched in (
                ("new", 100, "2026-12-06T00:00:00Z"),
                ("mid", 200, "2026-12-01T00:00:00Z"),
                ("old", 300, "2026-11-20T00:00:00Z"),
        ):
            p = st_root / name
            p.write_text(json.dumps({"owner": "a", "repo": name}), encoding="utf-8")
            (st_root / f"{name}.card.json").write_text(json.dumps({
                "publishable": True, "blocked_by": [], "payload_sha256": _sha(p),
                "stats": {"stars": stars, "fetched_at": fetched},
                "stats_provenance": "fetched",
            }), encoding="utf-8")
        s = staleness_summary(now, max_age=4, root=st_root)
        check("汇总：总数/新/旧对得上", s["total"] == 3 and s["fresh"] == 1
              and s["stale"] == 2 and s["unknown"] == 0, str(s))
        check("最旧排前面", s["worst"][0][0] == "old" and s["worst"][0][1] == 17,
              str(s["worst"]))
        check("超龄的都进了 worst", "mid" in {w[0] for w in s["worst"]})

        nodate = st_root / "nodate"
        nodate.mkdir()
        np_ = nodate / "x.json"
        np_.write_text("{}", encoding="utf-8")
        (nodate / "x.card.json").write_text(json.dumps({
            "publishable": True, "stats": {"stars": 1},
            "stats_provenance": "unknown",
        }), encoding="utf-8")
        s2 = staleness_summary(now, 4, root=st_root)
        check("没有 fetched_at 的算 unknown，不算旧", s2["unknown"] == 1
              and s2["stale"] == 2, str(s2))

    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="把出好的卡读回来：这批能不能发")
    ap.add_argument("dirs", nargs="*", help="daily/<date> 目录（默认最新的那个）")
    ap.add_argument("--all", action="store_true", help="daily/ 下每个日期都看")
    ap.add_argument("--max-age", type=int, default=PROVENANCE_WARN_DAYS,
                    help=f"数字超过 N 天就提醒（默认 {PROVENANCE_WARN_DAYS}）")
    ap.add_argument("--json", dest="as_json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    here = Path(__file__).resolve().parent
    daily = here / "daily"
    now = datetime.now(timezone.utc)

    if args.dirs:
        dirs = [Path(d) for d in args.dirs]
    elif args.all:
        dirs = sorted(p for p in daily.glob("*") if p.is_dir())
    else:
        dates = sorted(p for p in daily.glob("*") if p.is_dir())
        if not dates:
            raise SystemExit(f"{daily} 里没有日期目录")
        dirs = [dates[-1]]

    missing = [d for d in dirs if not d.is_dir()]
    if missing:
        raise SystemExit(f"目录不存在：{', '.join(str(d) for d in missing)}")

    reports = [report_dir(d, now, args.max_age) for d in dirs]
    if args.as_json:
        print(json.dumps(reports, ensure_ascii=False, indent=1))
    else:
        for i, rep in enumerate(reports):
            if i:
                print()
            print_dir(rep)
        if len(reports) > 1:
            bad = sum(1 for r in reports if not r["ok"])
            print(f"\n合计 {len(reports)} 天：{len(reports) - bad} 天可以发，{bad} 天有问题")

        # 整批的数字新不新（跨所有已出卡的档案汇总）
        summ = staleness_summary(now, args.max_age)
        if summ["total"]:
            print(f"\n数字时效（{summ['total']} 张有档案的卡）："
                  f"{summ['fresh']} 张在 {args.max_age} 天内 · "
                  f"{summ['stale']} 张超过（{summ['unknown']} 张没来源）")
            if summ["stale"]:
                worst = "、".join(f"{s}（{a} 天前）" for s, a in summ["worst"][:5])
                print(f"  最旧几张：{worst}"
                      f"{'…' if summ['stale'] > 5 else ''}")
                print("  → 这些卡发出去前值得先重抓一次数字（`repo_brief --full` 会顺手刷新）")
    return 0 if all(r["ok"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
