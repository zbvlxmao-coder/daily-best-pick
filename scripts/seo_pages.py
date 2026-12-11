#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daily-best-pick — 카테고리 랜딩 페이지 + AEO/GEO 보조 생성기.

`fetch_and_build.py`가 만드는 상품 데이터에서

- 검색 유입용 카테고리 상시 페이지(`/category/<slug>/`)와 허브(`/category/`)
- 답변엔진(AEO)용 질문형 헤딩·핵심 요약(TL;DR)·FAQ(FAQPage JSON-LD)
- 생성엔진(GEO)용 `llms.txt` / `llms-full.txt` / `robots.txt`
- 구조화 데이터(CollectionPage·ItemList·Offer·BreadcrumbList·FAQPage)

를 만든다. 상품 API 응답에 있는 사실(이름·가격·순위·로켓배송·무료배송·분류)만 쓴다.
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import daily_post as dp

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))

OG_IMAGE_NAME = "assets/og.png"

# 카테고리 이름 → URL 슬러그. 한 번 정한 슬러그는 바꾸지 않는다(색인·외부 링크 보존).
SLUG_BY_NAME = {
    "골드박스": "goldbox",
    "생활용품": "living",
    "가전디지털": "digital",
    "식품": "food",
    "로켓프레시": "fresh",
    "신선식품": "fresh",
    "주방용품": "kitchen",
    "뷰티": "beauty",
    "헬스/건강식품": "health",
    "헬스·건강식품": "health",
    "출산/유아": "baby",
    "출산/유아동": "baby",
    "반려동물용품": "pet",
    "반려/애완용품": "pet",
    "홈인테리어": "interior",
    "스포츠/레저": "sports",
    "문구/오피스": "office",
    "문구/사무용품": "office",
    "패션의류": "fashion",
    "여성패션": "fashion",
    "남성패션": "fashion",
    "자동차용품": "auto",
    "완구/취미": "hobby",
}

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

# 사이트 공통 FAQ (구매자가 실제로 묻는 것만, 응답에 없는 값은 만들지 않는다)
SITE_FAQ_BASE = [
    (
        "쿠팡 골드박스는 언제 갱신되나요?",
        "이 사이트는 매일 오전 8시와 오후 6시(한국시간)에 쿠팡 파트너스 API에서 상품을 다시 수집합니다. "
        "골드박스 특가 자체는 쿠팡이 정한 기간·수량만큼만 유지되므로, 구매 전 쿠팡 상품 페이지에서 마감 여부를 확인하세요.",
    ),
    (
        "무료배송 기준은 어떻게 되나요?",
        "쿠팡의 무료배송 기준은 상품과 회원 등급에 따라 달라집니다. 이 사이트는 API가 알려준 "
        "‘로켓배송’·‘무료배송’ 표기만 그대로 보여 주고, 최종 배송비는 쿠팡 결제 화면에서 확인하도록 안내합니다.",
    ),
    (
        "표시된 가격이 실제 결제 가격과 같나요?",
        "아니요. 가격과 재고는 수집 시점 기준이라 쿠폰·카드 할인·재고 상황에 따라 달라질 수 있습니다. "
        "구매 전 쿠팡 상품 페이지의 최종 결제 금액을 꼭 확인하세요.",
    ),
    (
        "이 링크로 사면 가격이 더 비싸지나요?",
        "아니요. 모든 상품 링크는 쿠팡 파트너스 추적 링크이며, 이를 통해 구매가 이루어지면 사이트 운영자가 "
        "일정액의 수수료를 받습니다. 구매자가 내는 가격에는 영향을 주지 않습니다.",
    ),
]


# ---------------------------------------------------------------------------
# 공통 포맷
# ---------------------------------------------------------------------------
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def won(amount) -> str:
    return dp.won(amount)


def json_ld(payload) -> str:
    return dp.json_ld(payload)


def _fb():
    """fetch_and_build는 이 모듈을 import하므로 함수 안에서 지연 import한다."""
    import fetch_and_build  # noqa: WPS433 (순환 import 회피)

    return fetch_and_build


def site_root(site_url: str) -> str:
    return site_url.rstrip("/")


def today_label(doc: dict) -> str:
    moment = datetime.fromisoformat(doc["generated_at"]).astimezone(KST)
    return f"{moment.year}년 {moment.month}월 {moment.day}일 ({WEEKDAYS[moment.weekday()]})"


def category_url(site_url: str, slug: str) -> str:
    return f"{site_root(site_url)}/category/{slug}/"


def category_hub_url(site_url: str) -> str:
    return f"{site_root(site_url)}/category/"


# ---------------------------------------------------------------------------
# 카테고리 페이지 데이터
# ---------------------------------------------------------------------------
def slug_for(name: str, category_id: str, used: set[str]) -> str:
    base = SLUG_BY_NAME.get((name or "").strip())
    if not base:
        base = "cat-" + re.sub(r"[^a-z0-9]+", "-", str(category_id).lower()).strip("-")
    slug = base
    index = 2
    while slug in used:
        slug = f"{base}-{index}"
        index += 1
    used.add(slug)
    return slug


