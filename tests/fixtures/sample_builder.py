"""自动化真实测试样本生成器：在 tests/samples/ 下生成全类别真实文件样本与边界异常样本。"""

from __future__ import annotations

import json
import math
import shutil
import sqlite3
import subprocess
import tarfile
import wave
import zipfile
from pathlib import Path
from typing import Any

import fitz
import pandas as pd
import py7zr
import pyzipper
import trimesh
from docx import Document
from ebooklib import epub
from openpyxl import Workbook
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches, Pt

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = PROJECT_ROOT / "tests" / "samples"
EXPECTED_DIR = PROJECT_ROOT / "tests" / "expected"
REPORTS_DIR = PROJECT_ROOT / "tests" / "reports"


def _find_system_ttf() -> Path | None:
    candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
        Path("/usr/share/yudit/fonts/yudit.ttf"),
        Path("/usr/share/fonts-droid-fallback/truetype/DroidSansFallback.ttf"),
    ]
    for p in candidates:
        if p.exists():
            return p
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if root.exists():
            for p in root.rglob("*.ttf"):
                return p
    return None


def _make_base_image(size: tuple[int, int] = (240, 160), with_alpha: bool = False) -> Image.Image:
    mode = "RGBA" if with_alpha else "RGB"
    bg = (245, 248, 255, 255) if with_alpha else (245, 248, 255)
    img = Image.new(mode, size, bg)
    draw = ImageDraw.Draw(img)
    # Draw crisp geometric gradients & shapes so SSIM/PSNR/edge tests are meaningful
    for x in range(0, size[0], 16):
        color = ((x * 2) % 220 + 20, 110, 210, 255) if with_alpha else ((x * 2) % 220 + 20, 110, 210)
        draw.rectangle([x, 12, x + 12, 60], fill=color)
    draw.ellipse([24, 72, 110, 148], fill=(230, 80, 60, 200) if with_alpha else (230, 80, 60))
    draw.rectangle([125, 76, 220, 144], fill=(40, 160, 95, 180) if with_alpha else (40, 160, 95))
    if with_alpha:
        # Leave a transparent corner badge to verify alpha preservation
        draw.rectangle([0, 0, 24, 24], fill=(0, 0, 0, 0))
    return img


def build_image_samples(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "images"
    d.mkdir(parents=True, exist_ok=True)

    rgb = _make_base_image((240, 160), with_alpha=False)
    rgba = _make_base_image((240, 160), with_alpha=True)

    # JPG with minimal EXIF tag
    exif = rgb.getexif()
    exif[271] = "UniversalConverterTestCam"  # Make
    exif[272] = "Phase7-Model"               # Model
    jpg_path = d / "sample.jpg"
    rgb.save(jpg_path, format="JPEG", quality=92, exif=exif.tobytes())
    out["jpg"] = str(jpg_path)

    png_path = d / "sample_alpha.png"
    rgba.save(png_path, format="PNG")
    out["png"] = str(png_path)

    webp_path = d / "sample.webp"
    rgb.save(webp_path, format="WEBP", quality=90)
    out["webp"] = str(webp_path)

    bmp_path = d / "sample.bmp"
    rgb.save(bmp_path, format="BMP")
    out["bmp"] = str(bmp_path)

    tiff_path = d / "sample.tiff"
    rgb.save(tiff_path, format="TIFF")
    out["tiff"] = str(tiff_path)

    gif_path = d / "sample.gif"
    rgb.save(gif_path, format="GIF")
    out["gif"] = str(gif_path)

    ico_path = d / "sample.ico"
    rgba.resize((64, 64)).save(ico_path, format="ICO", sizes=[(64, 64)])
    out["ico"] = str(ico_path)

    svg_path = d / "sample.svg"
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="160" viewBox="0 0 240 160">'
        '<rect width="240" height="160" fill="#eef4ff"/>'
        '<circle cx="70" cy="80" r="42" fill="#e6503c"/>'
        '<rect x="130" y="38" width="84" height="84" rx="10" fill="#28a05f"/>'
        '<text x="20" y="26" font-size="16" fill="#1b2a4a">Universal Converter SVG</text>'
        "</svg>",
        encoding="utf-8",
    )
    out["svg"] = str(svg_path)

    # Optional AVIF & HEIC via Pillow plugins
    try:
        import pillow_avif  # noqa: F401
        avif_path = d / "sample.avif"
        rgb.save(avif_path, format="AVIF", quality=85)
        out["avif"] = str(avif_path)
    except Exception:
        pass

    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        heic_path = d / "sample.heic"
        rgb.save(heic_path, format="HEIF", quality=85)
        out["heic"] = str(heic_path)
    except Exception:
        pass

    return out


