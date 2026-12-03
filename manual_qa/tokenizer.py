"""日本語向けの簡単な分かち書き（形態素解析の辞書を使わない）。

1. NFKC で正規化する（全角英数→半角、半角カナ→全角、「①」→「1」など）。英字は小文字にそろえる
2. 記号・空白で区切って「文字のかたまり」にする
3. 英数字のかたまりは、そのまま1語にする（"pc"、"usb"、"30" など）
4. 日本語のかたまりは、文字の 2-gram と 3-gram にする（「有給休暇」→「有給」「給休」「休暇」「有給休」「給休暇」）
   ひらがなだけの n-gram（「には」「ですか」など）は意味が薄いので捨てる

形態素解析器（MeCab・Sudachi など）を入れなくても、規程やマニュアルの検索には十分に効く。
"""

from __future__ import annotations

import re
import unicodedata

# 英数字のかたまり / それ以外の「文字」のかたまり（ひらがな・カタカナ・漢字・長音）
_ASCII_RUN = re.compile(r"[a-z0-9]+")
_JA_RUN = re.compile(r"[぀-ゟ゠-ヿ㐀-䶿一-鿿々ー]+")
_HIRAGANA_ONLY = re.compile(r"^[぀-ゟー]+$")
_TOKEN_SPLIT = re.compile(r"([a-z0-9]+)")


def normalize(text: str) -> str:
    """NFKC で正規化し、英字を小文字にする。"""
    return unicodedata.normalize("NFKC", text or "").lower()


def _ja_ngrams(run: str, sizes: tuple[int, ...]) -> list[str]:
    if len(run) == 1:
        # 1文字だけの漢字（「休」「印」など）も手がかりになるので残す。ひらがな1文字は捨てる
        return [] if _HIRAGANA_ONLY.match(run) else [run]
    out: list[str] = []
    for n in sizes:
        for i in range(len(run) - n + 1):
            gram = run[i : i + n]
            if not _HIRAGANA_ONLY.match(gram):
                out.append(gram)
    return out


def tokenize(text: str, sizes: tuple[int, ...] = (2, 3)) -> list[str]:
    """文をトークンの列にする（重複あり。BM25 の語の出現回数に使う）。"""
    s = normalize(text)
    tokens: list[str] = []
    for piece in _TOKEN_SPLIT.split(s):
        if not piece:
            continue
        if _ASCII_RUN.fullmatch(piece):
            tokens.append(piece)
            continue
        for run in _JA_RUN.findall(piece):
            tokens.extend(_ja_ngrams(run, sizes))
    return tokens
