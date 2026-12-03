"""コマンドラインで使う入口。

例:
    python -m manual_qa ingest samples/docs          # 資料を読み込んで索引を作る
    python -m manual_qa ask "有給は何日前までに申請しますか"
    python -m manual_qa ask "交通費の精算期限は？" --format json --mode cli
    python -m manual_qa search "パスワード"           # 検索の順位だけを見る（AI は呼ばない）
    python -m manual_qa docs                          # 読み込んだ資料の一覧
"""

from __future__ import annotations

import argparse
import json
import sys

from .answerer import AnswerFailed, ManualQA, format_citations
from .backends import BackendError
from .config import MODES, load_settings


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="manual-qa", description="社内のマニュアル・規程から、出典つきで答えます")
    p.add_argument("--mode", choices=MODES, help="AI の呼び出し方（設定より優先）")
    p.add_argument("--model", help="api モードのモデル（設定より優先）")
    p.add_argument("--config", help="設定ファイル（既定: ./config.toml）")
    p.add_argument("--index", help="索引のファイル（設定より優先）")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("ingest", help="資料のフォルダを読み込んで索引を作る")
    s.add_argument("folder", nargs="?", help="資料のフォルダ（省略すると設定の docs_dir）")

    s = sub.add_parser("ask", help="質問に答える")
    s.add_argument("question", nargs="?", help="質問（省略すると標準入力から読む）")
    s.add_argument("--no-mask", action="store_true", help="抜粋のメール・電話番号を伏せずに送る")
    s.add_argument("--mask-word", action="append", default=[], help="必ず伏せる言葉（名前など）。複数指定できる")
    s.add_argument("--format", choices=("text", "json"), default="text", help="出力の形（既定: text）")

    s = sub.add_parser("search", help="検索の順位だけを見る（AI は呼ばない）")
    s.add_argument("question")
    s.add_argument("-k", type=int, default=5)

    sub.add_parser("docs", help="読み込んだ資料の一覧")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(args.config, mode=args.mode, model=args.model, index_path=args.index)
        qa = ManualQA(settings)
    except (ValueError, BackendError) as e:
        print(f"設定エラー: {e}", file=sys.stderr)
        return 2

    try:
        if args.command == "ingest":
            index = qa.reindex(args.folder)
            for d in index.documents:
                pages = f"・{d['pages']}ページ" if d.get("pages") else ""
                print(f"  {d['file']:<28} {d['title']}（{d['chunks']} かたまり{pages}）")
            print(f"{len(index.documents)} 件の資料・{len(index.chunks)} かたまりを読み込みました → {settings.index_file}")
            return 0
        if args.command == "docs":
            for d in qa.index.documents:
                print(f"{d['file']}\t{d['title']}\t{d['chunks']}")
            return 0
        if args.command == "search":
            for rank, h in enumerate(qa.index.search(args.question, k=args.k), start=1):
                print(f"{rank}. {h.score:6.2f}  一致 {h.coverage:.0%}  {h.chunk.label}（{h.chunk.file}）")
            return 0

        question = args.question if args.question is not None else sys.stdin.read()
        result = qa.ask(question, mask_pii=False if args.no_mask else None, mask_words=args.mask_word)
    except FileNotFoundError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except (BackendError, AnswerFailed, ValueError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1

    if args.format == "json":
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(result.answer.answer)
        if result.answer.citations:
            print("\n出典:")
            print(format_citations(result))
        print(f"\n（モード: {result.mode} ／ 確からしさ: {result.answer.confidence}）")
    return 0
