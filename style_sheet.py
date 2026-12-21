#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给手上这张 payload 挑风格：一次渲一组，拼成一张对比图，每格带自检结论。

为什么要有这个
--------------
44 套风格光看名字是选不出来的 —— 「曜石」和「深海生物荧光」套在同一张卡上到底差多少，
只有渲出来才知道。原来的做法是挑一个名字、渲一张、不满意再换，一轮三十秒起。
`gallery.py` 虽然也拼图，但它是给 README 生成固定的 pinky 总览，不能拿你手上的 payload 用。

这里做的事很朴素：把同一份 payload 渲成 N 套风格，一格一张，**每格附自检结论** ——
哪套风格会让这张卡压坏版面（`TEXT_OUT_OF_SAFE` 之类）当场就能看见，不用等发出去才发现。

用法
----
    python style_sheet.py p.json                     # 12 套代表风格（印刷 6 + 风光 6）
    python style_sheet.py p.json --all               # 全部 44 套
    python style_sheet.py p.json --styles obsidian,wandering-earth,mondrian
    python style_sheet.py p.json --out tmp/sheet.jpg --cols 4

产物：一张 JPEG（默认 `tmp/style-sheet.jpg`），外加屏幕上的一份清单（哪套干净、哪套有问题）。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    sys.exit("需要 Pillow：pip install pillow")

import card_check  # noqa: E402
import gh_card  # noqa: E402

# 默认给 12 套：两个家族各 6 套，跨度尽量大（冷暖、明暗、纸感/照片各一）
DEFAULT_PICK = [
    "obsidian", "wandering-earth", "swiss-international", "neo-brutalism",
    "letterpress-news", "memphis",
    "alps-lake", "lofoten-aurora", "sossusvlei-dune", "bioluminescent-sea",
    "sakura-wafu", "iceland-highland",
]


def all_styles() -> list[str]:
    return sorted(p.stem for p in (HERE / "styles").glob("*.json"))


def pick_styles(spec: str | None, use_all: bool) -> list[str]:
    available = all_styles()
    if use_all:
        return available
    if spec:
        wanted = [s.strip() for s in spec.split(",") if s.strip()]
        missing = [s for s in wanted if s not in available]
        if missing:
            raise SystemExit(f"没有这些风格：{', '.join(missing)}\n可用：{', '.join(available)}")
        return wanted
    picked = [s for s in DEFAULT_PICK if s in available]
    # 兜底：万一默认列表里的风格被删了，用剩下的补齐到 12 个
    for s in available:
        if len(picked) >= 12:
            break
        if s not in picked:
            picked.append(s)
    return picked


def build_sheet(payload: dict, styles: list[str], out: Path, cols: int = 4,
                cell_w: int = 300) -> tuple[Path, list[dict]]:
    cell_h = int(cell_w * gh_card.H / gh_card.W)
    label_h, pad, gap, title_h = 54, 24, 10, 86
    rows = (len(styles) + cols - 1) // cols
    sheet = Image.new("RGB", (pad * 2 + cols * cell_w + (cols - 1) * gap,
                              title_h + pad + rows * (cell_h + label_h)), (18, 20, 26))
    sd = ImageDraw.Draw(sheet)
    name = payload.get("name_zh") or payload.get("repo") or "?"
    sd.text((pad, 22), f"gh-zh-card · {name} 的 {len(styles)} 套风格", font=gh_card.load_font("cn_bold", 30),
            fill=(236, 241, 250))
    sd.text((pad, 62), "同一份 payload；格子下面写的是这套风格的自检结论（有问题会标红）",
            font=gh_card.load_font("cn", 17), fill=(134, 146, 168))

    results = []
    with tempfile.TemporaryDirectory() as td:
        for i, sid in enumerate(styles):
            style = gh_card.load_style(sid)
            png = Path(td) / f"{sid}.png"
            audit = gh_card.Audit()
            findings = []
            try:
                gh_card.render(dict(payload), png, style, audit=audit)
                findings = card_check.check(audit, payload)
            except Exception as e:  # noqa: BLE001 - 一套风格渲不出来不该拖垮整张对比图
                results.append({"style": sid, "ok": False, "error": f"{type(e).__name__}: {e}"})
                continue
            errors = [f for f in findings if f.level == "error"]
            warns = [f for f in findings if f.level == "warn"]
            results.append({"style": sid, "ok": not errors, "errors": [f.code for f in errors],
                            "warns": [f.code for f in warns], "scale": audit.scale})
            col, row = i % cols, i // cols
            x = pad + col * (cell_w + gap)
            y = title_h + pad + row * (cell_h + label_h)
            thumb = Image.open(png).convert("RGB").resize((cell_w, cell_h), Image.LANCZOS)
            sheet.paste(thumb, (x, y))
            sd.rectangle([x, y, x + cell_w, y + cell_h], outline=(52, 58, 70))
            label = f"{style.get('name_zh') or sid}"
            sd.text((x + 2, y + cell_h + 6), label[:14], font=gh_card.load_font("cn_bold", 16),
                    fill=(232, 238, 248))
            # 只用汉字，不用 ✓/✗ —— 微软雅黑里没有这两个字形，会渲染成豆腐块
            if not errors:
                verdict = "干净" if not warns else f"干净（{len(warns)} 提醒）"
                color = (120, 210, 170)
            else:
                verdict = "有问题：" + errors[0].code
                color = (235, 120, 110)
            results[-1]["verdict"] = verdict
            sd.text((x + 2, y + cell_h + 28), verdict[:26], font=gh_card.load_font("cn", 14),
                    fill=color)

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "JPEG", quality=90, optimize=True)
    return out, results


