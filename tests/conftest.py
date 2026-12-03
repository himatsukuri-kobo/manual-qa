import pytest

from manual_qa import ManualQA
from manual_qa.config import DEFAULT_DOCS, Settings
from manual_qa.index import BM25Index


@pytest.fixture(scope="session")
def sample_index() -> BM25Index:
    """同梱のサンプル資料（Markdown 5件 + PDF 1件）の索引。"""
    return BM25Index.build(DEFAULT_DOCS)


@pytest.fixture
def settings(tmp_path) -> Settings:
    # 索引は一時フォルダに作る（いつもの .index/ には触らない）
    return Settings(mode="mock", index_path=str(tmp_path / "index.json"))


@pytest.fixture
def qa(settings, sample_index) -> ManualQA:
    return ManualQA(settings, index=sample_index)
