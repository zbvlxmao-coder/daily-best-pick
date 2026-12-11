# 데일리 베스트 픽 (daily-best-pick)

쿠팡 파트너스 오픈 API로 **생활용품 · 가전디지털 · 식품 · 주방용품 · 헬스·건강식품** 베스트와
**골드박스(오늘의 특가)** 상품을 모아, 매일 오전 8시·오후 6시(한국시간)에 자동으로 갱신되는
정적 사이트입니다. GitHub Pages로 바로 배포됩니다.

- 사이트: https://zbvlxmao-coder.github.io/daily-best-pick/
- 저장소: https://github.com/zbvlxmao-coder/daily-best-pick

## 구성

```
.github/workflows/deploy.yml   매일 2회 + 수동 실행 → GitHub Pages 배포
scripts/fetch_and_build.py     API 수집(HMAC-SHA256) + 정적 HTML/JSON 빌드
templates/index.html           페이지 템플릿(플레이스홀더 치환)
assets/style.css, app.js       반응형 스타일 · 탭/검색/정렬 스크립트
data/sample_products.json      API 키가 없을 때 쓰는 미리보기 데이터
tests/test_build.py            서명·수집·빌드 단위 테스트(모의 API 서버)
site/                          빌드 산출물 (커밋하지 않음)
```

## 동작

1. `.github/workflows/deploy.yml`이 `main` 푸시, 매일 `0 23 * * *`(08:00 KST)·`0 9 * * *`(18:00 KST),
   그리고 수동 실행(`workflow_dispatch`)에서 돕니다.
2. `scripts/fetch_and_build.py`가 GitHub Secrets의 `COUPANG_ACCESS_KEY` / `COUPANG_SECRET_KEY`로
   쿠팡 파트너스 API를 호출합니다.
   - `GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox`
   - `GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/bestcategories/{카테고리ID}`
   - (골드박스 응답이 없을 때만) `GET .../products/search?keyword=오늘의특가`
3. 수집 결과로 `site/index.html` · `site/data/products.json`을 만들고 Pages에 배포합니다.
4. 키가 없으면 `data/sample_products.json`으로 **미리보기 화면**을 만들고, 화면 상단에
   "지금은 미리보기(샘플) 화면입니다" 배너를 띄웁니다. 키를 연결하면 다음 실행부터 실데이터로 바뀝니다.

## 처음 설정 (관리자)

```bash
# 1) 저장소 시크릿 등록 (값은 대화·파일에 남기지 않고 vault에서 바로 전달)
gh secret set COUPANG_ACCESS_KEY --body "$COUPANG_ACCESS_KEY" -R zbvlxmao-coder/daily-best-pick
gh secret set COUPANG_SECRET_KEY --body "$COUPANG_SECRET_KEY" -R zbvlxmao-coder/daily-best-pick

# 2) GitHub Pages 소스를 "GitHub Actions"로 설정
gh api -X POST repos/zbvlxmao-coder/daily-best-pick/pages -f build_type=workflow

# 3) 수동 실행
gh workflow run deploy.yml -R zbvlxmao-coder/daily-best-pick
gh run list --workflow=deploy.yml -R zbvlxmao-coder/daily-best-pick
```

`COUPANG_SUB_ID`는 선택입니다. 채널(서브) ID를 넣으면 정산 때 유입 경로를 구분할 수 있습니다.

## 로컬에서 빌드

```bash
# 미리보기(샘플) 빌드
python3 scripts/fetch_and_build.py --out site

# 실제 수집 (환경변수는 vault에서 이름으로 읽힘)
COUPANG_ACCESS_KEY="$COUPANG_ACCESS_KEY" COUPANG_SECRET_KEY="$COUPANG_SECRET_KEY" \
  python3 scripts/fetch_and_build.py --out site

# 테스트
python3 -m unittest discover -s tests -v

# 결과 확인
python3 -m http.server 8000 --directory site
```

## 카테고리 바꾸기

`scripts/fetch_and_build.py`의 `CATEGORIES` 목록을 고치면 됩니다.
카테고리 ID: 1001 여성패션 · 1002 남성패션 · 1010 뷰티 · 1011 출산/유아동 · 1012 식품 ·
1013 주방용품 · 1014 생활용품 · 1015 홈인테리어 · 1016 가전디지털 · 1017 스포츠/레저 ·
1018 자동차용품 · 1019 도서/음반 · 1020 완구/취미 · 1021 문구/오피스 · 1024 헬스/건강식품 ·
1029 반려동물용품 · 1030 유아동패션

## 주의

- **호출 한도**: 쿠팡 파트너스 API는 계정당 시간당 호출 수가 제한됩니다(계정 상태에 따라 다르며,
  과호출 시 일시 정지될 수 있음). 이 저장소는 1회 실행에 6회(골드박스 1 + 카테고리 5)만 호출하고
  카테고리 사이에 1.2초씩 쉬도록 되어 있습니다. 카테고리를 늘릴 때는 실행 횟수와 함께 조정하세요.
- **공정위 문구**: 쿠팡 파트너스 활동에는 대가성 문구 표시가 필요합니다. 사이트 하단에
  "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."가
  고정 표시되며, `scripts/fetch_and_build.py`의 `DISCLOSURE` 상수와 템플릿에서 관리합니다.
- **가격·재고**: 수집 시점 기준입니다. 실제 결제 가격과 다를 수 있어 사이트 하단에 안내 문구를 둡니다.
- **할인율**: 쿠팡 파트너스 상품 API 응답에는 정가(할인 전 가격)가 포함되지 않습니다. 응답에
  `originalPrice`/`discountRate`가 있을 때만 할인율을 표시하고, 없으면 가격만 표시합니다.
- **시크릿**: 키는 GitHub Secrets와 vault에만 두고, 코드·커밋·로그에 남기지 않습니다.
