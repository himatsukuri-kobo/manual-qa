"""BM25 の検索順位・索引の保存・見つからないときの扱い・mock の答え・出典の表示。"""

import json

import pytest

from manual_qa import ManualQA
from manual_qa.answerer import format_citations
from manual_qa.index import BM25Index
from manual_qa.schema import NOT_FOUND_PHRASE

# 質問 → 正しい資料（ファイル）と、上位に来てほしい見出しの一部
CASES = [
    ("有給は何日前までに申請すればいいですか", "03_paid_leave.md", "申請のしかた"),
    ("年休の残りはどこで見られますか", "03_paid_leave.md", "もらえる日数"),
    ("立て替えた交通費の精算期限はいつまで？", "02_expense.md", "精算の期限"),
    ("パスワードは何文字以上にする必要がありますか", "04_pc_security.md", "パスワード"),
    ("始業時刻は何時ですか", "01_work_rules.md", "始業・終業"),
    ("社員証をなくしました", "05_newcomer_faq.md", "社員証"),
    ("出張の日当はいくらですか", "06_travel_rules.pdf", "日当"),
    ("私物のUSBメモリを使ってもいいですか", "04_pc_security.md", "USB"),
    ("残業するときの申請は", "01_work_rules.md", "残業"),
    ("給料日はいつ", "05_newcomer_faq.md", "給与"),
]

NOT_FOUND = ["社員旅行の行き先はどこですか", "今期のボーナスの支給額は", "駐車場は使えますか", "育児休業は何歳まで取れますか"]


@pytest.mark.parametrize("question,file,heading", CASES)
def test_right_document_wins(sample_index, question, file, heading):
    top = sample_index.search(question, k=3)[0].chunk
    assert top.file == file
    assert heading in top.heading


def test_paraphrase_still_within_top_k(sample_index):
    # 「期限」と言わずに聞くと1位は外れるが、AI に渡す上位4件には入る（AI ならここから正しく答えられる）
    hits = sample_index.search("立て替えた交通費は、いつまでに精算すればいい？", k=4)
    assert any("精算の期限" in h.chunk.heading for h in hits)


def test_synonym_brings_in_paid_leave_doc(sample_index):
    # 「年休」は資料に出てこないが、言いかえで「有給」の資料が見つかる
    assert all("年休" not in c.text for c in sample_index.chunks)
    assert sample_index.search("年休の残り", k=1)[0].chunk.file == "03_paid_leave.md"


def test_union_coverage_separates_found_and_not_found(sample_index):
    for q, _, _ in CASES:
        assert sample_index.union_coverage(q, sample_index.search(q, 4)) >= 0.3, q
    for q in NOT_FOUND:
        assert sample_index.union_coverage(q, sample_index.search(q, 4)) < 0.3, q


def test_index_save_and_load_roundtrip(sample_index, tmp_path):
    path = tmp_path / "sub" / "index.json"
    sample_index.save(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1 and len(data["chunks"]) == len(sample_index.chunks)
    loaded = BM25Index.load(path)
    q = "出張の日当はいくらですか"
    assert [h.chunk.id for h in loaded.search(q)] == [h.chunk.id for h in sample_index.search(q)]


def test_index_old_version_rejected(tmp_path):
    p = tmp_path / "i.json"
    p.write_text(json.dumps({"version": 0, "chunks": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        BM25Index.load(p)


def test_empty_question_search_returns_nothing(sample_index):
    assert sample_index.search("？？", k=3) == []


# ---- 答える（mock） ----


@pytest.mark.parametrize("question", NOT_FOUND)
def test_not_found_skips_ai(settings, sample_index, question):
    class Boom:
        name = "boom"

        def complete(self, system, user):  # 呼ばれたら失敗
            raise AssertionError("AI を呼んではいけない")

    r = ManualQA(settings, backend=Boom(), index=sample_index).ask(question)
    assert r.answer.answer.startswith(NOT_FOUND_PHRASE)
    assert "総務部に確認してください" in r.answer.answer
    assert r.answer.citations == [] and r.skipped_ai and r.attempts == 0


def test_not_found_contact_from_settings(sample_index, tmp_path):
    from manual_qa.config import Settings

    s = Settings(mode="mock", contact="人事部", index_path=str(tmp_path / "i.json"))
    assert "人事部に確認" in ManualQA(s, index=sample_index).ask("社員旅行の行き先は").answer.answer


def test_mock_answer_is_labeled_and_cited(qa):
    r = qa.ask("有給は何日前までに申請すればいいですか")
    d = r.to_dict()
    assert d["answer"].startswith("【お試しモード】")
    assert "3 営業日前まで" in d["answer"] and "[1]" in d["answer"]
    c = d["citations"][0]
    assert c["n"] == 1 and c["file"] == "03_paid_leave.md" and "申請のしかた" in c["label"]
    assert "3 営業日前まで" in c["text"]
    assert d["meta"]["mode"] == "mock" and d["found"]


def test_pdf_citation_has_page(qa):
    d = qa.ask("出張の日当はいくらですか").to_dict()
    assert d["citations"][0]["page"] == 2 and d["citations"][0]["label"].endswith("p.2")


def test_format_citations(qa):
    r = qa.ask("出張の日当はいくらですか")
    assert format_citations(r).splitlines()[0] == "[1] 出張旅費規程 › 第5条（日当） p.2（06_travel_rules.pdf）"


def test_masking_applied_to_sent_prompt_only(qa):
    r = qa.ask("経費精算の問い合わせ窓口のメールと電話は")
    assert "keiri@sample-shoji.example" not in r.sent_prompt
    assert "[メール]" in r.sent_prompt and r.masked.get("[メール]", 0) >= 1
    # 画面に出す出典（手元の資料）は、元の文のまま
    texts = " ".join(c["text"] for c in r.to_dict()["retrieved"])
    assert "keiri@sample-shoji.example" in texts


def test_masking_can_be_turned_off(qa):
    r = qa.ask("経費精算の問い合わせ窓口のメールと電話は", mask_pii=False)
    assert "keiri@sample-shoji.example" in r.sent_prompt and r.masked == {}


def test_reindex_writes_index_file(settings):
    qa = ManualQA(settings)
    assert not settings.index_file.exists()
    _ = qa.index  # なければ作って保存する
    assert settings.index_file.is_file()
    assert len(qa.reindex().documents) == 6


def test_question_validation(qa):
    with pytest.raises(ValueError):
        qa.ask("  ")
    with pytest.raises(ValueError):
        qa.ask("あ" * 501)
