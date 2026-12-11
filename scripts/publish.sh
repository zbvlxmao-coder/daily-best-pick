#!/usr/bin/env bash
# 데일리 베스트 픽 — 상품을 새로 모아 gh-pages 브랜치로 배포한다.
# 사용: scripts/publish.sh [fetch_and_build.py 에 넘길 인자...]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

REPO_URL="$(git remote get-url origin 2>/dev/null || echo https://github.com/zbvlxmao-coder/daily-best-pick.git)"

python3 scripts/fetch_and_build.py --out site "$@"

# 날짜별 비교 글 원본은 gh-pages가 아니라 main에 남긴다.
# (site/는 매번 새로 만들어지므로, 아카이브 원본이 main에 있어야 다음 빌드에서도 지난 글이 유지된다.)
if [ -n "$(git status --porcelain -- data/posts 2>/dev/null)" ]; then
  git add data/posts
  git -c user.name="daily-best-pick" -c user.email="zbvlxmao-coder@users.noreply.github.com" \
    commit -q -m "archive: 특가 비교 글 $(TZ=Asia/Seoul date '+%Y-%m-%d') 갱신"
  if git push -q origin HEAD:main; then
    echo "비교 글 원본을 main에 남겼습니다."
  else
    echo "경고: 비교 글 원본을 main에 올리지 못했습니다(로컬에는 남아 있고 사이트 배포는 계속합니다)."
  fi
fi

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
