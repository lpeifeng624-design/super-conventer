# 转换前后预览与多模态文件对比（File Comparison）

## 1. 多模态对比能力（`FileComparisonService` & `ComparisonPage`）
- **图片对比**：尺寸、色彩模式、透明通道、体积增减百分比、MAE 与 PSNR(dB)，并自动生成**像素差异放大热力图 PNG**与 **50% 透明度叠加对比图 PNG**。
- **PDF / 办公文档对比**：页数、字符数、`difflib` 文本相似度与统一差异预览（Unified Diff），支持使用 PyMuPDF 渲染 PDF 首页预览图。
- **音视频对比**：通过 `ffprobe` 对比时长差、码率、编码格式、采样率、声道与分辨率，并可通过 `ffmpeg` 提取视频首帧关键帧用于并排视觉预览。
- **3D 模型对比**：通过 `trimesh` 对比顶点数、面片数、材质数与三维边界盒尺寸（`extents`）。
