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
        description="是否启用 edge-tts 在线合成；失败自动回落假口型。")
    tts_voice: str = Field(
        default="zh-CN-XiaoxiaoNeural",
        description="edge-tts 音色：Xiaoxiao 温柔、Xiaoyi 活泼。")
    tts_rate: str = Field(default="+0%", description="语速，如 +0% / -8%。")
    tts_pitch: str = Field(
        default="+50Hz",
        description="音调偏移，如 +35Hz / +58Hz；升高更幼态，过高会发尖。")
    tts_timeout_sec: float = Field(default=6.0, description="单次合成超时秒数。")
    pet_char_base_url: str = Field(
        default="http://127.0.0.1:8011",
        description="3D 角色窗控制服务地址，用于推送音频播放。")

settings = Settings()