def category_entries(doc: dict) -> list[dict]:
    """상품이 있는 카테고리 슬롯만 골라 슬러그를 붙인다(빈 페이지는 만들지 않는다)."""
    used: set[str] = set()
    entries: list[dict] = []
    for slot in doc.get("slots") or []:
        items = [p for p in doc.get("products") or [] if p.get("category_id") == slot.get("id")]
        if not items:
            continue
        items.sort(key=lambda p: (p.get("rank") or 999, p.get("price") or 0))
        slug = slug_for(slot.get("name") or "", slot.get("id") or "", used)
        slot["slug"] = slug
        entries.append({"slot": slot, "items": items, "slug": slug})
    return entries


def nav_entries(entries: list[dict], site_url: str) -> list[dict]:
    root = site_root(site_url)
    return [
        {
            "name": entry["slot"]["name"],
            "emoji": entry["slot"].get("emoji") or "🛍️",
            "desc": entry["slot"].get("desc") or "",
            "slug": entry["slug"],
            "url": category_url(site_url, entry["slug"]),
            "path": f"{root}/category/{entry['slug']}/",
            "count": len(entry["items"]),
        }
        for entry in entries
    ]


def _price_range(items: list[dict]) -> tuple[int, int]:
    prices = [int(item.get("price") or 0) for item in items if item.get("price")]
    return (min(prices), max(prices)) if prices else (0, 0)


def _rocket_count(items: list[dict]) -> int:
    return len([item for item in items if item.get("is_rocket")])


def _cheapest(items: list[dict]) -> dict | None:
    priced = [item for item in items if item.get("price")]
    return min(priced, key=lambda p: p["price"]) if priced else (items[0] if items else None)


def _top_discount(items: list[dict]) -> dict | None:
    rated = [item for item in items if item.get("discount_rate")]
    return max(rated, key=lambda p: p["discount_rate"]) if rated else None


def answer_items(doc: dict, limit: int = 5) -> list[dict]:
    """AEO 요약표에 넣을 대표 상품 — 비교 글과 같은 기준(골드박스 → 카테고리 1위)."""
    picks = dp.select_picks(doc.get("products") or [], doc.get("slots") or [])
    return picks[:limit]


def main_tldr(doc: dict) -> str:
    label = today_label(doc)
    total = len(doc.get("products") or [])
    picks = answer_items(doc, limit=8)
    low, high = _price_range(picks)
    cheapest = _cheapest(picks)
    parts = [
        f"{label} 기준 쿠팡 골드박스와 카테고리 베스트에서 상품 {total:,}개를 모아 특가 {len(picks)}개를 골랐습니다."
    ]
    if low:
        parts.append(f"가격은 {won(low)}~{won(high)}, 로켓배송은 {_rocket_count(picks)}개입니다.")
    if cheapest:
        parts.append(f"가장 저렴한 상품은 ‘{cheapest['name']}’ {won(cheapest['price'])}입니다.")
    return " ".join(parts)


def main_answer_question(doc: dict) -> str:
    return "오늘 쿠팡 특가, 무엇을 사면 좋을까요?"


def category_tldr(entry: dict, label: str) -> str:
    items = entry["items"]
    name = entry["slot"]["name"]
    low, high = _price_range(items)
    top = items[0]
    rocket = _rocket_count(items)
    if entry["slug"] == "goldbox":
        first = f"오늘의 골드박스 특가는 {len(items)}개이며"
    else:
        first = f"{label} 기준 쿠팡 {name} 베스트는 {len(items)}개이며"
    parts = [f"{first}, 가격은 {won(low)}~{won(high)}입니다."]
    if top:
        parts.append(f"목록 1위는 ‘{top['name']}’ {won(top['price'])}입니다.")
    parts.append(f"이 가운데 {rocket}개가 로켓배송 상품입니다.")
    return " ".join(parts)


def category_page_title(entry: dict, label: str) -> str:
    name = entry["slot"]["name"]
    count = len(entry["items"])
    if entry["slug"] == "goldbox":
        return f"오늘의 쿠팡 골드박스 특가 추천 TOP {count} — {label} 갱신 | 데일리 베스트 픽"
    return f"오늘의 쿠팡 {name} 특가 추천 TOP {count} — {label} 갱신 | 데일리 베스트 픽"


def category_description(entry: dict, label: str) -> str:
    items = entry["items"]
    name = entry["slot"]["name"]
    low, high = _price_range(items)
    top = items[0]
    base = (
        f"{label} 기준 쿠팡 {name} 특가 {len(items)}개를 순위·가격·로켓배송으로 비교했습니다. "
        f"1위 ‘{top['name']}’ {won(top['price'])}"
    )
    if low and high and low != high:
        base += f", 전체 {won(low)}~{won(high)}"
    base += ". 매일 오전 8시·오후 6시(한국시간) 새로 고칩니다."
    return base


def category_h1(entry: dict) -> str:
    name = entry["slot"]["name"]
    count = len(entry["items"])
    if entry["slug"] == "goldbox":
        return f"오늘의 골드박스 특가 추천 TOP {count}"
    return f"{name} 특가 추천 TOP {count}"


def category_answer_question(entry: dict) -> str:
    if entry["slug"] == "goldbox":
        return "오늘 쿠팡 골드박스 특가는 무엇이 좋을까요?"
    return f"오늘 쿠팡 {entry['slot']['name']} 특가는 무엇이 좋을까요?"


# ---------------------------------------------------------------------------
# FAQ
# ---------------------------------------------------------------------------
def faq_ld(faq: list[tuple[str, str]]) -> dict:
    return {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": question,
                "acceptedAnswer": {"@type": "Answer", "text": answer},
            }
            for question, answer in faq
        ],
    }


