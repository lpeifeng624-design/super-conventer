"""离线智能转换方案推荐引擎：基于真实可用引擎、文件属性与可选历史偏好动态生成推荐方案，绝不虚构预估耗时或输出体积。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.services.history_service import HistoryService
from universal_converter.services.smart_inspector import SmartFileInspector, SmartFileProfile


@dataclass
class ConversionRecommendation:
    """单条动态转换推荐方案。"""

    target_format: str
    scenario: str
    engine_id: str
    engine_name: str
    quality_loss_risk: str  # "无损" | "低风险" | "中等（有损压缩或排版微调）" | "较高（跨模态/纯文本提取）"
    external_dependencies: list[str] = field(default_factory=list)
    estimated_output_size_note: str | None = None  # 无法可靠估算时必须为 None
    estimated_time_note: str | None = None         # 无可靠数据时必须为 None
    priority_score: int = 50
    recommended_options: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    from_user_history: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 本地离线领域推荐知识规则：(source_format_set, target_format, scenario, quality_risk, base_score, default_options)
_OFFLINE_RULES: list[tuple[set[str], str, str, str, int, dict[str, Any]]] = [
    # 图片
    ({"png", "bmp", "tiff", "tif", "webp", "avif", "heic", "heif"}, "jpg", "适合普通照片、邮件与全平台兼容展示", "中等（有损压缩，不支持透明通道）", 90, {"quality": 90}),
    ({"png", "jpg", "jpeg", "bmp", "tiff", "tif", "heic", "heif"}, "webp", "适合网页发布与显著减小图片体积（保留透明通道）", "低风险（支持高画质压缩与透明通道）", 95, {"quality": 85}),
    ({"jpg", "jpeg", "webp", "bmp", "tiff", "tif", "gif", "avif", "heic", "heif", "svg"}, "png", "适合无损保存、二次编辑与透明背景需求", "无损", 88, {}),
    ({"png", "jpg", "jpeg", "webp", "svg", "tiff", "tif"}, "pdf", "适合文档归档、打印或统一提交", "低风险", 80, {}),
    ({"png", "jpg", "jpeg", "webp"}, "avif", "新一代高压缩率图片格式，适合极限体积优化", "低风险（高压缩比有损）", 72, {"quality": 82}),
    # PDF
    ({"pdf"}, "docx", "适合重新编辑 PDF 文本与表格内容", "中等（复杂跨页排版可能存在微调）", 92, {}),
    ({"pdf"}, "txt", "适合快速提取纯文本内容用于检索或分析", "较高（仅保留文本，不含图片与排版）", 85, {}),
    ({"pdf"}, "png", "适合将 PDF 每页导出为高清图片用于演示或防篡改预览", "无损（按指定 DPI 光栅化）", 82, {"dpi": 150}),
    ({"pdf"}, "html", "适合网页内嵌阅读与内容抽取", "中等", 74, {}),
    # 办公文档
    ({"docx", "doc", "odt", "rtf", "pptx", "odp", "xlsx", "ods", "txt", "md", "html"}, "pdf", "适合定版阅读、跨设备分享与正式归档", "低风险", 96, {}),
    ({"docx", "doc", "odt", "rtf", "html", "md"}, "txt", "适合提取纯文本内容，体积极小", "较高（不保留格式与图片）", 80, {}),
    ({"docx", "doc", "odt", "rtf", "md"}, "html", "适合网页发布与富文本展示", "低风险", 82, {}),
    ({"docx", "html"}, "md", "适合技术文档、知识库与 Markdown 笔记管理", "中等（简化复杂样式）", 78, {}),
    ({"xlsx", "xls", "ods"}, "csv", "适合数据分析、程序导入与跨系统交换", "中等（仅导出当前工作表纯值，不含公式）", 90, {}),
    ({"csv", "tsv", "json", "ods"}, "xlsx", "适合在 Excel 中可视化编辑与汇总分析", "无损", 90, {}),
    # 音频
    ({"wav", "flac", "aiff", "alac", "m4a", "ogg", "opus", "wma", "aac"}, "mp3", "适合通用播放器、手机与跨平台分享", "中等（有损压缩，192kbps 听感接近无损）", 95, {"bitrate": "192k"}),
    ({"wav", "aiff", "alac"}, "flac", "适合无损压缩存档，兼顾音质与空间节省", "无损", 92, {}),
    ({"wav", "flac", "mp3", "ogg", "opus"}, "aac", "适合移动设备与主流流媒体工作流", "中等（高效率有损压缩）", 82, {"bitrate": "192k"}),
    ({"mp3", "flac", "aac", "m4a", "ogg", "opus"}, "wav", "适合音频剪辑软件与无压缩母带处理", "无损解码（体积增大）", 78, {}),
    # 视频
    ({"mov", "mkv", "avi", "wmv", "flv", "webm", "mpeg", "mpg", "ts", "3gp", "m4v"}, "mp4", "适合全平台广泛兼容播放与社交分享（H.264/AAC）", "低风险（高质量重编码）", 96, {}),
    ({"mp4", "mov", "mkv", "avi"}, "webm", "适合网页 HTML5 嵌入与在线播放", "中等（VP9/Opus 编码）", 84, {}),
    ({"mp4", "mov", "avi", "webm"}, "mkv", "适合多音轨/字幕封装与本地高清归档", "低风险", 82, {}),
    ({"mp4", "mov", "mkv", "avi", "webm", "flv"}, "mp3", "适合从视频中快速提取纯音频轨道", "较高（仅保留音轨，移除画面）", 76, {}),
    # 压缩包
    ({"zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz", "rar"}, "folder", "安全解压到独立目录（内置 ZIP-slip 路径穿越防护）", "无损", 95, {}),
    ({"7z", "tar", "tar.gz", "tgz"}, "zip", "转换为全平台免装软件即可打开的通用 ZIP 格式", "无损", 88, {}),
    ({"zip", "tar", "tar.gz"}, "7z", "适合更高压缩率归档节省磁盘空间", "无损", 84, {}),
    # 3D 模型
    ({"obj", "stl", "ply", "off", "gltf"}, "glb", "适合 Web 3D 展示、游戏引擎与单文件二进制分发", "低风险", 94, {}),
    ({"obj", "glb", "gltf", "ply"}, "stl", "适合 3D 打印切片软件导入", "中等（仅保留几何网格，不含材质与 UV）", 88, {}),
    ({"glb", "stl", "ply", "off"}, "obj", "适合主流 3D 建模软件通用导入与网格编辑", "低风险", 84, {}),
    # 电子书
    ({"epub", "fb2"}, "pdf", "适合固定版式阅读与打印", "低风险", 90, {}),
    ({"epub", "fb2"}, "docx", "适合提取电子书内容并进行排版编辑", "中等", 84, {}),
    ({"epub", "fb2"}, "txt", "适合纯文本阅读器或文本分析", "较高（仅保留纯文本）", 78, {}),
    # 字体
    ({"ttf", "otf", "woff"}, "woff2", "适合现代网页字体加载，压缩率最高", "无损字形（WOFF2 高效压缩）", 95, {}),
    ({"ttf", "otf", "woff2"}, "woff", "适合兼容旧版浏览器的网页字体", "无损字形", 84, {}),
    ({"woff", "woff2"}, "ttf", "还原为桌面系统可直接安装的 TrueType 字体", "无损字形", 86, {}),
    # 专业数据
    ({"json", "csv", "tsv", "sqlite"}, "parquet", "适合大数据列式存储与高性能分析", "无损", 92, {}),
    ({"parquet", "sqlite", "yaml", "yml", "xml", "toml"}, "json", "适合 API 调试、程序交换与通用阅读", "无损", 90, {}),
    ({"json", "parquet", "sqlite", "feather"}, "csv", "适合表格软件直接打开查看", "中等（嵌套结构将扁平化）", 86, {}),
    ({"json", "csv", "parquet"}, "sqlite", "适合本地 SQL 查询与关系型数据存档", "无损", 82, {}),
]


class SmartRecommendationService:
    """离线智能转换方案推荐引擎（绝不上传文件，绝不虚构预估体积或耗时）。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        inspector: SmartFileInspector | None = None,
        history_service: HistoryService | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._inspector = inspector or SmartFileInspector()
        self._history_service = history_service

    def _get_history_boost(self, source_format: str) -> dict[str, int]:
        """仅在用户允许历史记录时统计本地成功转换的偏好加分。"""
        if self._history_service is None:
            return {}
        counts: dict[str, int] = {}
        try:
            for item in self._history_service.list_recent(limit=100):
                if item.status == "completed" and item.source_format.lower() == source_format:
                    dst = item.target_format.lower()
                    counts[dst] = counts.get(dst, 0) + 1
        except Exception:
            pass
        return counts

    def recommend(
        self,
        file_path: Path | str,
        *,
        allow_history: bool = False,
        max_items: int = 5,
    ) -> tuple[SmartFileProfile, list[ConversionRecommendation]]:
        profile = self._inspector.inspect(file_path)
        if profile.is_unknown:
            return profile, []

        src = profile.detected_format
        available_targets = set(self._dispatcher.get_available_targets(src))
        history_counts = self._get_history_boost(src) if allow_history else {}

        candidates: dict[str, ConversionRecommendation] = {}

        # 1. 根据本地领域规则匹配，并严格按真实可用引擎过滤
        for src_set, dst, scenario, risk, base_score, default_opts in _OFFLINE_RULES:
            if src not in src_set or dst == src or dst not in available_targets:
                continue
            direct = self._dispatcher.registry.find_direct_plugins(src, dst)
            if not direct:
                continue
            plugin = direct[0]
            ok, _reason = plugin.is_available()
            if not ok:
                continue

            # 扫描 PDF 专项智能建议：若是扫描 PDF，提升 OCR 提取文本的推荐说明
            final_scenario = scenario
            final_opts = dict(default_opts)
            if src == "pdf" and profile.attributes.get("likely_scanned") and dst == "txt":
                final_scenario = "检测到可能是扫描版 PDF，建议启用离线 OCR 识别提取可编辑纯文本"
                final_opts["engine"] = "ocr_engine"
                base_score += 8

            hist_hits = history_counts.get(dst, 0)
            score = base_score + min(10, hist_hits * 3)
            warnings = plugin.get_quality_warnings(src, dst, Path(profile.file_path))

            candidates[dst] = ConversionRecommendation(
                target_format=dst,
                scenario=final_scenario,
                engine_id=plugin.plugin_id,
                engine_name=plugin.display_name,
                quality_loss_risk=risk,
                external_dependencies=list(plugin.dependencies),
                estimated_output_size_note=None,  # 不虚构预估体积
                estimated_time_note=None,         # 不虚构预估耗时
                priority_score=score,
                recommended_options=final_opts,
                limitations=warnings,
                from_user_history=hist_hits > 0,
            )

        # 2. 若规则未覆盖全部真实支持目标，补充剩余直连可用目标（兜底动态发现）
        if len(candidates) < max_items:
            for dst in sorted(available_targets):
                if dst in candidates or dst == src:
                    continue
                direct = self._dispatcher.registry.find_direct_plugins(src, dst)
                if not direct:
                    continue
                plugin = direct[0]
                ok, _ = plugin.is_available()
                if not ok:
                    continue
                candidates[dst] = ConversionRecommendation(
                    target_format=dst,
                    scenario=f"转换为 {dst.upper()} 格式（由 {plugin.plugin_id} 引擎支持）",
                    engine_id=plugin.plugin_id,
                    engine_name=plugin.display_name,
                    quality_loss_risk="按目标格式特性决定",
                    external_dependencies=list(plugin.dependencies),
                    estimated_output_size_note=None,
                    estimated_time_note=None,
                    priority_score=40 + min(10, history_counts.get(dst, 0) * 3),
                    limitations=plugin.get_quality_warnings(src, dst, Path(profile.file_path)),
                    from_user_history=history_counts.get(dst, 0) > 0,
                )

        ranked = sorted(candidates.values(), key=lambda r: (-r.priority_score, r.target_format))
        return profile, ranked[:max_items]


