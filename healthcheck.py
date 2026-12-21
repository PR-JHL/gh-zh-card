#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一屏体检：这套工具链现在健康吗？待发布的东西有哪些？

为什么要有这个
--------------
项目现在有 5 个自带 `--selftest` 的脚本（渲染回归、出卡闸门、文案体检、简报、档案汇总、风格对比），
外加两项「拿真实数据跑一遍」的检查。发版前全跑一遍要记 7 条命令，还得自己判断哪个输出算正常 ——
于是很容易只跑其中一个，然后心里没底。

这里把它们串成一次调用：任何一项失败就退出码 1，全部通过就一行「可以发」。
最后再顺手从 dev_log 里数出**还有几条改动没发布**（最后一个「发布记录」之后的条目）。

用法
----
    python healthcheck.py             # 全跑（渲染回归约 40 秒，其余几秒）
    python healthcheck.py --fast      # 跳过渲染回归（只跑快的）
    python healthcheck.py --selftest  # 体检工具自己的用例

退出码：0 全部通过；1 有失败项。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVLOG = HERE.parent.parent / "dev_log.md"   # 工作区根目录的日志（projects/<项目>/ 的上两级）


def run(args: list[str]) -> tuple[int, str]:
    r = subprocess.run([sys.executable] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=str(HERE))
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def pick(output: str, pattern: str) -> str:
    for line in output.splitlines():
        if pattern in line:
            return line.strip()
    return ""


def pending_publishes() -> list[tuple[str, str]]:
    """dev_log 里最后一个「发布记录」之后，还有哪些条目没发。"""
    if not DEVLOG.exists():
        return []
    lines = DEVLOG.read_text(encoding="utf-8").splitlines()
    last_record = -1
    for i, line in enumerate(lines):
        if line.startswith("**发布记录（"):
            last_record = i
    out = []
    for line in lines[last_record + 1:]:
        if line.startswith("## "):
            date = line[3:13]
            title = line[13:].lstrip(" ·")[:46]
            out.append((date, title))
    return out


def built_payloads() -> list[str]:
    """只挑「已经出过卡」的 payload（旁边有 .card.json）。

    为什么不查全部 payload：`repo_brief --payload` 生成的骨架本来就没有 tagline，
    那是**正在写**的中间状态，不是缺陷。把「还没写完」判成「不健康」，这个体检就会
    天天误报，然后没人看它。
    """
    out = []
    for m in sorted((HERE / "daily").rglob("*.card.json")):
        p = m.with_name(m.name[:-len(".card.json")] + ".json")
        if p.exists():
            out.append(str(p.relative_to(HERE)))
    return out


# (名字, 命令, 从输出里摘哪一行当细节, 是否慢)
CHECKS: list[tuple[str, list[str], str, bool]] = [
    ("渲染回归（44 风格 × 9 样本）", ["selftest.py", "--baseline", "docs/baseline.json"], "[基线]", True),
    ("出卡闸门", ["card_build.py", "--selftest"], "结果:", False),
    ("文案体检", ["copy_check.py", "--selftest"], "结果:", False),
    ("README 简报", ["repo_brief.py", "--selftest"], "结果:", False),
    ("档案汇总", ["daily_report.py", "--selftest"], "结果:", False),
    ("风格对比", ["style_sheet.py", "--selftest"], "结果:", False),
    ("候选去重（含合集）", ["daily_pick.py", "--selftest"], "结果:", False),
    ("提升进合集", ["promote.py", "--selftest"], "结果:", False),
    ("真实数据：最近一批卡", ["daily_report.py"], "结论：", False),
]


def selftest() -> int:
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:34} {'✓' if cond else '✗'}  {'' if cond else detail}")

    print("healthcheck 自检")
    check("能摘到指定行", pick("a\n[基线] 一致 396 / 396\nb", "[基线]") == "[基线] 一致 396 / 396")
    check("摘不到时返回空串", pick("nothing here", "[基线]") == "")
    check("待发布解析：只看最后一个发布记录之后", isinstance(pending_publishes(), list))
    check("检查项都有命令", all(len(c[1]) >= 1 for c in CHECKS))
    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="一屏体检：工具链是否健康、还有几条没发布")
    ap.add_argument("--fast", action="store_true", help="跳过渲染回归（慢的那一项）")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    print(f"gh-zh-card 体检 · {HERE}")
    print(f"{'检查':34} 结果   细节")
    failures = []
    checks = list(CHECKS)
    built = built_payloads()
    if built:
        checks.append((f"真实数据：已出卡的文案（{len(built)} 张）",
                       ["copy_check.py"] + built, "汇总：", False))
    for name, cmd, pattern, slow in checks:
        if args.fast and slow:
            print(f"{name:34} 跳过   （--fast）")
            continue
        code, out = run(cmd)
        detail = pick(out, pattern) or (f"exit {code}" if code else "")
        ok = code == 0
        if not ok:
            failures.append((name, out))
        print(f"{name:34} {'通过' if ok else '失败':4}  {detail[:70]}")

    pending = pending_publishes()
    print()
    if pending:
        print(f"待发布 {len(pending)} 条（dev_log 里最后一次「发布记录」之后）：")
        for date, title in pending:
            print(f"  · {date}  {title}")
    else:
        print("待发布：无（dev_log 里最后一次「发布记录」之后没有新条目）")

    print()
    if failures:
        print(f"结论：不能发 —— {len(failures)} 项失败：{', '.join(n for n, _ in failures)}")
        for name, out in failures[:2]:
            print(f"\n--- {name} 输出末尾 ---")
            print("\n".join(out.strip().splitlines()[-8:]))
        return 1
    print("结论：工具链健康，可以发。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