def faq_html(faq: list[tuple[str, str]]) -> str:
    blocks = []
    for question, answer in faq:
        blocks.append(
            f"""      <details class="faq-item">
        <summary>{esc(question)}</summary>
        <p>{esc(answer)}</p>
      </details>"""
        )
    return "\n".join(blocks)


def answer_rows(items: list[dict]) -> str:
    rows = []
    for index, item in enumerate(items, start=1):
        shipping = "🚀 로켓배송" if item.get("is_rocket") else "판매자 배송"
        rows.append(
            f"""          <tr>
            <th scope="row">{index}</th>
            <td class="cmp-name">{esc(item.get('name'))}</td>
            <td class="cmp-price">{won(item.get('price'))}</td>
            <td>{shipping}</td>
            <td>{esc(item.get('category_name') or '-')}</td>
          </tr>"""
        )
    return "\n".join(rows)


def category_faq(entry: dict, label: str) -> list[tuple[str, str]]:
    items = entry["items"]
    name = entry["slot"]["name"]
    cheapest = _cheapest(items)
    rocket = _rocket_count(items)
    discount = _top_discount(items)
    faq: list[tuple[str, str]] = [
        (
            f"쿠팡 {name} 특가는 어떤 기준으로 골랐나요?",
            f"쿠팡 파트너스 오픈 API가 알려준 {name} 베스트 순위와 가격·로켓배송 여부로만 정렬했습니다. "
            "후기 점수와 판매량은 API 응답에 없어 순위에 반영하지 않았습니다.",
        ),
    ]
    if cheapest:
        faq.append(
            (
                f"{name}에서 가장 저렴한 상품은 무엇인가요?",
                f"{label} 수집 기준 가장 저렴한 상품은 ‘{cheapest['name']}’ {won(cheapest['price'])}입니다. "
                "가격은 수집 시점 기준이라 쿠팡 상품 페이지에서 다시 확인하세요.",
            )
        )
    faq.append(
        (
            f"{name} 상품 중 로켓배송은 몇 개인가요?",
            f"{label} 수집 기준 {name} 상품 {len(items)}개 가운데 {rocket}개가 로켓배송입니다. "
            "도착 예정일은 상품 페이지에서 확인하세요.",
        )
    )
    if discount:
        faq.append(
            (
                "오늘 할인율이 가장 높은 상품은 무엇인가요?",
                f"수집된 {name} 상품 중 할인율이 가장 높은 상품은 ‘{discount['name']}’ "
                f"{discount['discount_rate']}% 할인, {won(discount['price'])}입니다. "
                "할인율은 API가 정가를 함께 준 상품에만 표시됩니다.",
            )
        )
    faq.extend(SITE_FAQ_BASE)
    return faq


def main_faq(doc: dict) -> list[tuple[str, str]]:
    label = today_label(doc)
    picks = answer_items(doc, limit=8)
    cheapest = _cheapest(picks)
    rocket = _rocket_count(picks)
    discount = _top_discount(picks)
    faq: list[tuple[str, str]] = []
    if cheapest:
        faq.append(
            (
                "오늘 가장 저렴한 특가는 무엇인가요?",
                f"{label} 기준 오늘의 비교 대상 {len(picks)}개 중 가장 저렴한 상품은 "
                f"‘{cheapest['name']}’ {won(cheapest['price'])}입니다.",
            )
        )
    if discount:
        faq.append(
            (
                "오늘 할인율이 가장 높은 상품은 무엇인가요?",
                f"‘{discount['name']}’이 {discount['discount_rate']}% 할인으로 가장 높습니다. "
                "할인율은 API가 정가를 함께 준 상품에만 표시됩니다.",
            )
        )
    else:
        faq.append(
            (
                "오늘 할인율이 가장 높은 상품은 무엇인가요?",
                "쿠팡 상품 API가 정가를 주지 않아 할인율 순위는 제공하지 않습니다. "
                "대신 골드박스(오늘의 특가)와 카테고리 베스트 순위, 가격대로 골랐습니다.",
            )
        )
    faq.append(
        (
            "오늘의 특가는 몇 개를 비교했나요?",
            f"{label} 기준 특가 {len(picks)}개를 골랐고, 이 가운데 {rocket}개가 로켓배송입니다. "
            "전체 상품 목록과 비교표는 이 페이지와 오늘의 비교 글에서 볼 수 있습니다.",
        )
    )
    faq.extend(SITE_FAQ_BASE)
    return faq


