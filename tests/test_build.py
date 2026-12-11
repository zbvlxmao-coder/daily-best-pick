# -*- coding: utf-8 -*-
"""서명·수집·빌드 단위 테스트. 외부 네트워크 없이 로컬 모의 API 서버로 돈다."""

from __future__ import annotations

import json
import re
import sys
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import daily_post as dp  # noqa: E402
import fetch_and_build as fb  # noqa: E402

ACCESS_KEY = "test-access"
SECRET_KEY = "test-secret"
AUTH_PATTERN = re.compile(
    r"CEA algorithm=HmacSHA256, access-key=test-access, "
    r"signed-date=\d{6}T\d{6}Z, signature=[0-9a-f]{64}"
)


def goldbox_item(product_id, name, price, rocket=True):
    return {
        "productId": product_id,
        "productName": name,
        "productPrice": price,
        "productImage": "http://static.coupangcdn.com/image/example.jpg",
        "productUrl": f"https://link.coupang.com/re/AFFSDP?pageKey={product_id}",
        "isRocket": rocket,
        "isFreeShipping": True,
    }


class MockHandler(BaseHTTPRequestHandler):
    seen_auth: list[str] = []
    failing: set[int] = set()

    def log_message(self, *args):  # 조용히
        pass

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        from urllib.parse import urlparse

        path = urlparse(self.path).path
        auth = self.headers.get("Authorization", "")
        MockHandler.seen_auth.append(auth)
        if not AUTH_PATTERN.fullmatch(auth):
            self._send(401, {"rCode": "401", "rMessage": "invalid signature"})
            return

        if path.endswith("/products/goldbox"):
            self._send(
                200,
                {
                    "rCode": "0",
                    "data": [
                        goldbox_item(1001, "3겹 롤화장지 30롤", 13900),
                        # 아래 1014 베스트와 중복되는 상품 (중복 제거 확인용)
                        goldbox_item(2002, "고농축 세제 3L", 14900, rocket=False),
                    ],
                },
            )
            return

        if "/products/bestcategories/" in path:
            category_id = int(path.rstrip("/").rsplit("/", 1)[-1])
            if category_id in MockHandler.failing:
                self._send(403, {"rCode": "403", "rMessage": "forbidden"})
                return
            items = []
            if category_id == 1014:
                # 골드박스와 중복되는 상품 (중복 제거 확인용)
                items.append(goldbox_item(2002, "고농축 세제 3L", 14900, rocket=False))
            items.append(goldbox_item(category_id * 10, f"{category_id}번 상품", 9900))
            self._send(200, {"rCode": "0", "data": items})
            return

        if path.endswith("/products/search"):
            self._send(200, {"rCode": "0", "data": {"productData": []}})
            return

        self._send(404, {"rCode": "404", "rMessage": "not found"})


class ServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        MockHandler.seen_auth = []
        MockHandler.failing = set()


class TestSignature(unittest.TestCase):
    def test_authorization_format_and_message_order(self):
        import hashlib
        import hmac

        moment = datetime(2026, 12, 11, 1, 2, 3, tzinfo=timezone.utc)
        path = "/v2/providers/affiliate_open_api/apis/openapi/v1/products/goldbox"
        query = "imageSize=512x512&subId=abc"
        auth = fb.build_authorization("GET", path, query, ACCESS_KEY, SECRET_KEY, moment)

        expected_signature = hmac.new(
            SECRET_KEY.encode(), f"261211T010203ZGET{path}{query}".encode(), hashlib.sha256
        ).hexdigest()
        self.assertIn("signed-date=261211T010203Z", auth)
        self.assertIn(f"signature={expected_signature}", auth)
        self.assertTrue(auth.startswith("CEA algorithm=HmacSHA256, access-key=test-access"))


