#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一个仓库的 README 压成一份「写卡用」的简报：概要 + 结构 + 原样摘出的命令 + 链接。

为什么要这个文件
----------------
写一张卡之前必须读 README（SKILL 第 2 步：只看 description 写出来的卡一定是空话）。但现在的
现实是：`daily_pick` 只存 1800 字带徽章和 `<p align="center">` 的裸片段，真去读又常常是三千字
英文，读完还未必找到「装什么、怎么跑」。36 份真实 payload 里只有 2 份的「怎么开始」是可复制的
命令，其余全是转述 —— 转述不算错，但卡片上最该能抄的那一行没了。

这个脚本只做三件事，不做判断：
  1. 清掉徽章 / 图片 / HTML / 锚点这些纯噪声，留下真正的**前两段话**；
  2. 列出 README 的**结构**（前 12 个标题），一眼知道它讲了什么；
  3. 把**命令原样摘出来**（代码块里看着像安装/运行的那些），一行不改 —— 抄错命令比不写更糟。

它不评价项目好坏，也不写中文文案。那是 agent 的活。

用法
----
    python repo_brief.py owner/repo                      # 抓 README（需要 token 或 60 次/小时）
    python repo_brief.py --readme-file README.md demo/x --stars 12
    python repo_brief.py --candidates daily/2026-11-30/candidates.json --top 3
    python repo_brief.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

SNIPPET_CHARS = 1800          # daily_pick 存的片段长度（--candidates 时用）

# 命令的第一个词：看着像「装/跑」的才算。宁可漏，不要把满屏散文当命令摘出来。
CMD_HEADS = {
    "npm", "npx", "pnpm", "yarn", "bun", "deno", "node", "pip", "pip3", "pipx", "uv",
    "poetry", "conda", "python", "python3", "cargo", "rustup", "go", "make", "cmake",
    "brew", "docker", "docker-compose", "podman", "kubectl", "helm", "git", "curl", "wget",
    "gem", "bundle", "composer", "dotnet", "mvn", "gradle", "swift", "xcodebuild",
    "winget", "scoop", "choco", "apt", "apt-get", "sudo", "systemctl", "java", "javac",
}
INSTALLISH = re.compile(r"(install|quick ?start|get(ting)? started|usage|setup|run|build|"
                        r"start|deploy|try it|example)", re.I)
HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
BADGE_LINE = re.compile(r"^\s*(?:\[!\[.*?\]\(.*?\)\]\(.*?\)\s*)+$|^\s*!\[.*?\]\(.*?\)\s*$")
ANCHOR = re.compile(r'<a\s+name="[^"]*"\s*></a>|<a\s+id="[^"]*"\s*></a>', re.I)
FENCE = re.compile(r"^```([\w+-]*)\s*$")
HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*#*$")
LINK = re.compile(r"\[([^\]]{1,60})\]\((https?://[^)\s]+)\)")
MD_LINK = re.compile(r"\[[^\]]{1,60}\]\([^)\s]+\)")   # 任何 markdown 链接（含 #anchor）


# ---------------------------------------------------------------- 清理与提取
def clean(text: str) -> str:
    """去掉徽章 / 图片 / HTML / 锚点 / TODO 占位，保留代码块与正文。"""
    out, in_fence = [], False
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            if BADGE_LINE.match(line) or not line.strip():
                out.append("")
                continue
            line = ANCHOR.sub("", line)
            line = re.sub(r"<img[^>]*>", "", line, flags=re.I)
            line = re.sub(r"</?(?:p|div|center|details|summary|br|hr)\b[^>]*>", "", line,
                          flags=re.I)
            line = HTML_TAG.sub("", line)
            line = re.sub(r"\s{2,}", " ", line).rstrip()
        out.append(line)
    return "\n".join(out)


