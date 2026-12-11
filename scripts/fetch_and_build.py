#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daily-best-pick — 쿠팡 파트너스 오픈 API 수집 + 정적 사이트 빌더.

쿠팡 파트너스 오픈 API(HMAC-SHA256 / CEA 인증)로 골드박스와 카테고리별 베스트
상품을 받아와 `site/` 아래에 GitHub Pages용 정적 사이트를 만든다.

환경변수
    COUPANG_ACCESS_KEY  쿠팡 파트너스 Access Key (없으면 미리보기(sample) 모드)
    COUPANG_SECRET_KEY  쿠팡 파트너스 Secret Key
    COUPANG_SUB_ID      선택: 채널(서브) ID — 정산 구분용
    COUPANG_API_BASE    선택: API 도메인 (테스트/프록시용, 기본 api-gateway.coupang.com)
    SITE_BASE_URL       선택: canonical/OG URL (예: https://아이디.github.io/daily-best-pick)

사용법
    python scripts/fetch_and_build.py --out site
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import html
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import daily_post
import seo_pages

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))

API_BASE_DEFAULT = "https://api-gateway.coupang.com"
API_PREFIX = "/v2/providers/affiliate_open_api/apis/openapi/v1"
DEFAULT_SITE_URL = "https://zbvlxmao-coder.github.io/daily-best-pick"

DISCLOSURE = "이 포스팅은 쿠팡 파트너스 활동의 일환으로, 이에 따른 일정액의 수수료를 제공받습니다."

# 수집 슬롯: 골드박스(오늘의 특가) + 주요 카테고리 베스트.
# API 호출 수를 아껴야 하므로(계정당 호출 제한) 기본 6개만 돈다.
# 카테고리 ID는 쿠팡 파트너스 문서의 표와 실제 응답이 달라서, 실제 응답으로 확인한
# ID를 쓴다(2026-12 확인: 1015=생활용품, 1010=뷰티, 1012=로켓프레시, 1013=주방용품,
# 1016=가전디지털, 1029=반려동물). 문서상 '1014 생활용품'은 지금은 출산/유아 상품이 온다.
CATEGORIES = [
    {
        "id": "goldbox",
        "name": "골드박스",
        "desc": "쿠팡이 매일 아침 고르는 오늘의 특가",
        "emoji": "⚡",
        "kind": "goldbox",
    },
    {
        "id": "1015",
        "name": "생활용품",
        "desc": "휴지·세제·욕실용품 등 매일 쓰는 필수템",
        "emoji": "🧺",
        "kind": "best",
    },
    {
        "id": "1016",
        "name": "가전디지털",
        "desc": "가전·노트북·모바일 액세서리 인기 상품",
        "emoji": "💻",
        "kind": "best",
    },
    {
        "id": "1012",
        "name": "식품",
        "desc": "생수·간식·커피 등 장바구니 단골",
        "emoji": "🛒",
        "kind": "best",
    },
    {
        "id": "1013",
        "name": "주방용품",
        "desc": "조리도구·보관용기·식기 베스트",
        "emoji": "🍳",
        "kind": "best",
    },
    {
        "id": "1010",
        "name": "뷰티",
        "desc": "스킨케어·메이크업 인기 상품",
        "emoji": "💄",
        "kind": "best",
    },
]

# 카테고리 코드 참고(실제 응답으로 확인한 것)
# 1010 뷰티 / 1011 출산·유아 / 1012 로켓프레시(신선) / 1013 주방용품 / 1014 출산·유아
# 1015 생활용품 / 1016 가전디지털 / 1017 생활용품(핫팩 등) / 1021 문구·사무용품
# 1024 로켓프레시 / 1029 반려·애완용품 / 1001 패션잡화
# 다른 카테고리를 넣으려면 CATEGORIES에 추가하고 호출 수를 함께 조정한다.


