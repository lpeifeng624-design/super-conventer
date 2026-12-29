"""3D 模型格式转换与结构检测引擎（trimesh + Blender/Assimp 外部工具检测）。

明确区分：
- 三角网格 / 场景格式（trimesh 原生支持）：OBJ、STL、GLB、GLTF、PLY、OFF、3MF
- 复杂场景 / 动画格式（需外部 Blender / Assimp）：FBX、DAE、USD、USDZ、ABC
- CAD 交换格式（实体 B-Rep，非三角网格）：STEP、IGES（明确提示需 OpenCASCADE/FreeCAD，绝不伪造转换）
"""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path
from typing import Any

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard

logger = logging.getLogger(__name__)

TRIMESH_NATIVE_FORMATS = frozenset({"obj", "stl", "glb", "gltf", "ply", "off", "3mf"})
BLENDER_EXTENDED_FORMATS = frozenset({"fbx", "dae", "usd", "usdz", "abc"})
CAD_FORMATS = frozenset({"step", "stp", "iges", "igs"})

_FORMAT_SUPPORTS_MATERIAL = frozenset({"obj", "glb", "gltf", "fbx", "dae", "3mf", "usd", "usdz"})
_FORMAT_SUPPORTS_TEXTURE = frozenset({"obj", "glb", "gltf", "fbx", "dae", "usd", "usdz"})
_FORMAT_SUPPORTS_UV = frozenset({"obj", "glb", "gltf", "fbx", "dae", "ply", "usd", "usdz"})
_FORMAT_SUPPORTS_RIG_ANIM = frozenset({"glb", "gltf", "fbx", "dae", "usd", "usdz", "abc"})


