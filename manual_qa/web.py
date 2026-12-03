"""デモ撮影用のローカル Web 画面（Flask）。

    python -m manual_qa.web                    # http://127.0.0.1:5000
    MANUAL_QA_MODE=mock python -m manual_qa.web --port 5050

自分のパソコンの中だけで動かす前提なので、127.0.0.1 でだけ待ち受ける。
"""

from __future__ import annotations

import argparse
import threading

from flask import Flask, jsonify, render_template, request

from .answerer import AnswerFailed, ManualQA
from .backends import BackendError
from .config import Settings, load_settings

SAMPLE_QUESTIONS = [
    "有給は何日前までに申請すればいいですか？",
    "立て替えた交通費の精算期限はいつまで？",
    "出張の日当はいくらですか？",
    "私物のUSBメモリを使ってもいいですか？",
    "社員証をなくしました。どうすればいいですか？",
    "社員旅行の行き先はどこですか？",
]


def create_app(settings: Settings | None = None, qa: ManualQA | None = None) -> Flask:
    app = Flask(__name__)
    settings = settings or load_settings()
    state: dict = {"qa": qa}
    lock = threading.Lock()

    def get_qa() -> ManualQA:
        if state["qa"] is None:
            state["qa"] = ManualQA(settings)
        return state["qa"]

    def docs_payload() -> dict:
        index = get_qa().index
        return {"documents": index.documents, "chunks": len(index.chunks), "built_at": index.built_at,
                "docs_dir": index.docs_dir}

    @app.get("/")
    def index():
        return render_template("index.html", mode=settings.mode, model=settings.model,
                               cli_model=settings.cli_model, mask=settings.mask, samples=SAMPLE_QUESTIONS)

    @app.get("/api/docs")
    def docs():
        try:
            return jsonify(docs_payload())
        except (FileNotFoundError, ValueError) as e:
            return jsonify(error=str(e)), 500

    @app.post("/api/reindex")
    def reindex():
        with lock:
            try:
                get_qa().reindex()
            except (FileNotFoundError, ValueError) as e:
                return jsonify(error=str(e)), 500
        return jsonify(docs_payload())

    @app.post("/api/ask")
    def ask():
        body = request.get_json(silent=True) or {}
        question = str(body.get("question", ""))
        mask = body.get("mask")
        try:
            result = get_qa().ask(question, mask_pii=None if mask is None else bool(mask))
        except ValueError as e:
            return jsonify(error=str(e)), 400
        except (BackendError, AnswerFailed) as e:
            return jsonify(error=str(e)), 502
        return jsonify(result.to_dict())

    return app


def main(argv: list[str] | None = None) -> None:  # pragma: no cover
    p = argparse.ArgumentParser(description="社内マニュアル AI チャットの Web 画面")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--mode", choices=("mock", "api", "cli"))
    args = p.parse_args(argv)
    app = create_app(load_settings(mode=args.mode))
    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":  # pragma: no cover
    main()
