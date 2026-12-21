#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一张 daily 卡「提升」进合集（collection/collection.json）。

为什么要有这个
--------------
合集是策展的那一层（`collection/collection.json` + `build_collection.py` 出的 index.html），
daily 是每天冒新卡的那一层。但一座 daily 卡想进合集，现在要手工改四处 JSON：
期号（下一个空着的）、风格映射（哪期用哪套风格）、期条目（日期/标题/主题）、卡条目本身。
漏一处，`build_collection.py` 就渲染错或者整页崩。

这个命令把四处一起做对：**期号自动取下一个空着的**、**风格取这张卡实际渲过的那套**
（读 `.card.json`）、期条目自动建（主题可以留空待补）、卡条目照 payload 搬。

用法
----
    python promote.py daily/2026-12-15/seeARMS__keystone.json          # 提升进合集
    python promote.py daily/.../x.json --dry-run                      # 只看会改什么，不写
    python promote.py daily/.../x.json --theme "agent 干活时它接住手"    # 补本期主题
    python promote.py daily/.../x.json --collection tmp/collection.json  # 写到别处（测试用）
    python promote.py --selftest

退出码：0 提升成功（或 dry-run 通过）；1 失败（已提升过 / 找不到档案 / JSON 坏了）。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_COLLECTION = HERE / "collection" / "collection.json"


