#!/usr/bin/env bash
# 데일리 베스트 픽 — 상품을 새로 모아 gh-pages 브랜치로 배포한다.
# 사용: scripts/publish.sh [fetch_and_build.py 에 넘길 인자...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REPO_URL="$(git remote get-url origin 2>/dev/null || echo https://github.com/zbvlxmao-coder/daily-best-pick.git)"

python3 scripts/fetch_and_build.py --out site "$@"

cd site
if [ ! -d .git ]; then
  git init -q -b gh-pages
  git config user.name "daily-best-pick"
  git config user.email "zbvlxmao-coder@users.noreply.github.com"
  git remote add origin "$REPO_URL"
fi

git add -A
if git diff --cached --quiet; then
  echo "변경된 상품이 없어 배포를 건너뜁니다."
else
  git commit -q -m "deploy: $(TZ=Asia/Seoul date '+%Y-%m-%d %H:%M') KST 자동 갱신"
  git push -q origin gh-pages
  echo "배포 완료 — https://zbvlxmao-coder.github.io/daily-best-pick/"
fi
