#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daily-best-pick — 날짜별 '오늘의 특가 비교' 글 생성기.

`fetch_and_build.py`가 모은 상품(골드박스 + 카테고리 베스트)에서 오늘 비교해 볼 만한
특가 5~8개를 골라, 날짜별 SEO 가이드 페이지(`/posts/YYYY-MM-DD/`)를 만든다.

- 날짜별 원본은 `data/posts/YYYY-MM-DD.json`에 쌓고, 빌드할 때마다 전 날짜 페이지를
  다시 그려 아카이브(`/posts/`)와 `sitemap.xml`에 모두 반영한다.
- 상품 API 응답에 있는 사실(가격·로켓배송·무료배송·카테고리·베스트 순위·골드박스 여부)만
  문장으로 쓴다. 후기 점수·판매량·할인율처럼 응답에 없는 값은 만들지 않는다.
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KST = timezone(timedelta(hours=9))

MAX_PICKS = 8
MIN_PICKS = 5
GOLDBOX_LIMIT = 3

WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]


# ---------------------------------------------------------------------------
# 공통 포맷
# ---------------------------------------------------------------------------
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def won(amount) -> str:
    if not amount:
        return "가격 확인"
    return f"{int(amount):,}원"


def json_ld(payload) -> str:
    """<script> 안에 넣어도 깨지지 않는 JSON-LD 문자열."""
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def verification_meta(google: str = "", naver: str = "") -> str:
    """검색엔진 소유 확인 메타 태그. 값이 없으면 빈 문자열(자리만 비워 둔다)."""
    lines = []
    if google:
        lines.append(f'<meta name="google-site-verification" content="{esc(google)}">')
    if naver:
        lines.append(f'<meta name="naver-site-verification" content="{esc(naver)}">')
    return "\n".join(lines)


def load_verification(root: Path | None = None, env=None) -> str:
    """환경변수 → `data/site_config.json` 순서로 검색엔진 인증 값을 읽는다."""
    root = root or ROOT
    env = os.environ if env is None else env
    config: dict = {}
    path = root / "data" / "site_config.json"
    if path.exists():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            config = {}
    google = (env.get("GOOGLE_SITE_VERIFICATION") or config.get("google_site_verification") or "").strip()
    naver = (env.get("NAVER_SITE_VERIFICATION") or config.get("naver_site_verification") or "").strip()
    return verification_meta(google, naver)


def parse_date(date: str) -> datetime:
    return datetime.strptime(date, "%Y-%m-%d")


def date_label(date: str) -> str:
    moment = parse_date(date)
    return f"{moment.year}년 {moment.month}월 {moment.day}일 ({WEEKDAYS[moment.weekday()]})"


def short_date(date: str) -> str:
    moment = parse_date(date)
    return f"{moment.month}월 {moment.day}일"


# ---------------------------------------------------------------------------
# 상품 고르기 / 문장 만들기
# ---------------------------------------------------------------------------
def price_tier(price) -> str:
    price = price or 0
    if not price:
        return ""
    if price < 5000:
        return "5천 원 이하 초저가"
    if price < 10000:
        return "1만 원 이하"
    if price < 20000:
        return "1만 원대"
    if price < 30000:
        return "2만 원대"
    if price < 50000:
        return "3만~5만 원대"
    if price < 100000:
        return "5만~10만 원대"
    return "10만 원 이상"


def pick_reason(item: dict) -> str:
    """응답에 있는 사실만으로 만든 한 줄 소개."""
    bits: list[str] = []
    if item.get("is_goldbox"):
        bits.append("오늘의 골드박스 특가")
    else:
        category = item.get("category_name") or "베스트"
        rank = item.get("rank")
        if rank and rank <= 5:
            bits.append(f"{category} 베스트 {rank}위")
        elif rank:
            bits.append(f"{category} 인기 {rank}위")
        else:
            bits.append(f"{category} 인기 상품")
    tier = price_tier(item.get("price"))
    if tier:
        bits.append(tier)
    if item.get("is_rocket"):
        bits.append("로켓배송")
    return " · ".join(bits)


