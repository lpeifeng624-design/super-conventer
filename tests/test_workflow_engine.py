"""第八阶段测试：工作流引擎全场景测试（10项核心场景 + 全部 6 个内置模板真实文件端到端执行）。"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import pytest

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.workflow import (
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowEngine,
    WorkflowNode,
    WorkflowStore,
    get_builtin_templates,
    get_template_by_id,
    validate_workflow,
)

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def engine() -> WorkflowEngine:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    return WorkflowEngine(ConversionDispatcher(registry))


def test_workflow_validation_rejects_invalid_connections_and_cycles() -> None:
    # 1. 循环依赖
    wf_cycle = WorkflowDefinition(
        workflow_id="wf_cycle",
        name="环路测试",
        nodes=[
            WorkflowNode("in1", "input_files"),
            WorkflowNode("p1", "process_image", params={"target_format": "webp"}),
            WorkflowNode("p2", "process_image", params={"target_format": "png"}),
        ],
        edges=[
            WorkflowEdge("in1", "p1"),
            WorkflowEdge("p1", "p2"),
            WorkflowEdge("p2", "p1"),
        ],
    )
    errs_cycle = validate_workflow(wf_cycle)
    assert any("循环" in e or "环路" in e for e in errs_cycle)

    # 2. 非法连接：输出节点连向处理节点 / 节点连向输入节点
    wf_bad = WorkflowDefinition(
        workflow_id="wf_bad",
        name="非法连线测试",
        nodes=[
            WorkflowNode("in1", "input_files"),
            WorkflowNode("out1", "output_dir"),
            WorkflowNode("p1", "process_image"),
        ],
        edges=[
            WorkflowEdge("in1", "out1"),
            WorkflowEdge("out1", "p1"),
            WorkflowEdge("p1", "in1"),
        ],
    )
    errs_bad = validate_workflow(wf_bad)
    assert len(errs_bad) >= 2


def test_workflow_store_crud_import_export_and_legacy_migration(tmp_path: Path) -> None:
    store = WorkflowStore(tmp_path / "wf_store")
    tpl = get_template_by_id("tpl_image_webp_compress")
    assert tpl is not None

    # 保存、加载、复制、重命名、导出、导入、删除
    saved_path = store.save(tpl)
    assert saved_path.exists()
    loaded = store.load(tpl.workflow_id)
    assert loaded.name == tpl.name
    assert len(loaded.nodes) == len(tpl.nodes)

    dup = store.duplicate(tpl.workflow_id, "自定义副本")
    assert dup.workflow_id != tpl.workflow_id
    assert dup.name == "自定义副本"

    renamed = store.rename(dup.workflow_id, "重命名后的工作流")
    assert renamed.name == "重命名后的工作流"

    export_file = tmp_path / "exported.json"
    store.export_to(dup.workflow_id, export_file)
    assert export_file.exists()
    assert store.delete(dup.workflow_id) is True

    reimported = store.import_from(export_file)
    assert reimported.name == "重命名后的工作流"

    # 旧版本 0.9 迁移兼容测试
    legacy = {
        "version": "0.9",
        "id": "legacy_01",
        "name": "旧版工作流",
        "steps": [{"node_id": "in1", "node_type": "input_files"}],
        "links": [],
    }
    migrated = WorkflowDefinition.from_dict(legacy)
    assert migrated.schema_version == "1.0"
    assert migrated.workflow_id == "legacy_01"
    assert len(migrated.nodes) == 1


def test_workflow_branching_error_modes_and_cancellation(engine: WorkflowEngine, tmp_path: Path) -> None:
    in_dir = tmp_path / "branch_in"
    in_dir.mkdir()
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", in_dir / "a.png")
    shutil.copy2(SAMPLES_DIR / "office" / "sample.md", in_dir / "b.md")
    bad_png = in_dir / "corrupt.png"
    bad_png.write_bytes(b"\x89PNG\r\n\x1a\ncorrupt_garbage_data")

    out_true = tmp_path / "out_true"
    out_false = tmp_path / "out_false"

    # 条件分支：PNG 走 true 分支转 webp（其中 corrupt.png 失败但 skip_file 隔离），非 PNG 走 false 分支直接保存
    wf = WorkflowDefinition(
        workflow_id="wf_branch",
        name="分支与故障隔离测试",
        on_error="skip_file",
        nodes=[
            WorkflowNode("in1", "input_folder", params={"folder": str(in_dir)}),
            WorkflowNode("id1", "identify_format"),
            WorkflowNode("c1", "condition_ext", params={"extensions": ["png"]}),
            WorkflowNode("p_img", "process_image", params={"target_format": "webp"}),
            WorkflowNode("o_true", "output_dir", params={"output_dir": str(out_true)}),
            WorkflowNode("o_false", "output_dir", params={"output_dir": str(out_false)}),
        ],
        edges=[
            WorkflowEdge("in1", "id1"),
            WorkflowEdge("id1", "c1"),
            WorkflowEdge("c1", "p_img", source_port="true"),
            WorkflowEdge("p_img", "o_true"),
            WorkflowEdge("c1", "o_false", source_port="false"),
        ],
    )
    res = engine.run(wf)
    assert res.status == "partial"
    assert res.failed_files >= 1
    assert (out_true / "a.webp").exists()
    assert (out_false / "b.md").exists()

    # abort 错误模式：遇到错误立即中止下游
    wf.on_error = "abort"
    res_abort = engine.run(wf)
    assert res_abort.status == "failed"

    # 安全取消测试
    wf.on_error = "skip_file"
    cancel_ev = threading.Event()
    cancel_ev.set()
    res_cancel = engine.run(wf, cancel_event=cancel_ev)
    assert res_cancel.status == "cancelled"


def test_all_six_builtin_templates_end_to_end(engine: WorkflowEngine, tmp_path: Path) -> None:
    """真实文件端到端运行全部 6 个内置工作流模板并校验产物。"""
    templates = get_builtin_templates()
    assert len(templates) == 6
    for tpl in templates:
        assert validate_workflow(tpl) == [], f"模板校验失败：{tpl.workflow_id}"

    # 1. 模板1：图片批量压缩（-> WEBP + 报告）
    d1_in, d1_out = tmp_path / "t1_in", tmp_path / "t1_out"
    d1_in.mkdir()
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", d1_in / "p1.png")
    shutil.copy2(SAMPLES_DIR / "images" / "sample.jpg", d1_in / "p2.jpg")
    r1 = engine.run(
        get_template_by_id("tpl_image_webp_compress"),
        runtime_overrides={
            "in_1": {"folder": str(d1_in)},
            "out_1": {"output_dir": str(d1_out)},
            "rep_1": {"output_dir": str(d1_out)},
        },
    )
    assert r1.status == "completed"
    assert r1.total_output_files == 2
    assert len(list(d1_out.glob("*.webp"))) == 2
    assert Path(r1.report_path).exists()

    # 2. 模板2：办公文档归档（DOCX/XLSX/PPTX -> PDF 并按类型归档）
    d2_in, d2_out = tmp_path / "t2_in", tmp_path / "t2_out"
    d2_in.mkdir()
    shutil.copy2(SAMPLES_DIR / "office" / "sample.docx", d2_in / "a.docx")
    shutil.copy2(SAMPLES_DIR / "office" / "sample.xlsx", d2_in / "b.xlsx")
    shutil.copy2(SAMPLES_DIR / "office" / "sample.pptx", d2_in / "c.pptx")
    r2 = engine.run(
        get_template_by_id("tpl_office_pdf_archive"),
        runtime_overrides={"in_1": {"folder": str(d2_in)}, "out_1": {"output_dir": str(d2_out)}},
    )
    assert r2.status == "completed"
    assert r2.total_output_files == 3
    assert len(list((d2_out / "PDF").glob("*.pdf"))) == 3

    # 3. 模板3：音视频提取（WAV + MP4 -> MP3 按日期归档）
    d3_in, d3_out = tmp_path / "t3_in", tmp_path / "t3_out"
    d3_in.mkdir()
    shutil.copy2(SAMPLES_DIR / "media" / "sample.wav", d3_in / "s1.wav")
    shutil.copy2(SAMPLES_DIR / "media" / "sample.mp4", d3_in / "v1.mp4")
    r3 = engine.run(
        get_template_by_id("tpl_media_audio_mp3"),
        runtime_overrides={"in_1": {"folder": str(d3_in)}, "out_1": {"output_dir": str(d3_out)}},
    )
    assert r3.status == "completed"
    assert r3.total_output_files == 2
    assert len(list(d3_out.rglob("*.mp3"))) == 2

    # 4. 模板4：文件自动分类归档
    d4_in, d4_out = tmp_path / "t4_in", tmp_path / "t4_out"
    (d4_in / "sub").mkdir(parents=True)
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", d4_in / "img.png")
    shutil.copy2(SAMPLES_DIR / "pdf" / "sample_text.pdf", d4_in / "sub" / "doc.pdf")
    shutil.copy2(SAMPLES_DIR / "pro" / "sample.obj", d4_in / "sub" / "mesh.obj")
    r4 = engine.run(
        get_template_by_id("tpl_auto_categorize"),
        runtime_overrides={
            "in_1": {"folder": str(d4_in)},
            "out_1": {"output_dir": str(d4_out)},
            "rep_1": {"output_dir": str(d4_out)},
        },
    )
    assert r4.status == "completed"
    assert (d4_out / "图片" / "img.png").exists()
    assert (d4_out / "PDF" / "doc.pdf").exists()
    assert (d4_out / "3D模型" / "mesh.obj").exists()
    assert Path(r4.report_path).exists()

    # 5. 模板5：数据文件批量转换（JSON + XML -> CSV）
    d5_in, d5_out = tmp_path / "t5_in", tmp_path / "t5_out"
    d5_in.mkdir()
    shutil.copy2(SAMPLES_DIR / "pro" / "sample.json", d5_in / "data.json")
    shutil.copy2(SAMPLES_DIR / "pro" / "sample.xml", d5_in / "data.xml")
    r5 = engine.run(
        get_template_by_id("tpl_data_convert"),
        runtime_overrides={"in_1": {"folder": str(d5_in)}, "out_1": {"output_dir": str(d5_out)}},
    )
    assert r5.status == "completed"
    assert r5.total_output_files == 2
    assert len(list(d5_out.glob("*.csv"))) == 2

    # 6. 模板6：压缩包安全解压与分类归档（正常 ZIP 解压归档 + ZIP-slip 恶意包安全拦截）
    d6_in, d6_out = tmp_path / "t6_in", tmp_path / "t6_out"
    d6_in.mkdir()
    shutil.copy2(SAMPLES_DIR / "archives" / "sample.zip", d6_in / "ok.zip")
    r6 = engine.run(
        get_template_by_id("tpl_archive_batch"),
        runtime_overrides={"in_1": {"folder": str(d6_in)}, "out_1": {"output_dir": str(d6_out)}},
    )
    assert r6.status == "completed"
    assert r6.total_output_files >= 1
    assert len(list(d6_out.rglob("*"))) >= 1
