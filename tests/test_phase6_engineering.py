"""第六阶段产品工程化、安全加固、配置备份恢复、诊断包、更新校验与中文路径自动化测试。"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from universal_converter.core.logging_config import SensitiveDataFilter, write_crash_report
from universal_converter.core.models import ConversionRequest
from universal_converter.core.runtime_env import check_disk_space, detect_portable_mode
from universal_converter.services.diagnostic_service import DiagnosticService
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.services.update_service import UpdateService


def test_config_split_corrupt_recovery_and_backup_restore(tmp_path: Path) -> None:
    data_dir = tmp_path / "user_data"
    svc = SettingsService(config_path=data_dir / "settings.json")
    svc.update(theme="dark", max_workers=6, media_concurrency=3, log_level="DEBUG")
    svc.add_recent_file(tmp_path / "示例文件.pdf")
    svc.set_custom_tool_path("ffmpeg", "/custom/bin/ffmpeg")

    assert (data_dir / "settings.json").exists()
    assert (data_dir / "user_preferences.json").exists()
    assert (data_dir / "engine_config.json").exists()

    # 导出配置备份
    backup_zip = tmp_path / "cfg_backup.zip"
    svc.backup_config(backup_zip)
    assert backup_zip.exists()

    # 模拟 settings.json 损坏 -> 必须自动备份损坏文件并恢复默认而不崩溃
    (data_dir / "settings.json").write_text("{corrupt json !!!", encoding="utf-8")
    recovered_svc = SettingsService(config_path=data_dir / "settings.json")
    assert recovered_svc.settings.theme == "light"
    assert list(data_dir.glob("settings.json.corrupt.*.bak"))

    # 从备份恢复原配置
    restored = recovered_svc.restore_config(backup_zip)
    assert restored.theme == "dark"
    assert restored.max_workers == 6
    assert restored.media_concurrency == 3
    assert recovered_svc.engine_config.custom_tool_paths.get("ffmpeg") == "/custom/bin/ffmpeg"

    # 清理自定义路径以免影响其他测试
    recovered_svc.set_custom_tool_path("ffmpeg", "")


def test_portable_flag_detection_and_disk_space_check(tmp_path: Path) -> None:
    app_dir = tmp_path / "portable_app"
    app_dir.mkdir()
    assert detect_portable_mode(app_dir=app_dir) is False
    (app_dir / "portable.flag").write_text("1", encoding="utf-8")
    assert detect_portable_mode(app_dir=app_dir) is True

    ok_small, free_b = check_disk_space(tmp_path, required_bytes=1024)
    assert ok_small is True and free_b > 0
    ok_huge, _ = check_disk_space(tmp_path, required_bytes=10**18)
    assert ok_huge is False


def test_crash_recovery_log_redaction_and_diagnostic_bundle(app_context, tmp_path: Path) -> None:
    # 1. 日志敏感词脱敏
    filt = SensitiveDataFilter()
    rec = logging.LogRecord("test", logging.INFO, "", 0, "connecting with password=TopSecret99 token=abc123", (), None)
    filt.filter(rec)
    assert "TopSecret99" not in rec.msg
    assert "abc123" not in rec.msg
    assert "password=***" in rec.msg

    # 2. 崩溃日志写入与脱敏
    log_dir = tmp_path / "logs"
    try:
        raise RuntimeError("boom password=MySecretPwd")
    except RuntimeError as exc:
        crash_file = write_crash_report(log_dir, type(exc), exc, exc.__traceback__, context="unit_test")
    assert crash_file.exists()
    crash_txt = crash_file.read_text(encoding="utf-8")
    assert "MySecretPwd" not in crash_txt and "password=***" in crash_txt

    # 3. 模拟异常退出残留 running 任务 -> 重启恢复必须标为 failed，绝不伪装完成
    hist_db = tmp_path / "hist_recover.db"
    hist = HistoryService(db_path=hist_db)
    with sqlite3.connect(hist_db) as conn:
        conn.execute(
            """
            INSERT INTO conversion_history (
                task_id, input_path, source_format, target_format, output_path,
                status, input_size_bytes, output_size_bytes, elapsed_seconds, message, created_at
            ) VALUES ('t_orphan', '/tmp/a.mp4', 'mp4', 'mkv', '', 'running', 100, 0, 0, '', '2026-12-28 00:00:00')
            """
        )
        conn.commit()
    fixed = hist.recover_interrupted_tasks()
    assert fixed == 1
    entries = hist.list_entries(limit=10)
    assert entries[0].status == "failed"
    assert "未完成" in entries[0].message

    # 批量删除历史记录
    deleted = hist.delete_entries([entries[0].id])
    assert deleted == 1
    assert hist.list_entries(limit=10) == []

    # 4. 可审查诊断包导出
    preview = DiagnosticService.build_preview(
        registry=app_context["registry"],
        history_service=app_context["history_service"],
        log_dir=log_dir,
    )
    assert "不包含任何用户文档内容" in preview["privacy_notice"]
    assert len(preview["plugins"]) >= 16

    diag_zip = tmp_path / "diagnostics.zip"
    DiagnosticService.export_bundle(
        diag_zip,
        registry=app_context["registry"],
        history_service=app_context["history_service"],
        log_dir=log_dir,
    )
    with zipfile.ZipFile(diag_zip, "r") as zf:
        names = set(zf.namelist())
        assert {"system_info.json", "external_tools_report.json", "plugins_report.json", "recent_failed_tasks.json", "recent_log_tail.txt"}.issubset(names)
        assert any(n.startswith("crashes/crash_") for n in names)


def test_update_service_https_and_sha256_verification(tmp_path: Path) -> None:
    # 拒绝不安全的 HTTP 更新地址
    with pytest.raises(ValueError, match="HTTPS"):
        UpdateService.check_for_updates(manifest_url="http://example.com/update.json")

    # 模拟本地更新包与清单
    pkg = tmp_path / "UniversalConverter-2.0.0-Setup.exe"
    pkg.write_bytes(b"Simulated installer binary payload 2026")
    good_sha = hashlib.sha256(pkg.read_bytes()).hexdigest()

    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(
        json.dumps(
            {
                "version": "2.0.0",
                "build_date": "2027-01-15",
                "channel": "stable",
                "download_url": "https://releases.example.com/UniversalConverter-2.0.0-Setup.exe",
                "sha256": good_sha,
                "release_notes": "测试模拟更新版本",
            }
        ),
        encoding="utf-8",
    )

    res = UpdateService.check_for_updates(local_manifest_path=manifest_file)
    assert res.has_update is True and res.latest_version == "2.0.0"

    ok, _ = UpdateService.verify_package_sha256(pkg, good_sha)
    assert ok is True

    # 篡改后必须拒绝
    pkg.write_bytes(b"Tampered payload!")
    ok_bad, msg_bad = UpdateService.verify_package_sha256(pkg, good_sha)
    assert ok_bad is False and "校验失败" in msg_bad


def test_chinese_path_and_filename_conversion(app_context, tmp_path: Path) -> None:
    cn_in_dir = tmp_path / "中文输入目录_2026"
    cn_out_dir = tmp_path / "中文输出目录_结果"
    cn_in_dir.mkdir()
    cn_img = cn_in_dir / "产品截图_测试样本.png"
    Image.new("RGBA", (64, 48), (30, 120, 220, 255)).save(cn_img)

    res = app_context["dispatcher"].convert(
        ConversionRequest(input_path=cn_img, target_format="webp", output_dir=cn_out_dir)
    )
    assert res.success and res.primary_output is not None
    assert res.primary_output.exists() and "产品截图_测试样本" in res.primary_output.name