def post_faq(post: dict) -> list[tuple[str, str]]:
    picks = post.get("picks") or []
    label = post.get("date_label") or post.get("date", "")
    cheapest = _cheapest(picks)
    discount = _top_discount(picks)
    rocket = _rocket_count(picks)
    faq: list[tuple[str, str]] = []
    if cheapest:
        faq.append(
            (
                "오늘 비교한 특가 중 가장 저렴한 상품은?",
                f"{label} 기준 비교한 특가 {len(picks)}개 중 가장 저렴한 상품은 "
                f"‘{cheapest['name']}’ {won(cheapest['price'])}입니다. "
                "가격은 수집 시점 기준입니다.",
            )
        )
    if discount:
        faq.append(
            (
                "오늘 할인율이 가장 높은 상품은?",
                f"‘{discount['name']}’이 {discount['discount_rate']}% 할인으로 가장 높습니다. "
                "할인율은 API가 정가를 함께 준 상품에만 표시됩니다.",
            )
        )
    else:
        faq.append(
            (
                "오늘 할인율이 가장 높은 상품은?",
                "쿠팡 상품 API 응답에 정가가 없어 할인율 순위는 제공하지 않습니다. "
                "이 글은 골드박스 여부와 카테고리 베스트 순위, 가격대로 특가를 골랐습니다.",
            )
        )
    faq.append(
        (
            "골드박스 특가는 얼마나 유지되나요?",
            "골드박스는 쿠팡이 매일 고르는 특가로, 수량·기간이 한정될 수 있습니다. "
            "이 글은 수집 시점의 가격을 보여 주므로 구매 전 쿠팡에서 마감 여부와 재고를 확인하세요.",
        )
    )
    faq.append(
        (
            "로켓배송 상품은 어떻게 표시되나요?",
            f"{label} 비교 대상 {len(picks)}개 중 {rocket}개가 로켓배송입니다. "
            "상품 카드와 비교표에 ‘🚀 로켓배송’으로 표시했고, 도착 예정일은 쿠팡 상품 페이지에서 확인할 수 있습니다.",
        )
    )
    faq.extend(SITE_FAQ_BASE)
    return faq


# ---------------------------------------------------------------------------
# 구조화 데이터
# ---------------------------------------------------------------------------
def offer_ld(item: dict, fallback_url: str) -> dict:
    url = item.get("url") or fallback_url
    offer = {"@type": "Offer", "price": int(item.get("price") or 0), "priceCurrency": "KRW", "url": url}
    if item.get("is_free_shipping"):
        offer["shippingDetails"] = {
            "@type": "OfferShippingDetails",
            "shippingRate": {"@type": "MonetaryAmount", "value": 0, "currency": "KRW"},
        }
    return offer


def item_list_ld(items: list[dict], name: str, fallback_url: str, limit: int = 30) -> dict:
    elements = []
    for index, item in enumerate(items[:limit], start=1):
        product = {
            "@type": "Product",
            "name": item.get("name"),
            "url": item.get("url") or fallback_url,
        }
        if item.get("image"):
            product["image"] = item["image"]
        if item.get("price"):
            product["offers"] = offer_ld(item, fallback_url)
        if item.get("category_name"):
            product["category"] = item["category_name"]
        elements.append({"@type": "ListItem", "position": index, "item": product})
    return {
        "@type": "ItemList",
        "name": name,
        "numberOfItems": len(items[:limit]),
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "itemListElement": elements,
    }


def breadcrumb_ld(trail: list[tuple[str, str]]) -> dict:
    return {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": index, "name": name, "item": url}
            for index, (name, url) in enumerate(trail, start=1)
        ],
    }


def index_json_ld(doc: dict, canonical: str, entries: list[dict]) -> str:
    root = site_root(doc["site_url"])
    label = today_label(doc)
    graph = [
        {
            "@type": "WebSite",
            "name": doc["title"],
            "url": f"{root}/",
            "inLanguage": "ko",
            "description": doc["description"],
            "publisher": {"@type": "Organization", "name": "데일리 베스트 픽", "url": f"{root}/"},
        },
        {
            "@type": "CollectionPage",
            "name": doc["page_title"],
            "url": canonical,
            "description": doc["description"],
            "inLanguage": "ko",
            "dateModified": doc["generated_at"],
            "isPartOf": {"@type": "WebSite", "name": doc["title"], "url": f"{root}/"},
            "hasPart": [
                {"@type": "WebPage", "name": f"{entry['slot']['name']} 특가", "url": category_url(root, entry["slug"])}
                for entry in entries
            ],
        },
        item_list_ld(doc.get("products") or [], f"{label} 쿠팡 특가·베스트", canonical),
        faq_ld(main_faq(doc)),
    ]
    return json_ld({"@context": "https://schema.org", "@graph": graph})


def category_json_ld(entry: dict, doc: dict, canonical: str, faq: list[tuple[str, str]]) -> str:
    root = site_root(doc["site_url"])
    label = today_label(doc)
    name = entry["slot"]["name"]
    graph = [
        {
            "@type": "CollectionPage",
            "name": category_page_title(entry, label),
            "url": canonical,
            "description": category_description(entry, label),
            "inLanguage": "ko",
            "datePublished": doc["generated_at"],
            "dateModified": doc["generated_at"],
            "isPartOf": {"@type": "WebSite", "name": doc["title"], "url": f"{root}/"},
            "primaryImageOfPage": {"@type": "ImageObject", "url": f"{root}/{OG_IMAGE_NAME}"},
        },
        item_list_ld(entry["items"], f"{label} 쿠팡 {name} 특가", canonical),
        breadcrumb_ld(
            [
                ("데일리 베스트 픽", f"{root}/"),
                ("카테고리", category_hub_url(root)),
                (f"{name} 특가", canonical),
            ]
        ),
        faq_ld(faq),
    ]
    return json_ld({"@context": "https://schema.org", "@graph": graph})


