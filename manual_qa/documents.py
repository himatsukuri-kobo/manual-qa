"""資料（Markdown・テキスト・PDF）を読み込み、見出しと段落ごとの「かたまり（チャンク）」に分ける。

チャンクには出典として「ファイル名・資料の題名・見出し・ページ（PDF のみ）」を持たせる。
長い節は段落の切れ目で分け、前のかたまりの終わりを少し重ねて（オーバーラップ）、
文の途中で話が切れて見つからない、ということを減らす。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

SUPPORTED = (".md", ".markdown", ".txt", ".pdf")

MAX_CHARS = 450  # 1つのかたまりの目安の長さ（文字）
OVERLAP_CHARS = 120  # 次のかたまりに重ねる長さの上限（文字）

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_DEPARTMENT = re.compile(r"(?:担当部署|担当|問い合わせ先|お問い合わせ)\s*[:：]\s*([^\s（(、。]+)")
# PDF の中で見出しとみなす行（「第3条（日当）」「■ 精算の方法」「1. 対象」など）
_PDF_HEADING = re.compile(r"^(第[0-9０-９一二三四五六七八九十百]+[条章節]|■|◆|【|[0-9０-９]+[.．]\s)")
_SENTENCE_END = re.compile(r"(?<=[。！？!?])")
_RADICALS = re.compile(r"[⺀-⻿⼀-⿟]")
# CJK 部首補助（U+2E80〜）は NFKC で戻らないので、よく出るものだけ表で戻す
_RADICAL_SUPPLEMENT = {"⻑": "長", "⻄": "西", "⻤": "鬼", "⻘": "青", "⻝": "食", "⻩": "黄", "⻭": "歯",
                       "⻲": "亀", "⺠": "民", "⻁": "虎", "⻫": "斉", "⻨": "麦", "⻯": "竜", "⺟": "母", "⻣": "骨"}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
PDF_WRAP_CHARS = 36  # PDF の1行がこの文字数以上なら「折り返し」とみなして次の行とつなげる


@dataclass
class Chunk:
    id: str
    file: str
    title: str
    heading: str
    text: str
    page: int | None = None
    department: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def label(self) -> str:
        """出典の表示（例: 「経費精算マニュアル › 2. 精算の期限」「出張旅費規程 › 第3条（日当） p.1」）。"""
        s = self.title + (f" › {self.heading}" if self.heading and self.heading != self.title else "")
        return s + (f" p.{self.page}" if self.page else "")


@dataclass
class Document:
    file: str
    title: str
    kind: str
    department: str = ""
    chunks: list[Chunk] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "file": self.file,
            "title": self.title,
            "kind": self.kind,
            "department": self.department,
            "chunks": len(self.chunks),
            "pages": max((c.page or 0 for c in self.chunks), default=0) or None,
        }


# ---- かたまりに分ける ----


def split_paragraphs(text: str) -> list[str]:
    """空行で段落に分ける。段落の中の改行は残す（箇条書き・表を崩さない）。"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text)]
    return [p for p in paras if p]


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    """長すぎる段落を、文の切れ目（。）で max_chars 以下に分ける。"""
    if len(paragraph) <= max_chars:
        return [paragraph]
    pieces: list[str] = []
    buf = ""
    for sentence in [s for s in _SENTENCE_END.split(paragraph) if s]:
        if buf and len(buf) + len(sentence) > max_chars:
            pieces.append(buf)
            buf = ""
        buf += sentence
        while len(buf) > max_chars:  # 句点のない、とても長い文
            pieces.append(buf[:max_chars])
            buf = buf[max_chars:]
    if buf:
        pieces.append(buf)
    return pieces


def _overlap_tail(text: str, limit: int) -> str:
    """前のかたまりの終わりから、重ねる部分を取り出す（最後の段落か、最後の文）。"""
    last_para = text.rsplit("\n\n", 1)[-1]
    if len(last_para) <= limit:
        return last_para
    sentences = [s for s in _SENTENCE_END.split(last_para) if s.strip()]
    tail = sentences[-1].strip() if sentences else ""
    return tail if len(tail) <= limit else tail[-limit:]


