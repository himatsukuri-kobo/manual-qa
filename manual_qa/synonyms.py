"""言いかえ（同義語）の表で、質問の言葉を広げる。

社員は「有給」と聞くのに、規程には「年次有給休暇」と書いてある、というずれを埋める。
質問にグループのどれかの言葉が入っていたら、同じグループのほかの言葉も（少し軽い重みで）検索に足す。

お客さんの会社の言い方に合わせて、資料のフォルダに `synonyms.txt` を置けば足せる:

    # 1行に1グループ。カンマ区切り
    有給,有休,年休,年次有給休暇
"""

from __future__ import annotations

from pathlib import Path

from .tokenizer import normalize

DEFAULT_GROUPS: list[list[str]] = [
    ["有給", "有休", "年休", "年次有給休暇", "有給休暇"],
    ["経費", "立替", "立て替え", "経費精算", "精算"],
    ["交通費", "旅費", "電車代", "運賃"],
    ["領収書", "レシート", "領収証"],
    ["パソコン", "pc", "端末", "ノートpc"],
    ["パスワード", "pw", "暗証"],
    ["在宅勤務", "リモートワーク", "テレワーク", "在宅"],
    ["残業", "時間外労働", "時間外勤務"],
    ["遅刻", "遅れる", "遅れて"],
    ["休む", "欠勤", "休み"],
    ["社員証", "入館証", "idカード"],
    ["出張", "出張旅費"],
    ["日当", "出張手当"],
    ["usb", "usbメモリ", "外部記憶媒体"],
    ["給料", "給与", "賃金"],
    ["いつまで", "期限", "締め切り", "締切"],
]


def load_groups(path: Path | None = None) -> list[list[str]]:
    """既定の表に、ファイル（あれば）の表を足して返す。"""
    groups = [list(g) for g in DEFAULT_GROUPS]
    if path and path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            words = [w.strip() for w in line.replace("、", ",").split(",") if w.strip()]
            if len(words) >= 2:
                groups.append(words)
    return groups


def synonym_variants(question: str, groups: list[list[str]] | None = None, limit: int = 12) -> list[str]:
    """質問の中の言葉を、同じグループのほかの言葉に置きかえた質問の一覧（元の質問が先頭）。"""
    q = normalize(question)
    out = [q]
    for group in groups if groups is not None else DEFAULT_GROUPS:
        words = sorted({normalize(w) for w in group}, key=len, reverse=True)
        hit = next((w for w in words if w in q), None)
        if hit is None:
            continue
        for alt in words:
            if alt != hit and len(out) < limit:
                out.append(q.replace(hit, alt))
    return out


def expand(question: str, groups: list[list[str]] | None = None) -> list[str]:
    """質問に出てくるグループの、ほかの言葉を返す（質問にすでに入っている言葉は除く）。"""
    q = normalize(question)
    extra: list[str] = []
    for group in groups if groups is not None else DEFAULT_GROUPS:
        words = [normalize(w) for w in group]
        present = [w for w in words if w in q]
        if present:
            for w in words:
                # 質問の言葉を含むだけの長い言い方（「有給」→「有給休暇」）は、足しても新しい手がかりにならないので除く
                if w not in q and w not in extra and not any(p in w for p in present):
                    extra.append(w)
    return extra