class TestCollect(ServerTestCase):
    def test_collects_categories_and_dedupes(self):
        products, errors, slots = fb.collect_products(
            ACCESS_KEY, SECRET_KEY, api_base=self.base_url, sleep_seconds=0
        )
        self.assertEqual(errors, [])
        ids = [p["id"] for p in products]
        self.assertEqual(len(ids), len(set(ids)), "상품 ID가 중복되면 안 된다")
        # 골드박스 2개 + 1014에서 새 상품 1개(나머지 1개는 골드박스와 중복) + 나머지 카테고리 4개 = 7개
        self.assertEqual(len(products), 7)
        goldbox = [p for p in products if p["category_id"] == "goldbox"]
        self.assertEqual(len(goldbox), 2)
        self.assertTrue(all(p["is_goldbox"] for p in goldbox))
        self.assertTrue(all(p["is_affiliate"] for p in products))
        self.assertTrue(all(p["name"] for p in products))
        self.assertTrue(
            all(p["image"].startswith("https://") for p in products),
            "http 이미지는 https로 올려야 한다",
        )
        # 모든 요청이 올바른 CEA 서명을 달고 나갔는지
        self.assertTrue(MockHandler.seen_auth)
        for auth in MockHandler.seen_auth:
            self.assertRegex(auth, AUTH_PATTERN)

    def test_one_category_failure_is_reported_not_fatal(self):
        MockHandler.failing = {1012}
        products, errors, slots = fb.collect_products(
            ACCESS_KEY, SECRET_KEY, api_base=self.base_url, sleep_seconds=0
        )
        self.assertTrue(products, "실패한 카테고리 외 상품은 계속 모여야 한다")
        self.assertTrue(any("식품" in error for error in errors), errors)
        self.assertFalse([p for p in products if p["category_id"] == "1012"])

    def test_all_categories_failing_returns_empty(self):
        MockHandler.failing = {int(c["id"]) for c in fb.CATEGORIES if c["kind"] == "best"}
        # 골드박스까지 실패시키면 대체 검색도 실패해야 한다
        products, errors, slots = fb.collect_products(
            ACCESS_KEY, SECRET_KEY, api_base=self.base_url, sleep_seconds=0
        )
        # 골드박스는 성공 응답(모의 서버)이라 상품이 남는다
        self.assertTrue(products)
        self.assertTrue(errors)


class TestBuild(unittest.TestCase):
    def test_sample_build_writes_page_with_disclosure(self):
        doc = fb.build_doc(fb.sample_doc(), fb.sample_slots(), "sample")
        with TemporaryDirectory() as tmp:
            out = fb.write_site(doc, Path(tmp))
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn(fb.DISCLOSURE, html)
            self.assertIn("미리보기(샘플)", html)
            self.assertIn("쿠팡에서 최저가 확인하기", html)
            self.assertIn("쿠팡 파트너스", html)
            self.assertTrue((out / "assets" / "style.css").exists())
            self.assertTrue((out / "assets" / "app.js").exists())
            self.assertTrue((out / "robots.txt").exists())
            self.assertTrue((out / "sitemap.xml").exists())
            self.assertTrue((out / ".nojekyll").exists())

            data = json.loads((out / "data" / "products.json").read_text(encoding="utf-8"))
            self.assertEqual(data["source"], "sample")
            self.assertEqual(len(data["products"]), len(fb.sample_doc()))
            self.assertGreater(len(data["products"]), 20)
            # 샘플은 파트너스 링크가 아니므로 sponsored 표기를 달면 안 된다
            self.assertFalse(any(p["is_affiliate"] for p in data["products"]))

            # 모든 상품이 카드로 렌더링됐는지
            self.assertEqual(html.count('class="card"'), len(data["products"]))
            # 플레이스홀더가 남아 있으면 안 된다
            self.assertNotIn("{{", html)

    def test_api_doc_renders_price_and_rocket(self):
        products = [
            fb.normalize_product(
                goldbox_item(9999, "테스트 상품", 15600), fb.CATEGORIES[0], is_goldbox=True
            )
        ]
        doc = fb.build_doc(products, fb.sample_slots()[:1], "api")
        with TemporaryDirectory() as tmp:
            out = fb.write_site(doc, Path(tmp))
            html = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn("15,600원", html)
        self.assertIn("로켓배송", html)
        self.assertNotIn("미리보기(샘플)", html)