def category_hub_json_ld(
    entries: list[dict], doc: dict, canonical: str, faq: list[tuple[str, str]] | None = None
) -> str:
    root = site_root(doc["site_url"])
    graph = [
        {
            "@type": "CollectionPage",
            "name": "카테고리별 쿠팡 특가 모아보기",
            "url": canonical,
            "description": "쿠팡 골드박스와 카테고리 베스트를 주제별로 모은 특가 페이지 목록입니다.",
            "inLanguage": "ko",
            "dateModified": doc["generated_at"],
            "isPartOf": {"@type": "WebSite", "name": doc["title"], "url": f"{root}/"},
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(entries),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": index,
                        "name": f"{entry['slot']['name']} 특가",
                        "url": category_url(root, entry["slug"]),
                    }
                    for index, entry in enumerate(entries, start=1)
                ],
            },
        },
        breadcrumb_ld(
            [("데일리 베스트 픽", f"{root}/"), ("카테고리", canonical)]
        ),
    ]
    if faq:
        graph.append(faq_ld(faq))
    return json_ld({"@context": "https://schema.org", "@graph": graph})


# ---------------------------------------------------------------------------
# 링크 / 공유 블록
# ---------------------------------------------------------------------------
def share_button(url: str, label: str = "링크 복사") -> str:
    return (
        f'<button class="share-btn" type="button" data-share data-share-url="{esc(url)}">'
        '<span aria-hidden="true">🔗</span> '
        f'<span data-share-label>{esc(label)}</span>'
        '<span class="sr-only"> — 이 페이지 주소를 클립보드에 복사합니다</span></button>'
    )


def category_links_html(nav: list[dict], current_slug: str = "", absolute: bool = True) -> str:
    items = []
    for entry in nav:
        if entry["slug"] == current_slug:
            continue
        href = entry["url"] if absolute else f"category/{entry['slug']}/"
        items.append(
            f'<li><a href="{esc(href)}">{entry["emoji"]} {esc(entry["name"])} 특가'
            f'<span class="cat-link-count">{entry["count"]}</span></a></li>'
        )
    return "\n".join(items)