def pick_checks(item: dict) -> list[str]:
    """구매 전 확인할 점 — 상품 상태에 따라 달라지는 항목만."""
    checks: list[str] = []
    if item.get("is_goldbox"):
        checks.append("골드박스 특가는 수량·기간이 한정될 수 있어 재고와 마감 시간을 확인하세요.")
    if item.get("is_rocket"):
        checks.append("로켓배송 상품입니다. 상품 페이지에서 도착 예정일을 확인하세요.")
    else:
        checks.append("판매자 배송 상품입니다. 배송비와 도착 예정일을 확인하세요.")
    if item.get("is_free_shipping"):
        checks.append("무료배송 표기 상품입니다. 결제 단계에서 배송비를 한 번 더 확인하세요.")
    if (item.get("price") or 0) >= 30000:
        checks.append("3만 원 이상 상품이라 옵션·구성품·보증 조건을 함께 비교해 보세요.")
    return checks[:3]


def _ordered(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda p: (p.get("rank") or 999, p.get("price") or 0))


def select_picks(
    products: list[dict],
    slots: list[dict] | None = None,
    max_picks: int = MAX_PICKS,
    min_picks: int = MIN_PICKS,
) -> list[dict]:
    """오늘의 비교 글에 실을 상품 5~8개를 고른다.

    1) 골드박스(오늘의 특가) 상위 3개
    2) 카테고리 베스트 슬롯마다 1개(순위 상위)
    3) 모자라면 카테고리를 돌아가며 8개까지 채운다.
    """
    usable = [p for p in products if p.get("price") or p.get("name")]
    if not usable:
        return []

    chosen: list[dict] = []
    seen: set[str] = set()

    def take(item: dict | None) -> bool:
        if not item or len(chosen) >= max_picks:
            return False
        key = str(item.get("id"))
        if key in seen:
            return False
        seen.add(key)
        chosen.append(item)
        return True

    goldbox = _ordered([p for p in usable if p.get("is_goldbox")])
    for item in goldbox[:GOLDBOX_LIMIT]:
        take(item)

    slot_ids: list[str] = []
    for slot in slots or []:
        slot_id = slot.get("id")
        if not slot_id or slot_id == "goldbox" or slot_id in slot_ids:
            continue
        slot_ids.append(slot_id)
        take(next(iter(_ordered([p for p in usable if p.get("category_id") == slot_id])), None))

    # 카테고리별 대기열을 만들어 돌아가며 채운다(한 카테고리가 목록을 독점하지 않게).
    remaining = [p for p in usable if str(p.get("id")) not in seen]
    extra_ids = sorted({p.get("category_id") for p in remaining} - set(slot_ids), key=str)
    buckets: list[list[dict]] = []
    for category_id in slot_ids + extra_ids:
        bucket = _ordered([p for p in remaining if p.get("category_id") == category_id])
        if bucket:
            buckets.append(bucket)
    while len(chosen) < max_picks and any(buckets):
        for bucket in buckets:
            if len(chosen) >= max_picks:
                break
            if bucket:
                take(bucket.pop(0))

    # 최소 개수도 못 채우면(카테고리 정보가 거의 없을 때) 남은 상품으로 채운다.
    for item in _ordered([p for p in usable if str(p.get("id")) not in seen]):
        if len(chosen) >= min_picks:
            break
        take(item)

    return chosen[:max_picks]


def enrich_pick(item: dict) -> dict:
    """저장·렌더에 필요한 필드만 남기고 설명 문장을 붙인다."""
    return {
        "id": str(item.get("id")),
        "name": item.get("name") or "",
        "price": int(item.get("price") or 0),
        "original_price": item.get("original_price"),
        "image": item.get("image") or "",
        "url": item.get("url") or "",
        "is_rocket": bool(item.get("is_rocket")),
        "is_free_shipping": bool(item.get("is_free_shipping")),
        "is_goldbox": bool(item.get("is_goldbox")),
        "is_affiliate": bool(item.get("is_affiliate")),
        "category_name": item.get("category_name") or item.get("api_category") or "",
        "rank": item.get("rank"),
        "reason": pick_reason(item),
        "checks": pick_checks(item),
    }


