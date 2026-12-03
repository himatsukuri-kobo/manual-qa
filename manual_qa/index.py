"""BM25 による検索と、索引のファイル保存。

外部の埋め込み（embedding）API は使わない。資料も質問も、このパソコンの中だけで検索する。

- 語の単位は tokenizer.py の文字 2-gram / 3-gram
- 質問は synonyms.py の言いかえ表で広げる（広げた語は重み 0.5）
- 見出しと資料の題名も本文と一緒に検索対象にする
- 索引は JSON ファイル 1つ（既定: .index/index.json）。`python -m manual_qa ingest` で作り直す
"""

from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .documents import Chunk, Document, load_folder
from .synonyms import expand, load_groups, synonym_variants
from .tokenizer import tokenize

INDEX_VERSION = 1
SYNONYM_WEIGHT = 0.5
KANA_MIXED_WEIGHT = 0.3
_HAS_HIRAGANA = re.compile(r"[぀-ゟ]")

# 質問によく付く言い回し。検索の手がかりにならないので、語に分ける前に取り除く
QUESTION_WORDS = ("教えてください", "教えて", "知りたい", "どうすれば", "どうしたら", "どうやって", "いくら", "いつまで", "いつ", "どこ", "ですか", "ますか", "でしょうか", "いいですか",
                  "について", "場合", "必要")


def strip_question_words(question: str) -> str:
    for w in QUESTION_WORDS:
        question = question.replace(w, " ")
    return question


@dataclass
class Hit:
    chunk: Chunk
    score: float
    coverage: float  # 質問の語のうち、このかたまりに出てきた割合（0〜1）

    def to_dict(self) -> dict:
        return {**self.chunk.to_dict(), "label": self.chunk.label, "score": round(self.score, 3),
                "coverage": round(self.coverage, 3)}


class BM25Index:
    def __init__(self, chunks: list[Chunk], documents: list[dict] | None = None, *, docs_dir: str = "",
                 synonym_groups: list[list[str]] | None = None, k1: float = 1.5, b: float = 0.75,
                 built_at: float | None = None) -> None:
        self.chunks = chunks
        self.documents = documents or []
        self.docs_dir = docs_dir
        self.synonym_groups = synonym_groups
        self.k1, self.b = k1, b
        self.built_at = built_at or time.time()
        self._tf: list[Counter] = [Counter(tokenize(self._searchable(c))) for c in chunks]
        self._len = [sum(tf.values()) for tf in self._tf]
        self._avg = (sum(self._len) / len(self._len)) if self._len else 0.0
        df: Counter = Counter()
        for tf in self._tf:
            df.update(tf.keys())
        n = len(chunks)
        self._idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    @staticmethod
    def _searchable(c: Chunk) -> str:
        # 見出しは内容をよく表すので、2回数えて少し重くする
        return f"{c.title}\n{c.heading}\n{c.heading}\n{c.text}"

    # ---- 作る・保存する・読む ----

    @classmethod
    def from_documents(cls, docs: list[Document], docs_dir: str = "",
                       synonym_groups: list[list[str]] | None = None) -> "BM25Index":
        chunks = [c for d in docs for c in d.chunks]
        return cls(chunks, [d.summary() for d in docs], docs_dir=docs_dir, synonym_groups=synonym_groups)

    @classmethod
    def build(cls, folder: Path) -> "BM25Index":
        folder = Path(folder)
        groups = load_groups(folder / "synonyms.txt")
        return cls.from_documents(load_folder(folder), docs_dir=str(folder), synonym_groups=groups)

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": INDEX_VERSION,
            "built_at": self.built_at,
            "docs_dir": self.docs_dir,
            "documents": self.documents,
            "synonym_groups": self.synonym_groups,
            "chunks": [c.to_dict() for c in self.chunks],
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "BM25Index":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("version") != INDEX_VERSION:
            raise ValueError("索引の形式が古いので、`python -m manual_qa ingest` で作り直してください")
        chunks = [Chunk(**c) for c in data["chunks"]]
        return cls(chunks, data.get("documents"), docs_dir=data.get("docs_dir", ""),
                   synonym_groups=data.get("synonym_groups"), built_at=data.get("built_at"))

    # ---- 検索 ----

    def query_weights(self, question: str) -> dict[str, float]:
        """質問の語と重み。言いかえで足した語は SYNONYM_WEIGHT。"""
        weights: dict[str, float] = {}
        for t in tokenize(strip_question_words(question)):
            # 「日は」「書を」のような助詞まじりの語は、手がかりとして弱いので軽くする
            weights[t] = KANA_MIXED_WEIGHT if _HAS_HIRAGANA.search(t) else 1.0
        for word in expand(question, self.synonym_groups):
            for t in tokenize(word):
                weights.setdefault(t, SYNONYM_WEIGHT)
        return weights

    def _coverage_base(self, weights: dict[str, float]) -> tuple[set[str], float]:
        """coverage（質問の中身がどれだけ当たったか）を測る語と、その分母。

        ひらがなを含まない語（漢字・カタカナ・英数字）の 2-gram だけで測る。「立て」「書を」のような
        送りがな・助詞まじりの語や、2-gram と重なる 3-gram で、見つからない判定がぶれないようにするため。
        資料に一度も出てこない語は「いちばん珍しい語」として数え、当たらなかった分だけ coverage を下げる。
        """
        content = {t for t in weights if not _HAS_HIRAGANA.search(t) and (len(t) <= 2 or t.isascii())} or set(weights)
        base = {t for t in content if weights[t] == 1.0} or content
        unseen = math.log(1 + (len(self.chunks) + 0.5) / 0.5)
        return content, (sum(self._idf.get(t, unseen) for t in base) or 1.0)

    def search(self, question: str, k: int = 4) -> list[Hit]:
        weights = self.query_weights(question)
        if not weights or not self.chunks:
            return []
        content, base_idf = self._coverage_base(weights)
        hits: list[Hit] = []
        for i, tf in enumerate(self._tf):
            score = 0.0
            matched_idf = 0.0
            norm = self.k1 * (1 - self.b + self.b * self._len[i] / (self._avg or 1))
            for t, w in weights.items():
                f = tf.get(t)
                if not f:
                    continue
                idf = self._idf[t]
                score += w * idf * f * (self.k1 + 1) / (f + norm)
                if t in content:
                    matched_idf += idf * w
            if score > 0:
                # 言いかえで当たった語も（重みつきで）数える。1 を超えたら 1 にそろえる
                hits.append(Hit(self.chunks[i], score, min(1.0, matched_idf / base_idf)))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:k]

    def union_coverage(self, question: str, hits: list[Hit]) -> float:
        """上位のかたまりを「合わせて」読んだとき、質問の中身の語（の重み）がどれだけ当たっているか（0〜1）。

        答えの材料が複数の節に分かれていることがあるので、見つからない判定はこちらを使う。
        """
        if not hits:
            return 0.0
        seen: set[str] = set()
        for h in hits:
            seen |= set(tokenize(self._searchable(h.chunk)))
        best = 0.0
        # 「給料日」→「給与日」のように、言いかえた質問でも測って、いちばん高いものを使う
        for variant in synonym_variants(question, self.synonym_groups):
            weights = self.query_weights(variant)
            content, base_idf = self._coverage_base(weights)
            matched = sum(self._idf.get(t, 0.0) * weights[t] for t in content if t in seen)
            best = max(best, min(1.0, matched / base_idf))
        return best