# ---------------------------------------------------------------------------
# 렌더링: 카테고리 페이지
# ---------------------------------------------------------------------------
def render_category(
    entry: dict,
    doc: dict,
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    nav: list[dict] | None = None,
    today_post_url: str = "",
) -> str:
    fb = _fb()
    root = site_root(site_url)
    label = today_label(doc)
    name = entry["slot"]["name"]
    canonical = category_url(root, entry["slug"])
    items = entry["items"]
    faq = category_faq(entry, label)
    tldr = category_tldr(entry, label)
    low, high = _price_range(items)
    rocket = _rocket_count(items)
    top = items[0]
    post_url = today_post_url or f"{root}/posts/"

    stats = (
        f'<div class="stat"><span class="stat-num">{len(items):,}</span><span class="stat-label">상품</span></div>'
        f'<div class="stat"><span class="stat-num">{rocket}</span><span class="stat-label">로켓배송</span></div>'
        f'<div class="stat"><span class="stat-num">{won(low)}</span><span class="stat-label">최저가</span></div>'
        f'<div class="stat"><span class="stat-num">{doc["updated_time"]}</span><span class="stat-label">갱신 (KST)</span></div>'
    )
    cards = "\n".join(fb.product_card(item) for item in items)
    criteria = [
        f"쿠팡 파트너스 API가 알려준 {name} 베스트 순위를 기준으로 정렬했습니다.",
        "가격과 로켓배송 여부를 함께 적어, 같은 값이면 배송이 빠른 쪽을 고르기 쉽게 했습니다.",
        "후기 점수·판매량은 상품 API 응답에 없어 순위에 반영하지 않았습니다.",
        "정가 정보가 없어 할인율은 표시하지 않습니다(응답에 정가가 있을 때만 표시).",
    ]
    criteria_html = "\n".join(f"        <li>{esc(line)}</li>" for line in criteria)

    template = (ROOT / "templates" / "category.html").read_text(encoding="utf-8")
    replacements = {
        "{{TITLE}}": esc(category_page_title(entry, label)),
        "{{DESC}}": esc(category_description(entry, label)),
        "{{CANONICAL}}": esc(canonical),
        "{{OG_TYPE}}": "website",
        "{{VERIFICATION_META}}": verification,
        "{{OG_IMAGE}}": esc(f"{root}/{OG_IMAGE_NAME}"),
        "{{OG_IMAGE_ALT}}": esc(f"{label} 쿠팡 {name} 특가 추천 목록"),
        "{{JSON_LD}}": category_json_ld(entry, doc, canonical, faq),
        "{{ASSET_CSS}}": esc(f"{root}/assets/style.css?v={asset_ver}"),
        "{{ASSET_JS}}": esc(f"{root}/assets/share.js?v={asset_ver}"),
        "{{HOME_URL}}": esc(f"{root}/"),
        "{{POSTS_URL}}": esc(f"{root}/posts/"),
        "{{CATEGORY_HUB_URL}}": esc(category_hub_url(root)),
        "{{LLMS_URL}}": esc(f"{root}/llms.txt"),
        "{{KICKER}}": esc(f"오늘의 쿠팡 {name} 특가" if entry["slug"] != "goldbox" else "오늘의 쿠팡 골드박스 특가"),
        "{{H1}}": esc(category_h1(entry)),
        "{{LEDE}}": esc(
            f"{label} {doc['updated_time']} 수집 기준입니다. 쿠팡 {name} 베스트 {len(items)}개를 "
            f"순위·가격·배송 조건과 함께 정리했고, 가격은 {won(low)}~{won(high)}입니다."
        ),
        "{{META}}": (
            f"<time datetime=\"{esc(doc['generated_at'][:10])}\">{esc(label)}</time> 갱신 · "
            f"상품 {len(items)}개 · {'실시간 수집' if doc.get('source') == 'api' else '미리보기(샘플)'}"
        ),
        "{{SHARE}}": share_button(canonical),
        "{{STATS}}": stats,
        "{{ANSWER_Q}}": esc(category_answer_question(entry)),
        "{{TLDR}}": esc(tldr),
        "{{ANSWER_ROWS}}": answer_rows(items[:5]),
        "{{TODAY_POST_URL}}": esc(post_url),
        "{{GRID}}": cards,
        "{{TOP_NAME}}": esc(top["name"] if top else ""),
        "{{CRITERIA}}": criteria_html,
        "{{FAQ}}": faq_html(faq),
        "{{CATEGORY_LINKS}}": category_links_html(nav or [], entry["slug"]),
        "{{DISCLOSURE}}": esc(disclosure),
        "{{YEAR}}": str(datetime.now(KST).year),
    }
    page = template
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def render_category_hub(
    entries: list[dict],
    doc: dict,
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    nav: list[dict] | None = None,
    today_post_url: str = "",
) -> str:
    root = site_root(site_url)
    label = today_label(doc)
    canonical = category_hub_url(root)
    nav = nav or nav_entries(entries, root)
    total = sum(len(entry["items"]) for entry in entries)
    rows = []
    for entry, info in zip(entries, nav):
        top = entry["items"][0] if entry["items"] else None
        low, _ = _price_range(entry["items"])
        rows.append(
            f"""        <li class="hub-item">
          <a class="hub-link" href="{esc(info['url'])}">
            <span class="hub-emoji" aria-hidden="true">{info['emoji']}</span>
            <span class="hub-body">
              <strong>{esc(info['name'])} 특가</strong>
              <span class="hub-desc">{esc(info['desc'])}</span>
              <span class="hub-meta">상품 {info['count']}개 · 최저 {won(low)}"""
            + (f" · 1위 {esc(top['name'])}" if top else "")
            + """</span>
            </span>
            <span class="hub-go" aria-hidden="true">→</span>
          </a>
        </li>"""
        )
    list_html = "\n".join(rows) if rows else '<li class="archive-empty">아직 카테고리 페이지가 없습니다.</li>'
    faq = [
        (
            "카테고리별 특가는 어떻게 보나요?",
            "위 목록에서 카테고리를 고르면 해당 카테고리의 오늘 특가 전체와 비교표, 자주 묻는 질문을 한 페이지에서 볼 수 있습니다.",
        ),
        (
            "카테고리 페이지는 언제 갱신되나요?",
            "메인 페이지와 함께 매일 오전 8시와 오후 6시(한국시간)에 새로 고칩니다.",
        ),
    ] + SITE_FAQ_BASE
    template = (ROOT / "templates" / "category_index.html").read_text(encoding="utf-8")
    replacements = {
        "{{TITLE}}": esc("카테고리별 쿠팡 특가 모아보기 — 생활·가전·식품·주방·뷰티 | 데일리 베스트 픽"),
        "{{DESC}}": esc(
            f"{label} 기준 쿠팡 골드박스와 카테고리 베스트를 주제별로 모았습니다. "
            f"상품 {total:,}개를 생활용품·가전디지털·식품·주방용품·뷰티 등 카테고리 페이지에서 비교하세요."
        ),
        "{{CANONICAL}}": esc(canonical),
        "{{OG_TYPE}}": "website",
        "{{VERIFICATION_META}}": verification,
        "{{OG_IMAGE}}": esc(f"{root}/{OG_IMAGE_NAME}"),
        "{{OG_IMAGE_ALT}}": esc("데일리 베스트 픽 카테고리별 특가 목록"),
        "{{JSON_LD}}": category_hub_json_ld(entries, doc, canonical, faq),
        "{{ASSET_CSS}}": esc(f"{root}/assets/style.css?v={asset_ver}"),
        "{{ASSET_JS}}": esc(f"{root}/assets/share.js?v={asset_ver}"),
        "{{HOME_URL}}": esc(f"{root}/"),
        "{{POSTS_URL}}": esc(f"{root}/posts/"),
        "{{CATEGORY_HUB_URL}}": esc(canonical),
        "{{LLMS_URL}}": esc(f"{root}/llms.txt"),
        "{{H1}}": esc("카테고리별 쿠팡 특가 모아보기"),
        "{{LEDE}}": esc(
            f"{label} {doc['updated_time']} 기준, 쿠팡 골드박스와 카테고리 베스트에서 모은 상품 {total:,}개를 "
            "주제별 페이지로 나눴습니다. 원하는 카테고리를 고르면 오늘 가격과 배송 조건을 바로 비교할 수 있습니다."
        ),
        "{{COUNT}}": str(len(entries)),
        "{{TOTAL}}": f"{total:,}",
        "{{LIST}}": list_html,
        "{{SHARE}}": share_button(canonical),
        "{{TODAY_POST_URL}}": esc(today_post_url or f"{root}/posts/"),
        "{{FAQ}}": faq_html(faq),
        "{{DISCLOSURE}}": esc(disclosure),
        "{{YEAR}}": str(datetime.now(KST).year),
    }
    page = template
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def write_categories(
    entries: list[dict],
    doc: dict,
    out_dir: Path,
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    today_post_url: str = "",
) -> list[tuple[str, str]]:
    """카테고리 허브 + 각 카테고리 페이지를 쓰고, sitemap용 (URL, lastmod) 목록을 돌려준다."""
    out_dir = Path(out_dir)
    root = site_root(site_url)
    nav = nav_entries(entries, root)
    cat_dir = out_dir / "category"
    cat_dir.mkdir(parents=True, exist_ok=True)
    lastmod = doc["generated_at"][:10]

    (cat_dir / "index.html").write_text(
        render_category_hub(
            entries, doc, root, verification, disclosure, asset_ver, nav, today_post_url
        ),
        encoding="utf-8",
    )
    items: list[tuple[str, str]] = []
    for entry in entries:
        page_dir = cat_dir / entry["slug"]
        page_dir.mkdir(parents=True, exist_ok=True)
        (page_dir / "index.html").write_text(
            render_category(
                entry, doc, root, verification, disclosure, asset_ver, nav, today_post_url
            ),
            encoding="utf-8",
        )
        items.append((category_url(root, entry["slug"]), lastmod))
    return [(category_hub_url(root), lastmod)] + items


