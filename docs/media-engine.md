# 音视频处理总架构（Media Engine Overview）

## 1. 设计原则

Universal Converter 第四阶段音视频引擎统一基于本地 **FFmpeg / FFprobe** 构建，严格遵守以下架构原则：

1. **进程隔离与 GUI 解耦**：所有 FFmpeg 子进程均在 `TaskManager` 后台线程池中执行，绝不在 PySide6 GUI 主线程运行。
2. **受控并发（防 CPU 过载）**：`TaskManager` 为 `TaskType.MEDIA_PROCESSING` 维护独立信号量（默认并发上限 `media_concurrency=2`，可动态调整），避免多路视频转码抢占全部 CPU 核心。
3. **无 Shell 安全调用**：通过 `SecurityGuard.build_safe_command` 以参数列表调用外部可执行文件，禁止 `shell=True` 与空字符注入。
4. **实时进度与取消清理**：通过 `-progress pipe:1` 解析 `out_time_us` 与 `speed`，实时回调进度百分比；收到 `cancel_event` 或超时后立即 `terminate()` → `kill()` 子进程并清理临时文件。
5. **容器封装 vs 重新编码分离**：明确区分无损封装（`-c copy`）与重新编码（H.264 / H.265 / VP9 / AV1 / MP3 / AAC / FLAC / Opus），并在转换结果与文档中如实说明。

## 2. 核心组件

| 组件 | 路径 | 职责 |
| :--- | :--- | :--- |
| 外部工具检测 | `core/external_tools.py` | 统一检测 `ffmpeg`、`ffprobe`、`7z`、`unrar`、`soffice`，支持自定义路径覆盖与版本号读取 |
| FFmpeg 运行器 | `plugins/ffmpeg_runner.py` | FFprobe JSON 元数据解析、编码器能力缓存、子进程进度流解析与安全终止 |
| 音频转换插件 | `plugins/audio_engine.py` | 10 种音频格式互转、裁剪/合并/分割、音量调节、Mutagen 标签读写与音质提示 |
| 视频处理插件 | `plugins/video_engine.py` | 12 种视频格式互转、无损封装、压缩/缩放/旋转/裁剪/合并/分割、音轨提取与封面截帧 |
| 音视频中心 UI | `ui/pages/media_page.py` | FFprobe 信息与首帧缩略图预览、参数面板、快捷提取音轨与截帧 |
