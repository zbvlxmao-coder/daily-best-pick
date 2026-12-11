#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""사이트 공유 이미지(assets/og.png, 1200×630)를 만든다. Pillow 필요."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "og.png"

FONT_CANDIDATES = [
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Bold.otf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJKkr-Bold.otf",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]

W, H = 1200, 630


def find_font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def main() -> None:
    image = Image.new("RGB", (W, H), "#0b1220")
    draw = ImageDraw.Draw(image)

    # 은은한 브랜드 그라데이션
    for y in range(H):
        ratio = y / H
        draw.line(
            [(0, y), (W, y)],
            fill=(
                int(11 + 30 * ratio),
                int(18 + 14 * ratio),
                int(32 + 8 * ratio),
            ),
        )

    # 장식 원
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.ellipse((-160, -220, 460, 400), fill=(255, 90, 45, 46))
    odraw.ellipse((880, 380, 1420, 920), fill=(31, 111, 235, 40))
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)

    kicker_font = find_font(34)
    title_font = find_font(96)
    sub_font = find_font(38)
    tags_font = find_font(30)

    draw.rounded_rectangle((80, 92, 372, 152), radius=30, fill="#ff5a2d")
    draw.text((110, 106), "오늘의 쿠팡 특가", font=kicker_font, fill="#ffffff")

    draw.text((80, 190), "데일리 베스트 픽", font=title_font, fill="#ffffff")
    draw.text(
        (80, 318),
        "매일 아침 8시 · 저녁 6시 자동 갱신",
        font=sub_font,
        fill="#c7d2e4",
    )
    draw.text(
        (80, 380),
        "생활용품 · 가전디지털 · 식품 · 주방 · 건강식품 · 골드박스",
        font=tags_font,
        fill="#8ea3c0",
    )

    draw.rounded_rectangle((80, 470, 620, 556), radius=20, fill="#ff5a2d")
    draw.text((112, 492), "쿠팡 최저가 확인하기 →", font=sub_font, fill="#ffffff")

    draw.text(
        (80, 580),
        "이 포스팅은 쿠팡 파트너스 활동의 일환으로 일정액의 수수료를 받을 수 있습니다.",
        font=find_font(22),
        fill="#6b7f9c",
    )

    image.save(OUT, "PNG", optimize=True)
    print(f"저장 완료: {OUT}")


if __name__ == "__main__":
    main()