# 화면 라벨: 카테고리 ID는 쿠팡 파트너스 문서 기준이지만, best 목록에 담기는 상품의 분류
# (categoryName)가 문서와 다를 때가 있어(예: 1014에 출산/유아 상품) 화면에는 API가 알려준
# 분류명을 그대로 쓴다. 잘못된 이름을 붙이는 것보다 실제 분류로 보여 주는 편이 낫다.
CATEGORY_EMOJI = {
    "골드박스": "⚡",
    "생활용품": "🧺",
    "가전디지털": "💻",
    "식품": "🛒",
    "주방용품": "🍳",
    "헬스/건강식품": "💊",
    "헬스·건강식품": "🏋️",
    "로켓프레시": "🥬",
    "신선식품": "🥬",
    "출산/유아": "👶",
    "출산/유아동": "👶",
    "뷰티": "💄",
    "스포츠/레저": "🏋️",
    "홈인테리어": "🛋️",
    "패션의류": "👕",
    "여성패션": "👗",
    "남성패션": "👔",
    "반려동물용품": "🐾",
    "자동차용품": "🚗",
    "문구/오피스": "✏️",
    "완구/취미": "🧸",
}
CATEGORY_DESC = {
    "골드박스": "쿠팡이 매일 아침 고르는 오늘의 특가",
    "생활용품": "휴지·세제·욕실용품 등 매일 쓰는 필수템",
    "가전디지털": "가전·노트북·모바일 액세서리 인기 상품",
    "식품": "생수·간식·커피 등 장바구니 단골",
    "주방용품": "조리도구·보관용기·식기 베스트",
    "로켓프레시": "신선식품·간편식 로켓프레시 인기 상품",
    "출산/유아": "육아 필수품과 아기용품 베스트",
    "헬스/건강식품": "운동·재활 용품과 건강기능식품",
    "뷰티": "스킨케어·메이크업 인기 상품",
    "홈인테리어": "침구·수납·인테리어 소품",
    "스포츠/레저": "운동·캠핑·레저 용품",
    "반려동물용품": "사료·간식·용품 베스트",
}


def dominant_category(items: list[dict]) -> str:
    """한 슬롯에 모인 상품들의 대표 분류명(최빈값)."""
    counts: dict[str, int] = {}
    for item in items:
        name = (item.get("api_category") or "").strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return ""
    return max(counts.items(), key=lambda pair: (pair[1], pair[0]))[0]


def make_slot(category: dict, items: list[dict] | None = None) -> dict:
    """수집 슬롯 → 화면에 쓸 카테고리 정보(이름·이모지·설명)."""
    slot = dict(category)
    name = category["name"]
    if category.get("kind") != "goldbox" and items:
        dominant = dominant_category(items)
        if dominant and dominant != name:
            slot["configured_name"] = name
            name = dominant
    slot["name"] = name
    slot["emoji"] = CATEGORY_EMOJI.get(name) or category.get("emoji") or "🛍️"
    slot["desc"] = CATEGORY_DESC.get(name) or f"{name} 인기 상품 모음"
    return slot


def merge_duplicate_slots(products: list[dict], slots: list[dict]) -> tuple[list[dict], list[dict]]:
    """같은 분류명으로 모인 슬롯을 하나로 합치고 상품의 category_id를 맞춘다.

    카테고리 ID가 달라도 상품 분류가 같으면(예: 두 슬롯 모두 로켓프레시) 탭이
    중복되므로 하나로 모은다.
    """
    merged: list[dict] = []
    by_name: dict[str, dict] = {}
    for slot in slots:
        existing = by_name.get(slot["name"])
        if existing is not None:
            existing["merged_ids"].append(slot["id"])
            continue
        slot = dict(slot)
        slot["merged_ids"] = [slot["id"]]
        by_name[slot["name"]] = slot
        merged.append(slot)

    id_map = {old_id: slot["id"] for slot in merged for old_id in slot["merged_ids"]}
    for item in products:
        item["category_id"] = id_map.get(item["category_id"], item["category_id"])
    return products, merged


class CoupangAPIError(RuntimeError):
    """쿠팡 파트너스 API가 정상 응답(rCode=0)을 주지 않았을 때."""


# ---------------------------------------------------------------------------
# 인증 / 요청
# ---------------------------------------------------------------------------
def signed_date(now: datetime | None = None) -> str:
    """CEA 서명용 UTC 시각 (yyMMdd'T'HHmmss'Z')."""
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return moment.strftime("%y%m%dT%H%M%SZ")


