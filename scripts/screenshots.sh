#!/bin/zsh
# mock モードで Web 画面を立ち上げ、ヘッドレスの Chrome でスクショを docs/screenshots/ に保存する。
# 使い方: ./scripts/screenshots.sh   （.venv を作ってから）
set -eu
cd "$(dirname "$0")/.."
# 空いているポートを使う（ほかのデモの画面が立ち上がっていても取り違えないように）
PORT=${PORT:-$(.venv/bin/python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')}
CHROME=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
OUT=docs/screenshots
mkdir -p "$OUT"

# 撮影用の索引は一時ファイルに作る（いつもの .index/ には触らない）
export MANUAL_QA_INDEX="$(mktemp -d)/index.json"
MANUAL_QA_MODE=mock .venv/bin/python -m manual_qa.web --port "$PORT" >/dev/null 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
for i in {1..100}; do curl -fs "http://127.0.0.1:$PORT/api/docs" >/dev/null && break; sleep 0.3; done
curl -fs "http://127.0.0.1:$PORT/" | grep -q "社内マニュアル AI チャット" || { echo "画面が立ち上がりませんでした" >&2; exit 1; }

shot() {  # shot <ファイル名> <幅,高さ> <URL のクエリ>
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
    --window-size="$2" --virtual-time-budget=4000 \
    --screenshot="$PWD/$OUT/$1" "http://127.0.0.1:$PORT/$3" >/dev/null 2>&1
  echo "saved $OUT/$1"
}
Q_LEAVE="q=%E6%9C%89%E7%B5%A6%E3%81%AF%E4%BD%95%E6%97%A5%E5%89%8D%E3%81%BE%E3%81%A7%E3%81%AB%E7%94%B3%E8%AB%8B%E3%81%99%E3%82%8C%E3%81%B0%E3%81%84%E3%81%84%E3%81%A7%E3%81%99%E3%81%8B%EF%BC%9F"  # 有給は何日前までに申請すればいいですか？
Q_PER_DIEM="q=%E5%87%BA%E5%BC%B5%E3%81%AE%E6%97%A5%E5%BD%93%E3%81%AF%E3%81%84%E3%81%8F%E3%82%89%E3%81%A7%E3%81%99%E3%81%8B%EF%BC%9F"  # 出張の日当はいくらですか？
Q_TRIP="q=%E7%A4%BE%E5%93%A1%E6%97%85%E8%A1%8C%E3%81%AE%E8%A1%8C%E3%81%8D%E5%85%88%E3%81%AF%E3%81%A9%E3%81%93%E3%81%A7%E3%81%99%E3%81%8B%EF%BC%9F"  # 社員旅行の行き先はどこですか？
Q_USB="q=%E7%A7%81%E7%89%A9%E3%81%AEUSB%E3%83%A1%E3%83%A2%E3%83%AA%E3%82%92%E4%BD%BF%E3%81%A3%E3%81%A6%E3%82%82%E3%81%84%E3%81%84%E3%81%A7%E3%81%99%E3%81%8B%EF%BC%9F"  # 私物のUSBメモリを使ってもいいですか？

shot 01_top.png 1280,800 ""
shot 02_answer_with_source.png 1280,800 "?$Q_LEAVE&open=1"
shot 03_pdf_and_not_found.png 1280,800 "?$Q_PER_DIEM&$Q_TRIP"
# スマートフォン幅（390px）。ヘッドレスの Chrome は幅 500px 未満の窓を作れないので、
# 390×844 の iframe を置いたページを撮る
PHONE="$(mktemp -d)/phone.html"
cat > "$PHONE" <<EOF
<!doctype html><meta charset="utf-8">
<body style="margin:0;height:100vh;display:grid;place-items:center;background:#dfe5eb">
<iframe src="http://127.0.0.1:$PORT/?$Q_USB&open=1" width="390" height="844"
  style="border:10px solid #1c2530;border-radius:36px;background:#fff;box-shadow:0 20px 50px rgba(0,0,0,.2)"></iframe>
</body>
EOF
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
  --window-size=520,920 --virtual-time-budget=5000 \
  --screenshot="$PWD/$OUT/04_mobile.png" "file://$PHONE" >/dev/null 2>&1
echo "saved $OUT/04_mobile.png"
