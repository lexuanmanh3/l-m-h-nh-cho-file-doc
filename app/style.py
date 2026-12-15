"""Sample images that define the visual style Muse should follow. Kept on the local machine only."""
import io
from pathlib import Path

from PIL import Image, ImageOps

MAX_STYLE_IMAGES = 3


def style_dir(data_dir):
    return Path(data_dir) / "style"


def list_images(data_dir):
    folder = style_dir(data_dir)
    return sorted(folder.glob("style-*.png")) if folder.exists() else []


def add_image(data_dir, raw):
    """Store a sample as a clean PNG (no metadata, at most 1600 px). Returns its file name."""
    images = list_images(data_dir)
    if len(images) >= MAX_STYLE_IMAGES:
        raise ValueError(f"Tối đa {MAX_STYLE_IMAGES} ảnh mẫu; bấm Xóa ảnh mẫu để thay bộ mới")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise ValueError("File không phải ảnh hợp lệ") from None
    image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    clean = Image.frombytes("RGB", image.size, image.tobytes())
    folder = style_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    number = max([int(p.stem.split("-")[1]) for p in images] + [0]) + 1
    path = folder / f"style-{number}.png"
    clean.save(path, format="PNG")
    return path.name


def clear(data_dir):
    for path in list_images(data_dir):
        path.unlink()


def palette(paths, colors=5):
    """Main colours across the samples, as hex codes, most common first."""
    counts = {}
    for path in paths:
        with Image.open(path) as image:
            small = image.convert("RGB").resize((96, 96))
            quantized = small.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
            palette_values = quantized.getpalette()
            for count, index in quantized.getcolors():
                r, g, b = palette_values[index * 3:index * 3 + 3]
                key = f"#{r:02x}{g:02x}{b:02x}"
                counts[key] = counts.get(key, 0) + count
    return [color for color, _ in sorted(counts.items(), key=lambda item: -item[1])][:colors]


def style_request(paths, description=""):
    """The sentence added to every Muse request so it follows the samples."""
    parts = []
    if paths:
        parts.append(f"Làm đúng phong cách của {len(paths)} ảnh mẫu đính kèm: bố cục, màu sắc, kiểu chữ, "
                     "kiểu minh họa và cách trình bày.")
        colors = palette(paths)
        if colors:
            parts.append("Màu chủ đạo của mẫu: " + ", ".join(colors) + ".")
    if description.strip():
        parts.append("Mô tả phong cách: " + description.strip())
    if parts:
        parts.append("Ảnh ngang 16:9, mỗi ảnh là một khung riêng, không ghép nhiều ảnh vào một.")
    return " ".join(parts)


def describe_locally(paths):
    """A plain description from the pixels, used when the AI site cannot be asked."""
    if not paths:
        return ""
    colors = palette(paths)
    brightness, wide = [], 0
    for path in paths:
        with Image.open(path) as image:
            gray = image.convert("L").resize((64, 64))
            brightness.append(sum(gray.getdata()) / (64 * 64))
            wide += image.width > image.height * 1.2
    tone = "nền sáng" if sum(brightness) / len(brightness) > 150 else (
        "nền tối" if sum(brightness) / len(brightness) < 90 else "độ sáng trung bình")
    shape = "khung ngang" if wide * 2 >= len(paths) else "khung dọc/vuông"
    return (f"{tone.capitalize()}, {shape}. Màu chủ đạo: {', '.join(colors)}. "
            "Giữ cùng bố cục, kiểu chữ và kiểu minh họa như ảnh mẫu.")
