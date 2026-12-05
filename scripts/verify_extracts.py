#!/usr/bin/env python3
"""Verify that every extract quote appears verbatim in its source lines.

Usage:
    python3 verify_extracts.py <research_dir>
    python3 verify_extracts.py <path/to/extracts.json>

Supported extracts.json formats:

1. imozuru format (object). Quotes live under claims[].quotes[] and each
   quote is {"file", "line", "end"?, "text"}. The file is resolved
   relative to the topic folder's sources/ folder first, then the
   topic folder itself. disagreements[].quotes[] are checked too.

2. Legacy list format. Each item is
   {"source", "line", "quote"} or
   {"source", "start_line", "end_line", "quote"} and the source is
   resolved relative to the folder that holds extracts.json.

Matching follows the original report.py approach, simplified. Text is
normalized with Unicode NFC first (added with imozuru v2.3.0, so that
composed/decomposed differences in French, German, Spanish, Korean and
similar scripts do not fail a verbatim quote). Whitespace
and line breaks are collapsed, bullet markers at line starts in .md
files are also tried stripped, the search window allows two lines of
slack before and after the stated range, and a quote split by "…"
passes when every piece appears in order. Words themselves are never
changed, so removing or adding a single word still fails.

Minus rule (ported from imozuru v2.2.0, issue #19): a line-start
"- " before a number is kept, not stripped as a bullet, and a piece
starting with a signed number never matches just after a minus sign.
So "- 5 mg" must be quoted with the minus, and a numeric bullet item
must be quoted with its "- ". Minus signs are "-", U+2212, U+FF0D
and U+2013. A hyphen inside a word (COVID-19, 18-65) and a spaced
en dash used as a range (2019 – 2020) are not treated as a minus.

Exit code 0 means every extract matched. Exit code 1 means at least one
extract was not found, or the input was invalid.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


# Minus characters treated as a sign, as in imozuru v2.2.0 report.py.
MINUS = ("-", "\u2212", "\uff0d", "\u2013")
# Start of a signed number. A lone "." is not a number ("- .NET 8"
# must not be treated as a signed number).
SIGNED_NUMBER = re.compile(r"[.．]?\d")
# A character before a minus that makes it part of a word or a range
# (COVID-19, 18-65, 50%–60%). Kana and kanji are deliberately excluded
# so that "気温は－5度" is still treated as a signed number.
WORD_CHAR = re.compile(r"[A-Za-z0-9０-９Ａ-Ｚａ-ｚ%％°]")


def norm_without_bullets(text: str) -> str:
    # Strip "*" bullets always, but keep a line-start "- " when a
    # (possibly dotted) number follows: it may be a minus sign (#19).
    return norm(re.sub(r"(?m)^\s*(?:\*|-(?!\s*[.．]?\d))\s+", " ", text))


def _after_minus(region: str, at: int) -> bool:
    """True when the piece at `at` starts just after a minus sign.

    The character immediately before the piece (ignoring spaces) must
    be a minus, and the character before that minus must not be a word
    character. A spaced en dash is a range/insertion dash, not a minus
    (a hyphen keeps its minus reading even with a space: "- 5 mg").
    """
    head = region[:at].rstrip()
    if not head.endswith(MINUS):
        return False
    if head.endswith("\u2013") and len(head) != at:
        return False
    return not WORD_CHAR.fullmatch(head[-2:-1] or " ")


def _pieces_in_order(pieces: list, region: str) -> bool:
    """Every piece appears in order, skipping after-minus matches."""
    signed = [bool(SIGNED_NUMBER.match(p)) for p in pieces]
    pos = 0
    for piece, number in zip(pieces, signed):
        at = region.find(piece, pos)
        while at >= 0 and number and _after_minus(region, at):
            at = region.find(piece, at + 1)
        if at < 0:
            return False
        pos = at + len(piece)
    return True


def quote_matches(quote: str, window_text: str, is_markdown: bool) -> bool:
    regions = [norm(window_text)]
    if is_markdown:
        regions.append(norm_without_bullets(window_text))
    pieces = [norm(p) for p in quote.split("…") if norm(p)]
    if not pieces:
        return False
    return any(_pieces_in_order(pieces, region) for region in regions)


def check_one(base: Path, source_rel: str, start: int, end: int, quote: str, label: str, failures: list) -> None:
    candidates = [base / source_rel, base / "sources" / source_rel]
    source_path = next((c for c in candidates if c.is_file()), None)
    if source_path is None:
        failures.append(f"{label}: source not found: {source_rel}")
        return
    if not isinstance(start, int) or not isinstance(end, int):
        failures.append(f"{label}: line numbers must be integers")
        return
    lines = source_path.read_text(encoding="utf-8", errors="replace").split("\n")
    if start < 1 or end > len(lines) or start > end:
        failures.append(
            f"{label}: line range {start}-{end} out of range for {source_rel} ({len(lines)} lines)"
        )
        return
    window_start = max(1, start - 2)
    window_end = min(len(lines), end + 2)
    window_text = "\n".join(lines[window_start - 1 : window_end])
    if not quote_matches(quote, window_text, source_path.suffix.lower() == ".md"):
        failures.append(
            f"{label}: quote not found verbatim in {source_rel} lines {start}-{end}"
        )


def collect_checks(data, base: Path):
    checks = []
    if isinstance(data, dict) and "claims" in data:
        for ci, claim in enumerate(data.get("claims", [])):
            for qi, q in enumerate(claim.get("quotes", [])):
                start = q.get("line")
                end = q.get("end") if q.get("end") is not None else start
                checks.append((q.get("file", ""), start, end, q.get("text", ""), f"claim {ci + 1} quote {qi + 1}"))
        for di, dis in enumerate(data.get("disagreements", [])):
            for qi, q in enumerate(dis.get("quotes", [])):
                start = q.get("line")
                end = q.get("end") if q.get("end") is not None else start
                checks.append((q.get("file", ""), start, end, q.get("text", ""), f"disagreement {di + 1} quote {qi + 1}"))
        # digest.json (upstream digest.py format): levels' sentences carry quotes
        # in the same {file, line, end?, text} shape. Walk every sentence list so
        # a digest written alongside digest.md can be verified the same way.
        levels = data.get("levels")
        if isinstance(levels, dict):
            def walk_sentences(sentences, label):
                for si, s in enumerate(sentences or []):
                    for qi, q in enumerate(s.get("quotes", [])):
                        start = q.get("line")
                        end = q.get("end") if q.get("end") is not None else start
                        checks.append((q.get("file", ""), start, end, q.get("text", ""), f"{label} sentence {si + 1} quote {qi + 1}"))
            for lv_name, lv in levels.items():
                if not isinstance(lv, dict):
                    continue
                walk_sentences(lv.get("summary"), f"{lv_name} summary")
                for ti, term in enumerate(lv.get("terms", [])):
                    walk_sentences(term.get("sentences"), f"{lv_name} term {ti + 1}")
                for ai, ans in enumerate(lv.get("answers", [])):
                    walk_sentences(ans.get("sentences"), f"{lv_name} answer {ai + 1}")
                for zi, quiz in enumerate(lv.get("quiz", [])):
                    walk_sentences(quiz.get("answer"), f"{lv_name} quiz {zi + 1}")
            walk_sentences(data.get("people_places"), "people_places")
        return checks
    if isinstance(data, list):
        for idx, item in enumerate(data):
            if "line" in item:
                start = end = item.get("line")
            else:
                start, end = item.get("start_line"), item.get("end_line")
            checks.append((item.get("source", ""), start, end, item.get("quote", ""), f"extract {idx + 1}"))
        return checks
    return None


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_extracts.py <research_dir or extracts.json>", file=sys.stderr)
        return 2

    arg = Path(sys.argv[1]).expanduser()
    if arg.is_dir():
        extracts_path = arg / "extracts.json"
        if not extracts_path.is_file() and (arg / "digest.json").is_file():
            extracts_path = arg / "digest.json"
    else:
        extracts_path = arg
    if not extracts_path.is_file():
        print(f"extracts file not found: {extracts_path}", file=sys.stderr)
        return 1

    base = extracts_path.parent
    try:
        data = json.loads(extracts_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"cannot read extracts.json: {exc}", file=sys.stderr)
        return 1

    checks = collect_checks(data, base)
    if not checks:
        print("extracts.json has no quotes to check", file=sys.stderr)
        return 1

    failures = []
    for source_rel, start, end, quote, label in checks:
        if not isinstance(start, int) or not isinstance(end, int):
            failures.append(f"{label}: invalid line numbers")
            continue
        check_one(base, source_rel, start, end, quote, label, failures)

    if failures:
        print("照合 NG: 原文に見つからない抜き書きがある")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print(f"照合 OK: 抜き書き {len(checks)} 件がすべて原文のとおり")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
