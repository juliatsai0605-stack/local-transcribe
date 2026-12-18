"""產生錄音轉稿工具的圖示（icon.png、icon.ico）。2026-12-15 Claude Code 自行繪製，不使用任何外部素材。
圖案：藍色圓角方塊，左邊白色麥克風，右邊三條文字線（代表逐字稿）。只用 numpy，不需要另外安裝套件。
"""
import struct
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def render(size):
    ss = 4  # 超取樣，邊緣較平滑
    n = size * ss
    y, x = np.mgrid[0:n, 0:n].astype(np.float32) / n  # 0..1 座標

    def rrect(x0, y0, x1, y1, r):
        cx = np.clip(x, x0 + r, x1 - r)
        cy = np.clip(y, y0 + r, y1 - r)
        return ((x - cx) ** 2 + (y - cy) ** 2 <= r * r) & (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)

    def ring(cx, cy, r_out, r_in):
        d = (x - cx) ** 2 + (y - cy) ** 2
        return (d <= r_out ** 2) & (d >= r_in ** 2)

    bg = rrect(0.02, 0.02, 0.98, 0.98, 0.22)
    # 背景漸層：深藍 → 天藍
    t = (x + y) / 2
    top = np.array([29, 78, 216], np.float32)
    bot = np.array([14, 165, 233], np.float32)
    rgb = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]

    white = np.zeros((n, n), bool)
    # 麥克風頭
    white |= rrect(0.20, 0.18, 0.40, 0.56, 0.10)
    # 麥克風外框（U 形）
    u = ring(0.30, 0.46, 0.185, 0.135) & (y >= 0.46)
    white |= u
    white |= rrect(0.115, 0.40, 0.165, 0.47, 0.02) | rrect(0.435, 0.40, 0.485, 0.47, 0.02)
    # 支架與底座
    white |= rrect(0.277, 0.64, 0.323, 0.76, 0.01)
    white |= rrect(0.19, 0.74, 0.41, 0.80, 0.03)
    # 逐字稿文字線
    white |= rrect(0.54, 0.26, 0.86, 0.33, 0.035)
    white |= rrect(0.54, 0.44, 0.86, 0.51, 0.035)
    white |= rrect(0.54, 0.62, 0.76, 0.69, 0.035)

    img = np.zeros((n, n, 4), np.float32)
    img[..., :3] = rgb
    img[..., 3] = bg * 255
    img[white & bg, :3] = 255
    # 縮回原尺寸（平均）
    img = img.reshape(size, ss, size, ss, 4).mean(axis=(1, 3))
    # 透明處的顏色改用預乘，避免邊緣發黑
    return np.clip(img, 0, 255).astype(np.uint8)


def png_bytes(img):
    h, w, _ = img.shape
    raw = b"".join(b"\x00" + img[r].tobytes() for r in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(sizes):
    pngs = [png_bytes(render(s)) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    entries = b""
    for s, p in zip(sizes, pngs):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off)
        off += len(p)
    return head + entries + b"".join(pngs)


def main():
    (HERE / "icon.png").write_bytes(png_bytes(render(256)))
    (HERE / "icon_64.png").write_bytes(png_bytes(render(64)))
    (HERE / "icon.ico").write_bytes(ico_bytes([16, 24, 32, 48, 64, 128, 256]))
    print("已產生 icon.png、icon_64.png、icon.ico")


if __name__ == "__main__":
    main()
