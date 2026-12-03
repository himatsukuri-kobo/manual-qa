"""出力の形（JSON）の定義と検証。

モデルの出力はこの形にそろえる:
    {
      "answer": "回答の本文。根拠の文の終わりに [1] [2] のように抜粋の番号を付ける",
      "citations": [1, 2],          # 根拠にした抜粋の番号
      "confidence": "高" | "中" | "低"
    }

資料に答えがないときは citations を空にし、answer に
「資料には書かれていません。○○に確認してください」と書く。
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

CONFIDENCES: tuple[str, ...] = ("高", "中", "低")
FIELDS: tuple[str, ...] = ("answer", "citations", "confidence")
NOT_FOUND_PHRASE = "資料には書かれていません"

# Claude API の structured outputs と `claude -p --json-schema` の両方に渡す JSON Schema
JSON_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "integer"}},
        "confidence": {"type": "string", "enum": list(CONFIDENCES)},
    },
    "required": list(FIELDS),
    "additionalProperties": False,
}

_MARKER = re.compile(r"\[(\d{1,2})\]")


class ValidationError(ValueError):
    """モデルの出力が決めた形になっていないときのエラー。"""


@dataclass(frozen=True)
class Answer:
    answer: str
    citations: list[int] = field(default_factory=list)
    confidence: str = "中"

    @property
    def found(self) -> bool:
        return bool(self.citations)

    def to_dict(self) -> dict:
        return asdict(self)


def not_found_answer(contact: str) -> Answer:
    return Answer(f"{NOT_FOUND_PHRASE}。{contact}に確認してください。", [], "低")


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def extract_json(text: str) -> dict:
    """モデルの出力文字列から JSON オブジェクトを取り出す（コードブロックや前後の説明文があっても読む）。"""
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("出力が空です")
    s = text.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1)
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        start, end = s.find("{"), s.rfind("}")
        if start == -1 or end <= start:
            raise ValidationError("JSON が見つかりません") from None
        try:
            data = json.loads(s[start : end + 1])
        except json.JSONDecodeError as e:
            raise ValidationError(f"JSON として読めません: {e}") from None
    if not isinstance(data, dict):
        raise ValidationError("JSON がオブジェクトではありません")
    return data


def markers_in(text: str) -> list[int]:
    """本文の中の [1] [2] の番号（出てきた順・重複なし）。"""
    seen: list[int] = []
    for m in _MARKER.finditer(text):
        n = int(m.group(1))
        if n not in seen:
            seen.append(n)
    return seen


def validate(data: dict, n_excerpts: int) -> Answer:
    """辞書が決めた形になっているか確かめ、Answer にする。

    - citations の番号は 1〜n_excerpts の範囲（渡していない抜粋は出典にできない）
    - 出典があるのに本文に [n] が1つもない、は不可
    - 出典がないなら、本文は「資料には書かれていません」で答える
    """
    if not isinstance(data, dict):
        raise ValidationError("JSON がオブジェクトではありません")
    missing = [f for f in FIELDS if f not in data]
    if missing:
        raise ValidationError(f"項目が足りません: {', '.join(missing)}")
    answer = data["answer"]
    if not isinstance(answer, str) or not answer.strip():
        raise ValidationError("answer が空か、文字列ではありません")
    if data["confidence"] not in CONFIDENCES:
        raise ValidationError(
            f"confidence は {'/'.join(CONFIDENCES)} のどれかにしてください（受け取った値: {data['confidence']}）"
        )
    raw = data["citations"]
    if not isinstance(raw, list) or any(isinstance(c, bool) or not isinstance(c, int) for c in raw):
        raise ValidationError("citations は抜粋の番号（整数）の配列にしてください")
    markers = markers_in(answer)
    out_of_range = sorted({c for c in [*raw, *markers] if not 1 <= c <= n_excerpts})
    if out_of_range:
        raise ValidationError(
            f"渡していない抜粋の番号が出典になっています: {out_of_range}（使えるのは 1〜{n_excerpts}）"
        )
    citations = sorted(set(raw) | set(markers))
    if citations and not markers:
        raise ValidationError("answer の中に [1] のような出典の番号を付けてください")
    if not citations and NOT_FOUND_PHRASE not in answer:
        raise ValidationError(f"出典がないときは、answer を「{NOT_FOUND_PHRASE}。…に確認してください」にしてください")
    return Answer(answer.strip(), citations, data["confidence"])


def parse(text: str, n_excerpts: int) -> Answer:
    return validate(extract_json(text), n_excerpts)
