"""朗读文本的韵律整理（只做确定性改写，不改变实词含义）。

为什么需要它：
    edge-tts 使用的微软 Read Aloud 接口不支持自定义 SSML，无法插入
    ``<break>``、逐词 ``<prosody>`` 或 ``express-as``。句内节奏只能依靠
    标点、句末语气和意群切分来引导神经语音模型。

本模块负责：
    1. 把产品分句符 ``|||`` 还原成带句末标点的短句，形成明显句间停顿；
    2. 动作/贴纸/URL/emoji 等不朗读内容清理或替换为停顿，避免句子粘连；
    3. 对没有标点的超长意群，在少量连接词前保守补逗号；
    4. 规范化重复/冲突标点，并在截断时补省略号。

明确不做：
    - 不随机把句号改成感叹号/省略号，避免改变情绪与语义；
    - 不猜测性删除所有圆括号内容，只移除命中动作提示词的短舞台说明；
    - 不做需要分词/NLP 模型的复杂句法分析，宁可少切、不可切错。
"""

from __future__ import annotations

import re

# [sticker:xxx] / [action:xxx] 等方括号标签。
_TAG_RE = re.compile(r"\[[^\[\]]{0,40}\]")
_URL_RE = re.compile(r"https?://\S+")
_WS_RE = re.compile(r"\s+")
_SPLIT_RE = re.compile(r"\|\|\|")

# 常见 emoji / 图形符号 / 变体选择符（不含中日韩文字与常规中文标点）。
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U0001F900-\U0001F9FF"
    "\U00002600-\U000027BF"
    "\U00002B00-\U00002BFF"
    "\U0001F1E6-\U0001F1FF"
    "\u2640-\u2642"
    "\uFE0F\u200D"
    "]+",
    flags=re.UNICODE,
)

# 圆括号里的短舞台说明，例如“（微笑）”“(配个表情)”。
_STAGE_PAREN_RE = re.compile(r"[（(]([^（）()]{1,12})[）)]")
_STAGE_KEYWORDS = (
    "表情", "微笑", "笑", "哭", "叹气", "点头", "摇头", "挥手", "眨眼",
    "害羞", "脸红", "沉默", "思考", "无奈", "跺脚", "清嗓子", "抱抱",
)
# 含人称或疑问的括号内容更可能是真实补充，不按舞台说明删除。
_STAGE_KEEP_RE = re.compile(r"[我你他她它咱吗呢?？]")

# 长意群中可作为停顿边界的连接词（仅在整句几乎没有停顿标点时使用）。
_PAUSE_HINTS = (
    "但是", "不过", "然后", "所以", "因为", "而且", "其实", "就是",
    "那个", "如果", "虽然", "于是", "可是", "后来",
)

# 超过该长度且缺少句内标点时，才尝试补一个逗号。
_LONG_CLAUSE_CHARS = 22

_ENDING_PUNCT = "。！？!?…～~"
_ENDING_RE = re.compile(r"[。！？!?…～~]+$")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?…])")
_TRAILING_DROP_RE = re.compile(r"^[，、\s]+|[，、\s]+$")


def _replace_stage_direction(match: re.Match) -> str:
    inner = match.group(1)
    if any(word in inner for word in _STAGE_KEYWORDS) and not _STAGE_KEEP_RE.search(inner):
        return "，"
    return match.group(0)


def _clean_inline(segment: str) -> str:
    """清理一个分句内部的非朗读内容，并把删除位变成短停顿。"""
    t = segment or ""
    t = _URL_RE.sub("一个链接", t)
    t = _TAG_RE.sub("，", t)
    t = _STAGE_PAREN_RE.sub(_replace_stage_direction, t)
    t = _EMOJI_RE.sub("", t)
    t = _WS_RE.sub(" ", t)
    return t.strip()


def _split_long_clause(sentence: str) -> str:
    """对没有句内停顿的长句，在靠近中部的连接词前补一个逗号。"""
    body = sentence.rstrip(_ENDING_PUNCT)
    if len(body) <= _LONG_CLAUSE_CHARS or re.search(r"[，、；,]", body):
        return sentence

    best_index = -1
    best_score = 2.0
    midpoint = len(body) / 2.0
    for word in _PAUSE_HINTS:
        start = 0
        while True:
            idx = body.find(word, start)
            if idx < 0:
                break
            # 连接词不能太靠句首或句尾，否则停顿位置不自然。
            if 6 <= idx <= len(body) - 4:
                score = abs(idx - midpoint) / max(len(body), 1)
                if score < best_score:
                    best_score = score
                    best_index = idx
            start = idx + len(word)

    if best_index >= 0:
        sentence = body[:best_index] + "，" + body[best_index:]
        # 保留原句末标点。
        ending = _ENDING_RE.search(sentence)
        return sentence if ending else sentence + "。"
    return sentence


def _ensure_ending(segment: str) -> str:
    """让每个 ``|||`` 分句以明确的句末标点收尾，形成句间停顿。"""
    t = _TRAILING_DROP_RE.sub("", segment.strip())
    if not t:
        return ""

    if _ENDING_RE.search(t):
        return t

    # 仅依据段末语气词补标点，不改动句中已有标点。
    if re.search(r"[吗么呢]$", t):
        return t + "？"
    if "！" in t or "!" in t:
        return t + "！"
    return t + "。"


def _normalize_punctuation(text: str) -> str:
    t = text
    # 三个及以上英文句点或连续中文句号，统一为省略号。
    t = re.sub(r"(?:\.{3,}|。{2,}|…{2,})", "……", t)
    # 连续逗号/顿号合并。
    t = re.sub(r"[，、]{2,}", "，", t)
    # 逗号与句末标点相邻时，去掉多余逗号。
    t = re.sub(r"[，、]+\s*([。！？…])", r"\1", t)
    t = re.sub(r"([。！？…])[，、]+", r"\1", t)
    # 重复的感叹/问号收敛为一个（省略号已单独处理）。
    t = re.sub(r"([！？!?])\1+", r"\1", t)
    t = _WS_RE.sub(" ", t)
    return t.strip()


def prepare_for_speech(text: str, *, max_chars: int = 300) -> str:
    """把聊天原文整理成适合 edge-tts 的朗读文本。

    返回空字符串表示没有可朗读内容（例如纯动作标签）。
    """
    raw = str(text or "")
    if not raw.strip():
        return ""

    segments: list[str] = []
    for raw_seg in _SPLIT_RE.split(raw):
        seg = _clean_inline(raw_seg)
        if not seg:
            continue

        # 先按已有句末标点拆开，逐句做长意群停顿，再拼回该分句。
        pieces = [p for p in _SENTENCE_SPLIT_RE.split(seg) if p.strip()]
        if pieces:
            seg = "".join(_split_long_clause(p.strip()) for p in pieces)

        seg = _ensure_ending(seg)
        if seg:
            segments.append(seg)

    result = _normalize_punctuation("".join(segments))

    if max_chars and len(result) > max_chars:
        result = result[:max_chars].rstrip()
        if not _ENDING_RE.search(result[-1:]):
            result += "……"

    return result