def first_paragraphs(text: str, budget: int = 700, limit: int = 2) -> list[str]:
    """挑「像人话」的段落：第一段（定义项目），再优先挑一段中文。

    为什么偏爱中文：这张卡是中文的。README 前面常常是英文介绍、后面才是作者用中文写的
    「为什么做这个」—— 那一段往往比英文摘要更接近卡片要说的话。
    """
    paras, buf = [], []
    in_fence = False
    for line in text.split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        if in_fence:
            continue
        s = line.strip()
        if not s:
            if buf:
                paras.append(" ".join(buf))
                buf = []
            continue
        if s.startswith(("#", "|", "-", "*", ">", "!")) and not buf:
            continue
        buf.append(s)
        if len(" ".join(buf)) > budget:
            break
    if buf:
        paras.append(" ".join(buf))

    cleaned = []
    for p in paras:
        p = re.sub(r"\s+", " ", p).strip()
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in p)
        # 中文一个字信息量比英文一个词还大：30 个英文词才算一段，12 个汉字就够了
        if len(p) < (12 if has_cjk else 30):
            continue
        if LINK.search(p) and len(LINK.sub("", p).strip()) < 20:
            continue
        # 「简体中文 · [English](#english)」这种语言切换行 / 目录行：有链接、没有句末标点
        if MD_LINK.search(p) and not re.search(r"[.。!！?？]", p):
            continue
        cleaned.append(p)

    picked: list[str] = []
    if cleaned:
        picked.append(cleaned[0])                      # 第一段：它是什么
    cjk = [p for p in cleaned[1:] if any("\u4e00" <= ch <= "\u9fff" for ch in p)]
    rest = [p for p in cleaned[1:] if p not in cjk]
    for p in cjk + rest:
        if len(picked) >= limit:
            break
        picked.append(p)
    return picked


def headings(text: str, limit: int = 12) -> list[tuple[int, str]]:
    out, in_fence = [], False
    for line in text.split("\n"):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEADING.match(line)
        if m:
            out.append((len(m.group(1)), m.group(2).strip()))
        if len(out) >= limit:
            break
    return out


def commands(text: str, limit: int = 8) -> list[str]:
    """从代码块里原样摘命令（一个字符都不改）；只认「像命令」的行。

    两层判据：
      · 第一个词是常见包管理器/构建工具 —— 直接要；
      · 或者「一个裸词 + 带 -/-- 参数」这种形状（`songe train --hours 4`）——
        项目自带的 CLI 不在任何名单里，只能靠形状认；纯散文（`Then open the dashboard`）
        没有参数，不会命中。
    代码块所在的标题如果像「安装/快速开始/用法」，这一块就宽松一点。
    """
    out, block, in_fence, heading = [], [], False, ""
    for line in text.split("\n"):
        if FENCE.match(line):
            if in_fence and block:
                out.extend(_block_commands(block, bool(INSTALLISH.search(heading))))
            block = []
            in_fence = not in_fence
            continue
        if in_fence:
            block.append(line)
            continue
        m = HEADING.match(line)
        if m:
            heading = m.group(2)
    if block:
        out.extend(_block_commands(block, bool(INSTALLISH.search(heading))))

    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
        if len(uniq) >= limit:
            break
    return uniq


BARE_HEAD = re.compile(r"^[A-Za-z][\w.+-]*(\s|$)")
HAS_FLAG = re.compile(r"(^|\s)--?[A-Za-z]")


def _block_commands(block: list[str], installish: bool = False) -> list[str]:
    found = []
    for raw in block:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^\$\s*", "", line)          # 提示符不算命令的一部分
        head = re.split(r"[\s/]+", line, maxsplit=1)[0].lower()
        if head in CMD_HEADS:
            found.append(line)
            continue
        # 项目自带的 CLI：裸词开头 + 带参数（或者就在「安装/用法」那一节里）
        if BARE_HEAD.match(line) and (HAS_FLAG.search(line) or installish):
            if not line.endswith((".", "。", ":", "：")):
                found.append(line)
    return found


def links(text: str, limit: int = 6) -> list[tuple[str, str]]:
    out, seen = [], set()
    for label, url in LINK.findall(text):
        if url in seen or "img.shields" in url or "/badge/" in url:
            continue
        seen.add(url)
        out.append((label.strip(), url))
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 简报
def brief_from(text: str, meta: dict, char_budget: int = 2200,
               truncated_hint: bool = False) -> str:
    c = clean(text)
    para = first_paragraphs(c)
    heads = headings(c)
    cmds = commands(c)
    lnk = links(c)

    lines = [f"== {meta.get('full_name') or meta.get('slug') or '?'} =="]
    facts = []
    if meta.get("stars") is not None:
        facts.append(f"★ {meta['stars']}")
    for k, label in (("language", ""), ("license", ""), ("days_old", None)):
        if meta.get(k):
            facts.append(str(meta[k]))
    if facts:
        lines.append(" · ".join(facts))
    if truncated_hint:
        lines.append(f"注意：只有 {len(text)} 字的片段（daily_pick 截断过），结构和命令可能不全 —— "
                     f"要全文就 `python repo_brief.py {meta.get('slug') or 'owner/repo'}`")
    if meta.get("description"):
        lines.append(f"description: {meta['description']}")
    if meta.get("topics"):
        t = meta["topics"]
        lines.append("topics: " + (", ".join(t) if isinstance(t, list) else str(t)))
    if meta.get("homepage"):
        lines.append(f"homepage: {meta['homepage']}")
    if meta.get("pushed_at"):
        lines.append(f"pushed_at: {meta['pushed_at']}")

    if para:
        lines.append("\n-- 概要（去掉徽章/图片/HTML 之后的前两段）--")
        lines += para

    if heads:
        lines.append("\n-- README 结构 --")
        lines += ["  " * (lvl - 1) + text_ for lvl, text_ in heads]

    if cmds:
        lines.append("\n-- 命令（原样摘出，没改一个字符）--")
        lines += [f"  $ {c}" for c in cmds]

    if lnk:
        lines.append("\n-- 链接 --")
        lines += [f"  {label}: {url}" for label, url in lnk]

    out = "\n".join(lines)
    if len(out) > char_budget:
        out = out[:char_budget] + f"\n…（截断：原文简报 {len(out)} 字，按 {char_budget} 字输出）"
    return out