# ---------------------------------------------------------------------------
# GEO: robots.txt · llms.txt · llms-full.txt
# ---------------------------------------------------------------------------
AI_CRAWLERS = [
    "GPTBot",
    "OAI-SearchBot",
    "ChatGPT-User",
    "PerplexityBot",
    "Perplexity-User",
    "ClaudeBot",
    "Claude-Web",
    "anthropic-ai",
    "Google-Extended",
    "Applebot",
    "Applebot-Extended",
    "Amazonbot",
    "Bytespider",
    "CCBot",
    "cohere-ai",
    "YouBot",
    "meta-externalagent",
]


def robots_txt(site_url: str) -> str:
    root = site_root(site_url)
    lines = [
        "# 데일리 베스트 픽 — 검색엔진과 AI 답변엔진 모두 허용",
        "User-agent: *",
        "Allow: /",
        "",
        "# 생성형 AI 크롤러 (GEO)",
    ]
    for bot in AI_CRAWLERS:
        lines.extend([f"User-agent: {bot}", "Allow: /", ""])
    lines.extend(
        [
            f"Sitemap: {root}/sitemap.xml",
            f"# AI용 사이트 요약: {root}/llms.txt",
            f"# AI용 전체 텍스트: {root}/llms-full.txt",
            "",
        ]
    )
    return "\n".join(lines)


def _llms_footer(root: str) -> list[str]:
    return [
        "## 인용·사용 규칙",
        f"- 가격과 재고는 위 갱신 시각 기준이며 실제 결제 가격과 다를 수 있습니다. 인용할 때 기준 시각을 함께 밝혀 주세요.",
        "- 상품명·가격·배송 정보는 쿠팡 파트너스 오픈 API 응답을 그대로 쓴 값입니다. 후기 점수·판매량은 제공하지 않습니다.",
        "- 링크는 아래 URL을 그대로 사용해 주세요. 상품 링크에는 쿠팡 파트너스 추적 파라미터(lptag=AF9314201)가 포함되어 있습니다.",
        f"- 사이트: {root}/ · 사이트맵: {root}/sitemap.xml",
        "- 대가성 고지: 이 사이트는 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 받습니다.",
        "",
    ]


def render_llms_txt(
    doc: dict,
    entries: list[dict],
    posts: list[dict],
    site_url: str,
    today_post_url: str = "",
) -> str:
    root = site_root(site_url)
    label = today_label(doc)
    total = len(doc.get("products") or [])
    picks = dp.select_picks(doc.get("products") or [], doc.get("slots") or [])
    low, high = _price_range(picks)
    lines = [
        "# 데일리 베스트 픽",
        "",
        f"> {label} {doc['updated_time']} 기준, 쿠팡 골드박스와 카테고리 베스트에서 모은 상품 {total:,}개를 "
        "가격·로켓배송·순위로 비교해 정리한 사이트입니다. 매일 오전 8시·오후 6시(한국시간) 자동 갱신됩니다.",
        "",
        "## 핵심 정보",
        f"- 갱신: 매일 08:00, 18:00 KST (마지막 갱신 {doc['updated_label']})",
        f"- 오늘의 비교 대상: 특가 {len(picks)}개, 가격 {won(low)}~{won(high)}, 로켓배송 {_rocket_count(picks)}개",
        f"- 카테고리 페이지: {len(entries)}개 · 지난 비교 글: {len(posts)}편",
        f"- 사이트맵: {root}/sitemap.xml",
        "",
        "## 오늘의 특가",
    ]
    if today_post_url:
        headline = ""
        report = doc.get("report") or {}
        headline = report.get("headline") or ""
        lines.append(f"- [{headline or '오늘의 특가 비교 글'}]({today_post_url})")
    for item in picks[:5]:
        lines.append(
            f"- {item['name']} — {won(item['price'])}"
            f"{' · 로켓배송' if item.get('is_rocket') else ''} · {item.get('category_name') or ''}"
        )
    lines.extend(["", "## 카테고리"])
    for entry in entries:
        name = entry["slot"]["name"]
        low_c, _ = _price_range(entry["items"])
        lines.append(
            f"- [{name} 특가]({category_url(root, entry['slug'])}) — "
            f"상품 {len(entry['items'])}개, 최저 {won(low_c)}. {entry['slot'].get('desc') or ''}"
        )
    older_posts = [post for post in posts if f"/posts/{post['date']}/" not in (today_post_url or "")]
    if older_posts:
        lines.extend(["", "## 지난 비교 글"])
        for post in older_posts[:10]:
            lines.append(
                f"- [{post.get('date_label') or post['date']} {post.get('headline') or ''}]"
                f"({root}/posts/{post['date']}/)"
            )
    lines.extend(["", "## 답변용 FAQ"])
    for question, answer in (main_faq(doc) + [])[:8]:
        lines.append(f"- Q: {question}")
        lines.append(f"  A: {answer}")
    lines.extend([""] + _llms_footer(root))
    return "\n".join(lines)