def build_pdf_samples(root: Path, image_paths: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "pdf"
    d.mkdir(parents=True, exist_ok=True)

    # 1. Native text PDF
    text_pdf = d / "sample_text.pdf"
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 80), "Universal Converter Phase 7 Quality Test", fontsize=18)
    page.insert_text((72, 120), "This is a native searchable PDF document with structured lines.", fontsize=12)
    page.insert_text((72, 150), "Metric A: 99.5%  |  Metric B: 1024 KB  |  Status: Verified", fontsize=11)
    doc.save(text_pdf)
    doc.close()
    out["pdf_text"] = str(text_pdf)

    # 2. Multi-page mixed PDF (text + image + table-like grid)
    multi_pdf = d / "sample_multipage.pdf"
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 72), "Page 1 - Executive Summary & Embedded Image", fontsize=16)
    p1.insert_text((72, 110), "Item\tQty\tPrice\nAlpha\t10\t25.00\nBeta\t20\t40.50", fontsize=11)
    if "jpg" in image_paths:
        p1.insert_image(fitz.Rect(72, 200, 312, 360), filename=image_paths["jpg"])
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 72), "Page 2 - Appendix Data", fontsize=16)
    p2.insert_text((72, 110), "Second page confirms multi-page extraction and page-count fidelity.", fontsize=12)
    doc.save(multi_pdf)
    doc.close()
    out["pdf_multipage"] = str(multi_pdf)

    # 3. Scanned-like PDF (image-only, no text layer)
    scanned_pdf = d / "sample_scanned.pdf"
    scan_img = Image.new("RGB", (600, 220), (255, 255, 255))
    draw = ImageDraw.Draw(scan_img)
    draw.rectangle([20, 20, 580, 200], outline=(30, 30, 30), width=3)
    draw.text((48, 80), "SCANNED DOCUMENT 2026 TEST 12345", fill=(0, 0, 0))
    scan_png = d / "_scan_tmp.png"
    scan_img.save(scan_png)
    doc = fitz.open()
    p = doc.new_page(width=595, height=300)
    p.insert_image(fitz.Rect(40, 40, 555, 240), filename=str(scan_png))
    doc.save(scanned_pdf)
    doc.close()
    scan_png.unlink(missing_ok=True)
    out["pdf_scanned"] = str(scanned_pdf)

    # 4. Encrypted PDF
    enc_pdf = d / "sample_encrypted.pdf"
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 80), "Confidential Encrypted PDF Content", fontsize=14)
    doc.save(
        enc_pdf,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="secret123",
        owner_pw="owner123",
    )
    doc.close()
    out["pdf_encrypted"] = str(enc_pdf)

    return out


