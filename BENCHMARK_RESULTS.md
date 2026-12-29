# Universal Converter 性能基准与压力测试报告（v1.1.0）

> 生成时间：2026-12-28T05:43:34 | 运行环境：Linux 6.12.117+ / Python 3.11.2 / 2 vCPU

## 一、单文件与并发批量性能基准（实测数据）

| 测试场景 | 格式组合 | 引擎 | 输入 (KB) | 输出 (KB) | 耗时 (s) | Python 峰值内存 (MB) | 吞吐 (MB/s) | 状态 |
|---|---|---|---|---|---|---|---|---|
| 小图 PNG→WEBP (240×160) | PNG→WEBP | `pillow_image` | 1.11 | 2.71 | 0.0871 | 1.38 | 0.012 | passed |
| 中图 PNG→JPG (1920×1080) | PNG→JPG | `pillow_image` | 11.18 | 49.03 | 0.0367 | 0.03 | 0.298 | passed |
| 大图 PNG→WEBP (3840×2160 4K) | PNG→WEBP | `pillow_image` | 34.26 | 34.53 | 0.4449 | 0.08 | 0.075 | passed |
| 办公 DOCX→PDF (LibreOffice) | DOCX→PDF | `word_engine` | 36.09 | 32.56 | 1.453 | 0.06 | 0.024 | passed |
| 多页 PDF→PNG (2页 150DPI) | PDF→PNG | `pdf_engine` | 10.37 | 86.15 | 0.2532 | 6.25 | 0.04 | passed |
| 音频 WAV→MP3 (FFmpeg 1.5s) | WAV→MP3 | `audio_engine` | 129.24 | 36.78 | 0.2032 | 0.09 | 0.621 | passed |
| 音频 WAV→FLAC (FFmpeg 无损) | WAV→FLAC | `audio_engine` | 129.24 | 29.9 | 0.2573 | 0.07 | 0.49 | passed |
| 视频 MP4→MKV (FFmpeg 320×240) | MP4→MKV | `video_engine` | 24.59 | 32.26 | 0.3978 | 0.09 | 0.06 | passed |
| 3D 模型 OBJ→GLB (trimesh) | OBJ→GLB | `model3d_engine` | 9.55 | 6.31 | 0.0202 | 0.37 | 0.461 | passed |
| 结构化数据 5000行 JSON→Parquet | JSON→PARQUET | `pro_data_engine` | 245.44 | 93.26 | 0.1255 | 2.75 | 1.909 | passed |
| 并发批量 20×PNG→WEBP (4线程) | PNG→WEBP | `pillow_image (4 workers)` | 22.25 | 54.18 | 0.1211 | 0.19 | 0.179 | passed |

## 二、稳定性与压力测试结果

- **连续 100 文件批量转换（PNG→WEBP，4 线程）**：成功 **100/100**，失败 **0**，总耗时 **0.3559s**，吞吐 **280.96 文件/秒**。
- **临时目录与资源泄漏核验**：转换前后系统临时目录 `uc_conv_*` 残留数 = **0**。
- **防重复提交 / 任务取消 / 同名冲突策略**：`DuplicateTaskError` 准确拦截；排队中任务可安全取消且 `wait_for_all()` 正常返回；`RENAME` / `OVERWRITE` / `SKIP` 三种策略均实测通过。
- **中文路径与特殊字符文件名**：`中文测试_报告.txt`、`中文图片_样本.png`、`sample (v2) [test] #1.png` 均 100% 通过转换与质量校验。

## 三、第七阶段发现并修复的关键性能瓶颈

1. **转换能力图与外部工具版本重复检测瓶颈（120× 加速）**：初版 `PluginRegistry.get_conversion_graph()` 在每次路径规划时对约 1,000+ 格式组合循环调用 `plugin.can_convert()`，触发 `ExternalToolManager._read_version()` 反复启动 `ffmpeg -version` / `soffice --version` 子进程，导致单次不支持路径查询耗时高达 **~35 秒**。通过在 `ExternalToolManager` 增加版本缓存并在 `PluginRegistry` 增加转换图缓存（注册/变更时自动失效），同等诊断用例耗时从 **50.50s 降至 0.42s**。
