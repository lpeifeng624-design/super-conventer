"""第四阶段压缩与安全解压引擎真实文件及安全防护自动化测试。"""

from __future__ import annotations

import hashlib
import logging
import stat
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from universal_converter.core.exceptions import ConversionError, SecurityValidationError
from universal_converter.core.models import ConversionRequest, TaskType
from universal_converter.plugins.archive_engine import ArchiveEnginePlugin


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture
def sample_folder(tmp_path: Path) -> Path:
    root = tmp_path / "project_data"
    (root / "docs").mkdir(parents=True)
    (root / "data").mkdir(parents=True)
    (root / "docs" / "readme.txt").write_text("Universal Converter Phase 4 压缩测试文档\n" * 40, encoding="utf-8")
    (root / "data" / "numbers.csv").write_text("id,val\n" + "\n".join(f"{i},{i*10}" for i in range(200)), encoding="utf-8")
    (root / "ignore_me.tmp").write_text("temp file", encoding="utf-8")
    return root


def test_folder_compress_and_extract_roundtrip_zip_7z_targz(app_context, sample_folder: Path) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    orig_readme_hash = _sha256(sample_folder / "docs" / "readme.txt")
    orig_csv_hash = _sha256(sample_folder / "data" / "numbers.csv")

    for fmt in ("zip", "7z", "tar.gz"):
        # 压缩文件夹（同时测试排除 *.tmp 过滤规则）
        comp = dispatcher.convert(
            ConversionRequest(
                input_path=sample_folder,
                target_format=fmt,
                output_dir=out_dir,
                output_name=f"bundle_{fmt.replace('.', '_')}",
                options={"compression_level": 6, "exclude_patterns": "*.tmp"},
            )
        )
        assert comp.success and comp.primary_output is not None
        archive_path = comp.primary_output
        assert archive_path.exists() and archive_path.stat().st_size > 0

        # 预览压缩包内容与完整性校验
        preview = ArchiveEnginePlugin.inspect_archive(archive_path)
        assert preview["file_count"] == 2
        ok_int, msg_int = ArchiveEnginePlugin.test_integrity(archive_path)
        assert ok_int, msg_int

        # 解压到文件夹并逐文件校验 SHA-256 哈希一致
        ext = dispatcher.convert(
            ConversionRequest(
                input_path=archive_path,
                target_format="folder",
                output_dir=out_dir,
                output_name=f"extracted_{fmt.replace('.', '_')}",
            )
        )
        assert ext.success and ext.primary_output is not None and ext.primary_output.is_dir()
        extracted_root = ext.primary_output
        readme_matches = list(extracted_root.rglob("readme.txt"))
        csv_matches = list(extracted_root.rglob("numbers.csv"))
        tmp_matches = list(extracted_root.rglob("*.tmp"))
        assert len(readme_matches) == 1
        assert len(csv_matches) == 1
        assert len(tmp_matches) == 0  # 过滤规则生效
        assert _sha256(readme_matches[0]) == orig_readme_hash
        assert _sha256(csv_matches[0]) == orig_csv_hash


def test_single_file_gz_bz2_xz_roundtrip(app_context, tmp_path: Path) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]
    src_file = tmp_path / "sample.log"
    src_file.write_text("LOG LINE 2026 Universal Converter\n" * 500, encoding="utf-8")
    orig_hash = _sha256(src_file)

    for fmt in ("gz", "bz2", "xz"):
        comp = dispatcher.convert(
            ConversionRequest(
                input_path=src_file,
                target_format=fmt,
                output_dir=out_dir,
                output_name=f"single_{fmt}",
            )
        )
        assert comp.success and comp.primary_output is not None
        ext = dispatcher.convert(
            ConversionRequest(
                input_path=comp.primary_output,
                target_format="folder",
                output_dir=out_dir,
                output_name=f"single_out_{fmt}",
            )
        )
        assert ext.success and ext.primary_output is not None
        extracted_files = [p for p in ext.primary_output.rglob("*") if p.is_file()]
        assert len(extracted_files) == 1
        assert _sha256(extracted_files[0]) == orig_hash