def build_authorization(
    method: str,
    path: str,
    query: str,
    access_key: str,
    secret_key: str,
    now: datetime | None = None,
) -> str:
    """CEA(HMAC-SHA256) Authorization 헤더 값.

    서명 대상 = signed-date + method + path + query (도메인 제외, '?' 제외).
    """
    moment = signed_date(now)
    message = f"{moment}{method}{path}{query}"
    signature = hmac.new(
        secret_key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return (
        f"CEA algorithm=HmacSHA256, access-key={access_key}, "
        f"signed-date={moment}, signature={signature}"
    )


def api_get(
    path: str,
    params: dict | None,
    access_key: str,
    secret_key: str,
    api_base: str = API_BASE_DEFAULT,
    timeout: int = 20,
    retries: int = 2,
) -> dict:
    """서명해서 GET, rCode 확인 후 JSON 반환. 일시 오류는 재시도."""
    query = urllib.parse.urlencode(params or {})
    url = f"{api_base.rstrip('/')}{path}" + (f"?{query}" if query else "")
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        headers = {
            "Authorization": build_authorization(
                "GET", path, query, access_key, secret_key
            ),
            "Content-Type": "application/json;charset=UTF-8",
            "Accept": "application/json",
        }
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as exc:  # 4xx/5xx
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            last_error = CoupangAPIError(
                f"HTTP {exc.code} — {detail or exc.reason}"
            )
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 + attempt * 3)
                continue
            raise last_error from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = CoupangAPIError(f"네트워크 오류 — {exc}")
            if attempt < retries:
                time.sleep(2 + attempt * 3)
                continue
            raise last_error from None
    else:  # pragma: no cover - 방어적
        raise last_error or CoupangAPIError("알 수 없는 오류")

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise CoupangAPIError(
            f"JSON이 아닌 응답 — {body[:200] or '(빈 응답)'}"
        ) from None

    if not isinstance(payload, dict):
        raise CoupangAPIError("예상하지 못한 응답 형식")

    rcode = str(payload.get("rCode", "0"))
    if rcode not in ("0", "200"):
        raise CoupangAPIError(
            f"rCode={rcode} {payload.get('rMessage') or payload.get('message') or ''}".strip()
        )
    return payload


def fetch_goldbox(access_key, secret_key, sub_id="", api_base=API_BASE_DEFAULT, image_size="512x512"):
    params = {"imageSize": image_size}
    if sub_id:
        params["subId"] = sub_id
    payload = api_get(f"{API_PREFIX}/products/goldbox", params, access_key, secret_key, api_base)
    data = payload.get("data")
    return data if isinstance(data, list) else []


def fetch_best(category_id, access_key, secret_key, sub_id="", api_base=API_BASE_DEFAULT,
               limit=40, image_size="512x512"):
    params = {"limit": int(limit), "imageSize": image_size}
    if sub_id:
        params["subId"] = sub_id
    payload = api_get(
        f"{API_PREFIX}/products/bestcategories/{category_id}", params,
        access_key, secret_key, api_base,
    )
    data = payload.get("data")
    return data if isinstance(data, list) else []


def fetch_search(keyword, access_key, secret_key, sub_id="", api_base=API_BASE_DEFAULT,
                 limit=10, image_size="512x512"):
    params = {"keyword": keyword, "limit": int(limit), "imageSize": image_size}
    if sub_id:
        params["subId"] = sub_id
    payload = api_get(f"{API_PREFIX}/products/search", params, access_key, secret_key, api_base)
    data = payload.get("data") or {}
    items = data.get("productData") if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


# ---------------------------------------------------------------------------
# 정리 / 변환
# ---------------------------------------------------------------------------
_TAG_RE = re.compile(r"<[^>]+>")


