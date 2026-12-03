"""mock: お試しモード。AI は使わない。

渡された抜粋の中から、質問の言葉がいちばん多く出てくる文を抜き出し、決まった文で包んで返す。
文章を考えて書くことはしないので、答えは「資料のこの辺りに書いてあります」という案内になる。
api / cli と同じ JSON を返すので、検証・出典の表示・画面はそのまま確かめられる。
"""

from __future__ import annotations

import json
import re

from ..prompt import parse_user_prompt
from ..schema import NOT_FOUND_PHRASE
from ..synonyms import expand
from ..tokenizer import tokenize

MOCK_PREFIX = "【お試しモード】AI は使わず、資料から質問に近い文を抜き出しました。"

_SPLIT = re.compile(r"(?<=[。！？])|\n")
_MD_MARKS = re.compile(r"^\s*(?:[-*・●]|\d+[.)．])\s*|\*\*|`")


def _sentences(text: str) -> list[str]:
    out = []
    for s in _SPLIT.split(text):
        s = _MD_MARKS.sub("", s or "").strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue  # 表の区切り行
            s = "：".join(c for c in cells if c)
        if len(s) >= 6:
            out.append(s)
    return out


def best_sentences(question: str, text: str, limit: int = 2) -> list[tuple[float, str]]:
    weights = {t: 1.0 for t in tokenize(question)}
    for w in expand(question):
        for t in tokenize(w):
            weights.setdefault(t, 0.5)
    scored = []
    for i, s in enumerate(_sentences(text)):
        toks = set(tokenize(s))
        score = sum(w for t, w in weights.items() if t in toks)
        if score > 0:
            scored.append((score, i, s))
    top = sorted(scored, key=lambda x: (-x[0], x[1]))[:limit]
    return [(score, s) for score, _, s in sorted(top, key=lambda x: x[1])]  # 資料の中の順に並べ直す


class MockBackend:
    name = "mock"

    def complete(self, system: str, user: str) -> str:
        question, excerpts, contact = parse_user_prompt(user)
        lines: list[str] = []
        cited: list[int] = []
        best_score = 0.0
        for e in excerpts[:2]:
            picked = best_sentences(question, e.text, limit=2 if e.n == 1 else 1)
            if not picked:
                continue
            if e.n > 1:
                # 2つ目の抜粋は、1つ目と同じ資料で近さも同じくらいのとき、または1つ目より近い文があるときだけ出す
                same_doc = e.label.split(" › ")[0] == excerpts[0].label.split(" › ")[0]
                top = max(s for s, _ in picked)
                if not ((same_doc and top >= best_score * 0.8) or top > best_score):
                    continue
            best_score = max(best_score, *(s for s, _ in picked))
            for _, sentence in picked:
                lines.append(f"・{sentence} [{e.n}]")
            cited.append(e.n)
        if not lines:
            dept = contact or "担当部署"
            return json.dumps(
                {"answer": f"{NOT_FOUND_PHRASE}。{dept}に確認してください。", "citations": [], "confidence": "低"},
                ensure_ascii=False,
            )
        answer = MOCK_PREFIX + "\n" + "\n".join(lines) + "\n正しい答えかどうかは、出典を開いて確かめてください。"
        confidence = "中" if best_score >= 4 else "低"
        return json.dumps({"answer": answer, "citations": cited, "confidence": confidence}, ensure_ascii=False)
