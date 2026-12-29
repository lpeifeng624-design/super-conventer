"""图片预览适配器：支持 PNG/JPG/JPEG/WEBP/BMP/GIF/TIFF/ICO/AVIF/HEIC，按需缩放、旋转、EXIF 提取与 GIF 帧预览。"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:
    pass

try:
    import pillow_avif  # noqa: F401
except Exception:
    pass

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload


class ImagePreviewAdapter(PreviewAdapter):
    adapter_id = "image_preview"
    display_name = "图片预览适配器 (Pillow)"
    supported_extensions = frozenset(
        {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif", "ico", "avif", "heic", "heif"}
    )

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in self.supported_extensions

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        exif_dict: dict[str, Any] = {}
        with Image.open(file_path) as img:
            w, h = img.size
            mode = img.mode
            fmt = img.format or ext.upper()
            n_frames = getattr(img, "n_frames", 1)
            is_animated = bool(getattr(img, "is_animated", False))
            has_alpha = mode in ("RGBA", "LA") or ("transparency" in img.info)
            try:
                raw_exif = img.getexif()
                if raw_exif:
                    for tag_id, val in raw_exif.items():
                        tag_name = ExifTags.TAGS.get(tag_id, str(tag_id))
                        exif_dict[str(tag_name)] = str(val)[:120]
            except Exception:
                pass

        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="image",
            editable=True,
            is_exact_layout=True,
            page_count=int(n_frames),
            attributes={
                "width": w,
                "height": h,
                "mode": mode,
                "format": fmt,
                "has_alpha": has_alpha,
                "is_animated": is_animated,
                "frame_count": int(n_frames),
                "exif": exif_dict,
            },
        )

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "image", self.adapter_id, error_message="预览已取消", cancelled=True)

        max_dim = int(opts.get("max_dim", 1600))
        rotate_deg = int(opts.get("rotate", 0)) % 360
        frame_index = max(0, int(opts.get("frame_index", 0)))
        original_size = bool(opts.get("original_size", False))

        meta = self.get_preview_metadata(file_path)
        with Image.open(file_path) as img:
            if getattr(img, "n_frames", 1) > 1:
                img.seek(min(frame_index, img.n_frames - 1))
            # 对超大图片按需 draft/thumbnail 避免爆内存
            work = ImageOps.exif_transpose(img).copy()
            if not original_size and max_dim > 0 and max(work.size) > max_dim:
                work.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            if rotate_deg:
                work = work.rotate(-rotate_deg, expand=True)

            buf = io.BytesIO()
            save_img = work if work.mode in ("RGB", "RGBA", "L") else work.convert("RGBA")
            save_img.save(buf, format="PNG")
            img_bytes = buf.getvalue()
            rendered_size = save_img.size

        return PreviewPayload(
            success=True,
            preview_mode="image",
            adapter_id=self.adapter_id,
            title=file_path.name,
            image_bytes=img_bytes,
            image_format="PNG",
            metadata=meta,
            structured_data={
                "rendered_width": rendered_size[0],
                "rendered_height": rendered_size[1],
                "rotate": rotate_deg,
                "frame_index": frame_index,
                "exif_count": len(meta.attributes.get("exif", {})),
            },
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        # Pillow 使用上下文管理器即时关闭句柄，无需持久常驻内存
        return None
