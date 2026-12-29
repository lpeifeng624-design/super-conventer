# 工作流 JSON 格式规范（Workflow Format Spec v1.0）

## 1. 安全约束
- 工作流文件仅保存**节点拓扑、参数配置与元信息**，**绝不嵌入用户原始文件内容或二进制数据**。

## 2. 标准结构（`schema_version = "1.0"`）
```json
{
  "workflow_id": "tpl_image_webp_compress",
  "name": "模板1：图片批量压缩（转 WEBP）",
  "description": "扫描输入文件夹中的图片并批量压缩为 WEBP",
  "schema_version": "1.0",
  "on_error": "skip_file",
  "tags": ["图片", "压缩", "WEBP"],
  "nodes": [
    {"node_id": "in_1", "node_type": "input_folder", "title": "输入图片文件夹", "params": {"folder": ""}, "x": 60, "y": 120}
  ],
  "edges": [
    {"source_id": "in_1", "target_id": "id_1", "source_port": "out", "target_port": "in"}
  ]
}
```

## 3. 旧版本迁移兼容
`migrate_workflow_dict()` 自动将 `0.9` 等旧版字段（`version` / `id` / `steps` / `links`）迁移为 `1.0` 标准结构。

## 4. 持久化管理（`WorkflowStore`）
支持本地目录的 `save`、`load`、`list_all`、`duplicate`、`rename`、`delete`、`export_to` 与 `import_from`。
