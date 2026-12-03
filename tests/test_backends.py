"""出力の検証とリトライ、api / cli の呼び出し方。実際の API や `claude -p` は呼ばず、モックで確かめる。"""

import json
import subprocess
from types import SimpleNamespace

import pytest

from manual_qa import AnswerFailed, ManualQA
from manual_qa.backends import BackendError, create_backend
from manual_qa.backends.api import FALLBACK_BETA, ApiBackend
from manual_qa.backends.cli import CliBackend, parse_cli_output
from manual_qa.backends.mock import MockBackend
from manual_qa.config import Settings
from manual_qa.prompt import SYSTEM_PROMPT, Excerpt, build_user_prompt, parse_user_prompt
from manual_qa.schema import JSON_SCHEMA, ValidationError, parse

GOOD = {"answer": "取りたい日の3営業日前までに申請します [1]。", "citations": [1], "confidence": "高"}
Q = "有給は何日前までに申請すればいいですか"


class Scripted:
    """決めた順に文字列を返すバックエンド。受け取ったプロンプトを記録する。"""

    name = "scripted"

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        return self.outputs.pop(0)


# ---- 出力の検証 ----


def test_parse_good_and_code_fence():
    assert parse(json.dumps(GOOD, ensure_ascii=False), 4).citations == [1]
    fenced = "```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```"
    assert parse(fenced, 4).confidence == "高"


@pytest.mark.parametrize(
    "data,msg",
    [
        ({"answer": "x [1]", "citations": [1]}, "項目が足りません"),
        ({"answer": "x [1]", "citations": [1], "confidence": "とても高い"}, "confidence"),
        ({"answer": "x [5]", "citations": [5], "confidence": "高"}, "渡していない抜粋"),
        ({"answer": "x", "citations": [1], "confidence": "高"}, "出典の番号"),
        ({"answer": "分かりません", "citations": [], "confidence": "低"}, "資料には書かれていません"),
        ({"answer": "x [1]", "citations": ["1"], "confidence": "高"}, "整数"),
        ({"answer": "", "citations": [], "confidence": "低"}, "answer"),
    ],
)
def test_validation_errors(data, msg):
    with pytest.raises(ValidationError, match=msg):
        parse(json.dumps(data, ensure_ascii=False), 4)


def test_markers_in_answer_are_merged_into_citations():
    a = parse(json.dumps({"answer": "A [1]。B [3]。", "citations": [1], "confidence": "中"}), 4)
    assert a.citations == [1, 3]


def test_not_found_answer_is_valid():
    a = parse(json.dumps({"answer": "資料には書かれていません。経理部に確認してください。", "citations": [],
                          "confidence": "低"}, ensure_ascii=False), 4)
    assert not a.found


def test_not_json_raises():
    with pytest.raises(ValidationError):
        parse("はい、3営業日前です。", 4)


# ---- リトライ ----


def test_retry_then_success(settings, sample_index):
    backend = Scripted(["これは JSON ではありません", json.dumps(GOOD, ensure_ascii=False)])
    r = ManualQA(settings, backend=backend, index=sample_index).ask(Q)
    assert r.attempts == 2 and r.answer.citations == [1] and r.mode == "scripted"
    retry_prompt = backend.calls[1][1]
    assert "前回の出力は決めた形になっていませんでした" in retry_prompt and "これは JSON" in retry_prompt


def test_retry_gives_up(settings, sample_index):
    backend = Scripted(["x", "y", "z"])
    with pytest.raises(AnswerFailed) as e:
        ManualQA(settings, backend=backend, index=sample_index).ask(Q)
    assert len(e.value.attempts) == 3  # 1回目 + やり直し2回（max_retries=2）


def test_out_of_range_citation_is_retried(settings, sample_index):
    bad = {"answer": "x [9]", "citations": [9], "confidence": "高"}
    backend = Scripted([json.dumps(bad), json.dumps(GOOD, ensure_ascii=False)])
    r = ManualQA(settings, backend=backend, index=sample_index).ask(Q)
    assert r.attempts == 2 and "渡していない抜粋" in backend.calls[1][1]


def test_prompt_contains_only_question_and_excerpts(settings, sample_index):
    backend = Scripted([json.dumps(GOOD, ensure_ascii=False)])
    ManualQA(settings, backend=backend, index=sample_index).ask(Q)
    system, user = backend.calls[0]
    assert system == SYSTEM_PROMPT and "抜粋だけを根拠" in system
    assert user.count("<excerpt ") == settings.top_k
    assert "<contact>総務部</contact>" in user
    assert 'source="有給休暇の取り方 › 2. 申請のしかた"' in user