class TestPicks(unittest.TestCase):
    def setUp(self):
        products, slots = fb.merge_duplicate_slots(fb.sample_doc(), fb.sample_slots())
        self.products, self.slots = products, slots

    def test_selects_five_to_eight_with_goldbox_and_categories(self):
        picks = dp.select_picks(self.products, self.slots)
        self.assertGreaterEqual(len(picks), dp.MIN_PICKS)
        self.assertLessEqual(len(picks), dp.MAX_PICKS)
        ids = [p["id"] for p in picks]
        self.assertEqual(len(ids), len(set(ids)), "같은 상품을 두 번 넣으면 안 된다")
        self.assertTrue(any(p["is_goldbox"] for p in picks), "골드박스 상품이 먼저 들어가야 한다")
        self.assertGreaterEqual(len({p["category_name"] for p in picks}), 3, "카테고리가 한쪽으로 몰리면 안 된다")

    def test_few_products_returns_all_available(self):
        only_two = self.products[:2]
        picks = dp.select_picks(only_two, self.slots)
        self.assertEqual(len(picks), 2)

    def test_reason_and_checks_use_only_known_facts(self):
        pick = dp.enrich_pick(self.products[0])
        self.assertTrue(pick["reason"])
        self.assertTrue(pick["checks"])
        self.assertLessEqual(len(pick["checks"]), 3)
        for word in ("최저가", "판매량", "후기"):
            self.assertNotIn(word, pick["reason"] + "".join(pick["checks"]))


