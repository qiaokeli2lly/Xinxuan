import os

try:
    from .config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_model = None


def _cache_dir() -> str:
    return os.path.join(settings.pet_data_dir, "models")


def _has_local_cache() -> bool:
    return os.path.isdir(os.path.join(_cache_dir(),
                                      "models--BAAI--bge-small-zh-v1.5"))


def _load():
    global _model
    if _model is None:
        # 本地已有缓存时直接离线加载，避免被系统 SOCKS 代理拖去联网
        if _has_local_cache():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            # hf_hub 新版用 httpx2 时会因 socks5 代理缺 socksio 直接崩，去掉 socks 代理
            for _k in ("ALL_PROXY", "all_proxy", "SOCKS_PROXY", "socks_proxy"):
                os.environ.pop(_k, None)
        else:
            print(f"[embedder] 首次加载模型 {_MODEL_NAME}，需要下载，请稍等...")
            # huggingface.co 直连在国内常被重置，默认走镜像；已有 HF_ENDPOINT 则不覆盖
            os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        from sentence_transformers import SentenceTransformer
        os.makedirs(_cache_dir(), exist_ok=True)
        _model = SentenceTransformer(_MODEL_NAME, cache_folder=_cache_dir())
    return _model


def encode(text: str) -> list[float]:
    """单条文本编码，L2 归一化。"""
    vec = _load().encode([text], normalize_embeddings=True)[0]
    return [float(x) for x in vec]


def encode_batch(texts: list[str]) -> list[list[float]]:
    vecs = _load().encode(texts, normalize_embeddings=True)
    return [[float(x) for x in v] for v in vecs]


def get_dim() -> int:
    return _load().get_embedding_dimension()
