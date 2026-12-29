# 内置 6 大可执行工作流模板清单（Workflow Templates）

所有 6 个内置模板定义于 `src/universal_converter/workflow/templates.py`，均已通过 `tests/test_workflow_engine.py` 真实文件端到端执行验证：

1. **模板 1：图片批量压缩（`tpl_image_webp_compress`）**
   - 流程：`input_folder` → `identify_format` → `condition_category(图片)` → `process_image(webp, quality=82)` → `output_dir` → `output_report`
2. **模板 2：办公文档归档（`tpl_office_pdf_archive`）**
   - 流程：`input_folder` → `identify_format` → `condition_ext(docx/xlsx/pptx/...)` → `process_document(pdf)` → `output_categorize`
3. **模板 3：音视频提取（`tpl_media_audio_mp3`）**
   - 流程：`input_folder` → `identify_format` → `condition_category(音频/视频)` → `process_video(mp3, 192k)` → `output_date_dir`
4. **模板 4：文件自动分类归档（`tpl_auto_categorize`）**
   - 流程：`input_recursive` → `identify_format` → `output_categorize` → `output_report`
5. **模板 5：数据文件批量转换（`tpl_data_convert`）**
   - 流程：`input_folder` → `identify_format` → `condition_category(数据文件)` → `process_data(csv)` → `output_dir`
6. **模板 6：压缩包安全解压与分类归档（`tpl_archive_batch`）**
   - 流程：`input_folder` → `identify_format` → `condition_category(压缩包)` → `process_archive_extract` → `output_categorize`