def build_office_samples(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "office"
    d.mkdir(parents=True, exist_ok=True)

    # DOCX
    docx_path = d / "sample.docx"
    doc = Document()
    doc.add_heading("Universal Converter 办公文档测试", level=1)
    doc.add_paragraph("本文件用于测试 DOCX 与 PDF、HTML、Markdown、TXT、ODT、RTF 的双向转换质量。")
    tbl = doc.add_table(rows=3, cols=3)
    rows = [("指标", "测试值", "状态"), ("页数", "1", "通过"), ("编码", "UTF-8", "通过")]
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            tbl.cell(r_idx, c_idx).text = val
    doc.save(docx_path)
    out["docx"] = str(docx_path)

    # XLSX
    xlsx_path = d / "sample.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Metrics"
    ws.append(["Engine", "Format", "PassRate", "AvgMs"])
    ws.append(["pillow_image", "PNG->WEBP", 100.0, 12.5])
    ws.append(["pdf_engine", "PDF->TXT", 100.0, 18.2])
    ws.append(["audio_engine", "WAV->MP3", 100.0, 95.0])
    ws2 = wb.create_sheet("Summary")
    ws2.append(["Total", "=COUNTA(Metrics!A2:A4)"])
    wb.save(xlsx_path)
    out["xlsx"] = str(xlsx_path)

    # PPTX
    pptx_path = d / "sample.pptx"
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "Universal Converter Phase 7"
    s1.placeholders[1].text = "Automated Compatibility & Quality Evaluation"
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "Core Metrics"
    tf = s2.placeholders[1].text_frame
    tf.text = "SSIM / PSNR for images"
    p = tf.add_paragraph()
    p.text = "FFprobe verification for audio/video"
    p.font.size = Pt(18)
    prs.save(pptx_path)
    out["pptx"] = str(pptx_path)

    # CSV
    csv_path = d / "sample.csv"
    csv_path.write_text(
        "id,name,score,category\n1,Alpha,98.5,image\n2,Beta,95.0,pdf\n3,Gamma,92.3,audio\n",
        encoding="utf-8",
    )
    out["csv"] = str(csv_path)

    # RTF
    rtf_path = d / "sample.rtf"
    rtf_path.write_text(
        r"{\rtf1\ansi\deff0 {\fonttbl {\f0 Arial;}} \f0\fs24 Universal Converter RTF Sample.\par Second line for verification.}",
        encoding="utf-8",
    )
    out["rtf"] = str(rtf_path)

    # MD, HTML, TXT
    md_path = d / "sample.md"
    md_path.write_text(
        "# Universal Converter Test\n\n- Item 1: **Markdown** conversion\n- Item 2: UTF-8 中文支持\n",
        encoding="utf-8",
    )
    out["md"] = str(md_path)

    html_path = d / "sample.html"
    html_path.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><title>Sample</title></head>"
        "<body><h1>Universal Converter HTML</h1><p>Structured paragraph with 中文内容.</p></body></html>",
        encoding="utf-8",
    )
    out["html"] = str(html_path)

    txt_path = d / "sample.txt"
    txt_path.write_text(
        "Universal Converter Plain Text Sample\nLine 2: 质量验证与兼容性测试。\n",
        encoding="utf-8",
    )
    out["txt"] = str(txt_path)

    return out


def build_media_samples(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "media"
    d.mkdir(parents=True, exist_ok=True)

    # Pure Python WAV (1.5s 440Hz mono 44.1kHz 16-bit) so it works even without ffmpeg
    wav_path = d / "sample.wav"
    sr = 44100
    duration = 1.5
    n_samples = int(sr * duration)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(16000 * math.sin(2.0 * math.pi * 440.0 * i / sr))
            frames.extend(val.to_bytes(2, byteorder="little", signed=True))
        wf.writeframes(bytes(frames))
    out["wav"] = str(wav_path)

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        mp3_path = d / "sample.mp3"
        subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(wav_path), "-b:a", "128k", str(mp3_path)],
            check=True,
            capture_output=True,
        )
        out["mp3"] = str(mp3_path)

        mp4_path = d / "sample.mp4"
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-f", "lavfi", "-i", "testsrc=duration=1.5:size=320x240:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5:sample_rate=44100",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(mp4_path),
            ],
            check=True,
            capture_output=True,
        )
        out["mp4"] = str(mp4_path)

    return out


