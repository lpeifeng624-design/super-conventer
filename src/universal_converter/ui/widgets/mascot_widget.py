"""Original Universal Converter 3D clay mascot widget ('转转怪') & sticker UI primitives.

Supports all 10 expressive moods with consistent character identity and
low-overhead, toggleable micro-animations (blink / gentle bounce on success or drop).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

MASCOT_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "mascot"

# All 10 requested expressions mapped to consistent 3D clay mascot poses + default funny captions
MOOD_CATALOG: dict[str, tuple[str, str]] = {
    "stare": ("mascot_side_eye.png", "一本正经地发呆中..."),
    "side_eye": ("mascot_side_eye.png", "斜眼观察你准备传什么神秘文件"),
    "tongue": ("mascot_tongue.png", "略略略，压缩包我直接坐上去"),
    "shocked": ("mascot_tongue.png", "震惊！这文件怎么这么大！"),
    "speechless": ("mascot_side_eye.png", "无语...但还是帮你干活吧"),
    "ecstatic": ("mascot_proud.png", "搞定！这把稳了！"),
    "collapsed": ("mascot_collapsed.png", "完了，这题超纲了..."),
    "working": ("mascot_working.png", "别催！正在施法！"),
    "confused": ("mascot_folder.png", "收到！让我研究研究。"),
    "proud": ("mascot_proud.png", "骄傲展示成果！看我多靠谱！"),
}

_PIXMAP_CACHE: dict[tuple[str, int], QPixmap] = {}


def load_mascot_pixmap(mood: str, size: int = 96) -> QPixmap:
    """Load and cache a scaled QPixmap for the requested mascot mood."""
    filename = MOOD_CATALOG.get(mood, MOOD_CATALOG["confused"])[0]
    key = (filename, size)
    if key in _PIXMAP_CACHE:
        return _PIXMAP_CACHE[key]
    path = MASCOT_ASSETS_DIR / filename
    pix = QPixmap(str(path))
    if not pix.isNull():
        pix = pix.scaled(
            size,
            size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    _PIXMAP_CACHE[key] = pix
    return pix


class StickerBadge(QLabel):
    """Bold pop-editorial sticker badge with ink border."""

    def __init__(self, text: str, bg_color: str = "#FFD93D", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setStyleSheet(
            f"background-color: {bg_color}; color: #302B25; border: 2px solid #302B25; "
            "border-radius: 10px; padding: 3px 10px; font-weight: 800; font-size: 12px;"
        )


class MascotWidget(QWidget):
    """Consistent 3D mascot display with optional low-CPU micro-animations."""

    _global_animations_enabled: bool = True

    def __init__(
        self,
        mood: str = "confused",
        *,
        size: int = 104,
        speech: Optional[str] = None,
        show_speech: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._mood = mood
        self._size = size
        self._show_speech = show_speech
        self._animations_enabled = MascotWidget._global_animations_enabled

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.avatar_frame = QFrame()
        self.avatar_frame.setFixedSize(size + 12, size + 12)
        self.avatar_frame.setStyleSheet(
            "background-color: #FFF8E8; border: 2px solid #302B25; border-radius: 18px;"
        )
        av_lay = QVBoxLayout(self.avatar_frame)
        av_lay.setContentsMargins(4, 4, 4, 4)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        av_lay.addWidget(self.image_label)
        layout.addWidget(self.avatar_frame)

        self.speech_bubble = QLabel()
        self.speech_bubble.setWordWrap(True)
        self.speech_bubble.setStyleSheet(
            "background-color: #FFFFFF; color: #302B25; border: 2px solid #302B25; "
            "border-radius: 14px; padding: 8px 12px; font-weight: 800; font-size: 13px;"
        )
        self.speech_bubble.setVisible(show_speech)
        layout.addWidget(self.speech_bubble, 1)

        # Gentle occasional peek/blink timer (every 5.5s, never continuous high-freq jitter)
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(5500)
        self._idle_timer.timeout.connect(self._gentle_idle_tick)
        self._hop_anim: Optional[QPropertyAnimation] = None

        self.set_mood(mood, speech=speech)
        if self._animations_enabled:
            self._idle_timer.start()

    @classmethod
    def set_global_animations_enabled(cls, enabled: bool) -> None:
        cls._global_animations_enabled = enabled

    def set_animations_enabled(self, enabled: bool) -> None:
        self._animations_enabled = enabled
        if enabled:
            self._idle_timer.start()
        else:
            self._idle_timer.stop()

    def set_mood(self, mood: str, *, speech: Optional[str] = None, animate: bool = False) -> None:
        self._mood = mood if mood in MOOD_CATALOG else "confused"
        default_caption = MOOD_CATALOG[self._mood][1]
        self.image_label.setPixmap(load_mascot_pixmap(self._mood, self._size))
        if self._show_speech:
            self.speech_bubble.setText(speech if speech is not None else default_caption)
        if animate and self._animations_enabled:
            self.bounce()

    def bounce(self) -> None:
        """One-shot light bounce on success, drop, or hover — never blocks GUI thread."""
        if not self._animations_enabled or not self.isVisible():
            return
        geo = self.image_label.geometry()
        if geo.width() <= 0:
            return
        up = QRect(geo.x(), max(0, geo.y() - 5), geo.width(), geo.height())
        anim = QPropertyAnimation(self.image_label, b"geometry", self)
        anim.setDuration(220)
        anim.setStartValue(geo)
        anim.setKeyValueAt(0.5, up)
        anim.setEndValue(geo)
        anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._hop_anim = anim
        anim.start()

    def _gentle_idle_tick(self) -> None:
        if self._animations_enabled and self.isVisible():
            self.bounce()