def load_collection(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"找不到合集文件：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit(f"合集文件不是合法 JSON：{path}")


def next_issue(coll: dict) -> int:
    nums = [i["n"] for i in coll.get("issues") or [] if isinstance(i, dict) and "n" in i]
    return (max(nums) + 1) if nums else 1


def already_promoted(coll: dict, owner: str, repo: str) -> bool:
    key = f"{owner}/{repo}".lower()
    return any(isinstance(c, dict) and f"{c.get('owner','')}/{c.get('repo','')}".lower() == key
               for c in coll.get("cards") or [])


def promote(payload: dict, style_id: str, theme: str | None, coll_path: Path) -> dict:
    """提升一张卡。返回 {issue, entry, changed_keys}；写盘由调用方决定。"""
    coll = load_collection(coll_path)
    owner = payload.get("owner") or ""
    repo = payload.get("repo") or ""
    if not owner or not repo:
        raise SystemExit("payload 里没有 owner/repo，提不进去")
    if already_promoted(coll, owner, repo):
        raise SystemExit(f"{owner}/{repo} 已经在合集里了 —— 不用再提升")

    issue = next_issue(coll)
    entry = {
        "issue": issue,
        "starred": False,
        "owner": owner,
        "repo": repo,
        "name_zh": payload.get("name_zh") or repo,
        "tagline": payload.get("tagline") or "",
        "pain": [p for p in (payload.get("pain") or []) if p],
        "for_who": payload.get("for_who") or "",
        "start": payload.get("start") or payload.get("install") or "",
        "verdict": payload.get("verdict") or "",
    }

    coll.setdefault("cards", []).append(entry)
    coll.setdefault("issues", []).append({
        "n": issue, "date": date.today().isoformat(),
        "title": f"第 {issue} 期", "theme": theme or "（待补主题）",
    })
    coll.setdefault("collection", {}).setdefault("styles", {})[str(issue)] = style_id
    # 副标题写着「N 期晨报讲过的 N 个项目」，数字要跟着走
    coll["collection"]["subtitle"] = (
        f"{len(coll['issues'])} 期晨报讲过的 {len(coll['cards'])} 个项目，一张卡看懂它到底能干什么")
    return {"issue": issue, "entry": entry, "collection": coll}


def read_card(payload_path: Path) -> tuple[dict, str]:
    """payload + 它渲过的那套风格（.card.json 里记着）。"""
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    manifest = payload_path.with_name(payload_path.stem + ".card.json")
    style_id = "obsidian"
    if manifest.exists():
        try:
            style_id = (json.loads(manifest.read_text(encoding="utf-8")).get("style") or {}).get("id") or "obsidian"
        except ValueError:
            pass
    return payload, style_id


# ---------------------------------------------------------------- 自检
def selftest() -> int:
    import tempfile

    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:40} {'✓' if cond else '✗'}  {'' if cond else detail}")

    print("promote 自检")
    payload = {"owner": "demo", "repo": "thing", "name_zh": "Thing",
               "tagline": "一句话", "pain": ["痛一", "痛二"],
               "for_who": "给谁", "start": "pip install thing", "verdict": "结论。"}
    with tempfile.TemporaryDirectory() as td:
        coll_path = Path(td) / "collection.json"
        coll_path.write_text(json.dumps({
            "collection": {"title": "合集", "subtitle": "旧", "styles": {"1": "obsidian"}},
            "issues": [{"n": 1, "date": "2026-11-13", "title": "第 1 期", "theme": "旧主题"}],
            "cards": [{"issue": 1, "owner": "a", "repo": "b", "name_zh": "B"}],
        }, ensure_ascii=False), encoding="utf-8")

        r = promote(payload, "wandering-earth", "agent 接住手", coll_path)
        # main() 的写盘路径：promote 只改内存，调用方负责落盘 —— 自检也要先落盘再测重复
        coll_path.write_text(json.dumps(r["collection"], ensure_ascii=False, indent=1),
                             encoding="utf-8")
        coll = r["collection"]
        check("期号自动 +1", r["issue"] == 2, str(r["issue"]))
        check("风格映射记上", coll["collection"]["styles"]["2"] == "wandering-earth")
        check("期条目建了", coll["issues"][-1]["theme"] == "agent 接住手")
        check("卡条目字段齐", all(k in r["entry"] for k in
                                  ("issue", "owner", "repo", "tagline", "pain", "verdict")))
        check("subtitle 数字更新", "2 期" in coll["collection"]["subtitle"]
              and "2 个项目" in coll["collection"]["subtitle"], coll["collection"]["subtitle"])

        # 重复提升会被拦（文件里已经有了）
        try:
            promote(payload, "obsidian", None, coll_path)
            check("重复提升被拦", False)
        except SystemExit:
            check("重复提升被拦", True)

        # 没有 owner/repo
        try:
            promote({"name_zh": "x"}, "obsidian", None, coll_path)
            check("缺 owner/repo 被拦", False)
        except SystemExit:
            check("缺 owner/repo 被拦", True)

        # 合集 JSON 坏了
        bad = Path(td) / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        try:
            promote(payload, "obsidian", None, bad)
            check("坏合集 JSON 被拦", False)
        except SystemExit:
            check("坏合集 JSON 被拦", True)

    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="把一张 daily 卡提升进合集")
    ap.add_argument("payload", nargs="?", help="daily payload JSON")
    ap.add_argument("--theme", help="本期主题（编辑判断；留空写「（待补主题）」）")
    ap.add_argument("--collection", default=str(DEFAULT_COLLECTION),
                    help="合集 JSON 路径（默认 collection/collection.json）")
    ap.add_argument("--dry-run", action="store_true", help="只看会改什么，不写盘")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    src = Path(args.payload)
    if not src.exists():
        raise SystemExit(f"找不到 {src}")
    payload, style_id = read_card(src)

    coll_path = Path(args.collection)
    try:
        result = promote(payload, style_id, args.theme, coll_path)
    except SystemExit as e:
        print(f"提升失败：{e}", file=sys.stderr)
        return 1

    e = result["entry"]
    print(f"提升进合集第 {result['issue']} 期：{e['owner']}/{e['repo']}"
          f"（{e['name_zh']}）· 风格 {style_id}")
    print(f"  期主题：{result['collection']['issues'][-1]['theme']}")
    if args.dry_run:
        print("  [dry-run] 没有写盘")
        return 0
    coll_path.write_text(json.dumps(result["collection"], ensure_ascii=False, indent=1) + "\n",
                         encoding="utf-8")
    print(f"  已写入 {coll_path}")
    print("  下一步：python collection/build_collection.py   # 重新出合集页")
    return 0


if __name__ == "__main__":
    sys.exit(main())