# ---------------------------------------------------------------------------
# 글 데이터
# ---------------------------------------------------------------------------
def make_post(
    date: str,
    picks: list[dict],
    site_url: str,
    source: str = "api",
    generated_at: str | None = None,
    total_products: int = 0,
) -> dict:
    now = datetime.now(KST)
    generated = generated_at or now.isoformat(timespec="seconds")
    enriched = [enrich_pick(item) for item in picks]
    count = len(enriched)

    categories: list[str] = []
    for item in enriched:
        name = item.get("category_name")
        if name and name not in categories:
            categories.append(name)

    prices = [item["price"] for item in enriched if item.get("price")]
    rocket_count = len([item for item in enriched if item.get("is_rocket")])
    has_goldbox = any(item.get("is_goldbox") for item in enriched)
    non_goldbox = [name for name in categories if name != "골드박스"]
    headline_categories = (non_goldbox or categories)[:3]
    categories_text = "·".join(headline_categories) if headline_categories else "카테고리 베스트"
    if len(non_goldbox or categories) > 3:
        categories_text += " 등"
    best_source = f"쿠팡 골드박스와 {categories_text} 베스트" if has_goldbox else f"{categories_text} 베스트"

    label = short_date(date)
    headline = f"{label}, 오늘 사면 좋은 특가 {count}선"
    title = f"{label} 쿠팡 특가 비교 — {categories_text} 가성비 TOP {count} | 데일리 베스트 픽"
    description = (
        f"{date_label(date)} 기준 {best_source}에서 고른 특가 {count}개를 "
        "가격·로켓배송·카테고리별로 비교했습니다. 상품별 가성비 체크포인트와 쿠팡 링크를 한 페이지에 정리했습니다."
    )
    if total_products:
        lede = (
            f"쿠팡 파트너스 오픈 API로 수집한 상품 {total_products:,}개 가운데, "
            f"{best_source} 상위 상품을 골라 {count}개를 추렸습니다. 가격과 배송 조건은 수집 시점 기준이며, "
            "아래 비교표에서 한눈에 확인할 수 있습니다."
        )
    else:
        lede = (
            f"{best_source} 상위 상품 가운데 {count}개를 골라 비교했습니다. "
            "가격과 배송 조건은 수집 시점 기준이며, 아래 비교표에서 한눈에 확인할 수 있습니다."
        )

    return {
        "date": date,
        "date_label": date_label(date),
        "generated_at": generated,
        "updated_label": datetime.fromisoformat(generated).astimezone(KST).strftime("%Y년 %m월 %d일 %H:%M"),
        "source": source,
        "site_url": site_url.rstrip("/"),
        "title": title,
        "description": description,
        "headline": headline,
        "lede": lede,
        "categories": categories,
        "criteria": [
            "골드박스(오늘의 특가)에 오른 상품을 먼저 봤습니다.",
            "카테고리 베스트는 순위가 높은 상품을 하나씩 골라 담았습니다.",
            "가격대와 로켓배송 여부를 함께 적어, 같은 값이면 배송이 빠른 쪽을 고르기 쉽게 했습니다.",
            "후기 점수·판매량은 상품 API 응답에 없어 순위에 반영하지 않았습니다.",
        ],
        "picks": enriched,
        "total_products": int(total_products or 0),
        "stats": {
            "count": count,
            "categories": len(categories),
            "rocket": rocket_count,
            "min_price": min(prices) if prices else 0,
            "max_price": max(prices) if prices else 0,
            "total_price": sum(prices),
        },
    }


def post_url(site_url: str, date: str) -> str:
    return f"{site_url.rstrip('/')}/posts/{date}/"


def save_post(post: dict, posts_dir: Path) -> Path:
    posts_dir = Path(posts_dir)
    posts_dir.mkdir(parents=True, exist_ok=True)
    path = posts_dir / f"{post['date']}.json"
    path.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_posts(posts_dir: Path) -> list[dict]:
    posts_dir = Path(posts_dir)
    if not posts_dir.exists():
        return []
    posts: list[dict] = []
    for path in posts_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(data, dict) or not data.get("date") or not data.get("picks"):
            continue
        posts.append(data)
    posts.sort(key=lambda post: post["date"], reverse=True)
    return posts


