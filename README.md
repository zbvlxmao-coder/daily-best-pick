# 데일리 베스트 픽 (daily-best-pick)

쿠팡 파트너스 오픈 API로 **생활용품 · 가전디지털 · 식품 · 주방용품 · 뷰티** 베스트와
**골드박스(오늘의 특가)** 상품을 모아, 매일 오전 8시·오후 6시(한국시간)에 새로 고치는
정적 사이트입니다. GitHub Pages(gh-pages 브랜치)로 배포됩니다.

- 사이트: https://zbvlxmao-coder.github.io/daily-best-pick/
- 저장소: https://github.com/zbvlxmao-coder/daily-best-pick

## 구성

```
scripts/fetch_and_build.py   API 수집(HMAC-SHA256) + 정적 HTML/JSON 빌드
scripts/publish.sh           빌드 후 gh-pages 브랜치로 배포(자동 갱신용)
scripts/make_og.py           공유 미리보기 이미지(assets/og.png) 생성
templates/index.html         페이지 템플릿(플레이스홀더 치환)
assets/style.css, app.js     반응형 스타일 · 탭/검색/정렬 스크립트
data/sample_products.json    API 키가 없을 때 쓰는 미리보기 데이터
tests/test_build.py          서명·수집·빌드 단위 테스트(모의 API 서버)
ci/deploy.yml                GitHub Actions 워크플로(매일 08:00·18:00 KST)
site/                        빌드 산출물 + gh-pages 작업 트리 (커밋하지 않음)
```

## 배포 방식

| 방식 | 상태 | 설명 |
| --- | --- | --- |
| `gh-pages` 브랜치 → GitHub Pages | **사용 중** | `scripts/publish.sh`가 빌드 결과를 `gh-pages`에 푸시하면 Pages(Deploy from a branch: `gh-pages` / root)가 그대로 게시합니다. |
| GitHub Actions(`ci/deploy.yml`) | 준비됨 | 매일 08:00·18:00 KST + 수동 실행. 저장소 연결에 **workflows / pages / secrets 권한**이 생기면 `.github/workflows/deploy.yml`로 복사하고 GitHub Secrets(`COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY`)를 등록해 켜면 됩니다. |

현재 Pickle의 GitHub 연결은 코드 푸시만 허용되어(워크플로 파일·Pages API·Secrets 차단) 위 표의
`gh-pages` 경로로 운영합니다. 갱신은 아래 중 하나로 돌립니다.

```bash
# 로컬에서 바로 갱신·배포
COUPANG_ACCESS_KEY="$COUPANG_ACCESS_KEY" COUPANG_SECRET_KEY="$COUPANG_SECRET_KEY" \
  scripts/publish.sh
```

## 동작

1. `scripts/fetch_and_build.py`가 `COUPANG_ACCESS_KEY` / `COUPANG_SECRET_KEY`로
   쿠팡 파트너스 오픈 API를 호출합니다.
   - `GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox`
   - `GET /v2/providers/affiliate_open_api/apis/openapi/v1/products/bestcategories/{카테고리ID}`
2. 수집 결과로 `site/index.html` · `site/data/products.json`을 만듭니다.
3. 키가 없으면 `data/sample_products.json`으로 **미리보기 화면**을 만들고 상단에
   "지금은 미리보기(샘플) 화면입니다" 배너를 띄웁니다.

실행 1회당 API 호출은 **6회**(골드박스 1 + 카테고리 5), 카테고리 사이 1.2초 대기입니다.
호출 한도가 계정마다 다르니 카테고리를 늘릴 때는 실행 횟수와 함께 조정하세요.

## 카테고리

`scripts/fetch_and_build.py`의 `CATEGORIES`가 수집 슬롯입니다.
**문서에 적힌 ID와 실제 응답이 달라서**, 아래 표는 2026-12 응답으로 확인한 값입니다.

| ID | 실제 응답 분류 | 비고 |
| --- | --- | --- |
| (goldbox) | 골드박스 | 오늘의 특가 |
| 1010 | 뷰티 | |
| 1011 | 출산/유아 | |
| 1012 | 로켓프레시 | 신선식품 |
| 1013 | 주방용품 | |
| 1014 | 출산/유아 | 문서상 '생활용품'이지만 실제로는 출산/유아 상품 |
| 1015 | 생활용품 | |
| 1016 | 가전디지털 | |
| 1017 | 생활용품 | 핫팩 등 |
| 1021 | 문구/사무용품 | |
| 1024 | 로켓프레시 | 문서상 '헬스/건강식품'이지만 실제로는 신선식품 |
| 1029 | 반려/애완용품 | |

화면 탭 이름은 상품 응답의 `categoryName`(최빈값)을 그대로 씁니다. 그래서 카테고리 ID를
바꾸거나 쿠팡 쪽 분류가 바뀌어도 **엉뚱한 이름이 붙지 않습니다**. 같은 이름으로 모인 슬롯은
하나의 탭으로 합쳐집니다(`merge_duplicate_slots`).

## 주의

- **공정위 문구**: 쿠팡 파트너스 활동에는 대가성 문구 표시가 필요합니다. 화면 하단에
  "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."가
  고정 표시됩니다(`DISCLOSURE` 상수).
- **가격·재고**: 수집 시점 기준이며 실제 결제 가격과 다를 수 있어 하단에 안내 문구를 둡니다.
- **할인율**: 상품 API 응답에 정가(할인 전 가격)가 없어 실제 데이터에는 할인율이 표시되지
  않습니다. 응답에 `originalPrice`/`discountRate`가 있을 때만 표시합니다.
- **시크릿**: 키는 vault와 GitHub Secrets에만 두고 코드·커밋·로그에 남기지 않습니다.
- **검색 API**: `products/search`는 `keyword`를 넣어도 골드박스 목록을 돌려주는 경우가 있어
  카테고리 구성에는 쓰지 않습니다(골드박스 실패 시 대체용으로만 사용).

## 테스트

```bash
python3 -m unittest discover -s tests -v
python3 -m http.server 8000 --directory site   # 결과 미리 보기
```
