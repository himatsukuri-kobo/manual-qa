"""AI に送る前に、抜粋の中の個人情報らしい部分を伏せる。

社内の資料には、担当者のメールアドレスや電話番号（直通・携帯）が書かれていることが多い。
回答にはほとんど要らないので、正規表現で見つけられるもの（メール・電話番号）は伏せてから送る。
人の名前は正規表現では確実に見つけられないので、`extra_words` で必ず伏せる言葉を渡す（README 参照）。
（問い合わせアシスタントの masking.py と同じ考え方）
"""

from __future__ import annotations

import re

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("[メール]", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("[電話]", re.compile(r"(?<![\d-])(?:0\d{1,4}-\d{1,4}-\d{3,4}|0\d{9,10}|\+81[- ]?\d{1,4}-\d{1,4}-\d{3,4})(?![\d-])")),
]


def mask(text: str, extra_words: list[str] | None = None) -> tuple[str, dict[str, int]]:
    """個人情報らしい部分を伏せ字に置きかえる。戻り値は（伏せたあとの文、種類ごとの件数）。"""
    counts: dict[str, int] = {}
    for word in extra_words or []:
        word = word.strip()
        if word and word in text:
            counts["[伏せ字]"] = counts.get("[伏せ字]", 0) + text.count(word)
            text = text.replace(word, "[伏せ字]")
    for label, pattern in _RULES:
        text, n = pattern.subn(label, text)
        if n:
            counts[label] = counts.get(label, 0) + n
    return text, counts


def merge_counts(*counts: dict[str, int]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in counts:
        for k, v in c.items():
            out[k] = out.get(k, 0) + v
    return out