def report_summary(post: dict, total_posts: int) -> dict:
    """메인 페이지 상단 카드에 쓸 요약."""
    picks = post.get("picks") or []
    return {
        "date": post["date"],
        "date_label": post.get("date_label") or date_label(post["date"]),
        "headline": post.get("headline") or "",
        "count": len(picks),
        "url": f"posts/{post['date']}/",
        "items": [
            {"name": item.get("name", ""), "price": won(item.get("price"))}
            for item in picks[:3]
        ],
        "total_posts": total_posts,
    }


# ---------------------------------------------------------------------------
# 페이지 렌더링
# ---------------------------------------------------------------------------
def _pick_badges(item: dict) -> str:
    """카드 배지 — 절대 위치(.badge) 대신 글 안에서 흐르는 태그 모양으로."""
    badges = []
    if item.get("is_goldbox"):
        badges.append('<span class="tag tag-gold">골드박스</span>')
    elif item.get("rank") and item["rank"] <= 3:
        badges.append(f'<span class="tag">BEST {item["rank"]}</span>')
    return "".join(badges)


def _pick_tags(item: dict) -> str:
    tags = []
    if item.get("is_rocket"):
        tags.append('<span class="tag tag-rocket">🚀 로켓배송</span>')
    if item.get("is_free_shipping"):
        tags.append('<span class="tag">무료배송</span>')
    if item.get("category_name") and item.get("category_name") != "골드박스":
        tags.append(f'<span class="tag">{esc(item["category_name"])}</span>')
    return "".join(tags)


def _affiliate_rel(item: dict) -> str:
    return ' rel="nofollow sponsored noopener"' if item.get("is_affiliate") else ' rel="noopener"'


def render_table_rows(picks: list[dict]) -> str:
    rows = []
    for index, item in enumerate(picks, start=1):
        rel = _affiliate_rel(item)
        url = esc(item.get("url"))
        name = esc(item.get("name"))
        shipping = "🚀 로켓배송" if item.get("is_rocket") else "판매자 배송"
        rows.append(
            f"""          <tr>
            <th scope="row">{index}</th>
            <td class="cmp-name"><a href="{url}"{rel} target="_blank">{name}</a></td>
            <td class="cmp-price">{won(item.get("price"))}</td>
            <td>{shipping}</td>
            <td>{esc(item.get("category_name") or "-")}</td>
            <td class="cmp-point">{esc(item.get("reason"))}</td>
            <td><a class="cta cta-sm" href="{url}"{rel} target="_blank">가격 보기</a></td>
          </tr>"""
        )
    return "\n".join(rows)


def render_pick_cards(picks: list[dict]) -> str:
    blocks = []
    for index, item in enumerate(picks, start=1):
        rel = _affiliate_rel(item)
        url = esc(item.get("url"))
        name = esc(item.get("name"))
        if item.get("image"):
            media = (
                f'<span class="pick-media"><img src="{esc(item["image"])}" alt="{name}" '
                'loading="lazy" decoding="async" width="120" height="120"></span>'
            )
        else:
            media = '<span class="pick-media pick-media-empty" aria-hidden="true">🛍️</span>'
        checks = "\n".join(f"              <li>{esc(check)}</li>" for check in item.get("checks") or [])
        blocks.append(
            f"""        <article class="pick" id="pick-{index}">
          {media}
          <div class="pick-body">
            <p class="pick-no">{index}번째 픽 {_pick_badges(item)}</p>
            <h3><a href="{url}"{rel} target="_blank">{name}</a></h3>
            <div class="card-tags">{_pick_tags(item)}</div>
            <p class="pick-price">{won(item.get("price"))} <span class="pick-reason">{esc(item.get("reason"))}</span></p>
            <ul class="pick-checks">
{checks}
            </ul>
            <a class="cta" href="{url}"{rel} target="_blank">쿠팡에서 가격 확인하기</a>
          </div>
        </article>"""
        )
    return "\n".join(blocks)


def render_post_stats(post: dict) -> str:
    stats = post.get("stats") or {}
    rows = [
        (f"{stats.get('count', len(post.get('picks') or []))}개", "비교한 특가"),
        (f"{stats.get('categories', len(post.get('categories') or []))}개", "카테고리"),
        (f"{stats.get('rocket', 0)}개", "로켓배송"),
    ]
    if stats.get("min_price") and stats.get("max_price"):
        rows.append((f"{won(stats['min_price'])}~{won(stats['max_price'])}", "가격 범위"))
    return "".join(
        f'<div class="stat"><span class="stat-num">{value}</span><span class="stat-label">{label}</span></div>'
        for value, label in rows
    )