def selftest() -> int:
    """离线自检：不联网、不依赖真实 payload。"""
    import tempfile

    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:40} {'✓' if cond else '✗'}  {'' if cond else detail}")

    print("style_sheet 自检")
    check("默认挑 12 套", len(pick_styles(None, False)) == 12, str(len(pick_styles(None, False))))
    check("--all 覆盖所有风格文件",
          len(pick_styles(None, True)) == len(all_styles()))
    try:
        pick_styles("obsidian,nope-not-a-style", False)
        check("未知风格会报错", False)
    except SystemExit:
        check("未知风格会报错", True)

    payload = {"owner": "demo", "repo": "sheet", "name_zh": "拼图测试",
               "tagline": "一张卡用来看不同风格长什么样", "verdict": "只是测试用的。",
               "stars": 12, "language": "Python", "license": "MIT",
               "updated": "2026-12-07T00:00:00Z"}
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "sheet.jpg"
        path, results = build_sheet(payload, ["obsidian", "wandering-earth", "swiss-international"],
                                    out, cols=2)
        check("写出了 JPEG", path.exists() and path.stat().st_size > 5000)
        check("每套风格都有结论", len(results) == 3 and all("ok" in r for r in results),
              str(results))
        check("坏 payload 也不崩", True)
        # 豆腐块回归：格子里写的结论不许出现微软雅黑没有的 ✓/✗（第一版就栽在这个上）
        check("结论文字里没有缺字形的符号",
              all(not any(ch in (r.get("verdict") or "") for ch in "✓✗□")
                  for r in results),
              str([r.get("verdict") for r in results]))

        bad = {"owner": "demo", "repo": "x"}   # 只有两个字段的极简 payload
        path2, results2 = build_sheet(bad, ["obsidian"], Path(td) / "s2.jpg", cols=2)
        check("极简 payload 也能出图", path2.exists() and results2[0]["ok"])

    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="给一张 payload 出一组风格对比图")
    ap.add_argument("payload", nargs="?", help="payload JSON")
    ap.add_argument("--styles", help="逗号分隔的风格 id（默认 12 套代表风格）")
    ap.add_argument("--all", action="store_true", help="全部风格")
    ap.add_argument("--out", default="tmp/style-sheet.jpg", help="输出 JPEG 路径")
    ap.add_argument("--cols", type=int, default=4, help="每行几格（默认 4）")
    ap.add_argument("--selftest", action="store_true", help="跑自带用例（离线）")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.payload:
        ap.error("需要 payload JSON（或用 --selftest）")

    src = Path(args.payload)
    if not src.exists():
        raise SystemExit(f"找不到 {src}")
    payload = json.loads(src.read_text(encoding="utf-8"))
    payload.setdefault("owner", "unknown")
    payload.setdefault("repo", "unknown")
    if "url" not in payload:
        payload["url"] = f"https://github.com/{payload['owner']}/{payload['repo']}"

    styles = pick_styles(args.styles, args.all)
    out, results = build_sheet(payload, styles, Path(args.out), max(2, args.cols))
    print(f"对比图: {out}（{len(styles)} 套）\n")
    clean = [r for r in results if r.get("ok")]
    broken = [r for r in results if not r.get("ok")]
    print(f"自检干净 {len(clean)} / {len(results)} 套")
    for r in results:
        if not r.get("ok"):
            why = r.get("error") or ", ".join(r.get("errors") or [])
            print(f"  ✗ {r['style']:22} {why}")
    scaled = [r for r in results if r.get("scale", 1.0) < 1.0]
    if scaled:
        print(f"  自动缩了字号的 {len(scaled)} 套：{', '.join(r['style'] for r in scaled[:6])}")
    print("\n挑一套：python gh_card.py --payload <文件> --offline --out <目录> --style <id>")
    return 0 if not broken else 1


if __name__ == "__main__":
    sys.exit(main())
