#!/usr/bin/env python3
"""Capture BEFORE/AFTER side-by-side comps for top-3 UI proposals."""
from __future__ import annotations

import pathlib
import sys

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765/index.html"
OUT = pathlib.Path(
    "/cursor/stores/bc-e3e07f0a-2514-41f0-8b54-733ecdc881d9/media/portfolio-ui-redesign"
)
TMP = pathlib.Path("/tmp/portfolio-ui-comps")
W, H = 1440, 900
GAP = 16
LABEL_H = 44
PAD = 20


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        p = pathlib.Path(path)
        if p.exists():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def prepare(page) -> None:
    page.evaluate(
        """() => {
          document.querySelectorAll('.fade').forEach(el => el.classList.add('in'));
          document.querySelectorAll('video').forEach(v => { try { v.pause(); } catch(e){} });
        }"""
    )
    page.wait_for_timeout(250)


def goto(page, url: str) -> None:
    # Videos keep connections open — don't wait for networkidle
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_selector(".home-ctas, #projects", timeout=15000)
    prepare(page)


def shot_clip(page, path: pathlib.Path, clip: dict) -> None:
    page.screenshot(path=str(path), type="png", clip=clip)


def element_clip(page, selector: str, pad: int = 12) -> dict:
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"No box for {selector}")
    x = max(0, box["x"] - pad)
    y = max(0, box["y"] - pad)
    return {
        "x": x,
        "y": y,
        "width": min(W - x, box["width"] + pad * 2),
        "height": box["height"] + pad * 2,
    }


def stack_clips(page, selectors: list[str], pad: int = 16) -> dict:
    boxes = []
    for sel in selectors:
        b = page.locator(sel).first.bounding_box()
        if b:
            boxes.append(b)
    if not boxes:
        raise RuntimeError(f"No boxes for {selectors}")
    x0 = max(0, min(b["x"] for b in boxes) - pad)
    y0 = max(0, min(b["y"] for b in boxes) - pad)
    x1 = max(b["x"] + b["width"] for b in boxes) + pad
    y1 = max(b["y"] + b["height"] for b in boxes) + pad
    return {
        "x": x0,
        "y": y0,
        "width": min(W - x0, x1 - x0),
        "height": y1 - y0,
    }


