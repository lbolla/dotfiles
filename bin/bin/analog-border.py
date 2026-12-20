#!/usr/bin/env python3
"""Apply an analog darkroom / filed-out negative carrier border to a photo.

Inspired by Mauro Fiorese photos (full-frame 1:1 medium-format prints with
hand-filed negative carrier borders and outward film-gate notches).
"""

import argparse
import subprocess
import numpy as np
from PIL import Image, ImageFilter


def fbm_1d(length: int, rng: np.random.Generator, octaves=(6, 18, 60, 180)) -> np.ndarray:
    """Smooth 1D multi-octave noise in [-1, 1] for hand-filed edge irregularity."""
    x = np.linspace(0.0, 1.0, length, endpoint=False)
    acc = np.zeros(length, dtype=np.float32)
    weight = 1.0
    total_w = 0.0
    for freq in octaves:
        n_ctrl = max(4, int(freq))
        ctrl = rng.uniform(-1.0, 1.0, size=n_ctrl).astype(np.float32)
        xp = np.linspace(0.0, 1.0, n_ctrl + 1)
        fp = np.append(ctrl, ctrl[0])
        acc += weight * np.interp(x, xp, fp)
        total_w += weight
        weight *= 0.45
    return acc / total_w


def build_analog_mask(
    w: int,
    h: int,
    border_x: int,
    border_y: int,
    seed: int = 42,
    hasselblad_notches: bool = True,
) -> Image.Image:
    """Build an alpha mask simulating a filed-out negative carrier."""
    rng = np.random.default_rng(seed)
    total_w = w + 2 * border_x
    total_h = h + 2 * border_y

    yy, xx = np.mgrid[0:total_h, 0:total_w].astype(np.float32)

    ref = min(border_x, border_y)
    amp_low = max(1.5, ref * 0.16)
    amp_high = max(0.7, ref * 0.06)

    top_n = fbm_1d(total_w, rng, (5, 16, 55, 160)) * amp_low + rng.normal(0, amp_high, total_w)
    bot_n = fbm_1d(total_w, rng, (5, 16, 55, 160)) * amp_low + rng.normal(0, amp_high, total_w)
    left_n = fbm_1d(total_h, rng, (5, 16, 55, 160)) * amp_low + rng.normal(0, amp_high, total_h)
    right_n = fbm_1d(total_h, rng, (5, 16, 55, 160)) * amp_low + rng.normal(0, amp_high, total_h)

    off_l = border_x + rng.uniform(-0.08, 0.08) * border_x
    off_r = total_w - border_x + rng.uniform(-0.08, 0.08) * border_x
    off_t = border_y + rng.uniform(-0.08, 0.08) * border_y
    off_b = total_h - border_y + rng.uniform(-0.08, 0.08) * border_y

    d_left = xx - (off_l + left_n[:, None])
    d_right = (off_r + right_n[:, None]) - xx
    d_top = yy - (off_t + top_n[None, :])
    d_bottom = (off_b + bot_n[None, :]) - yy

    if hasselblad_notches:
        # Two subtle V-notches on the left edge pointing outward into the border
        for ny_frac in (0.37, 0.43):
            ny = total_h * ny_frac
            notch_depth = border_x * 0.36
            notch_half_h = border_x * 0.28
            dy = np.abs(yy - ny)
            in_y = dy < notch_half_h
            notch_ext = notch_depth * np.maximum(0.0, 1.0 - dy / notch_half_h)
            d_left = np.where(in_y, d_left + notch_ext, d_left)

    corner_r = max(3.0, ref * 0.42)
    d_x = np.minimum(d_left, d_right)
    d_y = np.minimum(d_top, d_bottom)

    cx = np.maximum(corner_r - d_x, 0.0)
    cy = np.maximum(corner_r - d_y, 0.0)
    dist = np.where(
        (d_x < corner_r) & (d_y < corner_r),
        corner_r - np.hypot(cx, cy),
        np.minimum(d_x, d_y),
    )

    feather = max(1.0, ref * 0.07)
    alpha = np.clip((dist + feather * 0.5) / feather, 0.0, 1.0)
    mask_img = Image.fromarray((alpha * 255).astype(np.uint8), mode="L")
    mask_img = mask_img.filter(ImageFilter.GaussianBlur(radius=max(0.6, ref * 0.04)))
    return mask_img


def add_border(
    src_path: str,
    dst_path: str,
    ratio_x: float = 0.016,
    ratio_y: float = 0.012,
    seed: int = 42,
    notches: bool = True,
) -> None:
    """Apply the analog border and preserve EXIF/IPTC/XMP metadata."""
    img = Image.open(src_path).convert("RGB")
    arr = np.array(img)
    h, w = arr.shape[:2]
    border_x = max(8, int(round(w * ratio_x)))
    border_y = max(6, int(round(h * ratio_y)))
    total_w = w + 2 * border_x
    total_h = h + 2 * border_y

    # Edge-reflect the photo into the border margin so outward notches/wobble never hit black
    padded = np.pad(arr, ((border_y, border_y), (border_x, border_x), (0, 0)), mode="edge")
    canvas = Image.fromarray(padded, mode="RGB")

    # Dark film-rebate background with subtle grain
    rng = np.random.default_rng(seed + 1)
    bg_noise = rng.normal(12, 3.5, size=(total_h, total_w)).clip(4, 24).astype(np.uint8)
    bg_rgb = np.stack([bg_noise, bg_noise, bg_noise], axis=-1)
    bg_img = Image.fromarray(bg_rgb, mode="RGB")

    mask = build_analog_mask(w, h, border_x, border_y, seed=seed, hasselblad_notches=notches)
    out = Image.composite(canvas, bg_img, mask)
    out.save(dst_path, quality=95, subsampling=0)

    subprocess.run(
        ["exiftool", "-overwrite_original", "-TagsFromFile", src_path, "-all:all", dst_path],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Add an analog Mauro Fiorese-style border to a photo.")
    p.add_argument("src", help="Input image path")
    p.add_argument("dst", help="Output image path")
    p.add_argument("--ratio-x", type=float, default=0.016, help="Left/right border ratio (default: 0.016)")
    p.add_argument("--ratio-y", type=float, default=0.012, help="Top/bottom border ratio (default: 0.012)")
    p.add_argument("--seed", type=int, default=42, help="Random seed for edge irregularity")
    p.add_argument("--no-notches", action="store_true", help="Disable left-edge Hasselblad notches")
    args = p.parse_args()
    add_border(
        args.src,
        args.dst,
        ratio_x=args.ratio_x,
        ratio_y=args.ratio_y,
        seed=args.seed,
        notches=not args.no_notches,
    )