def _post_nav(posts: list[dict], post: dict, site_url: str) -> tuple[str, str]:
    """최신순 목록에서 바로 앞(최신)·뒤(과거) 글 링크."""
    dates = [item["date"] for item in posts]
    if post["date"] not in dates:
        return "", ""
    index = dates.index(post["date"])
    newer = posts[index - 1] if index > 0 else None
    older = posts[index + 1] if index + 1 < len(posts) else None
    prev_html = (
        f'<a class="post-nav-link" href="{esc(post_url(site_url, newer["date"]))}">'
        f'<span>← 다음 날 비교 글</span><strong>{esc(newer.get("headline") or newer["date"])}</strong></a>'
        if newer
        else '<span class="post-nav-link is-empty"></span>'
    )
    next_html = (
        f'<a class="post-nav-link" href="{esc(post_url(site_url, older["date"]))}">'
        f'<span>이전 비교 글 →</span><strong>{esc(older.get("headline") or older["date"])}</strong></a>'
        if older
        else '<span class="post-nav-link is-empty"></span>'
    )
    return prev_html, next_html


def post_tldr(post: dict) -> str:
    """글 상단 AEO 요약 — 2~3문장, 응답에 있는 값만."""
    picks = post.get("picks") or []
    stats = post.get("stats") or {}
    label = short_date(post["date"])
    prices = [item["price"] for item in picks if item.get("price")]
    rocket = len([item for item in picks if item.get("is_rocket")])
    parts = [f"{label} 기준 쿠팡 골드박스와 카테고리 베스트에서 특가 {len(picks)}개를 골랐습니다."]
    if prices:
        low, high = min(prices), max(prices)
        parts.append(f"가격은 {won(low)}~{won(high)}, 로켓배송은 {rocket}개입니다.")
    cheapest = min(picks, key=lambda p: p.get("price") or 10**12) if picks else None
    if cheapest and cheapest.get("price"):
        parts.append(f"가장 저렴한 상품은 ‘{cheapest.get('name')}’ {won(cheapest['price'])}입니다.")
    return " ".join(parts)


def post_answer_question(post: dict) -> str:
    return f"{short_date(post['date'])} 쿠팡 특가, 무엇을 사면 좋을까요?"