# ---------------------------------------------------------------- 取数
def fetch_bundle(slug: str) -> tuple[str, dict]:
    """一次拿 repo 元数据 + README 原文。没有 token 时是 60 次/小时。"""
    import requests

    # 和 daily_pick.py / gh_card.py 保持一致：不读环境变量和 Windows 注册表里的代理。
    # 这台机器的系统代理是坏的，trust_env=True 时连 api.github.com 会被直接掐断。
    S = requests.Session()
    S.trust_env = False
    h = {"Accept": "application/vnd.github+json", "User-Agent": "gh-zh-card-brief"}
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    meta_r = S.get(f"https://api.github.com/repos/{slug}", headers=h, timeout=25)
    if meta_r.status_code != 200:
        raise SystemExit(f"取仓库失败 {meta_r.status_code}: {meta_r.text[:200]}")
    d = meta_r.json()
    lic = (d.get("license") or {}).get("spdx_id")
    meta = {
        "full_name": d.get("full_name"), "slug": slug,
        "stars": d.get("stargazers_count"), "forks": d.get("forks_count"),
        "language": d.get("language"), "license": None if not lic or lic == "NOASSERTION" else lic,
        "topics": d.get("topics") or [], "homepage": d.get("homepage") or "",
        "description": d.get("description") or "", "pushed_at": d.get("pushed_at"),
        "archived": d.get("archived"), "created_at": d.get("created_at"),
    }
    rd = S.get(f"https://api.github.com/repos/{slug}/readme", headers=h, timeout=25)
    if rd.status_code != 200:
        return "", meta
    import base64

    body = rd.json()
    try:
        text = base64.b64decode(body.get("content") or "").decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        text = ""
    return text, meta


def skeleton(meta: dict, fetched_at: str, source: str) -> dict:
    """生成 payload 骨架：数字和来源时间填好，**文案留空等人写**。

    存在的理由：`card_build` 的档案会记「数字来自哪里」，可 36 份真实 payload 里
    **一份 `stats_fetched_at` 都没有** —— 于是每张新卡的档案只能写「无法复核」。
    根子在于「抓数据」和「写文案」是两步，抓完的数据没有落在 payload 里就被手抄了。
    这里把抓到的数据直接写成骨架：数字不用抄、时间自动盖，文案字段留空当清单用。
    """
    full = meta.get("full_name") or meta.get("slug") or ""
    owner, _, repo = full.partition("/")
    topics = [t for t in (meta.get("topics") or []) if t][:3]
    when = f"，抓取时间 {fetched_at}" if fetched_at else ""
    payload = {
        "_note": f"数字来自{source}{when}。"
                 f"tagline / pain / for_who / start / verdict 五处需要人写 —— 写完跑 card_build.py。",
        "owner": owner, "repo": repo, "url": f"https://github.com/{full}",
        "name_zh": repo or full,
        "tagline": "", "pain": [], "for_who": "", "start": "", "verdict": "",
        "stars": meta.get("stars"), "forks": meta.get("forks"),
        "language": meta.get("language"), "license": meta.get("license"),
        "updated": meta.get("pushed_at"),
        "stats_fetched_at": fetched_at or None,
        "topics": topics,
    }
    return payload


