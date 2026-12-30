"""配置中心：把环境变量收敛成 settings（数据目录、端口、模型与功能开关）。"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

CORE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = CORE_DIR.parent / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.local",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    deepseek_api_key: str = Field(..., description="DeepSeek 密钥")
    # 模型与地址收进配置：换模型只改环境变量 / .env.local，不用动代码。
    # 2026-07-24 起 deepseek-chat 已停用，现役模型见官方定价页（deepseek-flash / deepseek-v4-pro）。
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com",
        description="DeepSeek API 根地址（代码里拼接 /chat/completions）")
    deepseek_model: str = Field(
        default="deepseek-flash",
        description="聊天模型 ID（默认 deepseek-flash；也可配成 deepseek-v4-pro 等现役模型）")
    aliyun_api_key: str | None = None
    pet_core_port: int = 8010
    pet_data_dir: str = str(DEFAULT_DATA_DIR)

    # ====== Qdrant 向量库 ======
    qdrant_url: str = Field(
        default="http://127.0.0.1:6333",
        description="Qdrant 服务地址")
    qdrant_api_key: str | None = Field(
        default=None,
        description="Qdrant API Key（由环境变量 QDRANT_API_KEY 提供，未启用 Qdrant 时留空）")

    # ====== 本地 Ollama（后台记忆提取专用）======
    ollama_base_url: str = Field(
        default="http://127.0.0.1:11434/v1",
        description="Ollama 本地服务地址（OpenAI 兼容接口，末尾带 /v1）")
    ollama_model: str = Field(
        default="gemma3:4b",
        description="Ollama 本地模型名（用 ollama list 查看；"
                    "本机可选 qwen:0.5b / gemma3:4b）")
    ollama_enabled: bool = Field(
        default=False,
        description="是否优先用 Ollama 做后台记忆提取（False=强制走云端 DeepSeek）。"
                    "当前已全局切换至 DeepSeek，禁用本地 Ollama 释放 CPU 算力。")

    # ====== 桌面情境感知 ======
    context_enabled: bool = Field(
        default=True,
        description="是否采样前台窗口/空闲时间，用于主动消息与聊天上下文。")
    context_level: str = Field(
        default="title",
        description="process=只取进程类别；title=进程+窗口标题（敏感程序自动脱敏）；off=关闭。")

    # ====== TTS 语音合成 ======
    tts_enabled: bool = Field(
        default=True,
        description="是否启用在线语音合成；豆包通道失败时自动回落 edge-tts，再失败回落假口型。")
    tts_voice: str = Field(
        default="doubao:zh_female_vv_uranus_bigtts",
        description="默认音色：doubao:<speaker> 走豆包语音 2.0；zh-CN-...Neural 形式走 edge-tts。")
    tts_rate: str = Field(default="+0%", description="语速，如 +0% / -8%。")
    tts_pitch: str = Field(
        default="+0Hz",
        description="音调偏移，如 +35Hz / +50Hz；对豆包音色会按 240Hz 基准换算成半音。")
    tts_timeout_sec: float = Field(default=6.0, description="edge-tts 单次合成超时秒数。")
    tts_doubao_timeout_sec: float = Field(
        default=15.0, description="豆包语音单次合成超时秒数。")
    tts_fallback_voice: str = Field(
        default="zh-CN-XiaoyiNeural",
        description="豆包语音失败时自动回落的 edge-tts 音色。")
    doubao_speech_api_key: str | None = Field(
        default=None,
        description="可选：豆包语音 API Key；默认读取系统环境变量 Speech-API-KEY，"
                    "也可在 .env.local 用 DOUBAO_SPEECH_API_KEY 覆盖。")
    pet_char_base_url: str = Field(
        default="http://127.0.0.1:8011",
        description="3D 角色窗控制服务地址，用于推送音频播放。")

settings = Settings()
