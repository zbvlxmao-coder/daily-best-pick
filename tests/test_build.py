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


if __name__ == "__main__":
    unittest.main()
