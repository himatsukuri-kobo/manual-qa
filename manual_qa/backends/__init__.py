"""AI の呼び出し方（バックエンド）。

どのバックエンドも `complete(system, user) -> str` だけを持つ。
戻り値はモデルが返した文字列で、JSON かどうかの検証は answerer 側でまとめて行う。
"""

from __future__ import annotations

from typing import Protocol

from ..config import Settings


class Backend(Protocol):
    name: str

    def complete(self, system: str, user: str) -> str: ...


class BackendError(RuntimeError):
    """呼び出しそのものに失敗したとき（ネットワーク・ログイン切れなど）のエラー。"""


def create_backend(settings: Settings) -> Backend:
    if settings.mode == "mock":
        from .mock import MockBackend

        return MockBackend()
    if settings.mode == "api":
        from .api import ApiBackend

        return ApiBackend(settings)
    if settings.mode == "cli":
        from .cli import CliBackend

        return CliBackend(settings)
    raise ValueError(f"知らないモードです: {settings.mode}")
