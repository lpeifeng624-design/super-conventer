# 图片转换引擎技术文档（Image Engine）

## 1. 引擎组成
- **`PillowImagePlugin`**（`src/universal_converter/plugins/image_pillow.py`）：基于 Pillow 11 + `pillow-heif` + `pillow-avif-plugin` + ReportLab，处理位图格式互转、高级图像变换及单图/多图合并 PDF。
- **`SvgRasterPlugin`**（`src/universal_converter/plugins/image_svg.py`）：基于 CairoSVG，将 SVG 矢量图按缩放倍率或目标像素尺寸栅格化为 PNG / JPG / WEBP 或直接导出 PDF。

## 2. 支持格式与特殊规则
- **透明通道处理**：PNG / WEBP / TIFF / GIF / ICO / AVIF / HEIC 保留 RGBA；转 JPG / BMP / PDF 时自动在用户指定背景色（默认 `#FFFFFF`）上执行 Alpha 合成并返回质量提示。
- **多帧与多页**：支持 GIF `frame_index` 帧选择与多页 TIFF / GIF `export_all_frames=True` 拆分为多张独立图片。
- **HEIC / AVIF 编解码探测**：启动时动态探测 `pillow_heif` 与 `pillow_avif`，缺失时自动隐藏对应格式并报告原因，不引发崩溃。
- **安全限制**：启用 `Image.MAX_IMAGE_PIXELS = 178_956_970` 防范超大解压炸弹，校验宽高上限 `16384px` 与颜色十六进制格式。

## 3. 高级处理流水线
`EXIF 自动纠偏 → 裁剪 → 水平/垂直翻转 → 旋转 → 比例缩放 → 自定义宽高 / 最大宽高限制 → 色彩模式转换 → 目标编码与 DPI 写入 → 重新打开校验`。
