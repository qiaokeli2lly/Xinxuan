import os
import threading

try:
    from .config import settings
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"


def _cache_dir() -> str:
    return os.path.join(settings.pet_data_dir, "models")


def _has_local_cache() -> bool:
    return os.path.isdir(os.path.join(_cache_dir(),
                                      "models--BAAI--bge-small-zh-v1.5"))


def _load_model():
    """真正加载 SentenceTransformer。只应由 _Embedder 在锁内调用一次。"""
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
    return SentenceTransformer(_MODEL_NAME, cache_folder=_cache_dir())


class _Embedder:
    """模型持有者：进程内单例，首次 encode 时才真正加载模型。"""

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        # 双重检查锁：已加载则无锁快速返回，避免每次 encode 都抢锁
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                self._model = _load_model()
        return self._model

    def encode(self, text: str) -> list[float]:
        """单条文本编码，L2 归一化。"""
        vec = self._ensure_loaded().encode([text], normalize_embeddings=True)[0]
        return [float(x) for x in vec]

    def encode_batch(self, texts: list[str]) -> list[list[float]]:
        vecs = self._ensure_loaded().encode(texts, normalize_embeddings=True)
        return [[float(x) for x in v] for v in vecs]

    def get_dim(self) -> int:
        return self._ensure_loaded().get_embedding_dimension()


_embedder: _Embedder | None = None
_embedder_lock = threading.Lock()


def get_embedder() -> _Embedder:
    """获取全局共享的 Embedder 单例。

    注意：本函数本身不会加载模型；只有首次调用返回对象的
    encode / encode_batch / get_dim 时才会真正加载 SentenceTransformer。
    """
    global _embedder
    if _embedder is None:
        with _embedder_lock:
            if _embedder is None:
                _embedder = _Embedder()
    return _embedder


# ---- 向后兼容的模块级 API（保留原调用方式，内部统一走单例）----
def encode(text: str) -> list[float]:
    return get_embedder().encode(text)


def encode_batch(texts: list[str]) -> list[list[float]]:
    return get_embedder().encode_batch(texts)


def get_dim() -> int:
    return get_embedder().get_dim()