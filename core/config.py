from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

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
    pet_data_dir: str = r"D:\Xinxuan\xinxuan\data"

    # ====== Qdrant 向量库 ======
    qdrant_url: str = Field(
        default="http://127.0.0.1:6333",
        description="Qdrant 服务地址")
    qdrant_api_key: str = Field(
        default="lylyyuayuan11211long22liao11",
        description="Qdrant API Key（docker 容器 QDRANT__SERVICE__API_KEY 配置的）")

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

settings = Settings()