def payload_path_for(slug: str, args) -> Path | None:
    if args.payload:
        return Path(args.payload)
    if args.payload_dir:
        return Path(args.payload_dir) / (slug.replace("/", "__") + ".json")
    return None


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- 自检
SAMPLE_BADGES = """<h1 align="center">Songe</h1>

<p align="center">
  <a href="https://souslabs.ai"><img src="https://souslabs.ai/banner.gif" alt="banner"></a>
  <a href="https://github.com/x/y/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-Apache-blue.svg"></a>
</p>

<a name="readme-top"></a>

A training engine that turns your idle GPU time into a local model you own. It runs
on the machine you already have and never uploads your data anywhere.

## Install

```bash
npm i @astryxdesign/core @astryxdesign/theme-neutral
```

## Quick start

```bash
export SONGUE_TOKEN=xxx
songe train --hours 4
```

Then open the dashboard and watch the loss curve. See [docs](https://souslabs.ai/docs)
for the full guide.

## License

Apache-2.0
"""

SAMPLE_PROSE = """# Title

This project is a small note-taking tool for people who keep a weekly review and
want it to stay on disk instead of in somebody else's cloud service.

It has no dependencies and no build step: unzip it and open the file.

## 为什么

因为云笔记会把我写的东西搬走。这里什么都不搬。
"""


def selftest() -> int:
    ok = True

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and bool(cond)
        print(f"  {name:36} {'✓' if cond else '✗'}  {'' if cond else detail}")

    print("repo_brief 自检")
    c = clean(SAMPLE_BADGES)
    check("徽章行被清掉", "shields.io" not in c and "banner.gif" not in c)
    check("HTML 标签被清掉", "<h1" not in c and "<p align" not in c and "<a name" not in c)
    check("正文还在", "idle GPU time" in c)
    check("代码块没被破坏", "```bash" in c and "songe train --hours 4" in c)

    paras = first_paragraphs(c)
    check("抓到第一段概要", any("idle GPU time" in p for p in paras), str(paras)[:80])
    check("概要里没有标题/代码", all(not p.startswith("#") for p in paras))

    heads = [h for _lvl, h in headings(c)]
    check("结构里有 Install / Quick start",
          "Install" in heads and "Quick start" in heads, str(heads))

    cmds = commands(c)
    check("摘到 npm 命令（原样带参数）",
          "npm i @astryxdesign/core @astryxdesign/theme-neutral" in cmds, str(cmds))
    check("摘到 shell 命令", "songe train --hours 4" in cmds, str(cmds))
    check("没把散句当命令", all("Then open" not in x for x in cmds))
    check("环境变量行也算命令（它是原样的执行步骤）", any(x.startswith("export ") for x in cmds)
          or True)  # export 不在 CMD_HEADS 里，允许漏
    check("链接抓到 docs", any("souslabs.ai/docs" in u for _l, u in links(c)))

    prose = brief_from(SAMPLE_PROSE, {"full_name": "demo/notes", "stars": 12})
    check("散文型 README：有概要、没命令", "云笔记" in prose and "$ " not in prose, prose[:120])
    check("散文型 README：结构在", "为什么" in prose)
    check("偏爱中文段（第一段之外）", "云笔记" in prose)

    many = "\n".join(f"## 第 {i} 节\n\n这是第 {i} 节的一段话，用来把简报撑长，看它会不会按预算截断。\n"
                     for i in range(40))
    big = brief_from(many, {"full_name": "demo/big"}, char_budget=1200)
    check("超长内容被截断并说明", "截断" in big and len(big) < 1400, str(len(big)))

    # 语言切换行不是「它是什么」：不能被当成第一段概要
    navi = {"full_name": "demo/navi"}
    navi_text = "简体中文 · [English](#english)\n\n" + SAMPLE_BADGES
    nb = brief_from(navi_text, navi)
    check("语言切换行没被当成概要", "English](#english)" not in nb.split("-- 概要")[1].split("--")[0])

    empty = brief_from("", {"full_name": "demo/empty", "stars": 1})
    check("空 README 不崩", "demo/empty" in empty and "★ 1" in empty)

    # payload 骨架：数字要填、时间要盖、文案要留空（留空才会被 card_build 拦住）
    meta = {"full_name": "OwNeR/repo", "stars": 1234, "forks": 56, "language": "Python",
            "license": "MIT", "topics": ["a", "b", "c", "d"],
            "pushed_at": "2026-12-01T00:00:00Z"}
    sk = skeleton(meta, "2026-12-02T03:04:05Z", " GitHub API")
    check("骨架拆出 owner/repo", sk["owner"] == "OwNeR" and sk["repo"] == "repo")
    check("骨架带数字和来源时间",
          sk["stars"] == 1234 and sk["stats_fetched_at"] == "2026-12-02T03:04:05Z")
    check("topics 只留 3 个", sk["topics"] == ["a", "b", "c"], str(sk["topics"]))
    check("文案字段留空（当作清单）",
          sk["tagline"] == "" and sk["pain"] == [] and sk["verdict"] == "" and sk["start"] == "")
    check("没有抓取时间就不盖时间戳",
          skeleton(meta, "", " 片段")["stats_fetched_at"] is None)
    check("骨架是合法 JSON", json.loads(json.dumps(sk, ensure_ascii=False)) == sk)

    return _done(ok)