def clean_text(value) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def to_int(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    digits = re.sub(r"[^0-9]", "", str(value))
    return int(digits) if digits else None


def to_rate(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        rate = float(value)
    else:
        try:
            rate = float(re.sub(r"[^0-9.]", "", str(value)))
        except ValueError:
            return None
    if rate <= 0:
        return None
    # 0.32 처럼 소수로 오는 경우 보정
    if rate <= 1:
        rate *= 100
    return int(round(rate))


def normalize_image(url) -> str:
    url = clean_text(url)
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    return url


def normalize_product(raw: dict, category: dict, is_goldbox: bool = False) -> dict | None:
    if not isinstance(raw, dict):
        return None
    product_id = raw.get("productId") or raw.get("product_id")
    name = clean_text(raw.get("productName") or raw.get("product_name"))
    if not product_id or not name:
        return None

    price = to_int(raw.get("productPrice") or raw.get("product_price"))
    original = to_int(
        raw.get("originalPrice")
        or raw.get("productOriginalPrice")
        or raw.get("basePrice")
        or raw.get("listPrice")
    )
    rate = to_rate(
        raw.get("discountRate")
        or raw.get("productDiscountRate")
        or raw.get("discountPercentage")
    )
    if rate is None and original and price and original > price:
        rate = int(round((original - price) / original * 100))
    if rate is not None and rate >= 100:
        rate = None

    rank = to_int(raw.get("rank"))
    url = clean_text(raw.get("productUrl") or raw.get("product_url"))
    if not url:
        # 링크가 없으면(예시 데이터) 일반 검색 링크로 — 파트너스 추적 링크 아님
        url = "https://www.coupang.com/np/search?q=" + urllib.parse.quote(name)

    return {
        "id": str(product_id),
        "name": name,
        "price": price or 0,
        "original_price": original if original and price and original > price else None,
        "discount_rate": rate,
        "image": normalize_image(raw.get("productImage")),
        "url": url,
        "is_rocket": bool(raw.get("isRocket")),
        "is_free_shipping": bool(raw.get("isFreeShipping")),
        "category_id": category["id"],
        "category_name": category["name"],
        "api_category": clean_text(raw.get("categoryName")),
        "rank": rank,
        "is_goldbox": is_goldbox,
        "is_affiliate": "link.coupang.com" in url or "coupa.ng" in url,
    }


def load_sample(root: Path = ROOT) -> dict:
    path = root / "data" / "sample_products.json"
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def sample_slots() -> list[dict]:
    return [make_slot(category) for category in CATEGORIES]


def sample_doc(root: Path = ROOT) -> list[dict]:
    """API 키가 없을 때 쓰는 미리보기 데이터."""
    sample = load_sample(root)
    by_category = sample.get("categories", {})
    products: list[dict] = []
    seen: set[str] = set()
    for category in CATEGORIES:
        for index, raw in enumerate(by_category.get(category["id"], []), start=1):
            item = normalize_product(raw, category, is_goldbox=category["kind"] == "goldbox")
            if not item or item["id"] in seen:
                continue
            seen.add(item["id"])
            if item["rank"] is None:
                item["rank"] = index
            item["is_sample"] = True
            item["image"] = ""  # 예시 이미지는 CSS 자리표시자로
            products.append(item)
    return products


def collect_products(access_key: str, secret_key: str, sub_id: str = "",
                     api_base: str = API_BASE_DEFAULT, limit: int = 40,
                     sleep_seconds: float = 1.2, log=print) -> tuple[list[dict], list[str], list[dict]]:
    """카테고리별로 모아서 중복 제거한 상품 목록, 오류 목록, 화면용 슬롯 목록."""
    products: list[dict] = []
    errors: list[str] = []
    slots: list[dict] = []
    seen: set[str] = set()

    for index, category in enumerate(CATEGORIES):
        label = category["name"]
        try:
            if category["kind"] == "goldbox":
                raw_items = fetch_goldbox(access_key, secret_key, sub_id, api_base)
            else:
                raw_items = fetch_best(
                    category["id"], access_key, secret_key, sub_id, api_base, limit=limit
                )
        except CoupangAPIError as exc:
            message = f"{label}: {exc}"
            if category["kind"] == "goldbox":
                # 골드박스 API가 계정/시점에 따라 비어 있을 수 있어 검색으로 대체
                log(f"  ! {message} → 검색 결과로 대체 시도")
                try:
                    raw_items = fetch_search(
                        "오늘의특가", access_key, secret_key, sub_id, api_base, limit=10
                    )
                    category = {**category, "name": "특가", "note": "골드박스 API 응답이 없어 검색 결과로 대체했습니다."}
                except CoupangAPIError as fallback_exc:
                    errors.append(f"{message} / 대체 실패: {fallback_exc}")
                    log(f"  ✗ {label} 실패: {exc}")
                    raw_items = []
            else:
                errors.append(message)
                log(f"  ✗ {label} 실패: {exc}")
                raw_items = []

        added_items: list[dict] = []
        for raw in raw_items:
            item = normalize_product(raw, category, is_goldbox=category["kind"] == "goldbox")
            if not item or item["id"] in seen:
                continue
            # 대체 검색 결과는 골드박스 배지를 달지 않는다
            if category.get("note"):
                item["is_goldbox"] = False
            seen.add(item["id"])
            added_items.append(item)

        slot = make_slot(category, added_items)
        if category.get("note"):
            slot["note"] = category["note"]
        for item in added_items:
            item["category_name"] = slot["name"]
            products.append(item)
        slots.append(slot)
        log(f"  · {slot['name']}: {len(added_items)}개")

        if index < len(CATEGORIES) - 1 and sleep_seconds:
            time.sleep(sleep_seconds)

    products, slots = merge_duplicate_slots(products, slots)
    return products, errors, slots


# ---------------------------------------------------------------------------
# HTML 렌더링
# ---------------------------------------------------------------------------
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def won(amount) -> str:
    if not amount:
        return "가격 확인"
    return f"{int(amount):,}원"


def product_card(item: dict) -> str:
    emoji = CATEGORY_EMOJI.get(item["category_name"], "🛍️")
    name = item["name"]
    url = item["url"]
    rel = ' rel="nofollow sponsored noopener"' if item["is_affiliate"] else ' rel="noopener"'

    badges = []
    if item.get("is_goldbox"):
        badges.append('<span class="badge badge-gold">골드박스</span>')
    if item.get("rank") and item["rank"] <= 3:
        badges.append(f'<span class="badge badge-rank">BEST {item["rank"]}</span>')
    badge_html = "".join(badges)

    tags = []
    if item["is_rocket"]:
        tags.append('<span class="tag tag-rocket">🚀 로켓배송</span>')
    if item["is_free_shipping"]:
        tags.append('<span class="tag">무료배송</span>')
    if item["category_id"] == "goldbox":
        tags.append('<span class="tag tag-gold">오늘의 특가</span>')
    tag_html = "".join(tags)

    if item["image"]:
        media = (
            f'<img src="{esc(item["image"])}" alt="{esc(name)}" loading="lazy" '
            'decoding="async" width="300" height="300">'
        )
        media_class = "card-media"
    else:
        media_class = "card-media card-media-placeholder"
        media = f'<span class="ph-emoji" aria-hidden="true">{emoji}</span>'

    price_html = f'<span class="price">{won(item["price"])}</span>'
    if item.get("discount_rate"):
        price_html = (
            f'<span class="discount">{item["discount_rate"]}%</span>' + price_html
        )
    original_html = (
        f'<span class="original">{won(item["original_price"])}</span>'
        if item.get("original_price")
        else ""
    )

    return f"""      <article class="card" data-cat="{esc(item["category_id"])}" data-price="{item["price"]}" data-rank="{item["rank"] or 999}" data-rocket="{1 if item["is_rocket"] else 0}" data-name="{esc(name.lower())}">
        <a class="{media_class}" href="{esc(url)}"{rel} target="_blank" aria-label="{esc(name)} 쿠팡에서 보기">
          {media}
          {badge_html}
        </a>
        <div class="card-body">
          <div class="card-tags">{tag_html}</div>
          <h3 class="card-title"><a href="{esc(url)}"{rel} target="_blank">{esc(name)}</a></h3>
          <p class="price-row">{price_html}{original_html}</p>
          <a class="cta" href="{esc(url)}"{rel} target="_blank">쿠팡에서 최저가 확인하기</a>
        </div>
      </article>"""


def render_tabs(slots: list[dict], counts: dict, total: int) -> str:
    tabs = [
        f'<button class="tab is-active" type="button" role="tab" aria-selected="true" '
        f'data-cat="all">전체 <span class="tab-count">{total}</span></button>'
    ]
    for category in slots:
        count = counts.get(category["id"], 0)
        if not count:
            continue
        tabs.append(
            f'<button class="tab" type="button" role="tab" aria-selected="false" '
            f'data-cat="{category["id"]}">{category["emoji"]} {esc(category["name"])} '
            f'<span class="tab-count">{count}</span></button>'
        )
    return "\n        ".join(tabs)


def render_sections(groups: list[tuple[dict, list[dict]]]) -> str:
    blocks = []
    for category, items in groups:
        if not items:
            continue
        cards = "\n".join(product_card(item) for item in items)
        desc = category["desc"]
        if category.get("note"):
            desc = f'{desc} · {category["note"]}'
        collapsed = " is-collapsed" if len(items) > 24 else ""
        more = (
            f'<button class="more" type="button" data-more="{esc(category["id"])}">'
            f'더 보기 ({len(items) - 24}개)</button>'
            if len(items) > 24
            else ""
        )
        cat_link = (
            f'<a class="cat-more" href="category/{esc(category["slug"])}/">'
            f'{esc(category["name"])} 특가 전체 보기 →</a>'
            if category.get("slug")
            else ""
        )
        blocks.append(
            f"""    <section class="cat" id="cat-{esc(category["id"])}" data-cat="{esc(category["id"])}">
      <header class="cat-head">
        <h2>{category["emoji"]} {esc(category["name"])} <span class="cat-count">{len(items)}</span></h2>
        <p>{esc(desc)}</p>
        {cat_link}
      </header>
      <div class="grid{collapsed}">
{cards}
      </div><!-- /grid -->
      {more}
    </section>"""
        )
    return "\n".join(blocks)


def render_report_card(report: dict | None) -> str:
    """메인 상단 '오늘의 특가 비교 리포트' 카드."""
    if not report:
        return ""
    items = "".join(
        f'<li><span>{esc(item["name"])}</span><em>{esc(item["price"])}</em></li>'
        for item in report.get("items") or []
    )
    archive = (
        f'<a class="report-archive" href="posts/">지난 비교 글 전체 보기 ({report["total_posts"]}편)</a>'
        if report.get("total_posts", 0) > 1
        else '<a class="report-archive" href="posts/">비교 글 아카이브</a>'
    )
    return f"""  <section class="report-card" aria-labelledby="reportTitle">
    <p class="report-kicker">📝 오늘의 특가 비교 리포트</p>
    <h2 id="reportTitle"><a href="{esc(report["url"])}">{esc(report["headline"])}</a></h2>
    <p class="report-sub">{esc(report["date_label"])} 기준 · 특가 {report["count"]}개를 가격·배송·카테고리로 비교했습니다.</p>
    <ul class="report-list">{items}</ul>
    <div class="report-actions">
      <a class="cta report-cta" href="{esc(report["url"])}">오늘의 비교 글 보기 →</a>
      {archive}
    </div>
  </section>"""


def render_page(doc: dict, verification: str = "", entries: list[dict] | None = None) -> str:
    template = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    groups = [
        (slot, [p for p in doc["products"] if p["category_id"] == slot["id"]])
        for slot in doc["slots"]
    ]
    counts = {slot["id"]: len(items) for slot, items in groups}
    total = len(doc["products"])
    entries = entries if entries is not None else seo_pages.category_entries(doc)

    if doc["source"] == "sample":
        banner = (
            '<div class="banner banner-sample" role="status">'
            "<strong>지금은 미리보기(샘플) 화면입니다.</strong> "
            "쿠팡 파트너스 API 키를 연결하면 실제 특가 상품과 가격이 "
            f"매일 오전 8시·오후 6시에 자동으로 갱신됩니다. "
            "표시된 상품명·가격은 실제 상품이 아닌 예시입니다."
            "</div>"
        )
    elif doc.get("errors"):
        banner = (
            '<div class="banner banner-warn" role="status">'
            "<strong>일부 카테고리를 불러오지 못했습니다.</strong> "
            f"{esc('; '.join(doc['errors']))} — 다음 갱신 때 다시 시도합니다."
            "</div>"
        )
    else:
        banner = ""

    error_note = ""
    if doc["source"] == "api" and doc.get("errors"):
        error_note = (
            '<p class="error-note">수집 실패: '
            + esc(" / ".join(doc["errors"]))
            + "</p>"
        )

    site_url = doc["site_url"].rstrip("/")
    canonical = f"{site_url}/"
    stats = (
        f'<div class="stat"><span class="stat-num">{total:,}</span><span class="stat-label">오늘의 상품</span></div>'
        f'<div class="stat"><span class="stat-num">{len([c for c in counts.values() if c])}</span><span class="stat-label">카테고리</span></div>'
        f'<div class="stat"><span class="stat-num">{doc["updated_time"]}</span><span class="stat-label">마지막 갱신 (KST)</span></div>'
    )

    json_ld = seo_pages.index_json_ld(doc, canonical, entries)
    nav = seo_pages.nav_entries(entries, site_url)
    today_post_url = (
        f"posts/{doc['report']['date']}/" if doc.get("report") else "posts/"
    )

    replacements = {
        "{{LANG}}": "ko",
        "{{TITLE}}": esc(doc["page_title"]),
        "{{DESC}}": esc(doc["description"]),
        "{{CANONICAL}}": esc(canonical),
        "{{SITE_URL}}": esc(site_url),
        "{{OG_IMAGE}}": esc(f"{site_url}/assets/og.png"),
        "{{JSON_LD}}": json_ld,
        "{{VERIFICATION_META}}": verification,
        "{{LLMS_URL}}": esc(f"{site_url}/llms.txt"),
        "{{CATEGORY_HUB_URL}}": "category/",
        "{{SHARE}}": seo_pages.share_button(f"{site_url}/"),
        "{{ANSWER_Q}}": esc(seo_pages.main_answer_question(doc)),
        "{{TLDR}}": esc(seo_pages.main_tldr(doc)),
        "{{ANSWER_ROWS}}": seo_pages.answer_rows(seo_pages.answer_items(doc, limit=5)),
        "{{FAQ}}": seo_pages.faq_html(seo_pages.main_faq(doc)),
        "{{CATEGORY_LINKS}}": seo_pages.category_links_html(nav, "", absolute=False),
        "{{TODAY_POST_URL}}": esc(today_post_url),
        "{{REPORT_CARD}}": render_report_card(doc.get("report")),
        "{{BANNER}}": banner,
        "{{STATS}}": stats,
        "{{TABS}}": render_tabs(doc["slots"], counts, total),
        "{{SECTIONS}}": render_sections(groups),
        "{{ERROR_NOTE}}": error_note,
        "{{UPDATED}}": esc(doc["updated_label"]),
        "{{SOURCE_LABEL}}": "실시간 수집" if doc["source"] == "api" else "미리보기(샘플)",
        "{{DISCLOSURE}}": esc(DISCLOSURE),
        "{{ASSET_VER}}": doc["asset_ver"],
        "{{YEAR}}": str(datetime.now(KST).year),
        "{{TOTAL}}": f"{total:,}",
    }
    page = template
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def build_doc(products: list[dict], slots: list[dict], source: str, errors: list[str] | None = None,
              site_url: str = DEFAULT_SITE_URL, sub_id: str = "") -> dict:
    now = datetime.now(KST)
    return {
        "title": "데일리 베스트 픽",
        "page_title": "데일리 베스트 픽 — 매일 아침·저녁 쿠팡 특가·베스트 모음",
        "description": "생활·가전·식품·주방 등 카테고리 베스트와 쿠팡 골드박스 오늘의 특가를 "
        "매일 오전 8시·오후 6시에 자동으로 갱신하는 최저가 모음.",
        "source": source,
        "slots": slots,
        "generated_at": now.isoformat(timespec="seconds"),
        "updated_label": now.strftime("%Y년 %m월 %d일 %H:%M"),
        "updated_time": now.strftime("%H:%M"),
        "site_url": site_url,
        "sub_id": sub_id,
        "asset_ver": now.strftime("%Y%m%d%H%M"),
        "errors": errors or [],
        "products": products,
        "report": None,
        "disclosure": DISCLOSURE,
    }


def write_site(doc: dict, out_dir: Path, posts: list[dict] | None = None,
               verification: str = "") -> Path:
    out_dir = out_dir.resolve()
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    for name in ("style.css", "app.js", "share.js"):
        shutil.copyfile(ROOT / "assets" / name, assets_dir / name)
    og = ROOT / "assets" / "og.png"
    if og.exists():
        shutil.copyfile(og, assets_dir / "og.png")

    entries = seo_pages.category_entries(doc)
    (out_dir / "index.html").write_text(render_page(doc, verification, entries), encoding="utf-8")

    data_dir = out_dir / "data"
    data_dir.mkdir(exist_ok=True)
    (data_dir / "products.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    site_url = doc["site_url"].rstrip("/")
    report = doc.get("report") or {}
    today_post_url = f"{site_url}/posts/{report['date']}/" if report.get("date") else ""
    nav = seo_pages.nav_entries(entries, site_url)
    post_entries = daily_post.write_posts(
        posts or [], out_dir, site_url, verification, DISCLOSURE, doc["asset_ver"], nav
    )
    category_entries = seo_pages.write_categories(
        entries, doc, out_dir, site_url, verification, DISCLOSURE, doc["asset_ver"], today_post_url
    )
    seo_pages.write_geo_files(
        doc, entries, posts or [], out_dir, site_url, today_post_url
    )
    sitemap = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        f"  <url><loc>{esc(site_url)}/</loc>"
        f"<lastmod>{doc['generated_at'][:10]}</lastmod>"
        "<changefreq>hourly</changefreq><priority>1.0</priority></url>",
    ]
    for url, lastmod in category_entries:
        is_hub = url.rstrip("/").endswith("/category")
        sitemap.append(
            f"  <url><loc>{esc(url)}</loc><lastmod>{lastmod}</lastmod>"
            f"<changefreq>daily</changefreq><priority>{'0.8' if is_hub else '0.75'}</priority></url>"
        )
    if post_entries:
        sitemap.append(
            f"  <url><loc>{esc(site_url)}/posts/</loc>"
            f"<lastmod>{post_entries[0][1]}</lastmod>"
            "<changefreq>daily</changefreq><priority>0.8</priority></url>"
        )
        for url, lastmod in post_entries:
            sitemap.append(
                f"  <url><loc>{esc(url)}</loc><lastmod>{lastmod}</lastmod>"
                "<changefreq>weekly</changefreq><priority>0.7</priority></url>"
            )
    sitemap.append("</urlset>")
    (out_dir / "sitemap.xml").write_text("\n".join(sitemap) + "\n", encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return out_dir


def summary_markdown(doc: dict) -> str:
    lines = [
        f"### 데일리 베스트 픽 빌드 — {'실시간 수집' if doc['source'] == 'api' else '미리보기(샘플)'}",
        "",
        f"- 상품 **{len(doc['products']):,}개**, 갱신 {doc['updated_label']} (KST)",
    ]
    for category in doc["slots"]:
        count = len([p for p in doc["products"] if p["category_id"] == category["id"]])
        lines.append(f"- {category['name']}: {count}개")
    if doc["errors"]:
        lines.append("")
        lines.append("**오류**")
        lines.extend(f"- {error}" for error in doc["errors"])
    report = doc.get("report")
    if report:
        lines.append("")
        lines.append(
            f"- 오늘의 특가 비교 글: `/posts/{report['date']}/` (특가 {report['count']}개)"
            f" · 아카이브 {report['total_posts']}편"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="쿠팡 파트너스 상품 수집 → 정적 사이트 빌드")
    parser.add_argument("--out", default="site", help="출력 디렉터리 (기본 site)")
    parser.add_argument("--limit", type=int, default=40, help="카테고리별 최대 상품 수 (기본 40, 최대 100)")
    parser.add_argument("--sleep", type=float, default=1.2, help="카테고리 사이 대기 초 (기본 1.2)")
    parser.add_argument("--api-base", default=os.environ.get("COUPANG_API_BASE", API_BASE_DEFAULT))
    parser.add_argument("--site-url", default=os.environ.get("SITE_BASE_URL", DEFAULT_SITE_URL))
    parser.add_argument("--summary-file", default="", help="빌드 요약(마크다운)을 남길 경로")
    parser.add_argument("--force-sample", action="store_true", help="키가 있어도 미리보기 데이터로 빌드")
    parser.add_argument("--date", default="", help="비교 글 기준 날짜(YYYY-MM-DD, 기본 오늘 KST) — 테스트·재발행용")
    parser.add_argument("--posts-dir", default="data/posts", help="날짜별 비교 글 원본을 쌓을 디렉터리(기본 data/posts)")
    parser.add_argument("--no-posts", action="store_true", help="날짜별 비교 글을 만들지 않음")
    args = parser.parse_args(argv)

    access_key = (os.environ.get("COUPANG_ACCESS_KEY") or "").strip()
    secret_key = (os.environ.get("COUPANG_SECRET_KEY") or "").strip()
    sub_id = (os.environ.get("COUPANG_SUB_ID") or "").strip()

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    posts_dir = Path(args.posts_dir)
    if not posts_dir.is_absolute():
        posts_dir = ROOT / posts_dir
    build_date = args.date.strip() or datetime.now(KST).strftime("%Y-%m-%d")
    try:
        datetime.strptime(build_date, "%Y-%m-%d")
    except ValueError:
        print(f"--date 형식이 잘못되었습니다: {build_date} (YYYY-MM-DD)", file=sys.stderr)
        return 2
    verification = daily_post.load_verification(ROOT)

    if access_key and secret_key and not args.force_sample:
        print("쿠팡 파트너스 API로 상품을 수집합니다…")
        products, errors, slots = collect_products(
            access_key, secret_key, sub_id, args.api_base,
            limit=max(1, min(args.limit, 100)), sleep_seconds=args.sleep,
        )
        if not products:
            print("수집된 상품이 없습니다. API 키·호출 한도·응답을 확인하세요:", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
            return 1
        doc = build_doc(products, slots, "api", errors, args.site_url, sub_id)
    else:
        print("API 키가 없어 미리보기(샘플) 데이터로 빌드합니다.")
        products, slots = merge_duplicate_slots(sample_doc(), sample_slots())
        doc = build_doc(products, slots, "sample", [], args.site_url, sub_id)

    posts: list[dict] = []
    today_post: dict | None = None
    if doc["source"] == "api":
        # 오늘 글을 못 만들어도 지난 날짜 글은 계속 서비스한다.
        posts = daily_post.load_posts(posts_dir)
    if not args.no_posts:
        picks = daily_post.select_picks(products, slots)
        if len(picks) >= 3:
            today_post = daily_post.make_post(
                build_date, picks, args.site_url, doc["source"],
                generated_at=doc["generated_at"], total_products=len(products),
            )
            if doc["source"] == "api":
                daily_post.save_post(today_post, posts_dir)
                posts = daily_post.load_posts(posts_dir)
            else:
                posts = [today_post] + [p for p in posts if p["date"] != build_date]
            doc["report"] = daily_post.report_summary(today_post, len(posts))
            print(f"오늘의 특가 비교 글: {build_date} · 특가 {len(picks)}개 · 아카이브 {len(posts)}편")
        else:
            print(f"상품이 {len(picks)}개뿐이라 오늘의 비교 글은 건너뜁니다.", file=sys.stderr)

    write_site(doc, out_dir, posts=posts, verification=verification)
    summary = summary_markdown(doc)
    print(summary)
    print(f"빌드 완료 → {out_dir}")

    if args.summary_file:
        Path(args.summary_file).write_text(summary, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
