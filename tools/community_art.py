"""Render the open build's artwork from the bundled CC0 coast photograph."""
from io import BytesIO
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.make_distribution import ART, file_hash


def icon():
    size = 768
    logo = Image.new("RGBA", (size, size))
    mask = Image.new("L", logo.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), 172, fill=255)
    draw = ImageDraw.Draw(logo)
    stops = [(255, 168, 85), (235, 57, 130), (98, 44, 169), (24, 24, 66)]
    for y in range(size):
        position = y * (len(stops) - 1) / size
        a = int(position)
        color = tuple(round(x + (b - x) * (position - a)) for x, b in zip(stops[a], stops[a + 1]))
        draw.line((0, y, size, y), fill=color)
    logo.putalpha(mask)
    # A geometric VI mark. No platform fonts or third-party game graphics.
    draw.polygon([(75, 184), (198, 184), (307, 465), (410, 184),
                  (530, 184), (364, 598), (238, 598)], fill="white")
    draw.rectangle((565, 184, 677, 598), fill="white")
    return logo.resize((256, 256), Image.Resampling.LANCZOS)


def encode(image, fmt, **args):
    data = BytesIO()
    image.save(data, fmt, **args)
    return data.getvalue()


def generate():
    name = "ui/assets/club-coast.webp"
    if file_hash(ROOT / name) != ART[name]:
        raise ValueError("Check the CC0 source photo before building.")
    logo = icon()
    yield "ui/assets/brand.png", encode(logo, "PNG")
    yield "ui/assets/launcher.ico", encode(logo, "ICO", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    with Image.open(ROOT / name) as photo:
        coast = photo.convert("RGB")
    palette = {
        "beach": ("#0d254d", "#ffb784", .10), "rooftop": ("#201847", "#aecefe", .30),
        "sunset": ("#4d1127", "#ffd693", .27), "dusk": ("#221743", "#ac9bf2", .35),
        "dock": ("#042d37", "#b1f3ed", .32), "neon": ("#470d56", "#ff80c7", .29),
        "bay": ("#0d2652", "#9adde6", .30), "mural": ("#481133", "#ffe096", .35),
    }
    gray = ImageOps.grayscale(coast)
    for key, (low, high, ratio) in palette.items():
        graded = Image.blend(coast, ImageOps.colorize(gray, low, high), ratio)
        yield "ui/assets/vi-" + key + ".jpg", encode(graded, "JPEG", quality=88, optimize=True)


if __name__ == "__main__":
    for name, data in generate():
        path = ROOT / name
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"Move your custom file aside before generating {name}.")
        if not path.exists():
            path.write_bytes(data)
    print("Generated the community icon and eight CC0 backgrounds.")