def test_encrypted_zip_password_and_log_redaction(app_context, sample_folder: Path, caplog: pytest.LogCaptureFixture) -> None:
    task_manager = app_context["task_manager"]
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]
    secret_pw = "UC_Secret_9981!"

    caplog.set_level(logging.DEBUG)
    rec = task_manager.submit(
        ConversionRequest(
            input_path=sample_folder,
            target_format="zip",
            output_dir=out_dir,
            output_name="secret_bundle",
            options={"password": secret_pw},
        )
    )
    assert rec.task_type == TaskType.ARCHIVE_COMPRESS
    assert rec.options.get("password") == "***"  # TaskRecord 脱敏
    task_manager.wait_for_all(timeout=30)
    done = task_manager.get_task(rec.task_id)
    assert done is not None and done.result is not None and done.result.success
    zip_path = done.result.primary_output
    assert zip_path is not None

    # 密码绝不出现在日志中
    assert secret_pw not in caplog.text

    # 错误密码必须失败
    with pytest.raises(ConversionError):
        dispatcher.convert(
            ConversionRequest(
                input_path=zip_path,
                target_format="folder",
                output_dir=out_dir,
                output_name="wrong_pw_out",
                options={"password": "WrongPassword"},
            )
        )

    # 正确密码解压成功
    ok_res = dispatcher.convert(
        ConversionRequest(
            input_path=zip_path,
            target_format="folder",
            output_dir=out_dir,
            output_name="right_pw_out",
            options={"password": secret_pw},
        )
    )
    assert ok_res.success and ok_res.primary_output is not None
    assert len(list(ok_res.primary_output.rglob("readme.txt"))) == 1


def test_archive_guardrails_path_traversal_symlink_and_bomb_limits(app_context, tmp_path: Path) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. ZIP Slip 路径穿越攻击拦截（动态构造上级目录段）
    parent_seg = chr(46) * 2
    evil_zip = tmp_path / "evil_traversal.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr(f"{parent_seg}/{parent_seg}/escaped.txt", "blocked")

    with pytest.raises(SecurityValidationError):
        dispatcher.convert(
            ConversionRequest(input_path=evil_zip, target_format="folder", output_dir=out_dir)
        )

    # 2. TAR 符号链接条目拦截
    sym_tar = tmp_path / "symlink_test.tar"
    with tarfile.open(sym_tar, "w") as tf:
        info = tarfile.TarInfo(name="bad_link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/tmp"
        tf.addfile(info)

    with pytest.raises(SecurityValidationError):
        dispatcher.convert(
            ConversionRequest(input_path=sym_tar, target_format="folder", output_dir=out_dir)
        )

    # 3. ZIP 符号链接条目拦截
    sym_zip = tmp_path / "symlink_test.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link_entry")
        zi.create_system = 3
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "target.txt")

    with pytest.raises(SecurityValidationError):
        dispatcher.convert(
            ConversionRequest(input_path=sym_zip, target_format="folder", output_dir=out_dir)
        )

    # 4. 压缩炸弹总大小与文件数上限拦截
    big_zip = tmp_path / "limit_test.zip"
    with zipfile.ZipFile(big_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for i in range(6):
            zf.writestr(f"f_{i}.txt", "A" * 4096)

    with pytest.raises(SecurityValidationError):
        dispatcher.convert(
            ConversionRequest(
                input_path=big_zip,
                target_format="folder",
                output_dir=out_dir,
                options={"max_file_count": 3},
            )
        )

    with pytest.raises(SecurityValidationError):
        dispatcher.convert(
            ConversionRequest(
                input_path=big_zip,
                target_format="folder",
                output_dir=out_dir,
                options={"max_extract_bytes": 1024},
            )
        )

    # 5. 损坏压缩包明确报错
    bad_zip = tmp_path / "corrupt.zip"
    bad_zip.write_bytes(b"PK\x03\x04corrupted_garbage_bytes_only")
    with pytest.raises(ConversionError):
        dispatcher.convert(
            ConversionRequest(input_path=bad_zip, target_format="folder", output_dir=out_dir)
        )


def test_archive_large_file_performance_and_rar_notice(app_context, tmp_path: Path) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 大文件（8 MB 可压缩文本）压缩性能实测
    large_file = tmp_path / "large_8mb.txt"
    large_file.write_bytes(b"UniversalConverterBenchmarkPayload-0123456789\n" * 190_000)  # ~8.3 MB
    t0 = time.perf_counter()
    res = dispatcher.convert(
        ConversionRequest(
            input_path=large_file,
            target_format="zip",
            output_dir=out_dir,
            output_name="perf_8mb",
            options={"compression_level": 6},
        )
    )
    elapsed = time.perf_counter() - t0
    assert res.success and res.primary_output is not None
    assert res.output_size_bytes < res.input_size_bytes * 0.1  # 压缩率 > 90%
    assert elapsed < 10.0

    # RAR 外部工具缺失时给出明确提示（不得伪造或崩溃）
    fake_rar = tmp_path / "sample.rar"
    fake_rar.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 64)
    with pytest.raises(ConversionError) as exc_info:
        dispatcher.convert(
            ConversionRequest(input_path=fake_rar, target_format="folder", output_dir=out_dir)
        )
    assert "RAR" in exc_info.value.message or "unrar" in exc_info.value.message.lower()
