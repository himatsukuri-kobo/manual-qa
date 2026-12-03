"""設定・コマンド・Web 画面。"""

import json

import pytest

from manual_qa.cli import main
from manual_qa.config import DEFAULT_DOCS, load_settings
from manual_qa.web import create_app

# ---- 設定 ----


def test_settings_defaults(tmp_path):
    s = load_settings(tmp_path / "none.toml", env={})
    assert s.mode == "mock" and s.model == "claude-sonnet-5-5" and s.top_k == 4 and s.mask is True
    assert s.docs_path == DEFAULT_DOCS


def test_settings_precedence(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text('mode = "cli"\ntop_k = 3\nmask = false\ncontact = "人事部"\n', encoding="utf-8")
    s = load_settings(cfg, env={})
    assert (s.mode, s.top_k, s.mask, s.contact) == ("cli", 3, False, "人事部")
    s = load_settings(cfg, env={"MANUAL_QA_MODE": "api", "MANUAL_QA_MASK": "true"})
    assert s.mode == "api" and s.mask is True  # 環境変数が設定ファイルより優先
    assert load_settings(cfg, env={"MANUAL_QA_MODE": "api"}, mode="mock").mode == "mock"  # 引数が最優先


def test_settings_reject_api_key_in_file(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text('api_key = "sk-xxx"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        load_settings(cfg, env={})


@pytest.mark.parametrize("env", [{"MANUAL_QA_MODE": "gpt"}, {"MANUAL_QA_TOP_K": "0"}, {"MANUAL_QA_MAX_RETRIES": "-1"}])
def test_settings_invalid(tmp_path, env):
    with pytest.raises(ValueError):
        load_settings(tmp_path / "none.toml", env=env)


# ---- コマンド ----


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MANUAL_QA_MODE", "mock")
    monkeypatch.setenv("MANUAL_QA_INDEX", str(tmp_path / "index.json"))
    monkeypatch.setenv("MANUAL_QA_CONFIG", str(tmp_path / "none.toml"))
    return tmp_path


def test_cli_ingest(cli_env, capsys):
    assert main(["ingest", str(DEFAULT_DOCS)]) == 0
    out = capsys.readouterr().out
    assert "6 件の資料" in out and "06_travel_rules.pdf" in out
    assert (cli_env / "index.json").is_file()


def test_cli_ask_text_and_json(cli_env, capsys):
    assert main(["ask", "出張の日当はいくらですか"]) == 0
    out = capsys.readouterr().out
    assert "出典:" in out and "[1] 出張旅費規程 › 第5条（日当） p.2" in out
    assert main(["ask", "社員旅行の行き先は", "--format", "json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["found"] is False and d["citations"] == []


def test_cli_search(cli_env, capsys):
    assert main(["search", "パスワード", "-k", "2"]) == 0
    assert "04_pc_security.md" in capsys.readouterr().out.splitlines()[0]


def test_cli_bad_folder(cli_env, capsys):
    assert main(["ingest", str(cli_env / "nope")]) == 1
    assert "見つかりません" in capsys.readouterr().err


# ---- Web 画面 ----


@pytest.fixture
def client(settings, qa):
    app = create_app(settings, qa=qa)
    app.testing = True
    return app.test_client()


def test_web_index_shows_mode_badge(client):
    html = client.get("/").get_data(as_text=True)
    assert "お試し" in html and "資料を入れ直す" in html and "ひまつくり工房" in html


def test_web_docs_and_reindex(client):
    d = client.get("/api/docs").get_json()
    assert len(d["documents"]) == 6 and d["chunks"] > 30
    r = client.post("/api/reindex")
    assert r.status_code == 200 and len(r.get_json()["documents"]) == 6


def test_web_ask(client):
    d = client.post("/api/ask", json={"question": "私物のUSBメモリを使ってもいいですか"}).get_json()
    assert d["found"] and d["citations"][0]["file"] == "04_pc_security.md"
    assert d["meta"]["mode"] == "mock"


def test_web_ask_empty_is_400(client):
    r = client.post("/api/ask", json={"question": ""})
    assert r.status_code == 400 and "空" in r.get_json()["error"]
