"""cli: Claude Code のコマンド `claude -p` で動かす。個人向けの想定。

お客さんが「自分のパソコン」で「自分の Claude のサブスクリプション」にログインして使うためのもの。
提供者（ひまつくり工房）の契約で、他の人や会社の資料・質問をまとめて処理する使い方はしない（README 参照）。

呼び出す形:
    claude -p --output-format json --json-schema '<schema>' --tools "" \
           --system-prompt '<指示>' [--model <モデル>]
    （質問と抜粋は、コマンドの引数ではなく標準入力で渡す）
"""

from __future__ import annotations

import json
import shutil
import subprocess

from ..config import Settings
from ..schema import JSON_SCHEMA
from . import BackendError


class CliBackend:
    name = "cli"

    def __init__(self, settings: Settings, runner=subprocess.run) -> None:
        self.settings = settings
        self.runner = runner

    def build_command(self, system: str) -> list[str]:
        cmd = [
            self.settings.claude_bin,
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(JSON_SCHEMA, ensure_ascii=False),
            "--tools",
            "",  # ファイルの読み書きなどの道具は使わせない（渡した抜粋だけで答える）
            "--system-prompt",
            system,
        ]
        if self.settings.cli_model:
            cmd += ["--model", self.settings.cli_model]
        return cmd

    def complete(self, system: str, user: str) -> str:
        cmd = self.build_command(system)
        if self.runner is subprocess.run and shutil.which(self.settings.claude_bin) is None:
            raise BackendError(
                f"`{self.settings.claude_bin}` コマンドが見つかりません。Claude Code を入れて `claude` でログインしてください"
            )
        try:
            proc = self.runner(
                cmd,
                input=user,
                capture_output=True,
                text=True,
                timeout=self.settings.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise BackendError(f"claude コマンドが {self.settings.timeout} 秒で終わりませんでした") from e
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:300]
            raise BackendError(f"claude コマンドが失敗しました（終了コード {proc.returncode}）: {detail}")
        return parse_cli_output(proc.stdout)


def parse_cli_output(stdout: str) -> str:
    """`claude -p --output-format json` の出力から、モデルの答えの文字列を取り出す。

    --json-schema を使うと structured_output に JSON が入る。入っていなければ result（文字列）を使う。
    """
    try:
        envelope = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout  # 想定と違う形のときは、そのまま検証に回す（検証で失敗すればリトライになる）
    if not isinstance(envelope, dict):
        return stdout
    if envelope.get("is_error"):
        raise BackendError(f"claude コマンドがエラーを返しました: {str(envelope.get('result', ''))[:300]}")
    structured = envelope.get("structured_output")
    if isinstance(structured, dict):
        return json.dumps(structured, ensure_ascii=False)
    result = envelope.get("result")
    if isinstance(result, str):
        return result
    return stdout