def build_archive_samples(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "archives"
    d.mkdir(parents=True, exist_ok=True)

    payload_a = d / "_payload_a.txt"
    payload_b = d / "_payload_中文.txt"
    payload_a.write_text("Archive payload A - Universal Converter", encoding="utf-8")
    payload_b.write_text("压缩包中文文件名内容测试", encoding="utf-8")

    # Standard ZIP (with Chinese entry)
    zip_path = d / "sample.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(payload_a, arcname="a.txt")
        zf.write(payload_b, arcname="中文目录/中文文件.txt")
    out["zip"] = str(zip_path)

    # 7Z
    z7_path = d / "sample.7z"
    with py7zr.SevenZipFile(z7_path, "w") as sz:
        sz.write(payload_a, arcname="a.txt")
    out["7z"] = str(z7_path)

    # TAR & TAR.GZ
    tar_path = d / "sample.tar"
    with tarfile.open(tar_path, "w") as tf:
        tf.add(payload_a, arcname="a.txt")
    out["tar"] = str(tar_path)

    tgz_path = d / "sample.tar.gz"
    with tarfile.open(tgz_path, "w:gz") as tf:
        tf.add(payload_a, arcname="a.txt")
    out["tar_gz"] = str(tgz_path)

    # Empty ZIP
    empty_zip = d / "sample_empty.zip"
    with zipfile.ZipFile(empty_zip, "w"):
        pass
    out["zip_empty"] = str(empty_zip)

    # Password-protected AES ZIP
    pwd_zip = d / "sample_password.zip"
    with pyzipper.AESZipFile(pwd_zip, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zf:
        zf.setpassword(b"pass1234")
        zf.writestr("secret.txt", "Top secret archive content")
    out["zip_password"] = str(pwd_zip)

    # Nested ZIP
    nested_zip = d / "sample_nested.zip"
    with zipfile.ZipFile(nested_zip, "w") as zf:
        zf.write(zip_path, arcname="inner.zip")
    out["zip_nested"] = str(nested_zip)

    # Corrupt ZIP
    corrupt_zip = d / "sample_corrupt.zip"
    corrupt_zip.write_bytes(b"PK\x03\x04CORRUPTED_BINARY_STREAM_0000")
    out["zip_corrupt"] = str(corrupt_zip)

    # ZIP-slip malicious archive (for security test)
    slip_zip = d / "sample_zipslip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../../evil_escape.txt", "malicious payload")
    out["zip_slip"] = str(slip_zip)

    payload_a.unlink(missing_ok=True)
    payload_b.unlink(missing_ok=True)
    return out


def build_pro_samples(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "pro"
    d.mkdir(parents=True, exist_ok=True)

    # 3D meshes via trimesh
    mesh = trimesh.creation.icosphere(subdivisions=2, radius=1.0)
    obj_path = d / "sample.obj"
    stl_path = d / "sample.stl"
    glb_path = d / "sample.glb"
    ply_path = d / "sample.ply"
    mesh.export(obj_path)
    mesh.export(stl_path)
    mesh.export(glb_path)
    mesh.export(ply_path)
    out["obj"] = str(obj_path)
    out["stl"] = str(stl_path)
    out["glb"] = str(glb_path)
    out["ply"] = str(ply_path)

    # EPUB
    epub_path = d / "sample.epub"
    book = epub.EpubBook()
    book.set_identifier("uc-phase7-sample")
    book.set_title("Universal Converter Sample Book")
    book.set_language("zh")
    book.add_author("Universal Converter QA")
    c1 = epub.EpubHtml(title="第一章", file_name="chap_01.xhtml", lang="zh")
    c1.content = "<h1>第一章：测试章节</h1><p>这是用于测试电子书转换质量的正文内容。</p>"
    book.add_item(c1)
    book.toc = (epub.Link("chap_01.xhtml", "第一章", "ch1"),)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", c1]
    epub.write_epub(str(epub_path), book)
    out["epub"] = str(epub_path)

    # Real system TTF font
    sys_ttf = _find_system_ttf()
    if sys_ttf:
        ttf_path = d / "sample.ttf"
        shutil.copy2(sys_ttf, ttf_path)
        out["ttf"] = str(ttf_path)

    # Structured data: JSON, XML, YAML, Parquet, SQLite
    records = [
        {"id": 1, "engine": "pillow_image", "score": 99.2, "active": True},
        {"id": 2, "engine": "pdf_engine", "score": 96.5, "active": True},
        {"id": 3, "engine": "audio_engine", "score": 98.0, "active": True},
    ]
    json_path = d / "sample.json"
    json_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    out["json"] = str(json_path)

    xml_path = d / "sample.xml"
    xml_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<records>\n"
        '  <item id="1"><engine>pillow_image</engine><score>99.2</score></item>\n'
        '  <item id="2"><engine>pdf_engine</engine><score>96.5</score></item>\n'
        "</records>\n",
        encoding="utf-8",
    )
    out["xml"] = str(xml_path)

    yaml_path = d / "sample.yaml"
    yaml_path.write_text(
        "- id: 1\n  engine: pillow_image\n  score: 99.2\n- id: 2\n  engine: pdf_engine\n  score: 96.5\n",
        encoding="utf-8",
    )
    out["yaml"] = str(yaml_path)

    df = pd.DataFrame(records)
    parquet_path = d / "sample.parquet"
    df.to_parquet(parquet_path, index=False)
    out["parquet"] = str(parquet_path)

    sqlite_path = d / "sample.sqlite"
    if sqlite_path.exists():
        sqlite_path.unlink()
    conn = sqlite3.connect(sqlite_path)
    df.to_sql("records", conn, index=False, if_exists="replace")
    conn.close()
    out["sqlite"] = str(sqlite_path)

    return out


def build_edge_samples(root: Path, image_paths: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    d = root / "edge"
    d.mkdir(parents=True, exist_ok=True)

    zh_txt = d / "中文测试_报告.txt"
    zh_txt.write_text("中文路径与 UTF-8 内容转换验证。\n第二行测试。", encoding="utf-8")
    out["zh_txt"] = str(zh_txt)

    if "png" in image_paths:
        zh_png = d / "中文图片_样本.png"
        shutil.copy2(image_paths["png"], zh_png)
        out["zh_png"] = str(zh_png)

        special_png = d / "sample (v2) [test] #1.png"
        shutil.copy2(image_paths["png"], special_png)
        out["special_png"] = str(special_png)

    empty_file = d / "empty_0bytes.png"
    empty_file.write_bytes(b"")
    out["empty_png"] = str(empty_file)

    corrupt_jpg = d / "corrupt_fake.jpg"
    corrupt_jpg.write_bytes(b"\xff\xd8\xff\xe0NOT_A_REAL_JPEG_STREAM_99999")
    out["corrupt_jpg"] = str(corrupt_jpg)

    return out


def build_all_samples(root: Path = SAMPLES_DIR) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    images = build_image_samples(root)
    pdfs = build_pdf_samples(root, images)
    office = build_office_samples(root)
    media = build_media_samples(root)
    archives = build_archive_samples(root)
    pro = build_pro_samples(root)
    edge = build_edge_samples(root, images)

    manifest = {
        "images": images,
        "pdf": pdfs,
        "office": office,
        "media": media,
        "archives": archives,
        "pro": pro,
        "edge": edge,
        "total_files": sum(len(g) for g in (images, pdfs, office, media, archives, pro, edge)),
    }
    (EXPECTED_DIR / "corpus_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest


if __name__ == "__main__":
    result = build_all_samples()
    print(f"Generated {result['total_files']} real test samples in {SAMPLES_DIR}")