@dataclass
class ConversionPathPlan:
    """统一转换路径评估结果（含步骤、引擎、依赖、信息损失、风险与转换前检查）。"""

    source_format: str
    target_format: str
    supported: bool
    is_intermediate: bool
    steps: list[str] = field(default_factory=list)
    engines: list[str] = field(default_factory=list)
    external_dependencies: list[str] = field(default_factory=list)
    info_loss: str = ""
    risk_warnings: list[str] = field(default_factory=list)
    pre_checks: list[str] = field(default_factory=list)
    tested_reliable: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _evaluate_conversion_path_impl(
    service: SmartRecommendationService,
    file_path: Path | str,
    target_format: str,
) -> ConversionPathPlan:
    p = Path(file_path).expanduser().resolve()
    dst = target_format.strip().lower().lstrip(".")
    pre_checks: list[str] = []
    if not p.exists() or not p.is_file():
        return ConversionPathPlan(
            source_format="",
            target_format=dst,
            supported=False,
            is_intermediate=False,
            pre_checks=["输入文件不存在或不可读"],
            reason="输入文件不存在",
        )
    pre_checks.append(f"文件存在且可读（{p.stat().st_size} 字节）")
    profile = service._inspector.inspect(p)
    src = profile.detected_format.lower()
    if profile.is_unknown or not src:
        return ConversionPathPlan(
            source_format="unknown",
            target_format=dst,
            supported=False,
            is_intermediate=False,
            pre_checks=pre_checks + ["未能识别源文件真实格式"],
            reason="源文件格式未知，无法规划转换路径",
        )
    pre_checks.append(f"已识别真实格式：{src.upper()}（{getattr(profile, 'smart_category', 'other')}）")
    if src == dst:
        return ConversionPathPlan(
            source_format=src,
            target_format=dst,
            supported=False,
            is_intermediate=False,
            pre_checks=pre_checks,
            reason="源格式与目标格式相同，无需转换",
        )

    # 1. 优先查找直接可用路径
    direct = service._dispatcher.registry.find_direct_plugins(src, dst)
    for plugin in direct:
        ok, status_msg = plugin.is_available()
        if ok:
            warnings = plugin.get_quality_warnings(src, dst, p)
            pre_checks.append(f"主引擎 {plugin.plugin_id} 可用：{status_msg}")
            return ConversionPathPlan(
                source_format=src,
                target_format=dst,
                supported=True,
                is_intermediate=False,
                steps=[f"{src.upper()} → {dst.upper()}"],
                engines=[plugin.plugin_id],
                external_dependencies=list(plugin.dependencies),
                info_loss="视目标格式而定（见风险提示）" if warnings else "无明显已知结构损失（建议转换后自动校验）",
                risk_warnings=warnings,
                pre_checks=pre_checks,
                tested_reliable=not bool(plugin.dependencies),
                reason=f"支持直接转换（引擎：{plugin.display_name}）",
            )

    # 2. 尝试通过调度器规划可靠的两步中间路径（避免无意义的多跳转换）
    try:
        chain = service._dispatcher.find_conversion_chain(src, dst)
    except Exception:
        chain = []
    if chain and len(chain) <= 2:
        steps: list[str] = []
        engines: list[str] = []
        deps: list[str] = []
        warns: list[str] = ["经过中间格式转换，可能引入额外的排版、元数据或压缩损失"]
        for step in chain:
            # step 可能是 (plugin, step_src, step_dst) 或对象
            if isinstance(step, tuple) and len(step) >= 3:
                plg, s_fmt, t_fmt = step[0], step[1], step[2]
            else:
                plg = getattr(step, "plugin", None)
                s_fmt = getattr(step, "source_format", src)
                t_fmt = getattr(step, "target_format", dst)
            steps.append(f"{str(s_fmt).upper()} → {str(t_fmt).upper()}")
            if plg is not None:
                engines.append(plg.plugin_id)
                deps.extend(list(plg.dependencies))
        pre_checks.append(f"未找到直连引擎，已规划 {len(chain)} 步中间路径")
        return ConversionPathPlan(
            source_format=src,
            target_format=dst,
            supported=True,
            is_intermediate=True,
            steps=steps,
            engines=engines,
            external_dependencies=sorted(set(deps)),
            info_loss="中等偏高（中间格式转换可能丢失部分原始样式或元数据）",
            risk_warnings=warns,
            pre_checks=pre_checks,
            tested_reliable=False,
            reason="通过中间路径支持转换（未标记为无损可靠，请核对输出）",
        )

    return ConversionPathPlan(
        source_format=src,
        target_format=dst,
        supported=False,
        is_intermediate=False,
        pre_checks=pre_checks + ["未找到可用直连或两步中间转换路径"],
        reason=f"当前环境不支持 {src.upper()} → {dst.upper()}（缺少可用引擎或无合理转换路径）",
    )


SmartRecommendationService.evaluate_conversion_path = _evaluate_conversion_path_impl