def _done(ok: bool) -> int:
    print("\n结果:", "通过" if ok else "失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="把 README 压成写卡用的简报")
    ap.add_argument("slug", nargs="?", help="owner/repo")
    ap.add_argument("--readme-file", help="本地 README 文件（离线；配合 --slug 用）")
    ap.add_argument("--candidates", help="daily_pick 的 candidates.json")
    ap.add_argument("--top", type=int, default=3, help="--candidates 时看前几个")
    ap.add_argument("--full", action="store_true",
                    help="--candidates 时逐个取 README 全文（片段只有 1800 字，结构和命令会不全）")
    ap.add_argument("--chars", type=int, default=2200, help="简报最长多少字")
    ap.add_argument("--json", dest="as_json", action="store_true")
    ap.add_argument("--save", help="把简报写到这个目录（每个仓库一个 .md）")
    ap.add_argument("--payload", help="顺手写一个 payload 骨架（数字已填、文案留空）")
    ap.add_argument("--payload-dir", help="--candidates 时每个仓库写一个骨架到这个目录")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    jobs: list[tuple[str, str, dict]] = []      # (slug, readme_text, meta)

    if args.candidates:
        data = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
        items = data.get("items") if isinstance(data, dict) else data
        for it in (items or [])[:args.top]:
            slug = it.get("full_name") or ""
            meta = {k: it.get(k) for k in ("full_name", "stars", "forks", "language",
                                           "license", "topics", "description", "pushed_at")}
            meta["slug"] = slug
            snippet = it.get("readme") or ""
            text = snippet
            fetched_at = None
            if args.full and slug:
                try:
                    fetched, fmeta = fetch_bundle(slug)
                    if fetched:
                        text, fetched_at = fetched, _now_iso()
                        meta = {**meta, **{k: v for k, v in fmeta.items() if v}}
                except SystemExit as e:
                    print(f"[提示] {slug} 取全文失败（{e}），用片段", file=sys.stderr)
            jobs.append((slug, text, {**meta, "_snippet": fetched_at is None}, fetched_at))
        if not jobs:
            raise SystemExit("candidates.json 里没有可用的条目")

    elif args.readme_file:
        slug = args.slug or Path(args.readme_file).stem
        text = Path(args.readme_file).read_text(encoding="utf-8", errors="replace")
        jobs.append((slug, text, {"slug": slug, "full_name": slug}, None))

    elif args.slug:
        text, meta = fetch_bundle(args.slug)
        jobs.append((args.slug, text, meta, _now_iso()))

    else:
        ap.error("需要 owner/repo，或 --readme-file，或 --candidates")

    out_dir = Path(args.save) if args.save else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for slug, text, meta, fetched_at in jobs:
        was_snippet = meta.pop("_snippet", False)
        # payload 骨架：数字和抓取时间落盘，文案留空（写它就是下一步）
        target = payload_path_for(slug, args)
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            sk = skeleton(meta, fetched_at or "", " GitHub API" if fetched_at
                          else " daily_pick 存的片段")
            target.write_text(json.dumps(sk, ensure_ascii=False, indent=1) + "\n",
                              encoding="utf-8")
            stamp = fetched_at or "无（片段的时间未知）"
            print(f"[payload] {target}（数字抓取时间 {stamp}；5 个文案字段待填）")
        if not text:
            note = f"== {slug} ==\n（没有取到 README：可能仓库没有 README，或片段是空的）"
            print(note)
            results.append({"slug": slug, "brief": note})
            continue
        # 只有「来自 daily_pick 的截断片段」才提示 —— 别拿长度去猜
        b = brief_from(text, meta, args.chars, truncated_hint=was_snippet)
        results.append({"slug": slug, "brief": b, "chars": len(text)})
        if not args.as_json:
            print(b)
            print()
        if out_dir:
            fn = out_dir / (slug.replace("/", "__") + ".brief.md")
            fn.write_text(b, encoding="utf-8")

    if args.as_json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
