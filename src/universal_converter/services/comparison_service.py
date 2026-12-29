"""转换前后预览与文件对比服务：支持图片（差异热力图/透明度叠加/PSNR/尺寸体积）、PDF（页数/文本差异/页面渲染差异）、办公文档（段落/表格/文本差异）、音视频（FFprobe 指标与关键帧提取）与 3D 模型（顶点数/面片/边界盒/材质）对比。"""

from __future__ import annotations

import difflib
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from universal_converter.services.smart_inspector import SmartFileInspector


@dataclass
class ComparisonReport:
    """转换前后结构化对比报告。"""

    source_path: str
    target_path: str
    source_category: str
    target_category: str
    source_format: str
    target_format: str
    source_size_bytes: int
    target_size_bytes: int
    size_delta_bytes: int
    size_delta_percent: float
    metrics: dict[str, Any] = field(default_factory=dict)
    text_diff_preview: str = ""
    diff_image_path: str = ""
    overlay_image_path: str = ""
    source_preview_path: str = ""
    target_preview_path: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FileComparisonService:
    """转换前后多模态文件对比与可视化差异生成服务。"""

    def __init__(self, inspector: SmartFileInspector | None = None) -> None:
        self._inspector = inspector or SmartFileInspector()

    def compare(
        self,
        source_path: Path | str,
        target_path: Path | str,
        *,
        preview_dir: Path | str | None = None,
    ) -> ComparisonReport:
        src = Path(source_path).expanduser().resolve()
        dst = Path(target_path).expanduser().resolve()
        if not src.exists():
            raise FileNotFoundError(f"源文件不存在：{src}")
        if not dst.exists():
            raise FileNotFoundError(f"目标文件不存在：{dst}")

        p_src = self._inspector.inspect(src)
        p_dst = self._inspector.inspect(dst)

        src_size = p_src.file_size_bytes
        dst_size = p_dst.file_size_bytes
        delta = dst_size - src_size
        delta_pct = round((delta / src_size) * 100.0, 2) if src_size > 0 else 0.0

        out_dir = Path(preview_dir).expanduser().resolve() if preview_dir else None
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)

        report = ComparisonReport(
            source_path=str(src),
            target_path=str(dst),
            source_category=p_src.smart_category,
            target_category=p_dst.smart_category,
            source_format=p_src.detected_format,
            target_format=p_dst.detected_format,
            source_size_bytes=src_size,
            target_size_bytes=dst_size,
            size_delta_bytes=delta,
            size_delta_percent=delta_pct,
        )

        # 按类别执行深度对比
        if p_src.smart_category == "图片" and p_dst.smart_category == "图片":
            self._compare_images(src, dst, p_src.attributes, p_dst.attributes, report, out_dir)
        elif p_src.smart_category == "PDF" or p_dst.smart_category == "PDF":
            self._compare_pdf_or_doc(src, dst, p_src, p_dst, report, out_dir)
        elif p_src.smart_category == "办公文档" or p_dst.smart_category == "办公文档":
            self._compare_documents(src, dst, p_src, p_dst, report)
        elif p_src.smart_category in ("音频", "视频") or p_dst.smart_category in ("音频", "视频"):
            self._compare_media(src, dst, p_src, p_dst, report, out_dir)
        elif p_src.smart_category == "3D模型" and p_dst.smart_category == "3D模型":
            self._compare_3d(src, dst, p_src.attributes, p_dst.attributes, report)
        else:
            report.metrics["source_attributes"] = p_src.attributes
            report.metrics["target_attributes"] = p_dst.attributes

        return report

    @staticmethod
    def _compare_images(
        src: Path,
        dst: Path,
        src_attrs: dict[str, Any],
        dst_attrs: dict[str, Any],
        report: ComparisonReport,
        out_dir: Path | None,
    ) -> None:
        report.metrics.update(
            {
                "source_resolution": f"{src_attrs.get('width', '?')}x{src_attrs.get('height', '?')}",
                "target_resolution": f"{dst_attrs.get('width', '?')}x{dst_attrs.get('height', '?')}",
                "source_mode": src_attrs.get("color_mode", ""),
                "target_mode": dst_attrs.get("color_mode", ""),
                "source_has_alpha": src_attrs.get("has_alpha", False),
                "target_has_alpha": dst_attrs.get("has_alpha", False),
            }
        )
        try:
            with Image.open(src) as im1, Image.open(dst) as im2:
                rgb1 = im1.convert("RGB")
                rgb2 = im2.convert("RGB")
                if rgb2.size != rgb1.size:
                    rgb2_aligned = rgb2.resize(rgb1.size, Image.Resampling.BILINEAR)
                    report.notes.append("目标图片分辨率与源图不同，差异图已按源图尺寸对齐计算")
                else:
                    rgb2_aligned = rgb2

                arr1 = np.asarray(rgb1, dtype=np.float32)
                arr2 = np.asarray(rgb2_aligned, dtype=np.float32)
                diff = np.abs(arr1 - arr2)
                mse = float(np.mean(diff ** 2))
                mae = float(np.mean(diff))
                psnr = 99.0 if mse < 1e-9 else float(20.0 * np.log10(255.0 / np.sqrt(mse)))
                report.metrics["mae"] = round(mae, 3)
                report.metrics["psnr_db"] = round(psnr, 2)

                if out_dir is not None:
                    # 生成放大差异热力图（红色高亮差异区域）
                    mag = np.clip(np.mean(diff, axis=2) * 4.0, 0, 255).astype(np.uint8)
                    heat = np.zeros((mag.shape[0], mag.shape[1], 3), dtype=np.uint8)
                    heat[:, :, 0] = mag
                    heat[:, :, 1] = np.clip(mag // 3, 0, 255)
                    heat[:, :, 2] = 30
                    diff_path = out_dir / f"diff_{src.stem}_vs_{dst.stem}.png"
                    Image.fromarray(heat, mode="RGB").save(diff_path)
                    report.diff_image_path = str(diff_path)

                    # 生成 50% 透明度叠加对比图
                    overlay = Image.blend(rgb1, rgb2_aligned, alpha=0.5)
                    overlay_path = out_dir / f"overlay_{src.stem}_vs_{dst.stem}.png"
                    overlay.save(overlay_path)
                    report.overlay_image_path = str(overlay_path)
                    report.source_preview_path = str(src)
                    report.target_preview_path = str(dst)
        except Exception as exc:
            report.notes.append(f"图片像素级对比跳过：{exc}")

    @staticmethod
    def _extract_plain_text(path: Path, fmt: str) -> str:
        try:
            if fmt == "pdf":
                import pymupdf
                doc = pymupdf.open(path)
                parts = [page.get_text("text") for page in doc]
                doc.close()
                return "\n".join(parts)
            if fmt == "docx":
                from docx import Document
                d = Document(path)
                return "\n".join(p.text for p in d.paragraphs if p.text.strip())
            if fmt in {"txt", "md", "html", "csv", "json", "xml", "yaml", "yml"}:
                return path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""
        return ""

    def _compare_pdf_or_doc(
        self,
        src: Path,
        dst: Path,
        p_src: Any,
        p_dst: Any,
        report: ComparisonReport,
        out_dir: Path | None,
    ) -> None:
        report.metrics["source_page_count"] = p_src.attributes.get("page_count")
        report.metrics["target_page_count"] = p_dst.attributes.get("page_count")
        t1 = self._extract_plain_text(src, p_src.detected_format)
        t2 = self._extract_plain_text(dst, p_dst.detected_format)
        self._populate_text_diff(t1, t2, report)

        # 若提供 preview_dir，渲染 PDF 首页为 PNG 以便可视化预览/对比
        if out_dir is not None:
            try:
                import pymupdf
                for label, fp, fmt in (("source", src, p_src.detected_format), ("target", dst, p_dst.detected_format)):
                    if fmt == "pdf":
                        doc = pymupdf.open(fp)
                        if len(doc) > 0:
                            pix = doc[0].get_pixmap(dpi=120)
                            png_out = out_dir / f"{label}_page1_{fp.stem}.png"
                            pix.save(str(png_out))
                            if label == "source":
                                report.source_preview_path = str(png_out)
                            else:
                                report.target_preview_path = str(png_out)
                        doc.close()
            except Exception as exc:
                report.notes.append(f"PDF 页面预览渲染失败：{exc}")

    def _compare_documents(
        self,
        src: Path,
        dst: Path,
        p_src: Any,
        p_dst: Any,
        report: ComparisonReport,
    ) -> None:
        report.metrics["source_attributes"] = p_src.attributes
        report.metrics["target_attributes"] = p_dst.attributes
        t1 = self._extract_plain_text(src, p_src.detected_format)
        t2 = self._extract_plain_text(dst, p_dst.detected_format)
        self._populate_text_diff(t1, t2, report)

    @staticmethod
    def _populate_text_diff(t1: str, t2: str, report: ComparisonReport) -> None:
        l1 = [line.strip() for line in t1.splitlines() if line.strip()]
        l2 = [line.strip() for line in t2.splitlines() if line.strip()]
        ratio = difflib.SequenceMatcher(None, "\n".join(l1), "\n".join(l2)).ratio() if (l1 or l2) else 1.0
        report.metrics["source_char_count"] = len(t1)
        report.metrics["target_char_count"] = len(t2)
        report.metrics["text_similarity"] = round(ratio, 4)
        diff_lines = list(difflib.unified_diff(l1[:200], l2[:200], fromfile="转换前", tofile="转换后", lineterm=""))
        report.text_diff_preview = "\n".join(diff_lines[:80])

    @staticmethod
    def _compare_media(
        src: Path,
        dst: Path,
        p_src: Any,
        p_dst: Any,
        report: ComparisonReport,
        out_dir: Path | None,
    ) -> None:
        for key in ("duration_sec", "bitrate_kbps", "audio_codec", "sample_rate", "channels", "video_codec", "width", "height", "fps"):
            if key in p_src.attributes or key in p_dst.attributes:
                report.metrics[f"source_{key}"] = p_src.attributes.get(key)
                report.metrics[f"target_{key}"] = p_dst.attributes.get(key)

        if "duration_sec" in p_src.attributes and "duration_sec" in p_dst.attributes:
            report.metrics["duration_diff_sec"] = round(
                abs(float(p_src.attributes["duration_sec"]) - float(p_dst.attributes["duration_sec"])), 3
            )

        # 若为视频且存在 ffmpeg 与 preview_dir，提取首帧关键帧 PNG
        ffmpeg = shutil.which("ffmpeg")
        if out_dir is not None and ffmpeg:
            for label, fp, cat in (("source", src, p_src.smart_category), ("target", dst, p_dst.smart_category)):
                if cat == "视频":
                    frame_out = out_dir / f"{label}_keyframe_{fp.stem}.png"
                    proc = subprocess.run(
                        [ffmpeg, "-y", "-i", str(fp), "-frames:v", "1", str(frame_out)],
                        capture_output=True,
                        timeout=20,
                    )
                    if proc.returncode == 0 and frame_out.exists():
                        if label == "source":
                            report.source_preview_path = str(frame_out)
                        else:
                            report.target_preview_path = str(frame_out)

    @staticmethod
    def _compare_3d(
        src: Path,
        dst: Path,
        src_attrs: dict[str, Any],
        dst_attrs: dict[str, Any],
        report: ComparisonReport,
    ) -> None:
        for key in ("vertex_count", "face_count", "material_count", "texture_count"):
            report.metrics[f"source_{key}"] = src_attrs.get(key)
            report.metrics[f"target_{key}"] = dst_attrs.get(key)
        try:
            import trimesh
            m1 = trimesh.load(src)
            m2 = trimesh.load(dst)
            report.metrics["source_extents"] = [round(float(x), 4) for x in m1.extents] if hasattr(m1, "extents") else None
            report.metrics["target_extents"] = [round(float(x), 4) for x in m2.extents] if hasattr(m2, "extents") else None
        except Exception as exc:
            report.notes.append(f"3D 边界盒对比跳过：{exc}")
