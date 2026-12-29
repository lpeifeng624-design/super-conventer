"""第五阶段 3D 模型转换引擎真实文件自动化测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
import trimesh

from universal_converter.core.exceptions import ConversionError, UnsupportedConversionError
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.model3d_engine import Model3DEnginePlugin


@pytest.fixture(scope="module")
def sample_models(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("models_3d")
    box = trimesh.creation.box(extents=(2.0, 1.0, 3.0))
    sphere = trimesh.creation.icosphere(subdivisions=2, radius=1.5)

    obj_path = d / "cube.obj"
    box.export(str(obj_path), file_type="obj")

    stl_path = d / "sphere.stl"
    sphere.export(str(stl_path), file_type="stl")

    glb_path = d / "textured_cube.glb"
    box.export(str(glb_path), file_type="glb")

    ply_path = d / "mesh.ply"
    sphere.export(str(ply_path), file_type="ply")

    step_path = d / "part.step"
    step_path.write_text("ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n", encoding="utf-8")

    fbx_path = d / "rigged.fbx"
    fbx_path.write_bytes(b"Kaydara FBX Binary  \x00" + b"\x00" * 64)

    return {
        "obj": obj_path,
        "stl": stl_path,
        "glb": glb_path,
        "ply": ply_path,
        "step": step_path,
        "fbx": fbx_path,
    }


def test_3d_model_inspection_and_core_conversions(app_context, sample_models: dict[str, Path]) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("model3d_engine") is None:
        registry.register(Model3DEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 模型信息检测
    info_obj = Model3DEnginePlugin.inspect_model(sample_models["obj"])
    assert info_obj["vertices"] == 8 and info_obj["faces"] == 12
    assert info_obj["has_normals"] is True

    # 1. OBJ -> STL（检查材质/纹理丢失警示）
    res_stl = dispatcher.convert(
        ConversionRequest(input_path=sample_models["obj"], target_format="stl", output_dir=out_dir)
    )
    assert res_stl.success and res_stl.primary_output is not None
    stl_info = Model3DEnginePlugin.inspect_model(res_stl.primary_output)
    assert stl_info["faces"] == 12
    assert any("材质" in w for w in res_stl.warnings)

    # 2. STL -> OBJ（不能凭空恢复材质，附带警示）
    res_obj = dispatcher.convert(
        ConversionRequest(
            input_path=sample_models["stl"],
            target_format="obj",
            output_dir=out_dir,
            options={"recompute_normals": True},
        )
    )
    assert res_obj.success and res_obj.primary_output is not None
    obj_out_info = Model3DEnginePlugin.inspect_model(res_obj.primary_output)
    assert obj_out_info["faces"] > 100
    assert any("无法凭空恢复" in w for w in res_obj.warnings)

    # 3. OBJ -> GLB & GLB -> OBJ
    res_glb = dispatcher.convert(
        ConversionRequest(input_path=sample_models["obj"], target_format="glb", output_dir=out_dir)
    )
    assert res_glb.success and res_glb.primary_output is not None
    assert Model3DEnginePlugin.inspect_model(res_glb.primary_output)["faces"] == 12

    res_glb_obj = dispatcher.convert(
        ConversionRequest(
            input_path=sample_models["glb"],
            target_format="obj",
            output_dir=out_dir,
            output_name="from_glb",
        )
    )
    assert res_glb_obj.success and res_glb_obj.primary_output is not None
    assert Model3DEnginePlugin.inspect_model(res_glb_obj.primary_output)["faces"] == 12

    # 4. PLY -> OBJ & OBJ -> 3MF / OFF
    for src_key, dst_fmt in [("ply", "obj"), ("obj", "3mf"), ("obj", "off")]:
        res = dispatcher.convert(
            ConversionRequest(
                input_path=sample_models[src_key],
                target_format=dst_fmt,
                output_dir=out_dir,
                output_name=f"{src_key}_to_{dst_fmt}",
            )
        )
        assert res.success and res.primary_output is not None
        assert Model3DEnginePlugin.inspect_model(res.primary_output)["faces"] >= 12


def test_3d_cad_rejection_and_fbx_missing_engine_notice(app_context, sample_models: dict[str, Path]) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("model3d_engine") is None:
        registry.register(Model3DEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # STEP CAD 格式不得混同为三角网格转换
    with pytest.raises((UnsupportedConversionError, ConversionError)):
        dispatcher.convert(
            ConversionRequest(input_path=sample_models["step"], target_format="obj", output_dir=out_dir)
        )

    # FBX -> GLB 在未安装 Blender/Assimp 时给出清晰依赖缺失提示（绝不伪造）
    with pytest.raises(ConversionError) as exc_info:
        dispatcher.convert(
            ConversionRequest(input_path=sample_models["fbx"], target_format="glb", output_dir=out_dir)
        )
    assert "Blender" in exc_info.value.message or "Assimp" in exc_info.value.message
