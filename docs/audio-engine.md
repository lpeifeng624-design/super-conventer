# 音频转换与处理引擎（Audio Engine）

## 1. 支持格式（10 种）

- **有损格式**：MP3 (`libmp3lame`)、AAC (`aac`)、M4A (`aac` / IPOD 容器)、OGG (`libvorbis`)、OPUS (`libopus`)、WMA (`wmav2`)
- **无损格式**：WAV (`pcm_s16le`)、FLAC (`flac`)、AIFF (`pcm_s16be`)、ALAC (`alac`)

## 2. 核心与高级功能

- **任意合理路径互转**：WAV ↔ MP3、FLAC ↔ MP3、M4A/AAC/OGG/OPUS/WMA → MP3、AIFF ↔ WAV、ALAC ↔ FLAC 等。
- **参数控制**：
  - 比特率：`64k / 96k / 128k / 192k / 256k / 320k`
  - 采样率：`22050 / 44100 / 48000 / 96000 Hz`
  - 声道数：单声道 (`1`) / 立体声 (`2`)
  - 音量调整：`volume_db`（`-30 dB` 至 `+30 dB`）
- **高级处理**：
  - 音频裁剪（`start_time` / `end_time`）
  - 音频合并（`operation="merge"` + `extra_inputs`）
  - 音频分割（`operation="split"` + `segment_seconds`，自动过滤末尾无效空片段）
  - 元数据读取与 ID3/音频标签写入（`mutagen`）

## 3. 音质如实说明规则

- **无损 → 有损**（如 FLAC → MP3）：系统在结果 `warnings` 中明确提示「从无损格式转换为有损格式，会产生不可逆的高频细节与音质损失」。
- **有损 → 无损**（如 MP3 → FLAC）：系统明确警示「从有损格式转换为无损格式无法恢复已丢失的原始音质，仅会增大文件体积」。

## 4. 输出校验

所有输出音频均通过 `FFmpegRunner.probe()` 校验：确认文件非空、包含有效音频流且 `duration_seconds > 0`。