def test_prompt_roundtrip_for_mock():
    ex = [Excerpt(1, 'A › "B"', "経理部", "本文1"), Excerpt(2, "C", "", "本文2\n続き")]
    q, parsed, contact = parse_user_prompt(build_user_prompt("質問？", ex, "総務部"))
    assert q == "質問？" and contact == "総務部" and parsed == ex


def test_mock_backend_not_found_without_matching_sentence():
    out = MockBackend().complete(SYSTEM_PROMPT, build_user_prompt("駐車場", [Excerpt(1, "A", "", "関係のない文です。")], "総務部"))
    assert json.loads(out)["citations"] == []


# ---- api ----


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _response(text, stop_reason="end_turn"):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop_reason)


def _client(responses):
    beta, plain = FakeMessages(responses), FakeMessages(responses)
    return SimpleNamespace(beta=SimpleNamespace(messages=beta), messages=plain), beta, plain


def test_create_backend_by_mode():
    assert isinstance(create_backend(Settings(mode="mock")), MockBackend)
    assert isinstance(create_backend(Settings(mode="cli")), CliBackend)


def test_api_request_shape(settings, sample_index):
    client, beta, _ = _client([_response(json.dumps(GOOD, ensure_ascii=False))])
    s = Settings(mode="api", index_path=settings.index_path)
    r = ManualQA(s, backend=ApiBackend(s, client=client), index=sample_index).ask(Q)
    assert r.mode == "api" and r.answer.found
    call = beta.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["output_config"] == {"format": {"type": "json_schema", "schema": JSON_SCHEMA}}
    assert call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["system"] == SYSTEM_PROMPT and "<question>" in call["messages"][0]["content"]
    assert "api_key" not in call


def test_api_model_override_and_fallbacks_off():
    responses = [_response(json.dumps(GOOD))]
    client, beta, plain = _client(responses)
    plain.responses = responses
    ApiBackend(Settings(mode="api", model="claude-opus-5-5", fallbacks="off"), client=client).complete("s", "u")
    assert not beta.calls and plain.calls[0]["model"] == "claude-opus-5-5"


def test_api_refusal_and_errors():
    import anthropic
    import httpx2 as httpx

    client, _, _ = _client([_response("", stop_reason="refusal")])
    with pytest.raises(BackendError, match="断りました"):
        ApiBackend(Settings(mode="api"), client=client).complete("s", "u")
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(request=req)
    client, _, _ = _client([err])
    with pytest.raises(BackendError, match="つながりません"):
        ApiBackend(Settings(mode="api"), client=client).complete("s", "u")


# ---- cli ----


def _proc(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_cli_command_and_stdin(settings, sample_index):
    seen = {}

    def runner(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return _proc(json.dumps({"type": "result", "is_error": False, "structured_output": GOOD}, ensure_ascii=False))

    s = Settings(mode="cli", cli_model="sonnet", index_path=settings.index_path)
    r = ManualQA(s, backend=CliBackend(s, runner=runner), index=sample_index).ask(Q)
    cmd = seen["cmd"]
    assert cmd[:4] == ["claude", "-p", "--output-format", "json"]
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == JSON_SCHEMA
    assert cmd[cmd.index("--tools") + 1] == ""  # 道具は使わせない
    assert cmd[cmd.index("--system-prompt") + 1] == SYSTEM_PROMPT
    assert cmd[-2:] == ["--model", "sonnet"]
    # 質問と抜粋は引数ではなく標準入力で渡す
    assert "<question>" in seen["kw"]["input"] and not any("<question>" in c for c in cmd)
    assert r.mode == "cli" and r.answer.citations == [1]


def test_cli_without_model_flag():
    assert "--model" not in CliBackend(Settings(mode="cli")).build_command("s")


def test_cli_errors():
    with pytest.raises(BackendError, match="終了コード 1"):
        CliBackend(Settings(mode="cli"), runner=lambda c, **k: _proc(returncode=1, stderr="not logged in")).complete("s", "u")

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)

    with pytest.raises(BackendError, match="秒で終わりませんでした"):
        CliBackend(Settings(mode="cli", timeout=1), runner=slow).complete("s", "u")


def test_cli_missing_binary():
    with pytest.raises(BackendError, match="見つかりません"):
        CliBackend(Settings(mode="cli", claude_bin="claude-not-installed-xyz")).complete("s", "u")


def test_parse_cli_output_variants():
    assert json.loads(parse_cli_output(json.dumps({"structured_output": GOOD}))) == GOOD
    assert parse_cli_output(json.dumps({"result": "{\"a\": 1}"})) == "{\"a\": 1}"
    assert parse_cli_output("plain text") == "plain text"
    with pytest.raises(BackendError):
        parse_cli_output(json.dumps({"is_error": True, "result": "usage limit"}))
