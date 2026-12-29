"""生成多分辨率 Windows .ico 与 PNG 应用图标（Fluent Design 风格）。"""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def generate_app_icon(assets_dir: Path) -> tuple[Path, Path]:
    assets_dir.mkdir(parents=True, exist_ok=True)
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Fluent 圆角渐变底板（蓝紫深色科技感）
    margin = 24
    radius = 96
    for y in range(margin, size - margin):
        t = (y - margin) / (size - 2 * margin)
        r = int(16 + t * 28)
        g = int(110 + t * 48)
        b = int(218 - t * 22)
        draw.line([(margin, y), (size - margin, y)], fill=(r, g, b, 255))

    # 圆角蒙版
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([margin, margin, size - margin, size - margin], radius=radius, fill=255)
    base = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base.paste(img, (0, 0), mask)

    d = ImageDraw.Draw(base)
    # 双向转换箭头几何徽标
    white = (255, 255, 255, 255)
    soft = (210, 236, 255, 235)
    d.rounded_rectangle([118, 174, 344, 212], radius=18, fill=white)
    d.polygon([(324, 134), (404, 193), (324, 252)], fill=white)

    d.rounded_rectangle([168, 300, 394, 338], radius=18, fill=soft)
    d.polygon([(188, 260), (108, 319), (188, 378)], fill=soft)

    png_path = assets_dir / "UniversalConverter.png"
    ico_path = assets_dir / "UniversalConverter.ico"
    base.save(png_path, format="PNG")
    base.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return ico_path, png_path


if __name__ == "__main__":
    root = Path(__file__).resolve().parent / "assets"
    ico, png = generate_app_icon(root)
    print(f"Generated: {ico} & {png}")