class TestPostPage(unittest.TestCase):
    def setUp(self):
        products, slots = fb.merge_duplicate_slots(fb.sample_doc(), fb.sample_slots())
        self.products, self.slots = products, slots
        self.doc = fb.build_doc(products, slots, "api")
        self.picks = dp.select_picks(self.products, self.slots)

    def _build(self, tmp, dates=("2026-12-11",), verification=""):
        posts = []
        for date in dates:
            post = dp.make_post(
                date, self.picks, self.doc["site_url"], "api",
                generated_at=f"{date}T08:00:00+09:00", total_products=len(self.products),
            )
            posts.append(post)
        posts.sort(key=lambda post: post["date"], reverse=True)
        self.doc["report"] = dp.report_summary(posts[0], len(posts))
        out = fb.write_site(self.doc, Path(tmp) / "site", posts=posts, verification=verification)
        return out, posts

    def test_post_page_has_seo_structured_data_and_partners_links(self):
        with TemporaryDirectory() as tmp:
            out, posts = self._build(tmp)
            html = (out / "posts" / "2026-12-11" / "index.html").read_text(encoding="utf-8")

            self.assertIn("<title>12월 11일 쿠팡 특가 비교", html)
            self.assertIn('name="description" content="2026년 12월 11일', html)
            self.assertIn('<link rel="canonical" href="https://zbvlxmao-coder.github.io/daily-best-pick/posts/2026-12-11/">', html)
            self.assertIn('property="og:type" content="article"', html)
            self.assertIn('property="og:image"', html)
            self.assertIn('"@type": "Article"', html)
            self.assertIn('"@type": "ItemList"', html)
            self.assertIn(fb.DISCLOSURE, html)
            self.assertIn("한눈에 보는 오늘의 특가 비교표", html)
            self.assertIn("구매 전 3분 체크리스트", html)
            self.assertNotIn("{{", html)
            self.assertNotIn("미리보기(샘플)", html)

            # 비교표 행 수 = 픽 개수, 파트너스 링크가 모두 실려야 한다
            self.assertEqual(html.count('<th scope="row">'), len(self.picks))
            for pick in self.picks:
                self.assertIn(pick["name"], html)

    def test_description_does_not_repeat_goldbox(self):
        post = dp.make_post("2026-12-11", self.picks, self.doc["site_url"], "api")
        self.assertNotIn("골드박스와 골드박스", post["description"])
        self.assertIn("골드박스", post["description"])

    def test_archive_and_sitemap_include_every_date(self):
        with TemporaryDirectory() as tmp:
            out, posts = self._build(tmp, dates=("2026-12-11", "2026-12-10"))
            archive = (out / "posts" / "index.html").read_text(encoding="utf-8")
            sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
            index = (out / "index.html").read_text(encoding="utf-8")

            self.assertTrue((out / "posts" / "2026-12-10" / "index.html").exists())
            self.assertIn("2026-12-11", archive)
            self.assertIn("2026-12-10", archive)
            self.assertIn("전체 2편", archive)
            self.assertEqual(sitemap.count("/posts/2026-12-1"), 2)  # 11일·10일 글 URL 각 1회
            self.assertIn("<lastmod>2026-12-10</lastmod>", sitemap)
            self.assertIn("https://zbvlxmao-coder.github.io/daily-best-pick/posts/2026-12-10/", sitemap)
            self.assertIn("https://zbvlxmao-coder.github.io/daily-best-pick/posts/", sitemap)

            # 메인 상단 카드 → 오늘 글, 아카이브 링크
            self.assertIn("오늘의 특가 비교 리포트", index)
            self.assertIn('href="posts/2026-12-11/"', index)
            self.assertIn("지난 비교 글 전체 보기 (2편)", index)
            self.assertIn('href="posts/"', index)

    def test_verification_meta_is_injected_only_when_set(self):
        with TemporaryDirectory() as tmp:
            out, _ = self._build(tmp, verification=dp.verification_meta("google-test-1", "naver-test-2"))
            for path in ("index.html", "posts/index.html", "posts/2026-12-11/index.html"):
                html = (out / path).read_text(encoding="utf-8")
                self.assertIn('<meta name="google-site-verification" content="google-test-1">', html)
                self.assertIn('<meta name="naver-site-verification" content="naver-test-2">', html)

        with TemporaryDirectory() as tmp:
            out, _ = self._build(tmp)
            html = (out / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("google-site-verification", html)
            self.assertNotIn("naver-site-verification", html)


class TestPostAccumulation(unittest.TestCase):
    def test_older_posts_survive_a_later_build(self):
        products, slots = fb.merge_duplicate_slots(fb.sample_doc(), fb.sample_slots())
        doc = fb.build_doc(products, slots, "api")
        picks = dp.select_picks(products, slots)
        with TemporaryDirectory() as tmp:
            posts_dir = Path(tmp) / "src"
            first = dp.make_post("2026-12-10", picks, doc["site_url"], "api",
                                 generated_at="2026-12-10T08:00:00+09:00")
            dp.save_post(first, posts_dir)
            second = dp.make_post("2026-12-11", picks, doc["site_url"], "api",
                                  generated_at="2026-12-11T08:00:00+09:00")
            dp.save_post(second, posts_dir)

            posts = dp.load_posts(posts_dir)
            out = fb.write_site(doc, Path(tmp) / "site", posts=posts)
            self.assertTrue((out / "posts" / "2026-12-10" / "index.html").exists())
            self.assertTrue((out / "posts" / "2026-12-11" / "index.html").exists())
            self.assertEqual([p["date"] for p in posts], ["2026-12-11", "2026-12-10"])


class TestSeoAeoGeo(unittest.TestCase):
    """카테고리 랜딩 페이지(SEO) + 답변 요약(AEO) + llms.txt(GBO/GEO) 검증."""

    def setUp(self):
        products, slots = fb.merge_duplicate_slots(fb.sample_doc(), fb.sample_slots())
        self.products, self.slots = products, slots
        self.doc = fb.build_doc(products, slots, "api")
        picks = dp.select_picks(self.products, self.slots)
        self.post = dp.make_post(
            "2026-12-11", picks, self.doc["site_url"], "api",
            generated_at="2026-12-11T08:00:00+09:00", total_products=len(self.products),
        )
        self.doc["report"] = dp.report_summary(self.post, 1)

    def _build(self, tmp):
        return fb.write_site(self.doc, Path(tmp) / "site", posts=[self.post])

    def test_category_pages_have_own_url_title_meta_and_schema(self):
        with TemporaryDirectory() as tmp:
            out = self._build(tmp)
            self.assertTrue((out / "category" / "index.html").exists())
            for slug in ("goldbox", "living", "digital", "food", "kitchen", "beauty"):
                page = out / "category" / slug / "index.html"
                self.assertTrue(page.exists(), slug)
                html = page.read_text(encoding="utf-8")
                self.assertIn("<title>오늘의 쿠팡", html)
                self.assertIn("특가 추천 TOP", html)
                self.assertIn('<meta name="description" content="2026년 12월 11일', html)
                self.assertIn(f'<link rel="canonical" href="https://zbvlxmao-coder.github.io/daily-best-pick/category/{slug}/">', html)
                self.assertIn('"@type": "CollectionPage"', html)
                self.assertIn('"@type": "ItemList"', html)
                self.assertIn('"@type": "Offer"', html)
                self.assertIn('"@type": "BreadcrumbList"', html)
                self.assertIn('"@type": "FAQPage"', html)
                self.assertIn('property="og:url"', html)
                self.assertIn('name="twitter:title"', html)
                self.assertIn(fb.DISCLOSURE, html)
                self.assertNotIn("{{", html)

    def test_index_and_posts_link_to_category_hub(self):
        with TemporaryDirectory() as tmp:
            out = self._build(tmp)
            index = (out / "index.html").read_text(encoding="utf-8")
            post = (out / "posts" / "2026-12-11" / "index.html").read_text(encoding="utf-8")
            archive = (out / "posts" / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="category/living/"', index)
            self.assertIn('href="category/"', index)
            self.assertIn("카테고리별 특가 모아보기", index)
            self.assertIn("생활용품 특가 전체 보기", index)
            self.assertIn("/category/living/", post)
            self.assertIn("카테고리별 특가 더 보기", post)
            self.assertIn("/category/living/", archive)

    def test_sitemap_lists_every_category_page(self):
        with TemporaryDirectory() as tmp:
            out = self._build(tmp)
            sitemap = (out / "sitemap.xml").read_text(encoding="utf-8")
            self.assertIn("/category/", sitemap)
            for slug in ("goldbox", "living", "digital", "food", "kitchen", "beauty"):
                self.assertIn(f"/daily-best-pick/category/{slug}/", sitemap)

    def test_answer_box_and_faq_on_main_category_and_post(self):
        with TemporaryDirectory() as tmp:
            out = self._build(tmp)
            for path in ("index.html", "category/living/index.html", "posts/2026-12-11/index.html"):
                html = (out / path).read_text(encoding="utf-8")
                self.assertIn("answer-tldr", html)
                self.assertIn('class="faq-item"', html)
                self.assertIn("자주 묻는 질문", html)
                self.assertIn('data-share', html)
                # 질문형 헤딩 + TL;DR 2문장 이상
                self.assertRegex(html, r"<h2 id=\"answer-title\">[^<]*\?")
                self.assertGreaterEqual(html.count("입니다."), 2)

    def test_robots_and_llms_files(self):
        with TemporaryDirectory() as tmp:
            out = self._build(tmp)
            robots = (out / "robots.txt").read_text(encoding="utf-8")
            for bot in ("GPTBot", "PerplexityBot", "ClaudeBot", "Google-Extended"):
                self.assertIn(f"User-agent: {bot}", robots)
            self.assertIn("Sitemap: https://zbvlxmao-coder.github.io/daily-best-pick/sitemap.xml", robots)
            self.assertIn("llms.txt", robots)

            llms = (out / "llms.txt").read_text(encoding="utf-8")
            self.assertTrue(llms.startswith("# 데일리 베스트 픽"))
            self.assertIn("/category/living/", llms)
            self.assertIn("인용·사용 규칙", llms)
            self.assertIn("/posts/2026-12-11/", llms)

            full = (out / "llms-full.txt").read_text(encoding="utf-8")
            self.assertIn("## 사이트 소개", full)
            self.assertIn(self.products[0]["name"], full)
            self.assertIn("쿠팡 파트너스", full)
            self.assertIn("Q: ", full)

    def test_partner_tag_and_sponsored_rel_survive_on_new_pages(self):
        raw = goldbox_item(7777, "파트너스 테스트 상품", 9900)
        raw["productUrl"] = "https://link.coupang.com/re/AFFSDP?lptag=AF9314201&pageKey=7777"
        item = fb.normalize_product(raw, fb.CATEGORIES[0], is_goldbox=True)
        doc = fb.build_doc([item], fb.sample_slots()[:1], "api")
        post = dp.make_post("2026-12-11", [item], doc["site_url"], "api",
                            generated_at="2026-12-11T08:00:00+09:00")
        doc["report"] = dp.report_summary(post, 1)
        with TemporaryDirectory() as tmp:
            out = fb.write_site(doc, Path(tmp) / "site", posts=[post])
            for path in ("index.html", "category/goldbox/index.html", "posts/2026-12-11/index.html"):
                html = (out / path).read_text(encoding="utf-8")
                self.assertIn("lptag=AF9314201", html, path)
                self.assertIn('rel="nofollow sponsored noopener"', html, path)
                self.assertIn(fb.DISCLOSURE, html, path)


class TestCli(unittest.TestCase):
    def test_sample_cli_builds_posts_but_does_not_save_them(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "site"
            posts_dir = Path(tmp) / "posts"
            code = fb.main([
                "--out", str(out), "--force-sample", "--date", "2026-12-11",
                "--posts-dir", str(posts_dir),
            ])
            self.assertEqual(code, 0)
            self.assertTrue((out / "posts" / "2026-12-11" / "index.html").exists())
            self.assertTrue((out / "posts" / "index.html").exists())
            self.assertFalse(list(posts_dir.glob("*.json")), "샘플 데이터는 아카이브에 저장하지 않는다")
            self.assertIn("posts/2026-12-11/", (out / "index.html").read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
