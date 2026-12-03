#!/bin/zsh
# サンプルの PDF（出張旅費規程・2ページ）を、HTML からヘッドレスの Chrome で作り直す。
# 使い方: ./scripts/make_sample_pdf.sh
set -eu
cd "$(dirname "$0")/.."
CHROME=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$PWD/samples/docs/06_travel_rules.pdf" \
  "file://$PWD/scripts/sample_pdf/06_travel_rules.html" >/dev/null 2>&1
echo "saved samples/docs/06_travel_rules.pdf"
