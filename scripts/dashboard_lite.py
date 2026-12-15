#!/usr/bin/env python3
"""Dashboard substitute for Muse (upstream dashboard.py equivalent, light version).

Scans the research root for topic folders that hold a map.md and writes an
index.html history page: per investigation the title, question, how many
research points have sources attached, how many source files were saved,
how many rounds the log records, and links to map/log/report/digest.
Numbers come only from the folders' own records; anything not recorded is
shown as 記録なし, mirroring the upstream dashboard's rule.

Usage:
    python3 dashboard_lite.py [research_dir] [--out <index.html>]
"""

import html
import re
import sys
from pathlib import Path


def parse_map(map_path: Path):
    text = map_path.read_text(encoding="utf-8", errors="replace")
    title = ""
    question = ""
    m = re.search(r"^題:\s*(.+)$", text, re.M)
    if m:
        title = m.group(1).strip()
    if not title:
        m = re.search(r"^#\s*map:\s*(.+)$", text, re.M)
        if m:
            title = m.group(1).strip()
    m = re.search(r"^問い:\s*(.+)$", text, re.M)
    if m:
        question = m.group(1).strip()
    done = len(re.findall(r"^- \[x\]", text, re.M))
    todo = len(re.findall(r"^- \[ \]", text, re.M))
    return title or "（題なし）", question, done, todo


def count_rounds(log_path: Path):
    if not log_path.is_file():
        return None
    text = log_path.read_text(encoding="utf-8", errors="replace")
    rounds = set()
    for m in re.finditer(r"(\d+)\s*周目", text):
        rounds.add(int(m.group(1)))
    return max(rounds) if rounds else None


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = None
    if "--out" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--out") + 1]).expanduser()
    research_dir = Path(args[0]).expanduser() if args else Path("~/workspace/research").expanduser()
    if out is None:
        out = research_dir / "index.html"

    topics = []
    for folder in sorted(research_dir.iterdir()):
        if not folder.is_dir():
            continue
        map_path = folder / "map.md"
        if not map_path.is_file():
            continue
        title, question, done, todo = parse_map(map_path)
        sources_dir = folder / "sources"
        n_sources = sum(1 for p in sources_dir.iterdir() if p.is_file()) if sources_dir.is_dir() else 0
        rounds = count_rounds(folder / "log.md")
        docs = {}
        for name in ("map.md", "log.md", "report.md", "digest.md"):
            if (folder / name).is_file():
                docs[name] = f"{folder.name}/{name}"
        topics.append({
            "folder": folder.name,
            "title": title,
            "question": question,
            "done": done,
            "todo": todo,
            "sources": n_sources,
            "rounds": rounds,
            "docs": docs,
        })

    total_sources = sum(t["sources"] for t in topics)
    rows = []
    for t in topics:
        points = f"{t['done']}/{t['done'] + t['todo']} 件に原文" if (t["done"] + t["todo"]) else "記録なし"
        rounds = f"{t['rounds']} 周" if t["rounds"] is not None else "記録なし"
        links = " ・ ".join(f'<a href="{html.escape(path)}">{html.escape(name)}</a>' for name, path in t["docs"].items())
        rows.append(
            "<article>"
            f"<h2>{html.escape(t['title'])}</h2>"
            f"<p class='q'>{html.escape(t['question'])}</p>"
            f"<p class='meta'>論点: {points} ／ 原文: {t['sources']} 件 ／ たどった周: {rounds}</p>"
            f"<p class='links'>{links}</p>"
            "</article>"
        )

    page = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>芋づる式調査の履歴</title>
<style>
body {{ font-family: sans-serif; margin: 2em auto; max-width: 880px; padding: 0 1em; line-height: 1.7; }}
article {{ border: 1px solid #ccc; border-radius: 8px; padding: 1em 1.2em; margin: 1em 0; }}
h1 {{ font-size: 1.4em; }} h2 {{ font-size: 1.15em; margin: 0.2em 0; }}
.q {{ margin: 0.4em 0; }} .meta {{ color: #555; font-size: 0.9em; }} .links a {{ margin-right: 0.4em; }}
@media (prefers-color-scheme: dark) {{ body {{ background: #111; color: #eee; }} article {{ border-color: #444; }} .meta {{ color: #aaa; }} a {{ color: #8ab4f8; }} }}
</style>
</head>
<body>
<h1>芋づる式調査の履歴</h1>
<p>調査 {len(topics)} 件 ／ 保存した原文の合計 {total_sources} 件。数字は各フォルダの記録から数え、記録の無い所は「記録なし」と出す。</p>
{''.join(rows)}
</body>
</html>
"""
    out.write_text(page, encoding="utf-8")
    print(f"wrote {out} ({len(topics)} investigations, {total_sources} sources)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
