"""3D 模型预览适配器：基于 trimesh 解析 OBJ/STL/GLB/GLTF/PLY/3MF 网格统计、尺寸、材质信息，并通过 numpy+PIL 稳定渲染可旋转/缩放/平移/线框/坐标轴的三维投影图（明确说明不支持骨骼动画）。"""

from __future__ import annotations

import io
import math
import threading
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from PIL import Image, ImageDraw

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload

MAX_PREVIEW_FACES = 20000  # 控制渲染耗时与内存占用


class Model3DPreviewAdapter(PreviewAdapter):
    adapter_id = "model3d_preview"
    display_name = "3D 模型预览适配器 (trimesh + 软光栅投影)"
    supported_extensions = frozenset({"obj", "stl", "glb", "gltf", "ply", "3mf", "off"})

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in self.supported_extensions

    @staticmethod
    def _load_mesh(file_path: Path) -> tuple[trimesh.Trimesh, dict[str, Any]]:
        loaded = trimesh.load(str(file_path), force=None)
        material_names: list[str] = []
        has_texture = False
        if isinstance(loaded, trimesh.Scene):
            meshes = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
            for g in meshes:
                vis = getattr(g, "visual", None)
                mat = getattr(vis, "material", None)
                if mat is not None:
                    mname = getattr(mat, "name", None) or type(mat).__name__
                    material_names.append(str(mname))
                    if getattr(mat, "image", None) is not None or getattr(mat, "baseColorTexture", None) is not None:
                        has_texture = True
            if not meshes:
                raise ValueError("3D 场景中不包含可渲染的三角网格")
            mesh = trimesh.util.concatenate(meshes)
        elif isinstance(loaded, trimesh.Trimesh):
            mesh = loaded
            vis = getattr(mesh, "visual", None)
            mat = getattr(vis, "material", None)
            if mat is not None:
                material_names.append(str(getattr(mat, "name", None) or type(mat).__name__))
                if getattr(mat, "image", None) is not None:
                    has_texture = True
        else:
            raise ValueError(f"不支持的 3D 几何类型：{type(loaded).__name__}")

        return mesh, {"materials": sorted(set(material_names)), "has_texture": has_texture}

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        mesh, mat_info = self._load_mesh(file_path)
        extents = [round(float(x), 4) for x in mesh.extents] if len(mesh.vertices) > 0 else [0.0, 0.0, 0.0]
        warnings = ["当前 3D 预览支持几何网格、旋转/缩放/平移、线框与坐标轴显示；不支持骨骼绑定与时间轴动画播放。"]
        if mat_info["has_texture"]:
            warnings.append("模型包含纹理引用：软件投影预览展示几何轮廓与材质统计，PBR 贴图细节需专业 DCC 软件查看。")

        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="model3d",
            editable=False,
            is_exact_layout=False,
            page_count=1,
            attributes={
                "vertex_count": int(len(mesh.vertices)),
                "face_count": int(len(mesh.faces)),
                "extents_xyz": extents,
                "is_watertight": bool(mesh.is_watertight),
                "materials": mat_info["materials"],
                "has_texture": mat_info["has_texture"],
            },
            warnings=warnings,
        )

    @staticmethod
    def _render_projection(
        mesh: trimesh.Trimesh,
        *,
        width: int = 640,
        height: int = 480,
        azimuth_deg: float = 35.0,
        elevation_deg: float = 25.0,
        zoom: float = 1.0,
        pan_x: float = 0.0,
        pan_y: float = 0.0,
        wireframe: bool = True,
        show_axes: bool = True,
    ) -> bytes:
        img = Image.new("RGB", (width, height), (18, 24, 38))
        draw = ImageDraw.Draw(img)

        verts = np.asarray(mesh.vertices, dtype=np.float64)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        if len(verts) == 0:
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()

        center = verts.mean(axis=0)
        scale = float(np.max(np.linalg.norm(verts - center, axis=1))) or 1.0
        norm_v = (verts - center) / scale

        az = math.radians(azimuth_deg)
        el = math.radians(elevation_deg)
        rz = np.array([[math.cos(az), -math.sin(az), 0], [math.sin(az), math.cos(az), 0], [0, 0, 1]])
        rx = np.array([[1, 0, 0], [0, math.cos(el), -math.sin(el)], [0, math.sin(el), math.cos(el)]])
        rot = rx @ rz

        def _project(pts: np.ndarray) -> np.ndarray:
            p = pts @ rot.T
            f = min(width, height) * 0.38 * max(0.2, zoom)
            sx = width * 0.5 + pan_x + p[:, 0] * f
            sy = height * 0.5 + pan_y - p[:, 1] * f
            return np.stack([sx, sy, p[:, 2]], axis=1)

        if show_axes:
            axis_pts = np.array([[0, 0, 0], [1.2, 0, 0], [0, 1.2, 0], [0, 0, 1.2]], dtype=np.float64)
            ap = _project(axis_pts)
            o = (ap[0, 0], ap[0, 1])
            draw.line([o, (ap[1, 0], ap[1, 1])], fill=(239, 68, 68), width=2)   # X 红
            draw.line([o, (ap[2, 0], ap[2, 1])], fill=(34, 197, 94), width=2)   # Y 绿
            draw.line([o, (ap[3, 0], ap[3, 1])], fill=(59, 130, 246), width=2)  # Z 蓝

        proj = _project(norm_v)
        # 控制超大网格面数抽样防卡顿
        if len(faces) > MAX_PREVIEW_FACES:
            step = max(1, len(faces) // MAX_PREVIEW_FACES)
            faces = faces[::step]

        # 画家算法按深度排序绘制
        depths = proj[faces, 2].mean(axis=1)
        order = np.argsort(depths)
        for fi in order:
            tri = faces[fi]
            pts2d = [(float(proj[tri[0], 0]), float(proj[tri[0], 1])), (float(proj[tri[1], 0]), float(proj[tri[1], 1])), (float(proj[tri[2], 0]), float(proj[tri[2], 1]))]
            if wireframe:
                draw.polygon(pts2d, fill=(38, 64, 102), outline=(147, 197, 253))
            else:
                draw.polygon(pts2d, fill=(56, 132, 210))

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "model3d", self.adapter_id, error_message="预览已取消", cancelled=True)

        mesh, _ = self._load_mesh(file_path)
        meta = self.get_preview_metadata(file_path)
        img_bytes = self._render_projection(
            mesh,
            width=int(opts.get("width", 640)),
            height=int(opts.get("height", 480)),
            azimuth_deg=float(opts.get("azimuth", 35.0)),
            elevation_deg=float(opts.get("elevation", 25.0)),
            zoom=float(opts.get("zoom", 1.0)),
            pan_x=float(opts.get("pan_x", 0.0)),
            pan_y=float(opts.get("pan_y", 0.0)),
            wireframe=bool(opts.get("wireframe", True)),
            show_axes=bool(opts.get("show_axes", True)),
        )
        return PreviewPayload(
            success=True,
            preview_mode="model3d",
            adapter_id=self.adapter_id,
            title=file_path.name,
            image_bytes=img_bytes,
            image_format="PNG",
            metadata=meta,
            structured_data=dict(meta.attributes),
            warnings=list(meta.warnings),
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        return None
