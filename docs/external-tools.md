# 外部工具检测与配置指南（External Tools）

Universal Converter 默认纯本地处理，所有外部 CLI 工具均由 `universal_converter.core.external_tools.ExternalToolManager` 统一检测与管理，绝不假设外部工具必然存在。

## 1. 外部工具清单与用途

| 工具 | 关键用途 | 当前测试环境状态 | 缺失时降级策略 |
| :--- | :--- | :--- | :--- |
| **FFmpeg** (`ffmpeg`) | 音频/视频转码、无损封装、裁剪、合并、截帧 | ✅ `/usr/bin/ffmpeg` (`5.1.9-0+deb12u1`) | 明确提示安装 FFmpeg，UI 徽章标黄提醒 |
| **FFprobe** (`ffprobe`) | 音视频流信息解析、时长/分辨率校验 | ✅ `/usr/bin/ffprobe` (`5.1.9-0+deb12u1`) | 明确提示安装 FFprobe |
| **LibreOffice** (`soffice`) | DOC/RTF/ODT/XLS/PPT/ODP 高保真转 PDF | ✅ `/usr/bin/soffice` | 降级使用纯 Python 引擎或提示安装 LibreOffice |
| **7-Zip** (`7z` / `7za` / `7zz`) | RAR/特殊 7Z 外部备选支持 | ⚠ 未安装（常规 7Z 已由 `py7zr` 原生支持） | 7Z 仍可全功能读写，不受影响 |
| **UnRAR** (`unrar` / `rar`) | RAR 格式解压与内容预览 | ⚠ 未安装 | 解压 RAR 时明确返回安装提示，绝不崩溃或伪造结果 |

## 2. 自定义路径覆盖

可通过 `ExternalToolManager.set_custom_path(tool_key, path)` 或环境变量指定便携版工具路径；所有外部命令调用均采用列表参数 + 超时控制，严禁 `shell=True`。
