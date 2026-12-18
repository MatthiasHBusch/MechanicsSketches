"""Draws the application icon installer/mechanicssketches.ico (Setup, shortcuts, the .msketch file type, the
uninstall entry): a beam on a pinned and a roller support, loaded by a force; white and amber on a blue tile.

Every size is drawn on its own (16, 20, 24, 32, 40, 48, 64, 128, 256 px) with the geometry snapped to that size's
pixel grid, so that the small sizes stay sharp instead of being scaled down from the large one; from 48 px on, the
ground is hatched as in the sketches. Needs Pillow:

    python tools/make_icon.py [--preview DIR]      # --preview also writes DIR/icon-<size>.png, sheet.png, zoom.png

Run it after a change and commit the .ico; the build does not draw it.
"""
import argparse
import pathlib

from PIL import Image, ImageDraw

OUT = pathlib.Path(__file__).resolve().parents[1] / "installer" / "mechanicssketches.ico"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
SS = 8                                   # supersampling: drawn at SS times the size, then averaged down

TILE = (31, 58, 95, 255)                 # dark blue
INK = (255, 255, 255, 255)               # beam, supports, ground
FORCE = (255, 176, 0, 255)               # amber force arrow


def draw(n: int) -> Image.Image:
    """The icon at n x n pixels. The layout is given on a 16 x 16 grid; every coordinate is rounded to a whole pixel
    of the target size (then multiplied by SS for drawing), so edges fall on pixel boundaries."""
    u = n / 16
    hatch = n >= 48
    dy = 0 if hatch else 1               # without hatching the drawing moves down one unit (centred in the tile)

    def px(v: float) -> int:             # grid units -> whole target pixels -> supersampled pixels
        return int(v * u + 0.5) * SS

    def py(v: float) -> int:
        return px(v + dy)

    def even(v: float) -> int:           # a width as an even number of target pixels (>= 2): centred on a boundary
        return max(2, 2 * int(v * u / 2 + 0.5)) * SS

    one = max(SS, px(1))                 # one grid unit, at least one pixel
    img = Image.new("RGBA", (n * SS, n * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, n * SS - 1, n * SS - 1], radius=max(2, px(2.5)), fill=TILE)

    beam_top, beam_bot = py(6), py(8)
    d.rectangle([px(1.5), beam_top, px(14.5) - 1, beam_bot - 1], fill=INK)

    ground_top = py(12)
    half = even(4) // 2
    for cx_units, roller in ((4, False), (12, True)):
        cx = px(cx_units)
        base = ground_top - (one if roller else 0)       # roller: a gap between its base plate and the ground
        d.polygon([(cx, beam_bot), (cx - half, base), (cx + half, base)], fill=INK)
        if roller:
            d.rectangle([cx - half, base - max(SS, px(0.5)), cx + half - 1, base - 1], fill=INK)
        left, right = cx - half - px(0.75), cx + half + px(0.75)
        d.rectangle([left, ground_top, right - 1, ground_top + one - 1], fill=INK)
        if hatch:                                        # short strokes below the ground line, as in the sketches
            step, depth, width = px(1.1), px(1.1), max(SS, px(0.35))
            x = left + step
            while x <= right:
                d.line([(x, ground_top + one), (x - depth, ground_top + one + depth)], fill=INK, width=width)
                x += step

    cx = px(8)
    shaft = even(1.5) // 2
    head_half, head_top = even(4) // 2 + (SS if n < 24 else 0), py(3.25)
    d.rectangle([cx - shaft, py(0.5) if hatch else py(0), cx + shaft - 1, head_top], fill=FORCE)
    d.polygon([(cx - head_half, head_top), (cx + head_half, head_top), (cx, beam_top)], fill=FORCE)
    return img.resize((n, n), Image.BOX)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--preview", type=pathlib.Path, help="also write PNG files of every size into this folder")
    args = ap.parse_args(argv)
    images = [draw(n) for n in SIZES]
    OUT.parent.mkdir(exist_ok=True)
    images[-1].save(OUT, format="ICO", sizes=[(n, n) for n in SIZES], append_images=images[:-1])
    print(OUT)
    if args.preview:
        args.preview.mkdir(parents=True, exist_ok=True)
        sheet = Image.new("RGBA", (sum(SIZES) + 10 * len(SIZES) + 10, 276), (240, 240, 240, 255))
        x = 10
        for n, im in zip(SIZES, images):
            im.save(args.preview / f"icon-{n}.png")
            sheet.alpha_composite(im, (x, 10))
            x += n + 10
        sheet.save(args.preview / "sheet.png")
        small = [(n, im) for n, im in zip(SIZES, images) if n <= 32]   # enlarged without smoothing
        zoom = Image.new("RGBA", (sum(8 * n + 10 for n, _ in small) + 10, 8 * 32 + 20), (240, 240, 240, 255))
        x = 10
        for n, im in small:
            zoom.alpha_composite(im.resize((n * 8, n * 8), Image.NEAREST), (x, 10))
            x += n * 8 + 10
        zoom.save(args.preview / "zoom.png")
        print(args.preview)


if __name__ == "__main__":
    main()
