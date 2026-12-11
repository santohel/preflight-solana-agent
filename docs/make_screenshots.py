#!/usr/bin/env python3
"""Render README images from real Preflight verdict data.

Honest note: these are PNG renders of the actual verdict output (same data
the web UI shows), produced with Pillow because no headless browser was
available in the build environment. They are not browser screenshots.
Demo images use the offline fixture and say DEMO DATA on the image.
The live image calls the keyless GeckoTerminal fallback + Solana RPC.

Usage: python3 docs/make_screenshots.py [--live]
Requires: Pillow (only for regenerating images; the app itself is stdlib).
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from preflight.agent import run_preflight  # noqa: E402

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

ROOT = Path(__file__).resolve().parent
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
BG, CARD, BORDER = (11, 16, 32), (20, 27, 51), (38, 49, 92)
TEXT, MUTED = (232, 236, 248), (159, 176, 216)
COLORS = {"GO": (61, 220, 132), "CAUTION": (255, 200, 87), "NO-GO": (255, 92, 92),
          "pass": (61, 220, 132), "warn": (255, 200, 87),
          "fail": (255, 92, 92), "unknown": MUTED}
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def font(path, size):
    return ImageFont.truetype(path, size)


def render_verdict(report, out_name, banner=None):
    d = report.to_dict()
    width = 1200
    # First pass: measure wrapped evidence lines.
    rows = []
    for c in d["checks"]:
        ev = textwrap.wrap(c["evidence"], width=88)
        src = textwrap.wrap(c["source"], width=96)
        rows.append((c, ev, src))
    height = 430 + (56 if banner else 0) + sum(72 + 24 * (len(ev) + len(src)) for _, ev, src in rows) + 90
    img = Image.new("RGB", (width, height), BG)
    dr = ImageDraw.Draw(img)
    dr.text((48, 36), "Preflight", font=font(BOLD, 44), fill=TEXT)
    dr.text((48, 92), "Solana pre-trade safety agent — CoinGecko data cross-checked against Solana RPC",
            font=font(FONT, 21), fill=MUTED)
    y = 140
    if banner:
        dr.rounded_rectangle([48, y, width - 48, y + 40], 8, fill=(92, 74, 18))
        dr.text((68, y + 8), banner, font=font(BOLD, 20), fill=(255, 224, 138))
        y += 56
    dr.rounded_rectangle([48, y, width - 48, height - 64], 14, fill=CARD, outline=BORDER, width=2)
    y += 24
    dr.text((76, y), d["verdict"], font=font(BOLD, 58), fill=COLORS[d["verdict"]])
    t = d["token"] or {}
    meta = (f"Score {d['score']}/100   {t.get('symbol', '')} {t.get('name', '')}   "
            f"price ${t.get('price_usd', 'unknown')}   trade ${d['trade_usd']:,.0f}   "
            f"mode: {t.get('data_mode') or ('demo' if d['demo'] else 'live')}")
    dr.text((76, y + 76), meta, font=font(FONT, 21), fill=TEXT)
    dr.text((76, y + 106), f"mint {d['mint']}   generated {d['generated_at']}",
            font=font(MONO, 16), fill=MUTED)
    y += 150
    for c, ev, src in rows:
        dr.line([76, y - 8, width - 76, y - 8], fill=BORDER, width=1)
        dr.text((76, y), c["label"], font=font(FONT, 20), fill=TEXT)
        dr.text((width - 240, y), c["status"].upper(), font=font(BOLD, 20),
                fill=COLORS[c["status"]])
        dr.text((76, y + 28), c["value"], font=font(BOLD, 20), fill=TEXT)
        yy = y + 58
        for line in ev:
            dr.text((76, yy), line, font=font(FONT, 18), fill=MUTED)
            yy += 24
        for line in src:
            dr.text((76, yy), line, font=font(MONO, 15), fill=(120, 140, 190))
            yy += 24
        y = yy + 14
    dr.text((48, height - 44),
            "Data by CoinGecko · On-chain reads via Solana JSON-RPC (read-only) · Not financial advice",
            font=font(FONT, 18), fill=MUTED)
    out = ROOT / out_name
    img.save(out)
    print(f"wrote {out} {img.size} verdict={d['verdict']} score={d['score']}")


def render_cli(out_name):
    cmd = [sys.executable, "-m", "preflight", "check", USDC,
           "--trade-usd", "1000", "--demo"]
    text = "$ " + " ".join(cmd[2:]) + "\n" + subprocess.run(
        cmd, capture_output=True, text=True, cwd=ROOT.parent, check=True).stdout
    lines = []
    for raw in text.splitlines():
        lines.extend(textwrap.wrap(raw, width=118, subsequent_indent="    ") or [""])
    width, lh = 1400, 26
    height = 90 + lh * len(lines) + 40
    img = Image.new("RGB", (width, height), (8, 10, 18))
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle([24, 24, width - 24, height - 24], 12,
                         fill=(13, 17, 30), outline=BORDER, width=2)
    y = 48
    for line in lines:
        color = TEXT
        if "verdict: GO" in line:
            color = COLORS["GO"]
        elif "[PASS" in line:
            color = (170, 230, 190)
        elif line.startswith("$"):
            color = (140, 180, 255)
        dr.text((48, y), line, font=font(MONO, 18), fill=color)
        y += lh
    out = ROOT / out_name
    img.save(out)
    print(f"wrote {out} {img.size} lines={len(lines)}")


if __name__ == "__main__":
    render_verdict(run_preflight(USDC, 1000, demo=True),
                   "screenshot-demo-go.png",
                   banner="DEMO DATA — offline fixture, not live market data")
    render_cli("screenshot-cli-demo.png")
    if "--live" in sys.argv:
        render_verdict(run_preflight(BONK, 1000, demo=False),
                       "screenshot-live-bonk-caution.png")
