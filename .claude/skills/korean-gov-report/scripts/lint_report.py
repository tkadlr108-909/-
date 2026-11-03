#!/usr/bin/env python3
"""정부 보고서 서식 규칙 점검기 (마크업 텍스트 대상).

references/style-guide.md 의 규칙 중 기계적으로 확인 가능한 항목을 검사한다.

사용법:
    python3 lint_report.py input.txt
    python3 lint_report.py input.txt --strict   # 경고가 있으면 종료코드 1
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BULLET = re.compile(r"^(□|ㅇ|○|-|·)\s+(.*)$")
LEVEL = {"□": 1, "ㅇ": 2, "○": 2, "-": 3, "·": 4}
H1 = re.compile(r"^(?:#\s+)?[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]\.\s")
H2 = re.compile(r"^##\s+")

RULES = [
    (re.compile(r"\b(20\d\d)[.\-/](\d{1,2})[.\-/](\d{1,2})\b"),
     "날짜는 '2026. 11. 3.' 형식(마침표+띄어쓰기)으로 표기"),
    (re.compile(r"‘\d{2}(?=[년.\s월]|$)"),
     "연도 약칭은 오른쪽 작은따옴표(’26) 사용 — 왼쪽(‘26) 아님"),
    (re.compile(r"'\d{2}(?=[년.\s월]|$)"),
     "연도 약칭은 ’(U+2019) 사용 권장: '26 → ’26"),
    (re.compile(r"%\s*포인트"), "퍼센트포인트는 '%p'로 표기"),
    (re.compile(r"(오전|오후)\s*\d{1,2}\s*시"), "시각은 24시각제 '15:00' 형식 권장"),
]


def lint(text: str) -> list[str]:
    out: list[str] = []
    is_press = bool(re.search(r"^@유형\s*보도", text, re.M))
    prev_level = 0
    box_count = 0
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("◈"):
            box_count += 1
            if box_count == 5:
                out.append(f"{no}: ◈ 요약박스는 2~4줄 이내 권장")
        else:
            box_count = 0

        if H1.match(line) or H2.match(line) or line.startswith("@"):
            prev_level = 0
            continue

        for rx, msg in RULES:
            if rx.search(line):
                out.append(f"{no}: {msg} → {line[:40]}")

        m = BULLET.match(line)
        if not m:
            continue
        sym, body = m.group(1), m.group(2)
        lv = LEVEL[sym]
        if lv > prev_level + 1:
            out.append(f"{no}: 기호 위계 건너뜀({sym}) — 상위 기호(□→ㅇ→-→·) 없이 사용")
        prev_level = lv

        plain = re.sub(r"\*\*|__|\^\{|\}", "", body)
        if not is_press:
            if re.search(r"(니다|했다|한다|이다|있다|된다|였다)\.?$", plain):
                out.append(f"{no}: 개조식은 명사형 종결(~추진, ~마련, ~필요) — 서술형 어미 발견: …{plain[-12:]}")
            elif plain.endswith(".") and not re.search(r"\d\.$", plain):
                out.append(f"{no}: 개조식 항목 끝 마침표 생략")
        if len(plain) > 95:
            out.append(f"{no}: 한 항목이 너무 김({len(plain)}자) — 2줄(약 90자) 이내로 쪼개거나 하위 항목/주석(*)으로 분리")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    issues = lint(a.input.read_text(encoding="utf-8"))
    if not issues:
        print("OK: 서식 규칙 위반 없음")
        return
    print(f"경고 {len(issues)}건")
    for i in issues:
        print("  - " + i)
    if a.strict:
        sys.exit(1)


if __name__ == "__main__":
    main()
