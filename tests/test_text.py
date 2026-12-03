"""分かち書き・正規化・チャンク分け・言いかえ・伏せ字。"""

from pathlib import Path

import pytest

from manual_qa.config import DEFAULT_DOCS
from manual_qa.documents import (Chunk, fix_pdf_chars, load_folder, pack, parse_markdown, parse_pdf_pages,
                                 parse_text, read_pdf_pages)
from manual_qa.masking import mask, merge_counts
from manual_qa.synonyms import expand, load_groups, synonym_variants
from manual_qa.tokenizer import normalize, tokenize

# ---- 正規化・分かち書き ----


def test_normalize_nfkc_fullwidth_and_halfwidth_kana():
    assert normalize("ＰＣ１２３") == "pc123"
    assert normalize("ﾊﾟｽﾜｰﾄﾞ") == "パスワード"


def test_tokenize_bigrams_and_trigrams():
    toks = tokenize("有給休暇")
    assert {"有給", "給休", "休暇", "有給休", "給休暇"} <= set(toks)


def test_tokenize_drops_hiragana_only_ngrams():
    toks = tokenize("申請してください")
    assert "して" not in toks and "ください" not in toks
    assert "申請" in toks


def test_tokenize_ascii_words_kept_whole():
    assert tokenize("USBメモリ") [:1] == ["usb"]
    assert "メモ" in tokenize("USBメモリ")


def test_tokenize_single_kanji_kept():
    assert tokenize("休") == ["休"]
    assert tokenize("は") == []


def test_tokenize_full_and_half_width_match():
    assert tokenize("ＵＳＢ") == tokenize("usb")


def test_fix_pdf_chars_kangxi_radicals_and_control():
    assert fix_pdf_chars("\x01出張の⽇当（1泊ごと）、上⻑") == "出張の日当（1泊ごと）、上長"


# ---- チャンク分け ----

MD = """# テスト規程

担当部署: 総務部

## 第1章 総則

### 第1条 目的

目的の本文です。

## 第2章 休暇

休暇の本文です。**太字**も入ります。
"""


def test_markdown_title_department_and_heading_path():
    doc = parse_markdown(MD, "t.md")
    assert doc.title == "テスト規程" and doc.department == "総務部"
    headings = [c.heading for c in doc.chunks]
    assert "第1章 総則 › 第1条 目的" in headings
    assert "第2章 休暇" in headings


def test_markdown_chunk_keeps_source_and_strips_bold():
    doc = parse_markdown(MD, "t.md")
    c = next(c for c in doc.chunks if c.heading == "第2章 休暇")
    assert c.file == "t.md" and c.page is None and c.id.startswith("t.md#")
    assert "**" not in c.text and "太字" in c.text


def test_markdown_heading_inside_code_block_is_not_heading():
    doc = parse_markdown("# T\n\n## A\n\n```\n# not heading\n```\n", "c.md")
    assert [c.heading for c in doc.chunks] == ["A"]


def test_pack_splits_long_sections_with_overlap():
    paras = [f"これは{i}番目の段落です。" + "あ" * 150 + "。" for i in range(6)]
    chunks = pack(paras, max_chars=400, overlap=200)
    assert len(chunks) > 1
    assert all(len(c) <= 400 + 200 for c in chunks)
    # 2つ目のかたまりの頭に、1つ目の終わりが重なっている
    assert chunks[0].split("\n\n")[-1] in chunks[1]


def test_pack_splits_one_very_long_paragraph_by_sentence():
    para = "".join(f"文{i}です。" for i in range(200))
    chunks = pack([para], max_chars=300, overlap=0)
    assert len(chunks) > 2 and all(len(c) <= 300 for c in chunks)


def test_text_file_first_line_is_title():
    doc = parse_text("備品の貸し出し\n\nプロジェクターは総務部で貸し出します。\n\n返却は当日中です。", "b.txt")
    assert doc.title == "備品の貸し出し" and doc.kind == "txt"
    assert "プロジェクター" in doc.chunks[0].text


def test_pdf_pages_headings_and_page_numbers():
    pages = ["出張旅費規程\n第1条（目的）\nこの規程は旅費を定める。", "第5条（日当）\n日当は2,000円とする。"]
    doc = parse_pdf_pages(pages, "r.pdf")
    assert doc.title == "出張旅費規程"
    c = next(c for c in doc.chunks if c.heading == "第5条（日当）")
    assert c.page == 2 and "2,000円" in c.text
    assert c.label == "出張旅費規程 › 第5条（日当） p.2"


def test_sample_pdf_is_readable():
    pages = read_pdf_pages(DEFAULT_DOCS / "06_travel_rules.pdf")
    assert len(pages) == 2
    assert "日当" in pages[1] and "⽇" not in pages[1]


def test_load_folder_reads_all_samples_and_skips_hidden(tmp_path: Path):
    (tmp_path / "a.md").write_text("# A\n\n本文です。", encoding="utf-8")
    (tmp_path / "._a.md").write_bytes(b"\x00\x05junk")
    (tmp_path / "note.docx").write_text("x")
    docs = load_folder(tmp_path)
    assert [d.file for d in docs] == ["a.md"]
    samples = load_folder(DEFAULT_DOCS)
    assert {d.kind for d in samples} == {"md", "pdf"} and len(samples) == 6


def test_load_folder_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_folder(tmp_path / "nope")


def test_chunk_label_without_heading():
    assert Chunk("x#1", "x.md", "題名", "", "本文").label == "題名"


# ---- 言いかえ ----


def test_synonym_expand_paid_leave():
    extra = expand("年休は何日？")
    assert "有給" in extra and "年次有給休暇" in extra


def test_synonym_expand_skips_longer_forms_of_same_word():
    extra = expand("有給の申請")
    assert "年休" in extra and "有給休暇" not in extra


def test_synonym_expand_expense():
    assert "立替" in expand("経費の締め切り")


def test_synonym_variants_replace_word():
    assert "給与日はいつ" in synonym_variants("給料日はいつ")


def test_synonym_file_adds_groups(tmp_path):
    f = tmp_path / "synonyms.txt"
    f.write_text("# 会社独自の言い方\nサン商,サンプル商事\n", encoding="utf-8")
    groups = load_groups(f)
    assert "サンプル商事" in expand("サン商の住所", groups)


# ---- 伏せ字 ----


def test_mask_email_and_phone():
    text, counts = mask("連絡先 keiri@sample-shoji.example / 03-0000-1234 まで")
    assert "[メール]" in text and "[電話]" in text and "@" not in text
    assert counts == {"[メール]": 1, "[電話]": 1}


def test_mask_extra_words_and_merge():
    text, counts = mask("担当は架空花子です", ["架空花子"])
    assert text == "担当は[伏せ字]です"
    assert merge_counts(counts, {"[伏せ字]": 2}) == {"[伏せ字]": 3}


def test_mask_leaves_amounts_and_dates_alone():
    text, counts = mask("日当は2,000円、2024年4月1日から。内線 2100")
    assert counts == {} and "2,000円" in text
