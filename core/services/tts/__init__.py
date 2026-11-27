"""按需加载 TTS provider；纯文字/语音元数据模块不加载播放配置。"""

__all__ = ['DoubaoTTS', 'MLXAudioTTS', 'OpenAITTS']


def __getattr__(name):
    if name == 'DoubaoTTS':
        from .doubao import DoubaoTTS
        return DoubaoTTS
    if name == 'MLXAudioTTS':
        from .mlx_audio import MLXAudioTTS
        return MLXAudioTTS
    if name == 'OpenAITTS':
        from .openai import OpenAITTS
        return OpenAITTS
    raise AttributeError(name)
