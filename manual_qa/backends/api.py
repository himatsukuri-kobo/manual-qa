"""api: Anthropic の Claude API（公式 Python SDK）で動かす。企業向けの想定。

- API キーは環境変数 ANTHROPIC_API_KEY だけで渡す（コードや設定ファイルには書かない）
- structured outputs（output_config.format）で JSON Schema に沿った出力を頼む
- 安全上の理由で断られたときは、サーバー側のフォールバック（fallbacks="default"）で別モデルが続きを処理する。
  設定の fallbacks = "off" で止められる
"""

from __future__ import annotations

from ..config import Settings
from ..schema import JSON_SCHEMA
from . import BackendError

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ApiBackend:
    name = "api"

    def __init__(self, settings: Settings, client=None) -> None:
        self.settings = settings
        if client is None:
            try:
                import anthropic
            except ImportError as e:  # pragma: no cover - 依存が入っていない環境向け
                raise BackendError("anthropic パッケージが入っていません（pip install -r requirements.txt）") from e
            client = anthropic.Anthropic(timeout=settings.timeout)  # キーは ANTHROPIC_API_KEY から読まれる
        self.client = client

    def build_request(self, system: str, user: str) -> dict:
        return dict(
            model=self.settings.model,
            max_tokens=2048,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"format": {"type": "json_schema", "schema": JSON_SCHEMA}},
        )

    def complete(self, system: str, user: str) -> str:
        import anthropic

        kwargs = self.build_request(system, user)
        try:
            if self.settings.fallbacks == "off":
                response = self.client.messages.create(**kwargs)
            else:
                response = self.client.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks=self.settings.fallbacks, **kwargs
                )
        except anthropic.AuthenticationError as e:
            raise BackendError("API キーが正しくありません（ANTHROPIC_API_KEY を確かめてください）") from e
        except anthropic.RateLimitError as e:
            raise BackendError("API の利用上限に達しました。少し待ってからやり直してください") from e
        except anthropic.APIStatusError as e:
            raise BackendError(f"API がエラーを返しました（{e.status_code}）") from e
        except anthropic.APIConnectionError as e:
            raise BackendError("API につながりません（ネットワークを確かめてください）") from e

        if response.stop_reason == "refusal":
            raise BackendError("モデルがこの質問への回答を断りました。担当部署に直接確認してください")
        # max_tokens で途中で切れた出力もそのまま返し、answerer の検証で失敗させてリトライさせる
        return "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
