"""質問に、資料の抜粋だけを根拠に出典つきで答える本体（RAG）。

1. 索引（BM25）で、質問に近いかたまりを上位 k 件探す
2. 近いものが見つからなければ、AI を呼ばずに「資料には書かれていません」と返す（費用もかからない）
3. （既定で）抜粋の中のメール・電話番号を伏せる
4. バックエンド（mock / api / cli）を呼ぶ
5. 出力を JSON として検証する。形が崩れていたら、理由を添えて最大 max_retries 回やり直す
6. [1] [2] の番号を、ファイル名・見出し・ページの出典に戻す
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .backends import Backend, create_backend
from .config import Settings, load_settings
from .index import BM25Index, Hit
from .masking import mask, merge_counts
from .prompt import SYSTEM_PROMPT, Excerpt, build_retry_prompt, build_user_prompt
from .schema import Answer, ValidationError, not_found_answer, parse

# 上位のかたまりを合わせても、質問の中身の語（の重み）のこの割合しか当たらなければ「見つからない」とする
MIN_COVERAGE = 0.3


class AnswerFailed(RuntimeError):
    """リトライしても決めた形の出力が得られなかったとき。"""

    def __init__(self, message: str, attempts: list[str]):
        super().__init__(message)
        self.attempts = attempts


@dataclass
class Result:
    question: str
    answer: Answer
    mode: str
    attempts: int
    hits: list[Hit]
    sent_prompt: str = ""
    masked: dict[str, int] = field(default_factory=dict)
    skipped_ai: bool = False

    def citation(self, n: int) -> dict:
        h = self.hits[n - 1]
        c = h.chunk
        return {"n": n, "label": c.label, "file": c.file, "title": c.title, "heading": c.heading,
                "page": c.page, "department": c.department, "text": c.text}

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "answer": self.answer.answer,
            "citations": [self.citation(n) for n in self.answer.citations],
            "confidence": self.answer.confidence,
            "found": self.answer.found,
            "retrieved": [{**self.citation(i + 1), "score": round(h.score, 2), "cited": (i + 1) in self.answer.citations}
                          for i, h in enumerate(self.hits)],
            "meta": {"mode": self.mode, "attempts": self.attempts, "masked": self.masked,
                     "skipped_ai": self.skipped_ai},
        }


def format_citations(result: Result) -> str:
    """コマンドで表示するときの出典の一覧（例: 「[1] 経費精算マニュアル › 2. 精算の期限（02_expense.md）」）。"""
    lines = []
    for c in result.to_dict()["citations"]:
        lines.append(f"[{c['n']}] {c['label']}（{c['file']}）")
    return "\n".join(lines)


class ManualQA:
    def __init__(self, settings: Settings | None = None, backend: Backend | None = None,
                 index: BM25Index | None = None) -> None:
        self.settings = settings or load_settings()
        self.backend = backend or create_backend(self.settings)
        self._index = index

    # ---- 索引 ----

    @property
    def index(self) -> BM25Index:
        if self._index is None:
            path = self.settings.index_file
            if path.is_file():
                self._index = BM25Index.load(path)
            else:
                self._index = self.reindex()
        return self._index

    def reindex(self, docs_dir: str | Path | None = None) -> BM25Index:
        """資料のフォルダを読み直して索引を作り、ファイルに保存する。"""
        folder = Path(docs_dir) if docs_dir else self.settings.docs_path
        index = BM25Index.build(folder)
        index.save(self.settings.index_file)
        self._index = index
        return index

    # ---- 質問に答える ----

    def ask(self, question: str, *, mask_pii: bool | None = None, mask_words: list[str] | None = None) -> Result:
        if not question or not question.strip():
            raise ValueError("質問が空です")
        question = question.strip()
        if len(question) > 500:
            raise ValueError("質問は 500 文字以内にしてください")
        hits = self.index.search(question, k=self.settings.top_k)
        if self.index.union_coverage(question, hits) < MIN_COVERAGE:
            # 近い箇所がない。AI を呼ばずに、決まった文で返す
            return Result(question, not_found_answer(self.settings.contact), self.backend.name, 0, [],
                          skipped_ai=True)

        do_mask = self.settings.mask if mask_pii is None else mask_pii
        excerpts: list[Excerpt] = []
        counts: dict[str, int] = {}
        for n, h in enumerate(hits, start=1):
            text = h.chunk.text
            if do_mask:
                text, c = mask(text, mask_words)
                counts = merge_counts(counts, c)
            excerpts.append(Excerpt(n, h.chunk.label, h.chunk.department, text))

        contact = self.settings.contact
        user = build_user_prompt(question, excerpts, contact)
        first_prompt = user
        outputs: list[str] = []
        last_error = ""
        for attempt in range(1, self.settings.max_retries + 2):
            raw = self.backend.complete(SYSTEM_PROMPT, user)
            outputs.append(raw)
            try:
                answer = parse(raw, len(excerpts))
            except ValidationError as e:
                last_error = str(e)
                user = build_retry_prompt(question, excerpts, contact, raw, last_error)
                continue
            return Result(question, answer, self.backend.name, attempt, hits, first_prompt, counts)
        raise AnswerFailed(
            f"{len(outputs)} 回試しましたが、決めた形の出力になりませんでした（最後の理由: {last_error}）",
            outputs,
        )