class Model3DEnginePlugin(ConverterPlugin):
    """3D 模型格式转换、结构检测与质量评估报告引擎。"""

    @property
    def plugin_id(self) -> str:
        return "model3d_engine"

    @property
    def display_name(self) -> str:
        return "3D 模型引擎（trimesh：OBJ/STL/GLB/GLTF/PLY/OFF/3MF；FBX/DAE 需 Blender/Assimp）"

    @property
    def plugin_version(self) -> str:
        return "1.0.0"

    @property
    def category(self) -> str:
        return "model3d"

    @property
    def priority(self) -> int:
        return 12

    @property
    def supported_input_formats(self) -> set[str]:
        return set(TRIMESH_NATIVE_FORMATS | BLENDER_EXTENDED_FORMATS | CAD_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(TRIMESH_NATIVE_FORMATS | {"fbx", "dae"})

    @property
    def capabilities(self) -> tuple[str, ...]:
        return (
            "format_conversion",
            "model_inspection",
            "triangulate",
            "recompute_normals",
            "mesh_simplify",
            "quality_report",
        )

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("trimesh", "numpy", "blender (可选)", "assimp (可选)")

    @property
    def min_dependency_versions(self) -> dict[str, str]:
        return {"trimesh": "4.0", "numpy": "1.24", "blender": "3.6", "assimp": "5.0"}

    @property
    def quality_limits(self) -> str:
        return (
            "STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；"
            "STL→OBJ 仅转换几何无法凭空恢复材质；FBX/DAE/USD 骨骼动画依赖 Blender/Assimp；"
            "STEP/IGES 为 CAD 实体格式，不混同为三角网格。"
        )

    def is_available(self) -> tuple[bool, str]:
        try:
            import trimesh  # noqa: F401
        except ImportError:
            return False, "未安装 trimesh 依赖（pip install trimesh）"
        bl = ExternalToolManager.check_blender()
        asmp = ExternalToolManager.check_assimp()
        ext_notes = []
        if bl.available:
            ext_notes.append("Blender 就绪")
        if asmp.available:
            ext_notes.append("Assimp 就绪")
        extra = "，".join(ext_notes) if ext_notes else "未安装 Blender/Assimp（FBX/DAE/USD 不可用）"
        return True, f"trimesh 已就绪；{extra}"

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src in CAD_FORMATS or dst in CAD_FORMATS:
            return False
        if src not in self.supported_input_formats or dst not in self.supported_output_formats:
            return False
        ok, _ = self.is_available()
        if not ok:
            return False
        # 如果涉及 Blender/Assimp 专属格式，仅在对应工具可用或显式报错提示时处理
        if src in BLENDER_EXTENDED_FORMATS or dst in BLENDER_EXTENDED_FORMATS:
            return True  # 进入 convert 后根据实际工具存在性执行或给出明确依赖缺失提示
        return True

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("triangulate", "强制三角化网格", "bool", False),
            ParameterSpec("recompute_normals", "重计算顶点/面法线", "bool", False),
            ParameterSpec("simplify_ratio", "网格简化保留比例 (0.1-1.0, 1.0=不简化)", "float", 1.0, min_value=0.1, max_value=1.0),
        ]

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        warnings: list[str] = []
        if src in _FORMAT_SUPPORTS_MATERIAL and dst not in _FORMAT_SUPPORTS_MATERIAL:
            warnings.append(f"{src.upper()} → {dst.upper()}：{dst.upper()} 不支持完整材质、纹理与场景层级，将仅保留几何网格。")
        if src == "stl" and dst in _FORMAT_SUPPORTS_MATERIAL:
            warnings.append(f"STL → {dst.upper()}：STL 仅包含三角面几何信息，转换后无法凭空恢复原始材质与纹理。")
        if src in _FORMAT_SUPPORTS_RIG_ANIM and dst not in _FORMAT_SUPPORTS_RIG_ANIM:
            warnings.append(f"{src.upper()} → {dst.upper()}：目标格式不支持骨骼、蒙皮、动画、相机与灯光信息。")
        if src == "glb" and dst == "obj":
            warnings.append("GLB → OBJ：将导出网格与配套材质/纹理，但 PBR 金属度/粗糙度等高级着色参数可能部分简化。")
        if src in BLENDER_EXTENDED_FORMATS or dst in BLENDER_EXTENDED_FORMATS:
            if not ExternalToolManager.check_blender().available and not ExternalToolManager.check_assimp().available:
                warnings.append(f"{src.upper()}/{dst.upper()} 需要本机安装 Blender 或 Assimp 外部引擎。")
        return warnings

    @staticmethod
    def inspect_model(file_path: Path) -> dict[str, Any]:
        """全面检测 3D 模型几何、材质、纹理、法线、UV、单位与坐标轴信息。"""
        ext = file_path.suffix.lower().lstrip(".")
        size_bytes = file_path.stat().st_size if file_path.exists() else 0
        if ext in CAD_FORMATS:
            return {
                "filename": file_path.name,
                "format": ext.upper(),
                "file_size_bytes": size_bytes,
                "engine": "CAD (未安装 OpenCASCADE/FreeCAD)",
                "vertices": 0,
                "faces": 0,
                "mesh_count": 0,
                "material_count": 0,
                "textures": [],
                "units": "未知",
                "coordinate_axis": "未知",
                "has_normals": False,
                "has_uv": False,
                "is_watertight": False,
                "note": f"{ext.upper()} 属于 CAD 实体交换格式（B-Rep），不能与普通三角网格模型混为一谈。",
            }

        if ext not in TRIMESH_NATIVE_FORMATS:
            raise ConversionError(
                f"当前内置 trimesh 引擎无法直接解析 {ext.upper()} 格式，请安装 Blender 或 Assimp 后再检测。"
            )

        import trimesh

        try:
            loaded = trimesh.load(str(file_path), force=None)
        except Exception as exc:
            raise ConversionError(f"3D 模型解析失败（可能已损坏）：{exc}") from exc

        if isinstance(loaded, trimesh.Scene):
            meshes = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
            units = getattr(loaded, "units", None) or "未知"
        elif isinstance(loaded, trimesh.Trimesh):
            meshes = [loaded]
            units = getattr(loaded, "units", None) or "未知"
        else:
            meshes = []
            units = "未知"

        total_vertices = sum(len(m.vertices) for m in meshes)
        total_faces = sum(len(m.faces) for m in meshes)
        has_normals = any(
            getattr(m, "face_normals", None) is not None and len(m.face_normals) > 0
            for m in meshes
        )
        has_uv = False
        materials: set[str] = set()
        textures: list[str] = []

        for m in meshes:
            vis = getattr(m, "visual", None)
            if vis is not None:
                uv = getattr(vis, "uv", None)
                if uv is not None and len(uv) > 0:
                    has_uv = True
                mat = getattr(vis, "material", None)
                if mat is not None:
                    mat_name = getattr(mat, "name", None) or type(mat).__name__
                    materials.add(str(mat_name))
                    img = getattr(mat, "image", None) or getattr(mat, "baseColorTexture", None)
                    if img is not None:
                        tex_name = getattr(img, "filename", None) or f"embedded_texture_{len(textures) + 1}"
                        textures.append(str(tex_name))

        # 坐标轴约定推断（无法确切判定时明确标注“未知”）
        if ext in {"glb", "gltf"}:
            axis_info = "Y-Up（glTF 2.0 规范默认）"
        elif ext == "3mf":
            axis_info = "Z-Up（3MF 规范默认）"
        else:
            axis_info = "未知（文件头未声明坐标系）"

        # 附带检测同目录外部纹理/MTL 引用（OBJ）
        if ext == "obj":
            try:
                head_text = file_path.read_text(encoding="utf-8", errors="ignore")[:16384]
                for line in head_text.splitlines():
                    if line.lower().startswith("mtllib "):
                        mtl_name = line.split(None, 1)[1].strip()
                        mtl_path = file_path.parent / mtl_name
                        if mtl_path.exists():
                            materials.add(mtl_name)
                            for mline in mtl_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                                if mline.strip().lower().startswith("map_"):
                                    parts = mline.strip().split(None, 1)
                                    if len(parts) == 2:
                                        textures.append(parts[1].strip())
            except Exception:
                pass

        return {
            "filename": file_path.name,
            "format": ext.upper(),
            "file_size_bytes": size_bytes,
            "engine": f"trimesh {trimesh.__version__}",
            "vertices": int(total_vertices),
            "faces": int(total_faces),
            "mesh_count": len(meshes),
            "material_count": len(materials),
            "textures": list(dict.fromkeys(textures)),
            "units": str(units),
            "coordinate_axis": axis_info,
            "has_normals": has_normals,
            "has_uv": has_uv,
            "is_watertight": bool(meshes and all(m.is_watertight for m in meshes)),
        }

    @classmethod
    def build_quality_report(
        cls,
        src_ext: str,
        dst_ext: str,
        src_info: dict[str, Any],
        dst_info: dict[str, Any],
        engine_used: str,
        warnings: list[str],
    ) -> dict[str, Any]:
        """每次 3D 转换完成后生成结构化质量与属性保留报告。"""
        geom_ok = dst_info.get("vertices", 0) > 0 and dst_info.get("faces", 0) > 0
        had_mat = src_info.get("material_count", 0) > 0
        had_tex = len(src_info.get("textures", [])) > 0
        had_uv = bool(src_info.get("has_uv", False))

        mat_preserved = (not had_mat) or (dst_ext in _FORMAT_SUPPORTS_MATERIAL and dst_info.get("material_count", 0) > 0)
        tex_preserved = (not had_tex) or (dst_ext in _FORMAT_SUPPORTS_TEXTURE and len(dst_info.get("textures", [])) > 0)
        uv_preserved = (not had_uv) or (dst_ext in _FORMAT_SUPPORTS_UV and bool(dst_info.get("has_uv", False)))

        axis_changed = (
            src_info.get("coordinate_axis", "未知") != dst_info.get("coordinate_axis", "未知")
            and "未知" not in {src_info.get("coordinate_axis", "未知"), dst_info.get("coordinate_axis", "未知")}
        )
        unit_changed = (
            src_info.get("units", "未知") != dst_info.get("units", "未知")
            and "未知" not in {src_info.get("units", "未知"), dst_info.get("units", "未知")}
        )

        return {
            "engine_used": engine_used,
            "source_format": src_ext.upper(),
            "target_format": dst_ext.upper(),
            "source_vertices": src_info.get("vertices", 0),
            "target_vertices": dst_info.get("vertices", 0),
            "source_faces": src_info.get("faces", 0),
            "target_faces": dst_info.get("faces", 0),
            "geometry_preserved": geom_ok,
            "materials_preserved": mat_preserved,
            "textures_preserved": tex_preserved,
            "uv_preserved": uv_preserved,
            "skeleton_preserved": False if engine_used.startswith("trimesh") else (dst_ext in _FORMAT_SUPPORTS_RIG_ANIM),
            "animation_preserved": False if engine_used.startswith("trimesh") else (dst_ext in _FORMAT_SUPPORTS_RIG_ANIM),
            "cameras_lights_preserved": False if engine_used.startswith("trimesh") else (dst_ext in _FORMAT_SUPPORTS_RIG_ANIM),
            "axis_or_unit_changed": axis_changed or unit_changed,
            "warnings": list(dict.fromkeys(warnings)),
        }

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src_ext = (request.source_format or request.input_path.suffix).strip().lower().lstrip(".")
        dst_ext = request.target_format.strip().lower().lstrip(".")

        if src_ext in CAD_FORMATS or dst_ext in CAD_FORMATS:
            raise ConversionError(
                f"{src_ext.upper()}/{dst_ext.upper()} 属于 CAD 实体交换格式（B-Rep），"
                "不能混同为三角网格转换；如需 CAD 转换请安装 OpenCASCADE / FreeCAD 专用引擎。"
            )

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        # 涉及 FBX / DAE / USD / USDZ / ABC 时优先检查 Blender / Assimp
        if src_ext in BLENDER_EXTENDED_FORMATS or dst_ext in BLENDER_EXTENDED_FORMATS:
            return self._convert_with_external_3d_tool(
                request, output_path, src_ext, dst_ext, progress_callback, cancel_event
            )

        if src_ext not in TRIMESH_NATIVE_FORMATS or dst_ext not in TRIMESH_NATIVE_FORMATS:
            raise ConversionError(f"3D 引擎暂不支持 {src_ext.upper()} → {dst_ext.upper()} 转换。")

        import trimesh

        if progress_callback:
            progress_callback(15, f"正在加载 {src_ext.upper()} 3D 模型...")
        src_info = self.inspect_model(request.input_path)
        loaded = trimesh.load(str(request.input_path), force=None)

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        opts = request.options
        triangulate = bool(opts.get("triangulate", False))
        recompute_normals = bool(opts.get("recompute_normals", False))
        simplify_ratio = float(opts.get("simplify_ratio", 1.0) or 1.0)

        if progress_callback:
            progress_callback(45, "正在处理 3D 网格与几何属性...")

        # 统一对单个或多个子网格应用可选后处理
        def _process_mesh(m: trimesh.Trimesh) -> trimesh.Trimesh:
            if triangulate or recompute_normals:
                m.fix_normals()
            if 0.1 <= simplify_ratio < 0.99 and len(m.faces) > 20:
                target_faces = max(4, int(len(m.faces) * simplify_ratio))
                try:
                    m = m.simplify_quadric_decimation(face_count=target_faces)
                except Exception:
                    # 无 fast_simplification 时采用顶点聚类兜底降采样或保留原网格
                    logger.info("当前环境未安装 fast_simplification，跳过二次误差简化并保留完整几何。")
            return m

        if isinstance(loaded, trimesh.Scene):
            if dst_ext in {"stl", "off", "ply"}:
                # 纯单网格格式需合并场景内全部几何
                merged = loaded.dump(concatenate=True)
                if not isinstance(merged, trimesh.Trimesh):
                    raise ConversionError("场景中未找到可导出的有效 3D 网格。")
                export_obj: Any = _process_mesh(merged)
            else:
                for key, geom in list(loaded.geometry.items()):
                    if isinstance(geom, trimesh.Trimesh):
                        loaded.geometry[key] = _process_mesh(geom)
                export_obj = loaded
        elif isinstance(loaded, trimesh.Trimesh):
            export_obj = _process_mesh(loaded)
        else:
            raise ConversionError(f"无法将「{request.input_path.name}」解析为有效的 3D 网格对象。")

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if progress_callback:
            progress_callback(75, f"正在导出为 {dst_ext.upper()}...")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            export_obj.export(str(output_path), file_type=dst_ext)
        except Exception as exc:
            raise ConversionError(f"3D 模型导出为 {dst_ext.upper()} 失败：{exc}") from exc

        dst_info = self.inspect_model(output_path)
        warnings = self.get_quality_warnings(src_ext, dst_ext, request.input_path)
        report = self.build_quality_report(
            src_ext, dst_ext, src_info, dst_info, f"trimesh {trimesh.__version__}", warnings
        )
        # 将结构化质量报告写回 request.options["_quality_report"] 供调用方读取
        request.options["_quality_report"] = report

        if progress_callback:
            progress_callback(100, "3D 模型转换完成")
        return [output_path]

    def _convert_with_external_3d_tool(
        self,
        request: ConversionRequest,
        output_path: Path,
        src_ext: str,
        dst_ext: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        assimp_st = ExternalToolManager.check_assimp()
        blender_st = ExternalToolManager.check_blender()

        if assimp_st.available:
            if progress_callback:
                progress_callback(30, f"正在调用 Assimp 转换 {src_ext.upper()} → {dst_ext.upper()}...")
            cmd = SecurityGuard.build_safe_command(
                assimp_st.executable_path,
                ["export", str(request.input_path), str(output_path)],
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
            if proc.returncode != 0 or not output_path.exists():
                raise ConversionError(f"Assimp 转换失败：{(proc.stderr or proc.stdout).strip()[:300]}")
            return [output_path]

        if blender_st.available:
            raise ConversionError(
                f"已检测到 Blender ({blender_st.version})，请使用 Blender 后台脚本桥接执行 {src_ext.upper()} → {dst_ext.upper()}。"
            )

        raise ConversionError(
            f"转换 {src_ext.upper()} ↔ {dst_ext.upper()} 需要本机安装外部 3D 引擎（Blender >= 3.6 或 Assimp >= 5.0）。"
            "当前系统未检测到 Blender 或 Assimp，系统不会伪造转换结果。请在「引擎与依赖管理」中查看安装指引。"
        )

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出 3D 模型文件不存在或为空"
        try:
            info = self.inspect_model(output_path)
            if info.get("vertices", 0) <= 0 or info.get("faces", 0) <= 0:
                return False, "输出 3D 模型不包含有效顶点或三角面"
            return True, f"3D 校验通过（{info['vertices']} 顶点, {info['faces']} 面）"
        except Exception as exc:
            return False, f"3D 输出模型校验失败：{exc}"