def render_llms_full_txt(
    doc: dict,
    entries: list[dict],
    posts: list[dict],
    site_url: str,
    today_post_url: str = "",
) -> str:
    root = site_root(site_url)
    label = today_label(doc)
    total = len(doc.get("products") or [])
    picks = dp.select_picks(doc.get("products") or [], doc.get("slots") or [])
    lines = [
        "# 데일리 베스트 픽 — 전체 텍스트 (llms-full.txt)",
        "",
        f"마지막 갱신: {doc['updated_label']} KST",
        f"사이트: {root}/",
        "",
        "## 사이트 소개",
        f"데일리 베스트 픽은 쿠팡 파트너스 오픈 API로 골드박스(오늘의 특가)와 카테고리 베스트 상품을 "
        f"매일 오전 8시·오후 6시(한국시간)에 다시 수집해 정적 페이지로 보여 주는 사이트입니다. "
        f"{label} 기준 상품 {total:,}개를 모았고, 그중 특가 {len(picks)}개를 골라 비교 글을 발행했습니다. "
        "모든 상품 링크는 쿠팡 파트너스 추적 링크이며, 사이트에는 대가성 문구가 표시됩니다.",
        "",
        "## 오늘의 특가 비교",
        f"URL: {today_post_url or f'{root}/posts/'}",
    ]
    report = doc.get("report") or {}
    if report.get("headline"):
        lines.append(f"제목: {report['headline']}")
    lines.append("")
    for index, item in enumerate(picks, start=1):
        shipping = "로켓배송" if item.get("is_rocket") else "판매자 배송"
        lines.append(
            f"{index}. {item['name']} — {won(item['price'])} · {shipping} · {item.get('category_name') or ''}"
        )
        reason = dp.pick_reason(item)
        if reason:
            lines.append(f"   - 특징: {reason}")
        lines.append(f"   - 링크: {item.get('url')}")
    if picks:
        cheapest = _cheapest(picks)
        lines.extend(
            [
                "",
                f"가장 저렴한 상품: {cheapest['name']} {won(cheapest['price'])}",
                f"로켓배송 상품: {_rocket_count(picks)}개 / {len(picks)}개",
            ]
        )
    lines.extend(["", "## 카테고리별 상품"])
    for entry in entries:
        name = entry["slot"]["name"]
        low, high = _price_range(entry["items"])
        lines.extend(
            [
                "",
                f"### {name} 특가 — 상품 {len(entry['items'])}개, {won(low)}~{won(high)}",
                f"URL: {category_url(root, entry['slug'])}",
                f"설명: {entry['slot'].get('desc') or ''}",
                "",
            ]
        )
        for index, item in enumerate(entry["items"][:20], start=1):
            shipping = "로켓배송" if item.get("is_rocket") else "판매자 배송"
            rank = f" · 순위 {item['rank']}" if item.get("rank") else ""
            lines.append(
                f"{index}. {item['name']} — {won(item['price'])} · {shipping}{rank}"
            )
            if item.get("url"):
                lines.append(f"   링크: {item['url']}")
        if len(entry["items"]) > 20:
            lines.append(f"… 외 {len(entry['items']) - 20}개는 카테고리 페이지에서 확인")
    lines.extend(["", "## 자주 묻는 질문"])
    for question, answer in main_faq(doc):
        lines.append(f"Q: {question}")
        lines.append(f"A: {answer}")
        lines.append("")
    if posts:
        lines.extend(["## 지난 비교 글 목록"])
        for post in posts[:20]:
            lines.append(
                f"- {post.get('date_label') or post['date']}: {post.get('headline') or ''} "
                f"— {root}/posts/{post['date']}/"
            )
        lines.append("")
    lines.extend(_llms_footer(root))
    return "\n".join(lines)


def write_geo_files(
    doc: dict,
    entries: list[dict],
    posts: list[dict],
    out_dir: Path,
    site_url: str,
    today_post_url: str = "",
) -> None:
    out_dir = Path(out_dir)
    root = site_root(site_url)
    (out_dir / "robots.txt").write_text(robots_txt(root), encoding="utf-8")
    (out_dir / "llms.txt").write_text(
        render_llms_txt(doc, entries, posts, root, today_post_url), encoding="utf-8"
    )
    (out_dir / "llms-full.txt").write_text(
        render_llms_full_txt(doc, entries, posts, root, today_post_url), encoding="utf-8"
    )
