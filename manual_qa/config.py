"""設定の読み込み。

優先順位: コマンドの引数 > 環境変数 > 設定ファイル（config.toml） > 既定値

| 環境変数 | config.toml のキー | 既定値 | 意味 |
| --- | --- | --- | --- |
| MANUAL_QA_MODE | mode | mock | mock / api / cli |
| MANUAL_QA_MODEL | model | claude-sonnet-5-5 | api モードで使うモデル |
| MANUAL_QA_CLI_MODEL | cli_model | （空＝claude の既定） | cli モードで使うモデル |
| MANUAL_QA_CLAUDE_BIN | claude_bin | claude | cli モードで呼ぶコマンド |
| MANUAL_QA_MAX_RETRIES | max_retries | 2 | 出力の形が崩れたときにやり直す回数 |
| MANUAL_QA_TIMEOUT | timeout | 120 | 1回の呼び出しの待ち時間（秒） |
| MANUAL_QA_FALLBACKS | fallbacks | default | api モードで、断られたときに別モデルで再実行するか（default / off） |
| MANUAL_QA_DOCS | docs_dir | samples/docs | 読み込む資料のフォルダ |
| MANUAL_QA_INDEX | index_path | .index/index.json | 索引を保存するファイル |
| MANUAL_QA_TOP_K | top_k | 4 | AI に渡す抜粋の数 |
| MANUAL_QA_CONTACT | contact | 総務部 | 資料に答えがないときに案内する問い合わせ先 |
| MANUAL_QA_MASK | mask | true | AI に送る前に抜粋のメール・電話番号を伏せる |
| MANUAL_QA_CONFIG | — | ./config.toml | 設定ファイルの場所 |

API キーは設定ファイルに書かず、環境変数 ANTHROPIC_API_KEY で渡す。
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

MODES = ("mock", "api", "cli")

# デモのフォルダ（demos/manual-qa）。どこから実行しても同梱の資料を見つけられるようにする
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOCS = PROJECT_ROOT / "samples" / "docs"
DEFAULT_INDEX = PROJECT_ROOT / ".index" / "index.json"


@dataclass(frozen=True)
class Settings:
    mode: str = "mock"
    model: str = "claude-sonnet-5-5"
    cli_model: str = ""
    claude_bin: str = "claude"
    max_retries: int = 2
    timeout: int = 120
    fallbacks: str = "default"
    docs_dir: str = ""
    index_path: str = ""
    top_k: int = 4
    contact: str = "総務部"
    mask: bool = True

    @property
    def docs_path(self) -> Path:
        return Path(self.docs_dir) if self.docs_dir else DEFAULT_DOCS

    @property
    def index_file(self) -> Path:
        return Path(self.index_path) if self.index_path else DEFAULT_INDEX


_ENV = {
    "mode": "MANUAL_QA_MODE",
    "model": "MANUAL_QA_MODEL",
    "cli_model": "MANUAL_QA_CLI_MODEL",
    "claude_bin": "MANUAL_QA_CLAUDE_BIN",
    "max_retries": "MANUAL_QA_MAX_RETRIES",
    "timeout": "MANUAL_QA_TIMEOUT",
    "fallbacks": "MANUAL_QA_FALLBACKS",
    "docs_dir": "MANUAL_QA_DOCS",
    "index_path": "MANUAL_QA_INDEX",
    "top_k": "MANUAL_QA_TOP_K",
    "contact": "MANUAL_QA_CONTACT",
    "mask": "MANUAL_QA_MASK",
}


def _to_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_settings(config_path: str | Path | None = None, env: dict[str, str] | None = None, **overrides) -> Settings:
    env = dict(os.environ) if env is None else env
    path = Path(config_path or env.get("MANUAL_QA_CONFIG") or "config.toml")
    values: dict = {}
    if path.is_file():
        with path.open("rb") as f:
            raw = tomllib.load(f)
        if "api_key" in raw or "ANTHROPIC_API_KEY" in raw:
            raise ValueError("API キーは設定ファイルに書かず、環境変数 ANTHROPIC_API_KEY で渡してください")
        values.update({k: v for k, v in raw.items() if k in _ENV})
    for key, name in _ENV.items():
        if env.get(name):
            values[key] = env[name]
    values.update({k: v for k, v in overrides.items() if v is not None})

    names = {f.name for f in fields(Settings)}
    for key in ("max_retries", "timeout", "top_k"):
        if key in values:
            values[key] = int(values[key])
    if "mask" in values:
        values["mask"] = _to_bool(values["mask"])
    settings = replace(Settings(), **{k: v for k, v in values.items() if k in names})
    if settings.mode not in MODES:
        raise ValueError(f"mode は {' / '.join(MODES)} のどれかにしてください（受け取った値: {settings.mode}）")
    if settings.max_retries < 0:
        raise ValueError("max_retries は 0 以上にしてください")
    if not 1 <= settings.top_k <= 10:
        raise ValueError("top_k は 1〜10 にしてください")
    return settings
