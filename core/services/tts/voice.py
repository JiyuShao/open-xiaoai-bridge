"""在 Agent 回复与 TTS provider 之间共享并校验语音指令。"""

from dataclasses import dataclass
import re
from typing import Any


_LANGUAGE_RE = re.compile(r"^[a-z]{2,8}(?:-[a-z]{2,8})?$")
_LANGUAGE_ALIASES = {
    "中文": "zh-cn",
    "普通话": "zh-cn",
    "国语": "zh-cn",
    "英文": "en",
    "英语": "en",
    "日文": "ja",
    "日语": "ja",
    "韩文": "ko",
    "韩语": "ko",
}
# Vivi 2.0 的官方 explicit_dialect 枚举。
# 这些值来自火山引擎 API 参数说明；粤语使用 ``yue``，不是中文名或
# ``cantonese``。保留白名单可以避免模型元数据把任意字符串传给供应商。
_DIALECTS = frozenset((
    "dongbei",
    "sichuan",
    "shaanxi",
    "yue",
    "beijing",
    "henan",
    "tianjin",
    "shanghai",
))
_DIALECT_ALIASES = {
    "东北话": "dongbei",
    "东北": "dongbei",
    "四川话": "sichuan",
    "四川": "sichuan",
    "陕西话": "shaanxi",
    "陕西": "shaanxi",
    "粤语": "yue",
    "广东话": "yue",
    "粤": "yue",
    "北京话": "beijing",
    "北京": "beijing",
    "河南话": "henan",
    "河南": "henan",
    "天津话": "tianjin",
    "天津": "tianjin",
    "上海话": "shanghai",
    "上海": "shanghai",
    "cantonese": "yue",
}


@dataclass(frozen=True)
class VoiceDirective:
    """单句语音控制，以及可选的当前会话阶段偏好。"""

    context_text: str | None = None
    explicit_language: str | None = None
    explicit_dialect: str | None = None
    emotion: str | None = None
    persist: bool = False
    speed: float | None = None

    @classmethod
    def from_mapping(cls, value: Any, *, default_persist: bool = False) -> "VoiceDirective | None":
        """解析可选模型元数据；格式异常不能阻断文字回复。"""
        if not isinstance(value, dict):
            return None

        context = value.get("context_text")
        if context is None:
            contexts = value.get("context_texts")
            context = contexts[0] if isinstance(contexts, list) and contexts else None
        if not isinstance(context, str) or not context.strip():
            context = None
        else:
            context = context.strip()[:200]

        language = value.get("explicit_language", value.get("language"))
        if not isinstance(language, str):
            language = None
        else:
            language = language.strip().lower()
            language = _LANGUAGE_ALIASES.get(language, language)
            if not _LANGUAGE_RE.fullmatch(language):
                language = None

        dialect = value.get("explicit_dialect", value.get("dialect"))
        if not isinstance(dialect, str):
            dialect = None
        else:
            dialect = dialect.strip().lower()
            dialect = _DIALECT_ALIASES.get(dialect, dialect)
            if dialect not in _DIALECTS:
                dialect = None
        # 火山接口把简写 ``zh`` 和明确的 ``zh-cn`` 都视为中文；中文
        # 方言可以与二者一起发送。其他语种携带方言时丢弃方言，避免
        # 生成一个供应商不接受的组合。
        if dialect and language not in (None, "zh", "zh-cn"):
            dialect = None

        emotion = value.get("emotion")
        if not isinstance(emotion, str) or not emotion.strip():
            emotion = None
        else:
            emotion = emotion.strip()[:40]

        persist = value.get("persist", value.get("session_preference", default_persist))
        persist = persist is True
        raw_speed = value.get("speed", value.get("speech_rate"))
        speed = None
        if isinstance(raw_speed, (int, float)) and not isinstance(raw_speed, bool):
            candidate = float(raw_speed)
            if 0.5 <= candidate <= 2.0:
                speed = candidate
        if not any((context, language, dialect, emotion, speed is not None)):
            return None
        return cls(context, language, dialect, emotion, persist, speed)

    def context_texts(self) -> list[str] | None:
        if self.context_text:
            return [self.context_text]
        if self.emotion:
            return [f"请用明显的{self.emotion}情绪语气说话，保持自然和当前音量。"]
        return None

    def for_one_turn(self) -> "VoiceDirective":
        return VoiceDirective(
            self.context_text,
            self.explicit_language,
            self.explicit_dialect,
            self.emotion,
            False,
            self.speed,
        )
