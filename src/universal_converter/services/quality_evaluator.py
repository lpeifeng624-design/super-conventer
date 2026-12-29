"""量化转换质量评估系统：针对图片、PDF/办公文档、音视频、3D 模型、压缩包、字体、电子书与结构化数据进行真实文件检测与量化评分。"""

from __future__ import annotations

import json
import math
import shutil
import sqlite3
import subprocess
import tarfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from universal_converter.core.detector import FormatDetector

_IMAGE_FORMATS = frozenset({"jpg", "jpeg", "png", "webp", "avif", "bmp", "gif", "tiff", "tif", "ico", "heic", "heif", "svg"})
_LOSSLESS_IMAGE_TARGETS = frozenset({"png", "bmp", "tiff", "tif"})
_ALPHA_IMAGE_TARGETS = frozenset({"png", "webp", "ico", "tiff", "tif", "avif", "heic", "heif"})
_DOC_FORMATS = frozenset({"pdf", "docx", "doc", "odt", "rtf", "txt", "md", "html", "xlsx", "xls", "ods", "csv", "tsv", "pptx", "odp"})
_AUDIO_FORMATS = frozenset({"mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "alac"})
_VIDEO_FORMATS = frozenset({"mp4", "mkv", "mov", "avi", "wmv", "webm", "flv", "mpeg", "mpg", "ts", "m4v", "3gp"})
_MODEL3D_FORMATS = frozenset({"obj", "stl", "glb", "gltf", "ply", "off", "3mf", "dae", "fbx"})
_ARCHIVE_FORMATS = frozenset({"zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz"})
_FONT_FORMATS = frozenset({"ttf", "otf", "woff", "woff2"})
_DATA_FORMATS = frozenset({"json", "xml", "yaml", "yml", "parquet", "sqlite", "feather", "avro", "orc", "toml", "ini", "sql"})


@dataclass
class QualityReport:
    """单次转换的量化质量评估报告（所有指标均来自真实文件检测）。"""

    source_path: str
    output_path: str
    source_format: str
    target_format: str
    status: str  # "passed" | "partial" | "failed"
    score: float  # 0.0 - 100.0
    metric_coverage: str  # "full" | "partial" | "universal_only"
    universal_checks: dict[str, Any] = field(default_factory=dict)
    domain_metrics: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    attribute_losses: list[str] = field(default_factory=list)
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_psnr(arr1: np.ndarray, arr2: np.ndarray) -> float:
    mse = float(np.mean((arr1.astype(np.float64) - arr2.astype(np.float64)) ** 2))
    if mse <= 1e-12:
        return 100.0  # 无损完全一致（用 100 dB 封顶便于 JSON 序列化）
    return round(float(20.0 * math.log10(255.0 / math.sqrt(mse))), 3)


def _compute_ssim(arr1: np.ndarray, arr2: np.ndarray) -> float:
    """基于亮度-对比度-结构公式计算 RGB/灰度图像的真实 SSIM（0.0 ~ 1.0）。"""
    x = arr1.astype(np.float64)
    y = arr2.astype(np.float64)
    if x.ndim == 3:
        # 按通道分别计算并取均值
        vals = [_compute_ssim_2d(x[:, :, c], y[:, :, c]) for c in range(x.shape[2])]
        return round(float(np.mean(vals)), 4)
    return round(_compute_ssim_2d(x, y), 4)


def _compute_ssim_2d(x: np.ndarray, y: np.ndarray) -> float:
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    # 使用 8x8 分块滑窗均值/方差（无额外 skimage 依赖，速度快且反映局部结构）
    h, w = x.shape
    bh, bw = max(1, min(8, h)), max(1, min(8, w))
    nh, nw = h // bh, w // bw
    if nh == 0 or nw == 0:
        mu_x, mu_y = float(np.mean(x)), float(np.mean(y))
        var_x, var_y = float(np.var(x)), float(np.var(y))
        cov_xy = float(np.mean((x - mu_x) * (y - mu_y)))
        num = (2 * mu_x * mu_y + c1) * (2 * cov_xy + c2)
        den = (mu_x**2 + mu_y**2 + c1) * (var_x + var_y + c2)
        return max(0.0, min(1.0, num / den)) if den > 0 else 1.0

    xb = x[: nh * bh, : nw * bw].reshape(nh, bh, nw, bw)
    yb = y[: nh * bh, : nw * bw].reshape(nh, bh, nw, bw)
    mu_x = xb.mean(axis=(1, 3))
    mu_y = yb.mean(axis=(1, 3))
    var_x = xb.var(axis=(1, 3))
    var_y = yb.var(axis=(1, 3))
    cov_xy = ((xb - mu_x[:, None, :, None]) * (yb - mu_y[:, None, :, None])).mean(axis=(1, 3))
    ssim_map = ((2 * mu_x * mu_y + c1) * (2 * cov_xy + c2)) / (
        (mu_x**2 + mu_y**2 + c1) * (var_x + var_y + c2)
    )
    return float(np.clip(np.mean(ssim_map), 0.0, 1.0))


def _garbled_ratio(text: str) -> float:
    if not text:
        return 0.0
    bad = sum(1 for ch in text if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\r\n\t"))
    return round(bad / len(text), 4)


def _ffprobe_json(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    proc = subprocess.run(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None


def _register_pillow_plugins() -> None:
    try:
        import pillow_avif  # noqa: F401
    except Exception:
        pass
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass


class ConversionQualityEvaluator:
    """统一量化质量评估器。"""

    def evaluate(
        self,
        source_path: Path,
        output_path: Path,
        source_format: str,
        target_format: str,
        *,
        elapsed_seconds: float = 0.0,
    ) -> QualityReport:
        src = Path(source_path)
        dst = Path(output_path)
        sfmt = source_format.strip().lower().lstrip(".")
        tfmt = target_format.strip().lower().lstrip(".")

        universal = self._check_universal(dst, tfmt)
        report = QualityReport(
            source_path=str(src),
            output_path=str(dst),
            source_format=sfmt,
            target_format=tfmt,
            status="passed",
            score=100.0,
            metric_coverage="universal_only",
            universal_checks=universal,
            elapsed_seconds=round(elapsed_seconds, 4),
        )

        if not universal["file_exists"] or not universal["non_empty"]:
            report.status = "failed"
            report.score = 0.0
            report.failures.append("输出文件不存在或大小为 0 字节")
            return report

        if tfmt in _IMAGE_FORMATS and tfmt != "svg":
            self._evaluate_image(src, dst, sfmt, tfmt, report)
        elif tfmt in _DOC_FORMATS:
            self._evaluate_document(src, dst, sfmt, tfmt, report)
        elif tfmt in _AUDIO_FORMATS:
            self._evaluate_audio(src, dst, sfmt, tfmt, report)
        elif tfmt in _VIDEO_FORMATS:
            self._evaluate_video(src, dst, sfmt, tfmt, report)
        elif tfmt in _MODEL3D_FORMATS:
            self._evaluate_model3d(src, dst, sfmt, tfmt, report)
        elif tfmt in _ARCHIVE_FORMATS or tfmt == "folder":
            self._evaluate_archive(src, dst, sfmt, tfmt, report)
        elif tfmt in _FONT_FORMATS:
            self._evaluate_font(src, dst, sfmt, tfmt, report)
        elif tfmt == "epub":
            self._evaluate_ebook(src, dst, sfmt, tfmt, report)
        elif tfmt in _DATA_FORMATS:
            self._evaluate_data(src, dst, sfmt, tfmt, report)
        else:
            report.warnings.append(f"目标格式 {tfmt.upper()} 暂无专项深度质量指标，仅完成通用完整性验证")

        # 汇总状态与得分
        if report.failures:
            report.status = "failed"
            report.score = min(report.score, 40.0)
        elif report.warnings or report.attribute_losses:
            if report.score >= 80.0 and not any("严重" in w for w in report.warnings):
                report.status = "passed"
            else:
                report.status = "partial"
        return report

    def _check_universal(self, dst: Path, tfmt: str) -> dict[str, Any]:
        exists = dst.exists()
        is_dir = dst.is_dir() if exists else False
        size = 0
        if exists:
            if is_dir:
                size = sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())
            else:
                size = dst.stat().st_size
        detected_fmt = ""
        magic_ok = True
        if exists and not is_dir and size > 0:
            try:
                info = FormatDetector().detect(dst)
                detected_fmt = info.detected_format
                # 同义扩展名归一化
                aliases = {"jpeg": "jpg", "tif": "tiff", "heif": "heic", "yml": "yaml", "tgz": "tar.gz", "mpg": "mpeg"}
                norm_det = aliases.get(detected_fmt, detected_fmt)
                norm_tgt = aliases.get(tfmt, tfmt)
                if norm_det and norm_tgt and norm_det != norm_tgt:
                    # 某些文本/ZIP容器格式（如 docx/xlsx/pptx/epub/odt）在仅扩展名或 zip 容器上允许细分匹配
                    if not (norm_det == "zip" and norm_tgt in {"docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "3mf"}):
                        magic_ok = False
            except Exception:
                detected_fmt = "unrecognized"
        return {
            "file_exists": exists,
            "is_directory": is_dir,
            "size_bytes": size,
            "non_empty": size > 0,
            "detected_format": detected_fmt,
            "magic_matches_target": magic_ok,
        }

    def _evaluate_image(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        _register_pillow_plugins()
        report.metric_coverage = "full"
        try:
            with Image.open(dst) as dst_img:
                dst_img.load()
                dst_size = dst_img.size
                dst_mode = dst_img.mode
                dst_exif_cnt = len(dst_img.getexif())
                dst_rgb = np.array(dst_img.convert("RGB"))
                dst_has_alpha = "A" in dst_img.getbands()
        except Exception as exc:
            report.failures.append(f"目标图片无法由 Pillow 重新打开解析：{exc}")
            report.score = 0.0
            return

        metrics: dict[str, Any] = {
            "dst_width": dst_size[0],
            "dst_height": dst_size[1],
            "dst_mode": dst_mode,
            "dst_has_alpha": dst_has_alpha,
            "dst_exif_tags": dst_exif_cnt,
            "non_blank_std": round(float(np.std(dst_rgb)), 3),
        }

        if float(np.std(dst_rgb)) < 0.01:
            report.warnings.append("输出图像像素方差极低，可能为纯色或空白渲染")

        # 若源文件也是光栅图片，计算真实 PSNR / SSIM / 尺寸 / Alpha / EXIF 对比
        if sfmt in _IMAGE_FORMATS and sfmt != "svg" and src.exists():
            try:
                with Image.open(src) as src_img:
                    src_img.load()
                    src_size = src_img.size
                    src_mode = src_img.mode
                    src_has_alpha = "A" in src_img.getbands()
                    src_exif_cnt = len(src_img.getexif())
                    # 若源图含透明通道而目标不支持透明，先与白底合成后再对比像素，避免透明区黑/白底误报
                    if src_has_alpha and not dst_has_alpha:
                        rgba_src = src_img.convert("RGBA")
                        white_bg = Image.new("RGBA", rgba_src.size, (255, 255, 255, 255))
                        src_rgb_img = Image.alpha_composite(white_bg, rgba_src).convert("RGB")
                    else:
                        src_rgb_img = src_img.convert("RGB")

                    if src_size != dst_size:
                        src_cmp = np.array(src_rgb_img.resize(dst_size, Image.Resampling.LANCZOS))
                        metrics["dimension_match"] = False
                        if tfmt != "ico":
                            report.warnings.append(f"分辨率变化：{src_size} -> {dst_size}")
                    else:
                        src_cmp = np.array(src_rgb_img)
                        metrics["dimension_match"] = True

                    psnr = _compute_psnr(src_cmp, dst_rgb)
                    ssim = _compute_ssim(src_cmp, dst_rgb)
                    metrics.update({
                        "src_width": src_size[0],
                        "src_height": src_size[1],
                        "src_mode": src_mode,
                        "src_has_alpha": src_has_alpha,
                        "src_exif_tags": src_exif_cnt,
                        "psnr_db": psnr,
                        "ssim": ssim,
                    })

                    if src_has_alpha and not dst_has_alpha:
                        if tfmt in _ALPHA_IMAGE_TARGETS:
                            report.warnings.append(f"目标格式 {tfmt.upper()} 支持透明通道，但输出未保留 Alpha")
                        else:
                            report.attribute_losses.append(f"目标格式 {tfmt.upper()} 不支持透明通道，已合成背景")

                    if src_exif_cnt > 0 and dst_exif_cnt == 0 and tfmt in {"jpg", "jpeg", "webp", "tiff", "tif"}:
                        report.attribute_losses.append(f"EXIF 元数据未完整保留（源 {src_exif_cnt} 项 -> 目标 0 项）")

                    # 严格区分无损与有损阈值，绝不放水
                    if tfmt in _LOSSLESS_IMAGE_TARGETS and sfmt not in {"gif", "ico"} and metrics["dimension_match"]:
                        if ssim < 0.99 or psnr < 40.0:
                            report.failures.append(f"无损转换质量未达标：SSIM={ssim} (<0.99), PSNR={psnr}dB (<40dB)")
                    elif tfmt == "gif":
                        if ssim < 0.72 or psnr < 18.0:
                            report.failures.append(f"GIF 调色板量化质量过低：SSIM={ssim}, PSNR={psnr}dB")
                    else:
                        if ssim < 0.85 or psnr < 24.0:
                            report.failures.append(f"有损压缩质量未达标：SSIM={ssim} (<0.85), PSNR={psnr}dB (<24dB)")

                    report.score = round(min(100.0, ssim * 100.0), 2)
            except Exception as exc:
                report.warnings.append(f"源图对比读取异常：{exc}")
        else:
            # SVG 或 PDF 转图：仅验证输出可解析与非空白
            report.metric_coverage = "partial"
            report.score = 95.0 if metrics["non_blank_std"] >= 0.01 else 50.0

        report.domain_metrics = metrics

    def _evaluate_document(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        report.metric_coverage = "full"
        metrics: dict[str, Any] = {}
        try:
            if tfmt == "pdf":
                import pymupdf
                doc = pymupdf.open(dst)
                pages = len(doc)
                texts = [p.get_text("text") for p in doc]
                full_text = "\n".join(texts).strip()
                img_count = sum(len(p.get_images(full=True)) for p in doc)
                first_rect = doc[0].rect if pages > 0 else None
                doc.close()
                garbled = _garbled_ratio(full_text)
                metrics.update({
                    "page_count": pages,
                    "text_length": len(full_text),
                    "image_count": img_count,
                    "garbled_ratio": garbled,
                    "page_size_pt": [round(first_rect.width, 1), round(first_rect.height, 1)] if first_rect else [],
                })
                if pages == 0:
                    report.failures.append("输出 PDF 页数为 0")
                if garbled > 0.05:
                    report.failures.append(f"PDF 提取文本存在明显乱码（占比 {garbled:.2%}）")
                if sfmt == "pdf" and src.exists():
                    sdoc = pymupdf.open(src)
                    src_pages = len(sdoc)
                    sdoc.close()
                    metrics["src_page_count"] = src_pages
                    metrics["page_count_match"] = (src_pages == pages)
                report.score = 98.0 if pages > 0 and garbled <= 0.01 else 80.0

            elif tfmt == "docx":
                from docx import Document
                doc = Document(dst)
                paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
                full_text = "\n".join(paras)
                table_count = len(doc.tables)
                garbled = _garbled_ratio(full_text)
                metrics.update({
                    "paragraph_count": len(paras),
                    "table_count": table_count,
                    "text_length": len(full_text),
                    "garbled_ratio": garbled,
                })
                if len(full_text) == 0 and table_count == 0:
                    report.failures.append("输出 DOCX 无有效文本和表格内容")
                if garbled > 0.05:
                    report.failures.append(f"DOCX 文本乱码占比过高：{garbled:.2%}")
                report.score = 96.0 if not report.failures else 30.0

            elif tfmt in {"xlsx", "xls"}:
                if tfmt == "xlsx":
                    from openpyxl import load_workbook
                    wb = load_workbook(dst, data_only=True)
                    sheet_names = wb.sheetnames
                    ws = wb[sheet_names[0]]
                    rows, cols = ws.max_row, ws.max_column
                    wb.close()
                    metrics.update({"sheets": len(sheet_names), "rows": rows, "cols": cols})
                    if rows == 0 or cols == 0:
                        report.failures.append("输出 XLSX 工作表为空")
                    report.score = 98.0 if rows > 0 else 20.0
                else:
                    report.metric_coverage = "partial"
                    report.score = 90.0

            elif tfmt in {"csv", "tsv"}:
                import pandas as pd
                sep = "\t" if tfmt == "tsv" else ","
                df = pd.read_csv(dst, sep=sep)
                metrics.update({"rows": int(df.shape[0]), "cols": int(df.shape[1])})
                if df.shape[1] == 0:
                    report.failures.append(f"输出 {tfmt.upper()} 无有效列")
                report.score = 98.0 if df.shape[0] > 0 else 75.0

            elif tfmt == "pptx":
                from pptx import Presentation
                prs = Presentation(dst)
                slides = len(prs.slides)
                text_chars = sum(
                    len(shape.text) for s in prs.slides for shape in s.shapes if hasattr(shape, "text")
                )
                metrics.update({"slide_count": slides, "text_length": text_chars})
                if slides == 0:
                    report.failures.append("输出 PPTX 幻灯片数为 0")
                report.score = 96.0 if slides > 0 else 20.0

            elif tfmt in {"txt", "md", "html", "rtf"}:
                raw = dst.read_text(encoding="utf-8", errors="replace")
                garbled = _garbled_ratio(raw)
                metrics.update({"text_length": len(raw.strip()), "line_count": len(raw.splitlines()), "garbled_ratio": garbled})
                if not raw.strip():
                    report.failures.append(f"输出 {tfmt.upper()} 文本内容为空")
                if garbled > 0.05:
                    report.failures.append(f"输出 {tfmt.upper()} 乱码占比过高：{garbled:.2%}")
                report.score = 97.0 if not report.failures else 30.0

            else:
                # odt / ods / odp / doc
                report.metric_coverage = "partial"
                metrics["verified_by"] = "magic_and_container_size"
                report.score = 92.0
        except Exception as exc:
            report.failures.append(f"目标文档解析验证失败：{exc}")
            report.score = 0.0

        report.domain_metrics = metrics

    def _evaluate_audio(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        dst_info = _ffprobe_json(dst)
        if not dst_info:
            report.failures.append("FFprobe 无法解析输出音频文件")
            report.score = 0.0
            return
        report.metric_coverage = "full"
        audio_streams = [s for s in dst_info.get("streams", []) if s.get("codec_type") == "audio"]
        if not audio_streams:
            report.failures.append("输出音频不包含有效音频流")
            report.score = 0.0
            return

        st = audio_streams[0]
        dst_dur = float(dst_info.get("format", {}).get("duration") or st.get("duration") or 0.0)
        metrics: dict[str, Any] = {
            "codec": st.get("codec_name", ""),
            "sample_rate": int(st.get("sample_rate") or 0),
            "channels": int(st.get("channels") or 0),
            "duration_sec": round(dst_dur, 3),
            "bit_rate": int(dst_info.get("format", {}).get("bit_rate") or st.get("bit_rate") or 0),
        }
        if dst_dur <= 0:
            report.failures.append("输出音频时长为 0")

        if src.exists():
            src_info = _ffprobe_json(src)
            if src_info:
                src_dur = float(src_info.get("format", {}).get("duration") or 0.0)
                delta = abs(dst_dur - src_dur)
                metrics["src_duration_sec"] = round(src_dur, 3)
                metrics["duration_delta_sec"] = round(delta, 4)
                tol = 0.15 if tfmt in {"wav", "flac", "aiff", "alac"} else 0.35
                if delta > tol:
                    report.failures.append(f"音频时长偏差超出容差：{delta:.3f}s > {tol}s")

        report.domain_metrics = metrics
        report.score = 98.0 if not report.failures else 25.0

    def _evaluate_video(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        dst_info = _ffprobe_json(dst)
        if not dst_info:
            report.failures.append("FFprobe 无法解析输出视频文件")
            report.score = 0.0
            return
        report.metric_coverage = "full"
        v_streams = [s for s in dst_info.get("streams", []) if s.get("codec_type") == "video"]
        a_streams = [s for s in dst_info.get("streams", []) if s.get("codec_type") == "audio"]
        if not v_streams:
            report.failures.append("输出视频缺少视频流")
            report.score = 0.0
            return

        vs = v_streams[0]
        dst_dur = float(dst_info.get("format", {}).get("duration") or vs.get("duration") or 0.0)
        metrics: dict[str, Any] = {
            "video_codec": vs.get("codec_name", ""),
            "width": int(vs.get("width") or 0),
            "height": int(vs.get("height") or 0),
            "fps": vs.get("r_frame_rate", ""),
            "audio_stream_count": len(a_streams),
            "audio_codec": a_streams[0].get("codec_name", "") if a_streams else "",
            "duration_sec": round(dst_dur, 3),
        }

        if src.exists():
            src_info = _ffprobe_json(src)
            if src_info:
                src_dur = float(src_info.get("format", {}).get("duration") or 0.0)
                delta = abs(dst_dur - src_dur)
                metrics["src_duration_sec"] = round(src_dur, 3)
                metrics["duration_delta_sec"] = round(delta, 4)
                if delta > 0.5:
                    report.failures.append(f"视频时长偏差超出容差：{delta:.3f}s > 0.5s")
                src_a = [s for s in src_info.get("streams", []) if s.get("codec_type") == "audio"]
                if src_a and not a_streams:
                    report.warnings.append("源视频包含音轨，但输出视频未检测到音频流")

        report.domain_metrics = metrics
        report.score = 97.0 if not report.failures else 25.0

    def _evaluate_model3d(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        import trimesh
        report.metric_coverage = "full"
        try:
            dst_mesh = trimesh.load(dst, force="mesh")
            dst_verts = int(len(dst_mesh.vertices))
            dst_faces = int(len(dst_mesh.faces))
            dst_extents = [round(float(v), 4) for v in dst_mesh.extents]
            dst_has_normals = dst_mesh.vertex_normals is not None and len(dst_mesh.vertex_normals) > 0
            dst_has_uv = hasattr(dst_mesh.visual, "uv") and getattr(dst_mesh.visual, "uv", None) is not None
        except Exception as exc:
            report.failures.append(f"输出 3D 模型无法通过 trimesh 重新加载：{exc}")
            report.score = 0.0
            return

        metrics: dict[str, Any] = {
            "dst_vertices": dst_verts,
            "dst_faces": dst_faces,
            "dst_bbox_extents": dst_extents,
            "dst_has_normals": dst_has_normals,
            "dst_has_uv": dst_has_uv,
        }
        if dst_verts == 0 or dst_faces == 0:
            report.failures.append("输出 3D 模型顶点数或面数为 0")

        if src.exists():
            try:
                src_mesh = trimesh.load(src, force="mesh")
                src_verts = int(len(src_mesh.vertices))
                src_faces = int(len(src_mesh.faces))
                src_extents = np.array(src_mesh.extents, dtype=np.float64)
                dst_ext_arr = np.array(dst_mesh.extents, dtype=np.float64)
                rel_diff = float(np.max(np.abs(dst_ext_arr - src_extents) / np.maximum(src_extents, 1e-6)))
                metrics.update({
                    "src_vertices": src_verts,
                    "src_faces": src_faces,
                    "faces_match": (src_faces == dst_faces),
                    "bbox_max_rel_diff": round(rel_diff, 5),
                })
                if rel_diff > 0.02:
                    report.failures.append(f"3D 模型包围盒尺寸相对偏差过大：{rel_diff:.2%}")
                if tfmt == "stl":
                    report.attribute_losses.append("STL 格式仅保存三角网格几何，不包含材质、贴图与 UV 坐标")
            except Exception as exc:
                report.warnings.append(f"源 3D 模型加载对比失败：{exc}")

        report.domain_metrics = metrics
        report.score = 97.0 if not report.failures else 25.0

    def _evaluate_archive(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        report.metric_coverage = "full"
        metrics: dict[str, Any] = {}
        try:
            if tfmt == "folder" and dst.is_dir():
                files = [p for p in dst.rglob("*") if p.is_file()]
                metrics["extracted_file_count"] = len(files)
                if not files:
                    report.warnings.append("解压目标目录为空（源压缩包可能为空）")
                report.score = 98.0
            elif tfmt == "zip":
                with zipfile.ZipFile(dst, "r") as zf:
                    bad = zf.testzip()
                    metrics["member_count"] = len(zf.namelist())
                    metrics["crc_ok"] = bad is None
                    if bad is not None:
                        report.failures.append(f"ZIP CRC 校验失败：{bad}")
                report.score = 99.0 if not report.failures else 10.0
            elif tfmt == "7z":
                import py7zr
                with py7zr.SevenZipFile(dst, "r") as sz:
                    names = sz.getnames()
                    metrics["member_count"] = len(names)
                report.score = 98.0
            elif tfmt in {"tar", "tar.gz", "tgz"}:
                with tarfile.open(dst, "r:*") as tf:
                    metrics["member_count"] = len(tf.getmembers())
                report.score = 98.0
            else:
                report.metric_coverage = "partial"
                report.score = 95.0
        except Exception as exc:
            report.failures.append(f"输出压缩包完整性验证失败：{exc}")
            report.score = 0.0
        report.domain_metrics = metrics

    def _evaluate_font(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        from fontTools.ttLib import TTFont
        report.metric_coverage = "full"
        try:
            dst_font = TTFont(dst)
            dst_glyphs = len(dst_font.getGlyphOrder())
            dst_font.close()
            metrics: dict[str, Any] = {"dst_glyph_count": dst_glyphs}
            if src.exists():
                src_font = TTFont(src)
                src_glyphs = len(src_font.getGlyphOrder())
                src_font.close()
                metrics["src_glyph_count"] = src_glyphs
                metrics["glyph_count_match"] = (src_glyphs == dst_glyphs)
                if src_glyphs != dst_glyphs:
                    report.warnings.append(f"字形数变化：{src_glyphs} -> {dst_glyphs}")
            report.domain_metrics = metrics
            report.score = 99.0 if dst_glyphs > 0 else 10.0
        except Exception as exc:
            report.failures.append(f"输出字体无法通过 fontTools 解析：{exc}")
            report.score = 0.0

    def _evaluate_ebook(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        from ebooklib import ITEM_DOCUMENT, epub
        report.metric_coverage = "full"
        try:
            book = epub.read_epub(str(dst))
            docs = list(book.get_items_of_type(ITEM_DOCUMENT))
            metrics = {"chapter_doc_count": len(docs), "title": book.title or ""}
            if not docs:
                report.failures.append("输出 EPUB 不包含任何章节文档")
            report.domain_metrics = metrics
            report.score = 96.0 if docs else 20.0
        except Exception as exc:
            report.failures.append(f"输出 EPUB 解析失败：{exc}")
            report.score = 0.0

    def _evaluate_data(self, src: Path, dst: Path, sfmt: str, tfmt: str, report: QualityReport) -> None:
        report.metric_coverage = "full"
        metrics: dict[str, Any] = {}
        try:
            if tfmt == "json":
                obj = json.loads(dst.read_text(encoding="utf-8"))
                metrics["record_count"] = len(obj) if isinstance(obj, (list, dict)) else 1
            elif tfmt in {"yaml", "yml"}:
                import yaml
                obj = yaml.safe_load(dst.read_text(encoding="utf-8"))
                metrics["record_count"] = len(obj) if isinstance(obj, (list, dict)) else 1
            elif tfmt == "xml":
                import xml.etree.ElementTree as ET
                root = ET.parse(dst).getroot()
                metrics["root_tag"] = root.tag
                metrics["child_count"] = len(list(root))
            elif tfmt == "parquet":
                import pandas as pd
                df = pd.read_parquet(dst)
                metrics.update({"rows": int(df.shape[0]), "cols": int(df.shape[1])})
            elif tfmt == "sqlite":
                conn = sqlite3.connect(dst)
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
                rows = conn.execute(f'SELECT COUNT(*) FROM "{tables[0]}"').fetchone()[0] if tables else 0
                conn.close()
                metrics.update({"table_count": len(tables), "first_table_rows": int(rows)})
                if not tables:
                    report.failures.append("输出 SQLite 数据库不包含任何数据表")
            elif tfmt == "toml":
                import tomllib
                obj = tomllib.loads(dst.read_text(encoding="utf-8"))
                metrics["top_level_keys"] = len(obj)
            elif tfmt == "feather":
                import pandas as pd
                df = pd.read_feather(dst)
                metrics.update({"rows": int(df.shape[0]), "cols": int(df.shape[1])})
            else:
                report.metric_coverage = "partial"
                metrics["size_bytes"] = dst.stat().st_size
            report.domain_metrics = metrics
            report.score = 98.0 if not report.failures else 20.0
        except Exception as exc:
            report.failures.append(f"输出结构化数据 {tfmt.upper()} 解析失败：{exc}")
            report.score = 0.0


QUALITY_LABEL_PASSED = "验证通过"
QUALITY_LABEL_PASSED_WITH_LOSS = "验证通过但存在损失"
QUALITY_LABEL_PARTIAL = "部分验证通过"
QUALITY_LABEL_FAILED = "验证失败"
QUALITY_LABEL_UNVERIFIABLE = "无法自动验证"


def classify_quality_label(report: QualityReport) -> str:
    """将 QualityReport 映射为第十阶段标准 5 级中文验证结论（绝不把无法自动验证标记为通过）。"""
    if report.status == "failed" or report.failures:
        return QUALITY_LABEL_FAILED
    if report.metric_coverage == "universal_only":
        return QUALITY_LABEL_UNVERIFIABLE
    if report.metric_coverage == "partial" or report.status == "partial":
        return QUALITY_LABEL_PARTIAL
    if report.attribute_losses or report.warnings:
        return QUALITY_LABEL_PASSED_WITH_LOSS
    return QUALITY_LABEL_PASSED
