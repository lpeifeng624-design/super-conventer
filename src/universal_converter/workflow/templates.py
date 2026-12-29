"""第八阶段内置 6 大可执行工作流模板库。"""

from __future__ import annotations

from universal_converter.workflow.schema import WorkflowDefinition, WorkflowEdge, WorkflowNode


def get_builtin_templates() -> list[WorkflowDefinition]:
    """返回全部 6 个可直接运行的内置工作流模板。"""
    return [
        # 模板 1：图片批量压缩（-> WEBP）
        WorkflowDefinition(
            workflow_id="tpl_image_webp_compress",
            name="模板1：图片批量压缩（转 WEBP）",
            description="扫描输入文件夹中的图片文件，自动识别后批量压缩转换为高压缩比 WEBP 格式并生成执行报告。",
            tags=["图片", "压缩", "WEBP"],
            nodes=[
                WorkflowNode("in_1", "input_folder", "输入图片文件夹", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "智能识别文件", {}, 260, 120),
                WorkflowNode("cond_1", "condition_category", "筛选图片文件", {"categories": ["图片"]}, 460, 120),
                WorkflowNode("proc_1", "process_image", "图片压缩转 WEBP", {"target_format": "webp", "options": {"quality": 82}}, 680, 120),
                WorkflowNode("out_1", "output_dir", "输出到目标目录", {"output_dir": ""}, 900, 120),
                WorkflowNode("rep_1", "output_report", "生成压缩报告", {"output_dir": "", "report_name": "image_compress_report.json"}, 1120, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "cond_1"),
                WorkflowEdge("cond_1", "proc_1", source_port="true"),
                WorkflowEdge("proc_1", "out_1"),
                WorkflowEdge("out_1", "rep_1"),
            ],
        ),
        # 模板 2：办公文档归档（DOCX/XLSX/PPTX -> PDF 并按类型归档）
        WorkflowDefinition(
            workflow_id="tpl_office_pdf_archive",
            name="模板2：办公文档归档（转 PDF）",
            description="筛选 DOCX / XLSX / PPTX 等办公文档，统一转换为定版 PDF 并按类别归档。",
            tags=["办公文档", "PDF", "归档"],
            nodes=[
                WorkflowNode("in_1", "input_folder", "输入办公文档目录", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "智能识别格式", {}, 260, 120),
                WorkflowNode("cond_1", "condition_ext", "筛选 Office 文档", {"extensions": ["docx", "xlsx", "pptx", "doc", "xls", "ppt", "odt"]}, 460, 120),
                WorkflowNode("proc_1", "process_document", "统一转为 PDF", {"target_format": "pdf"}, 680, 120),
                WorkflowNode("out_1", "output_categorize", "按类型安全归档", {"output_dir": ""}, 900, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "cond_1"),
                WorkflowEdge("cond_1", "proc_1", source_port="true"),
                WorkflowEdge("proc_1", "out_1"),
            ],
        ),
        # 模板 3：音视频提取（音频/视频 -> MP3 按日期归档）
        WorkflowDefinition(
            workflow_id="tpl_media_audio_mp3",
            name="模板3：音视频提取（转 MP3 按日期归档）",
            description="从音频或视频文件中提取并转换为通用 MP3 音频，按文件日期自动归档。",
            tags=["音频", "视频", "MP3", "日期归档"],
            nodes=[
                WorkflowNode("in_1", "input_folder", "输入媒体目录", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "识别音视频格式", {}, 260, 120),
                WorkflowNode("cond_1", "condition_category", "筛选音频与视频", {"categories": ["音频", "视频"]}, 460, 120),
                WorkflowNode("proc_1", "process_video", "提取/转换为 MP3", {"target_format": "mp3", "options": {"bitrate": "192k"}}, 680, 120),
                WorkflowNode("out_1", "output_date_dir", "按日期目录归档", {"output_dir": ""}, 900, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "cond_1"),
                WorkflowEdge("cond_1", "proc_1", source_port="true"),
                WorkflowEdge("proc_1", "out_1"),
            ],
        ),
        # 模板 4：文件自动分类
        WorkflowDefinition(
            workflow_id="tpl_auto_categorize",
            name="模板4：文件自动分类归档",
            description="递归扫描混乱目录，通过多维度魔数与结构识别自动按 11 大智能类别安全复制归档并输出清单报告。",
            tags=["自动分类", "归档", "整理"],
            nodes=[
                WorkflowNode("in_1", "input_recursive", "递归扫描源目录", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "多维度智能识别", {}, 280, 120),
                WorkflowNode("out_1", "output_categorize", "按类型自动归档", {"output_dir": ""}, 520, 120),
                WorkflowNode("rep_1", "output_report", "生成分类报告", {"output_dir": "", "report_name": "categorize_report.json"}, 760, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "out_1"),
                WorkflowEdge("out_1", "rep_1"),
            ],
        ),
        # 模板 5：数据文件转换（JSON/XML/CSV -> 目标数据格式）
        WorkflowDefinition(
            workflow_id="tpl_data_convert",
            name="模板5：数据文件批量转换",
            description="识别 JSON / XML / CSV / YAML / Parquet 等结构化数据文件，批量转换为目标数据格式（默认 CSV 或 JSON）。",
            tags=["数据文件", "JSON", "CSV", "Parquet"],
            nodes=[
                WorkflowNode("in_1", "input_folder", "输入数据目录", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "识别数据格式", {}, 260, 120),
                WorkflowNode("cond_1", "condition_category", "筛选数据文件", {"categories": ["数据文件"]}, 460, 120),
                WorkflowNode("proc_1", "process_data", "转换为目标格式", {"target_format": "csv"}, 680, 120),
                WorkflowNode("out_1", "output_dir", "保存转换结果", {"output_dir": ""}, 900, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "cond_1"),
                WorkflowEdge("cond_1", "proc_1", source_port="true"),
                WorkflowEdge("proc_1", "out_1"),
            ],
        ),
        # 模板 6：压缩包批量处理（安全检查 -> 解压 -> 按类型分类归档）
        WorkflowDefinition(
            workflow_id="tpl_archive_batch",
            name="模板6：压缩包安全解压与分类归档",
            description="批量识别 ZIP / 7Z / TAR 等压缩包，执行 ZIP-slip 安全解压并将解压出的文件按类型自动归档。",
            tags=["压缩包", "安全解压", "归档"],
            nodes=[
                WorkflowNode("in_1", "input_folder", "输入压缩包目录", {"folder": ""}, 60, 120),
                WorkflowNode("id_1", "identify_format", "识别压缩包格式", {}, 260, 120),
                WorkflowNode("cond_1", "condition_category", "筛选压缩包", {"categories": ["压缩包"]}, 460, 120),
                WorkflowNode("proc_1", "process_archive_extract", "安全解压", {}, 680, 120),
                WorkflowNode("out_1", "output_categorize", "解压文件分类归档", {"output_dir": ""}, 900, 120),
            ],
            edges=[
                WorkflowEdge("in_1", "id_1"),
                WorkflowEdge("id_1", "cond_1"),
                WorkflowEdge("cond_1", "proc_1", source_port="true"),
                WorkflowEdge("proc_1", "out_1"),
            ],
        ),
    ]


def get_template_by_id(template_id: str) -> WorkflowDefinition | None:
    for tpl in get_builtin_templates():
        if tpl.workflow_id == template_id:
            return tpl
    return None