def stack_v(top: pathlib.Path, bottom: pathlib.Path, out: pathlib.Path) -> None:
    t = Image.open(top).convert("RGB")
    b = Image.open(bottom).convert("RGB")
    w = max(t.width, b.width)
    gap = 12
    canvas = Image.new("RGB", (w, t.height + gap + b.height), (0, 0, 0))
    canvas.paste(t, ((w - t.width) // 2, 0))
    canvas.paste(b, ((w - b.width) // 2, t.height + gap))
    canvas.save(out)


def side_by_side(
    before: pathlib.Path,
    after: pathlib.Path,
    out: pathlib.Path,
    title: str,
) -> None:
    a = Image.open(before).convert("RGB")
    b = Image.open(after).convert("RGB")
    panel_w = (2880 - GAP - PAD * 2) // 2

    def fit(im: Image.Image) -> Image.Image:
        scale = panel_w / im.width
        nh = max(1, int(im.height * scale))
        return im.resize((panel_w, nh), Image.Resampling.LANCZOS)

    left = fit(a)
    right = fit(b)
    ph = max(left.height, right.height)
    if left.height != ph:
        c = Image.new("RGB", (panel_w, ph), (8, 8, 10))
        c.paste(left, (0, 0))
        left = c
    if right.height != ph:
        c = Image.new("RGB", (panel_w, ph), (8, 8, 10))
        c.paste(right, (0, 0))
        right = c

    frame_w = PAD * 2 + panel_w * 2 + GAP
    frame_h = PAD + LABEL_H + ph + PAD
    frame = Image.new("RGB", (frame_w, frame_h), (12, 12, 14))
    draw = ImageDraw.Draw(frame)
    title_f = font(18)
    label_f = font(15)
    draw.text((PAD, 10), title, fill=(200, 200, 205), font=title_f)

    ly = PAD + 2
    for text, x in (("BEFORE", PAD), ("AFTER", PAD + panel_w + GAP)):
        fill = (41, 151, 255) if text == "AFTER" else (40, 40, 44)
        ink = (10, 10, 10) if text == "AFTER" else (230, 230, 235)
        draw.rounded_rectangle((x, ly + 20, x + 92, ly + 20 + 26), radius=6, fill=fill)
        draw.text((x + 12, ly + 24), text, fill=ink, font=label_f)

    y_img = PAD + LABEL_H
    frame.paste(left, (PAD, y_img))
    frame.paste(right, (PAD + panel_w + GAP, y_img))
    dx = PAD + panel_w + GAP // 2
    draw.line([(dx, y_img), (dx, y_img + ph)], fill=(60, 60, 66), width=2)
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.save(out, "PNG")
    print(f"wrote {out} ({frame_w}x{frame_h})")


def capture_pair_scroll(
    page,
    url_before: str,
    url_after: str,
    scroll_js: str,
    selectors: list[str],
    before_path: pathlib.Path,
    after_path: pathlib.Path,
    max_h: int | None = None,
) -> None:
    for url, path in ((url_before, before_path), (url_after, after_path)):
        goto(page, url)
        page.evaluate(scroll_js)
        page.wait_for_timeout(450)
        clip = stack_clips(page, selectors, pad=16)
        if max_h:
            clip["height"] = min(clip["height"], max_h)
        shot_clip(page, path, clip)


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": W, "height": H},
            device_scale_factor=1,
            reduced_motion="reduce",
        )
        page = context.new_page()

        # --- Comp 1: contrast (hero CTAs + footer meta) ---
        for label, url in (("before", BASE), ("after", BASE + "?comp=1")):
            goto(page, url)
            cta = page.locator(".home-ctas").bounding_box()
            clip_hero = {
                "x": 0,
                "y": 0,
                "width": W,
                "height": min(H, int((cta["y"] + cta["height"] + 48) if cta else 560)),
            }
            shot_clip(page, TMP / f"c1-{label}-hero.png", clip_hero)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(350)
            foot = element_clip(page, "footer", pad=28)
            shot_clip(page, TMP / f"c1-{label}-foot.png", foot)

        stack_v(TMP / "c1-before-hero.png", TMP / "c1-before-foot.png", TMP / "c1-before.png")
        stack_v(TMP / "c1-after-hero.png", TMP / "c1-after-foot.png", TMP / "c1-after.png")
        side_by_side(
            TMP / "c1-before.png",
            TMP / "c1-after.png",
            OUT / "comp-1-contrast-sidebyside.png",
            "1 · CTA + footer contrast (AA)",
        )

        # --- Comp 2: type floors + body weight ---
        capture_pair_scroll(
            page,
            BASE,
            BASE + "?comp=2",
            "document.getElementById('projects')?.scrollIntoView()",
            ["#projects .s-hdr", ".proj-card.featured .proj-body"],
            TMP / "c2-before.png",
            TMP / "c2-after.png",
            max_h=820,
        )
        side_by_side(
            TMP / "c2-before.png",
            TMP / "c2-after.png",
            OUT / "comp-2-type-sidebyside.png",
            "2 · Type floors ≥12px + body weight 400",
        )

        # --- Comp 3: de-glow + distill projects fold ---
        for label, url in (("before", BASE), ("after", BASE + "?comp=3")):
            goto(page, url)
            page.evaluate("document.getElementById('projects')?.scrollIntoView()")
            page.wait_for_timeout(450)
            clip_proj = stack_clips(
                page,
                ["#projects .s-hdr", ".filter-bar", ".proj-card.featured .proj-cover"],
                pad=16,
            )
            clip_proj["height"] = min(clip_proj["height"], 640)
            shot_clip(page, TMP / f"c3-{label}-proj.png", clip_proj)
            page.evaluate("document.getElementById('about')?.scrollIntoView()")
            page.wait_for_timeout(400)
            status = element_clip(page, ".about-status", pad=24)
            shot_clip(page, TMP / f"c3-{label}-status.png", status)

        stack_v(TMP / "c3-before-proj.png", TMP / "c3-before-status.png", TMP / "c3-before.png")
        stack_v(TMP / "c3-after-proj.png", TMP / "c3-after-status.png", TMP / "c3-after.png")
        side_by_side(
            TMP / "c3-before.png",
            TMP / "c3-after.png",
            OUT / "comp-3-distill-sidebyside.png",
            "3 · Remove status glows + distill projects fold",
        )

        browser.close()

    for name in (
        "comp-1-contrast-sidebyside.png",
        "comp-2-type-sidebyside.png",
        "comp-3-distill-sidebyside.png",
    ):
        pth = OUT / name
        assert pth.exists() and pth.stat().st_size > 1000, pth
        print(f"ok {pth} {pth.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
