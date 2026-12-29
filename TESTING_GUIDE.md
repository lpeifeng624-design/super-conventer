# Universal Converter 自动化测试指南（v1.1.0）

## 一、测试目录结构
- `tests/fixtures/sample_builder.py`：一键生成 50 个覆盖图片、PDF、办公、音视频、压缩包、3D、电子书、字体、结构化数据与边界异常的真实测试样本。
- `tests/samples/`：自动化生成的真实测试样本库。
- `tests/expected/corpus_manifest.json`：样本清单与元数据索引。
- `tests/reports/`：真实测试结果产物（`matrix_results.json`、`benchmark_results.json`、`stress_results.json`）。

## 二、常用测试命令

```bash
# 1. 重建全类别真实测试样本库
PYTHONPATH=src python3 tests/fixtures/sample_builder.py

# 2. 运行全量七阶段回归测试（含 GUI 无头冒烟与 21 页面验证）
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest -q

# 3. 单独运行 82 组全格式转换组合矩阵测试
PYTHONPATH=src:tests python3 -m pytest tests/test_conversion_matrix.py -v

# 4. 运行真实性能基准测试
PYTHONPATH=src python3 tests/benchmark_runner.py

# 5. 运行 100 文件连续压测与批量规则测试
PYTHONPATH=src python3 -m pytest tests/test_stress_and_batch.py -v
```