def post_json_ld(post: dict, site_url: str, faq: list[tuple[str, str]] | None = None) -> str:
    url = post_url(site_url, post["date"])
    og_image = f"{site_url.rstrip('/')}/assets/og.png"
    items = []
    for index, item in enumerate(post.get("picks") or [], start=1):
        product = {
            "@type": "Product",
            "name": item.get("name"),
            "url": item.get("url") or url,
        }
        if item.get("image"):
            product["image"] = item["image"]
        if item.get("category_name"):
            product["category"] = item["category_name"]
        if item.get("price"):
            product["offers"] = {
                "@type": "Offer",
                "price": item["price"],
                "priceCurrency": "KRW",
                "url": item.get("url") or url,
                "availability": "https://schema.org/InStock",
            }
        items.append({"@type": "ListItem", "position": index, "item": product})

    graph = [
        {
            "@type": "Article",
            "headline": post.get("title"),
            "description": post.get("description"),
            "datePublished": post.get("generated_at", "")[:10],
            "dateModified": post.get("generated_at"),
            "inLanguage": "ko",
            "mainEntityOfPage": {"@type": "WebPage", "@id": url},
            "author": {"@type": "Organization", "name": "데일리 베스트 픽"},
            "publisher": {"@type": "Organization", "name": "데일리 베스트 픽"},
            "isPartOf": {"@type": "WebSite", "name": "데일리 베스트 픽", "url": f"{site_url.rstrip('/')}/"},
            "image": og_image,
        },
        {
            "@type": "ItemList",
            "name": post.get("headline"),
            "numberOfItems": len(items),
            "itemListOrder": "https://schema.org/ItemListOrderAscending",
            "itemListElement": items,
        },
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "데일리 베스트 픽", "item": f"{site_url.rstrip('/')}/"},
                {"@type": "ListItem", "position": 2, "name": "특가 비교 글", "item": f"{site_url.rstrip('/')}/posts/"},
                {"@type": "ListItem", "position": 3, "name": post.get("headline"), "item": url},
            ],
        },
    ]
    if faq:
        graph.append(
            {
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
        )
    return json_ld({"@context": "https://schema.org", "@graph": graph})


def render_post(
    post: dict,
    posts: list[dict],
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    categories: list[dict] | None = None,
) -> str:
    import seo_pages as sp  # seo_pages가 이 모듈을 쓰므로 지연 import

    template = (ROOT / "templates" / "post.html").read_text(encoding="utf-8")
    site_root = site_url.rstrip("/")
    canonical = post_url(site_root, post["date"])
    picks = post.get("picks") or []
    total_products = post.get("total_products") or 0
    prev_html, next_html = _post_nav(posts, post, site_root)
    faq = sp.post_faq(post)
    category_hub = f"{site_root}/category/"
    llms_url = f"{site_root}/llms.txt"

    replacements = {
        "{{TITLE}}": esc(post.get("title")),
        "{{DESC}}": esc(post.get("description")),
        "{{CANONICAL}}": esc(canonical),
        "{{VERIFICATION_META}}": verification,
        "{{OG_IMAGE}}": esc(f"{site_root}/assets/og.png"),
        "{{PUBLISHED}}": esc(post.get("generated_at", "")),
        "{{MODIFIED}}": esc(post.get("generated_at", "")),
        "{{JSON_LD}}": post_json_ld(post, site_root, faq),
        "{{ASSET_CSS}}": esc(f"{site_root}/assets/style.css?v={asset_ver}"),
        "{{ASSET_JS}}": esc(f"{site_root}/assets/share.js?v={asset_ver}"),
        "{{HOME_URL}}": esc(f"{site_root}/"),
        "{{POSTS_URL}}": esc(f"{site_root}/posts/"),
        "{{CATEGORY_HUB_URL}}": esc(category_hub),
        "{{LLMS_URL}}": esc(llms_url),
        "{{SHARE}}": sp.share_button(canonical),
        "{{ANSWER_Q}}": esc(post_answer_question(post)),
        "{{TLDR}}": esc(post_tldr(post)),
        "{{FAQ}}": sp.faq_html(faq),
        "{{CATEGORY_LINKS}}": sp.category_links_html(categories or [], ""),
        "{{DATE_LABEL}}": esc(post.get("date_label")),
        "{{DATE}}": esc(post.get("date")),
        "{{KICKER}}": esc(f"오늘의 특가 비교 · {short_date(post['date'])}"),
        "{{H1}}": esc(post.get("headline")),
        "{{LEDE}}": esc(post.get("lede")),
        "{{UPDATED}}": esc(post.get("updated_label")),
        "{{COUNT}}": str(len(picks)),
        "{{SOURCE_LABEL}}": "실시간 수집" if post.get("source") == "api" else "미리보기(샘플)",
        "{{STATS}}": render_post_stats(post),
        "{{TOTAL_SUFFIX}}": f" ({total_products:,}개 상품)" if total_products else "",
        "{{TABLE_ROWS}}": render_table_rows(picks),
        "{{PICKS}}": render_pick_cards(picks),
        "{{CRITERIA}}": "\n".join(f"            <li>{esc(line)}</li>" for line in post.get("criteria") or []),
        "{{PREV_LINK}}": prev_html,
        "{{NEXT_LINK}}": next_html,
        "{{DISCLOSURE}}": esc(disclosure),
        "{{YEAR}}": str(datetime.now(KST).year),
    }
    page = template
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def render_archive(
    posts: list[dict],
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    categories: list[dict] | None = None,
) -> str:
    import seo_pages as sp

    template = (ROOT / "templates" / "archive.html").read_text(encoding="utf-8")
    site_root = site_url.rstrip("/")
    canonical = f"{site_root}/posts/"
    items = []
    for post in posts:
        picks = post.get("picks") or []
        top = picks[:3]
        top_html = "".join(
            f'<li><span>{esc(item.get("name"))}</span><em>{won(item.get("price"))}</em></li>' for item in top
        )
        items.append(
            f"""        <li class="archive-item">
          <a class="archive-link" href="{esc(post_url(site_root, post["date"]))}">
            <span class="archive-date">{esc(post.get("date_label") or post["date"])}</span>
            <strong>{esc(post.get("headline") or post["date"])}</strong>
            <span class="archive-meta">특가 {len(picks)}개 · {esc(", ".join(post.get("categories") or []))}</span>
          </a>
          <ul class="archive-top">{top_html}</ul>
        </li>"""
        )
    list_html = "\n".join(items) if items else '<li class="archive-empty">아직 생성된 비교 글이 없습니다.</li>'
    latest = posts[0]["date"] if posts else ""
    json_ld_block = json_ld(
        {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "CollectionPage",
                    "name": "오늘의 특가 비교 글 모음",
                    "description": "매일 아침·저녁 갱신되는 쿠팡 특가 비교 가이드 모음",
                    "url": canonical,
                    "inLanguage": "ko",
                    "dateModified": latest or None,
                    "mainEntity": {
                        "@type": "ItemList",
                        "numberOfItems": len(posts),
                        "itemListElement": [
                            {
                                "@type": "ListItem",
                                "position": index,
                                "name": post.get("headline"),
                                "url": post_url(site_root, post["date"]),
                            }
                            for index, post in enumerate(posts, start=1)
                        ],
                    },
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "데일리 베스트 픽", "item": f"{site_root}/"},
                        {"@type": "ListItem", "position": 2, "name": "특가 비교 글", "item": canonical},
                    ],
                },
            ],
        }
    )

    replacements = {
        "{{TITLE}}": esc("오늘의 특가 비교 글 모음 — 데일리 베스트 픽"),
        "{{DESC}}": esc(
            "쿠팡 골드박스와 카테고리 베스트에서 고른 오늘의 특가를 날짜별로 비교한 글 모음입니다. "
            "매일 아침·저녁 새 글이 쌓입니다."
        ),
        "{{CANONICAL}}": esc(canonical),
        "{{VERIFICATION_META}}": verification,
        "{{OG_IMAGE}}": esc(f"{site_root}/assets/og.png"),
        "{{JSON_LD}}": json_ld_block,
        "{{ASSET_CSS}}": esc(f"{site_root}/assets/style.css?v={asset_ver}"),
        "{{ASSET_JS}}": esc(f"{site_root}/assets/share.js?v={asset_ver}"),
        "{{HOME_URL}}": esc(f"{site_root}/"),
        "{{POSTS_URL}}": esc(canonical),
        "{{CATEGORY_HUB_URL}}": esc(f"{site_root}/category/"),
        "{{LLMS_URL}}": esc(f"{site_root}/llms.txt"),
        "{{SHARE}}": sp.share_button(canonical),
        "{{CATEGORY_LINKS}}": sp.category_links_html(categories or [], ""),
        "{{COUNT}}": str(len(posts)),
        "{{LIST}}": list_html,
        "{{LATEST}}": esc(posts[0].get("date_label") if posts else ""),
        "{{DISCLOSURE}}": esc(disclosure),
        "{{YEAR}}": str(datetime.now(KST).year),
    }
    page = template
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def write_posts(
    posts: list[dict],
    out_dir: Path,
    site_url: str,
    verification: str = "",
    disclosure: str = "",
    asset_ver: str = "",
    categories: list[dict] | None = None,
) -> list[tuple[str, str]]:
    """모든 날짜 글 + 아카이브를 site/posts/ 아래에 쓰고, sitemap용 (URL, 날짜) 목록을 돌려준다."""
    out_dir = Path(out_dir)
    posts_dir = out_dir / "posts"
    posts_dir.mkdir(parents=True, exist_ok=True)

    for post in posts:
        page_dir = posts_dir / post["date"]
        page_dir.mkdir(parents=True, exist_ok=True)
        page = render_post(post, posts, site_url, verification, disclosure, asset_ver, categories)
        (page_dir / "index.html").write_text(page, encoding="utf-8")

    archive = render_archive(posts, site_url, verification, disclosure, asset_ver, categories)
    (posts_dir / "index.html").write_text(archive, encoding="utf-8")

    return [(post_url(site_url, post["date"]), post["date"]) for post in posts]