def pack(paragraphs: list[str], max_chars: int = MAX_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    """段落を max_chars くらいずつにまとめる。2つ目以降のかたまりの頭には、前の終わりを重ねる。"""
    pieces: list[str] = []
    for p in paragraphs:
        pieces.extend(_split_long(p, max_chars))
    chunks: list[str] = []
    buf: list[str] = []
    size = 0
    for p in pieces:
        if buf and size + len(p) > max_chars:
            chunks.append("\n\n".join(buf))
            tail = _overlap_tail(chunks[-1], overlap) if overlap else ""
            buf, size = ([tail] if tail and tail != p else []), len(tail)
        buf.append(p)
        size += len(p)
    if buf:
        chunks.append("\n\n".join(buf))
    return chunks


def _find_department(text: str) -> str:
    m = _DEPARTMENT.search(text)
    return m.group(1) if m else ""


# ---- 種類ごとの読み込み ----


def parse_markdown(text: str, file: str) -> Document:
    """Markdown を見出し（#）ごとの節に分け、節の中を段落でかたまりにする。"""
    title = ""
    stack: list[str] = []  # 見出しの階層（h1, h2, h3 ...）
    sections: list[tuple[str, list[str]]] = []
    lines: list[str] = []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if body:
            heading = " › ".join(h for h in stack[1:] if h) or (stack[0] if stack else "")
            sections.append((heading, split_paragraphs(body)))
        lines.clear()

    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else _MD_HEADING.match(line)
        if m:
            flush()
            level, name = len(m.group(1)), m.group(2).strip()
            if level == 1 and not title:
                title = name
            del stack[level - 1 :]
            stack.extend([""] * (level - 1 - len(stack)))
            stack.append(name)
        else:
            lines.append(line)
    flush()

    title = title or Path(file).stem
    doc = Document(file=file, title=title, kind="md", department=_find_department(text))
    for heading, paragraphs in sections:
        for body in pack(paragraphs):
            # 太字の記号（**）は出典の表示で読みにくいので外す
            body = re.sub(r"\*\*(.+?)\*\*", r"\1", body)
            doc.chunks.append(_chunk(doc, heading if heading != title else "", body))
    return doc


def parse_text(text: str, file: str) -> Document:
    """プレーンテキスト。1行目が短ければ題名とみなし、残りを段落でかたまりにする。"""
    lines = text.strip().splitlines()
    title = Path(file).stem
    if lines and 0 < len(lines[0].strip()) <= 40:
        title = lines[0].strip()
        text = "\n".join(lines[1:])
    doc = Document(file=file, title=title, kind="txt", department=_find_department(text))
    for body in pack(split_paragraphs(text)):
        doc.chunks.append(_chunk(doc, "", body))
    return doc


def parse_pdf_pages(pages: list[str], file: str) -> Document:
    """PDF の各ページの文字から、見出しらしい行（第N条・■ など）で節に分ける。ページ番号を残す。"""
    first_lines = [ln.strip() for ln in (pages[0] if pages else "").splitlines() if ln.strip()]
    title = first_lines[0] if first_lines and len(first_lines[0]) <= 40 else Path(file).stem
    doc = Document(file=file, title=title, kind="pdf", department=_find_department("\n".join(pages)))
    heading = ""
    for page_no, page_text in enumerate(pages, start=1):
        sections: list[tuple[str, list[str]]] = []
        current: list[str] = []
        for raw in page_text.splitlines():
            line = raw.strip()
            if not line or (page_no == 1 and line == title):
                continue
            if _PDF_HEADING.match(line) and len(line) <= 40:
                if current:
                    sections.append((heading, current))
                heading, current = line, []
            else:
                current.append(line)
        if current:
            sections.append((heading, current))
        for sec_heading, sec_lines in sections:
            # PDF では行の折り返しごとに改行が入るので、行いっぱいまで続いている行は次の行とつなげる。
            # 文の終わり（。）や短い行（表の行・箇条書き）は改行を残す
            joined = ""
            for ln in sec_lines:
                wraps = len(ln) >= PDF_WRAP_CHARS and not ln.endswith(("。", "：", ":"))
                joined += ln + ("" if wraps else "\n")
            paragraphs = [p.strip() for p in joined.split("\n") if p.strip()]
            for body in pack(paragraphs):
                doc.chunks.append(_chunk(doc, sec_heading, body.replace("\n\n", "\n"), page=page_no))
    return doc


def fix_pdf_chars(text: str) -> str:
    """PDF から取り出すと、「日」「月」などが康熙部首（⽇ ⽉ など見た目が同じ別の文字）になることがある。
    検索でも表示でも困るので、その範囲の文字だけ NFKC で普通の漢字に戻す。"""
    text = _CONTROL.sub("", text)
    return _RADICALS.sub(lambda m: _RADICAL_SUPPLEMENT.get(m.group(0)) or unicodedata.normalize("NFKC", m.group(0)), text)


def read_pdf_pages(path: Path) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return [fix_pdf_chars(page.extract_text() or "") for page in reader.pages]


def _chunk(doc: Document, heading: str, text: str, page: int | None = None) -> Chunk:
    n = len(doc.chunks) + 1
    return Chunk(
        id=f"{doc.file}#{n}",
        file=doc.file,
        title=doc.title,
        heading=heading,
        text=text.strip(),
        page=page,
        department=doc.department,
    )


def load_document(path: Path, root: Path | None = None) -> Document:
    name = str(path.relative_to(root)) if root else path.name
    suffix = path.suffix.lower()
    if suffix in (".md", ".markdown"):
        return parse_markdown(path.read_text(encoding="utf-8"), name)
    if suffix == ".txt":
        return parse_text(path.read_text(encoding="utf-8"), name)
    if suffix == ".pdf":
        return parse_pdf_pages(read_pdf_pages(path), name)
    raise ValueError(f"この形式の資料は読めません: {path.name}")


def load_folder(folder: Path) -> list[Document]:
    """フォルダの中（サブフォルダも）の資料をすべて読む。macOS の `._*` などの隠しファイルは飛ばす。"""
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"資料のフォルダが見つかりません: {folder}")
    docs: list[Document] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name.startswith((".", "_")) or path.suffix.lower() not in SUPPORTED:
            continue
        if path.name == "synonyms.txt":
            continue
        doc = load_document(path, folder)
        if doc.chunks:
            docs.append(doc)
    return docs
