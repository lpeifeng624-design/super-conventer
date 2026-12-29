# 视频转换与处理引擎（Video Engine）

## 1. 支持格式

- **视频容器（12 种）**：MP4、MKV、MOV、AVI、WMV、WebM、FLV、MPEG、MPG、TS、M4V、3GP
- **音频提取目标（7 种）**：MP3、WAV、AAC、FLAC、M4A、OGG、OPUS
- **画面截帧/封面提取目标**：PNG、JPG

## 2. 容器封装与编码器策略

- **智能无损封装（Stream Copy）**：当 `stream_copy=True` 且未启用任何画面滤镜（分辨率/旋转/FPS/CRF/裁剪），且源视频/音频编码与目标容器兼容时（例如 H.264+AAC 的 MOV → MP4 或 MP4 → MKV），自动使用 `-c copy` 秒级无损封装。
- **可控重编码**：支持 H.264 (`libx264`)、H.265/HEVC (`libx265`)、VP9 (`libvpx-vp9`)、AV1 (`libsvtav1` / `libaom-av1`)，执行前动态核验当前 FFmpeg 编码器列表。

## 3. 高级视频处理

- **分辨率等比缩放**：支持 `resolution="1280x720"` 或 `width` / `height` 单边约束，使用 `force_original_aspect_ratio=decrease` + 偶数对齐，绝不拉伸变形。
- **画质与码率控制**：CRF（0–45）、目标视频码率、帧率（FPS）。
- **画面旋转**：90° / 180° / 270°（`transpose` 滤镜）。
- **裁剪、合并、分割**：支持 `start_time`/`end_time` 裁剪、多视频 `merge` 拼接、按时长 `split` 分段。
- **首帧预览**：`VideoEnginePlugin.extract_first_frame_bytes()` 通过管道提取单帧 JPEG 字节供 UI 缩略图展示。
