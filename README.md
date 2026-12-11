# 데일리 베스트 픽 (daily-best-pick)

쿠팡 파트너스 오픈 API로 **생활용품 · 가전디지털 · 식품 · 주방용품 · 뷰티** 베스트와
**골드박스(오늘의 특가)** 상품을 모아, 매일 오전 8시·오후 6시(한국시간)에 새로 고치는
정적 사이트입니다. GitHub Pages(gh-pages 브랜치)로 배포됩니다.

- 사이트: https://zbvlxmao-coder.github.io/daily-best-pick/
- 저장소: https://github.com/zbvlxmao-coder/daily-best-pick

## 구성

```
scripts/fetch_and_build.py   API 수집(HMAC-SHA256) + 정적 HTML/JSON 빌드
scripts/daily_post.py        날짜별 '오늘의 특가 비교' 글 생성(픽 선정·비교표·아카이브·FAQ)
scripts/seo_pages.py         카테고리 랜딩 페이지(/category/) + AEO 요약·FAQ + llms.txt/robots.txt
scripts/publish.sh           빌드 후 gh-pages 브랜치로 배포(자동 갱신용)
scripts/make_og.py           공유 미리보기 이미지(assets/og.png) 생성
templates/index.html         메인 페이지 템플릿(플레이스홀더 치환)
templates/post.html          날짜별 비교 글 템플릿(Article/ItemList/FAQPage 구조화 데이터)
templates/archive.html       비교 글 아카이브(/posts/) 템플릿
templates/category.html      카테고리 랜딩 페이지(/category/<slug>/) 템플릿
templates/category_index.html 카테고리 허브(/category/) 템플릿
assets/style.css, app.js     반응형 스타일 · 탭/검색/정렬 스크립트
assets/share.js              '링크 복사(공유)' 버튼 스크립트(모든 페이지)
data/sample_products.json    API 키가 없을 때 쓰는 미리보기 데이터
data/posts/YYYY-MM-DD.json   날짜별 비교 글 원본(누적 보관 — 메인 페이지 아카이브의 원천)
data/site_config.example.json 검색엔진 소유 확인 값 설정 예시
tests/test_build.py          서명·수집·빌드·비교 글·SEO/AEO/GEO 단위 테스트(모의 API 서버)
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
3. 같은 데이터에서 **오늘의 특가 비교 글**을 만들어 누적합니다.
   - `/posts/YYYY-MM-DD/` : 골드박스 상위 3개 + 카테고리별 베스트 1개씩, 최대 8개를
     가격·로켓배송·카테고리·가성비 체크포인트로 비교한 글(비교표 + 상품 카드 + 구매 체크리스트).
     `<title>`·`meta description`·Open Graph·JSON-LD(Article + ItemList + BreadcrumbList) 포함.
   - `/posts/` : 날짜별 글 아카이브. 메인 페이지 상단 "오늘의 특가 비교 리포트" 카드와
     헤더의 "특가 비교 글" 링크로 들어갈 수 있습니다.
   - `sitemap.xml`에 메인·`/posts/`·누적된 모든 `/posts/YYYY-MM-DD/`·`/category/`·모든 `/category/<slug>/` URL이 자동으로 들어갑니다.
   - 날짜별 원본은 `data/posts/YYYY-MM-DD.json`에 저장됩니다. 같은 날 다시 빌드하면 그 날짜 글을
     최신 가격으로 덮어쓰고, 지난 날짜 글은 그대로 다시 그려 아카이브에 남깁니다.
   - 미리보기(샘플) 모드에서는 글을 만들되 `data/posts/`에 저장하지 않습니다(실데이터 아카이브 오염 방지).
4. 키가 없으면 `data/sample_products.json`으로 **미리보기 화면**을 만들고 상단에
   "지금은 미리보기(샘플) 화면입니다" 배너를 띄웁니다.

실행 1회당 API 호출은 **6회**(골드박스 1 + 카테고리 5), 카테고리 사이 1.2초 대기입니다.
호출 한도가 계정마다 다르니 카테고리를 늘릴 때는 실행 횟수와 함께 조정하세요.

비교 글만 다시 만들거나 특정 날짜로 만들 때:

```bash
python3 scripts/fetch_and_build.py --out site --date 2026-12-11   # 날짜 지정(기본 오늘 KST)
python3 scripts/fetch_and_build.py --out site --no-posts           # 비교 글 없이 메인만
python3 scripts/fetch_and_build.py --out site --posts-dir data/posts
```

`scripts/publish.sh`는 빌드 뒤 `data/posts/`가 바뀌었으면 그 원본을 `main`에도 커밋합니다
(gh-pages는 매번 새로 만들어지므로, 아카이브 원본은 main에 남겨야 다음 빌드에서도 유지됩니다).
main 푸시가 거부되어도(예: 다른 작업과 충돌) 로컬 원본은 남고 사이트 배포는 계속 진행됩니다.

## 검색·AI 노출 (SEO · AEO · GEO)

빌드할 때마다 아래 페이지와 파일이 자동으로 만들어져 `gh-pages`에 함께 올라갑니다.

### 카테고리 랜딩 페이지 (SEO)

- `/category/` : 카테고리 허브. 각 카테고리 상품 수·최저가·1위 상품으로 연결됩니다.
- `/category/<slug>/` : 카테고리별 상시 페이지. 슬러그는 한 번 정하면 바꾸지 않습니다
  (`goldbox`, `living`, `digital`, `food`, `kitchen`, `beauty`, `health`, `baby`, `pet` 등).
- 제목은 검색 의도에 맞춰 `오늘의 쿠팡 생활용품 특가 추천 TOP 36 — 2026년 12월 11일 (금) 갱신` 형태이고,
  메타 설명에는 갱신일·상품 수·1위 상품·가격 범위가 들어갑니다.
- 각 페이지에 `CollectionPage` + `ItemList`(상품별 `Offer`) + `BreadcrumbList` + `FAQPage` JSON-LD,
  Open Graph/Twitter Card, `링크 복사` 버튼이 들어가고, 메인·비교 글·아카이브에서 링크됩니다.
- `sitemap.xml`에 `/category/`와 모든 카테고리 페이지가 자동 포함됩니다.

### 답변엔진 최적화 (AEO)

- 메인·카테고리·비교 글 상단에 **질문형 헤딩**(예: "오늘 쿠팡 생활용품 특가는 무엇이 좋을까요?")과
  **핵심 요약(TL;DR 2~3문장)**, 상위 5개 **핵심 비교표**를 둡니다.
- 실제 구매자가 묻는 질문(가장 싼 상품, 골드박스 갱신 시각, 무료배송 기준, 가격 차이, 파트너스 고지)으로
  FAQ 섹션(`<details>`)과 `FAQPage` JSON-LD를 만듭니다. 답은 API 응답에 있는 값만 씁니다.

### 생성엔진 최적화 (GEO)

- `/llms.txt` : 사이트 소개, 갱신 시각, 오늘의 특가, 카테고리 링크, 지난 글, 답변용 FAQ, 인용 규칙.
- `/llms-full.txt` : 소개 + 오늘 픽 전체 + 카테고리별 상품(각 20개, 가격·배송·순위·링크) + FAQ 전문.
- `/robots.txt` : 일반 검색봇과 `GPTBot`, `OAI-SearchBot`, `PerplexityBot`, `ClaudeBot`, `Google-Extended`
  등 AI 크롤러를 명시적으로 허용하고 `Sitemap:`·`llms.txt` 위치를 안내합니다.
- 구조화 데이터: 메인의 `WebSite`+`CollectionPage`+`ItemList`+`FAQPage`, 글의 `Article`(`datePublished`·`dateModified`)+
  `ItemList`+`BreadcrumbList`+`FAQPage`.

### 배포 후 확인

```bash
BASE=https://zbvlxmao-coder.github.io/daily-best-pick
for u in / /posts/2026-12-11/ /category/ /category/living/ /sitemap.xml /robots.txt /llms.txt /llms-full.txt; do
  printf '%s %s\n' "$(curl -s -o /dev/null -w '%{http_code}' "$BASE$u")" "$u"
done
```

## 검색엔진 등록 준비

Google Search Console·네이버 서치어드바이저에서 발급하는 소유 확인 값을 환경변수나 설정 파일로 넣으면
모든 페이지 `<head>`에 메타 태그가 자동으로 들어갑니다(값이 없으면 태그도 없음).

```bash
GOOGLE_SITE_VERIFICATION="발급값" NAVER_SITE_VERIFICATION="발급값" scripts/publish.sh
# 또는 data/site_config.json 파일에 {"google_site_verification": "...", "naver_site_verification": "..."}
```

- 예시: `data/site_config.example.json`
- `sitemap.xml` 주소: `https://zbvlxmao-coder.github.io/daily-best-pick/sitemap.xml`
- `robots.txt`가 sitemap을 가리킵니다.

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

테스트는 서명·수집·중복 제거·비교 글 픽 선정·비교표/JSON-LD·아카이브 누적·sitemap·
검색엔진 메타 태그까지 확인합니다(외부 네트워크 없이 모의 API 서버로 실행).
