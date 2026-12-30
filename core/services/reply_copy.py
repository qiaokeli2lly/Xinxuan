"""面向用户的固定台词与版式集中处。

routers/ 只负责取参数、调业务、把这里返回的字符串塞进响应，不允许再出现中文台词：
改语气、换措辞、加情绪变体都只改这一个文件。
"""

from __future__ import annotations


# ---------------- 斜杠指令 ----------------

def inject_no_upload() -> str:
    return "【系统】还没有上传文件，请先把 txt 拖拽到窗口里。"


def inject_format() -> str:
    return ("【系统】格式：/注入 书名（使用最新上传文件）"
            "，或 /注入 文件绝对路径 | 书名 | 主角名")


def inject_accepted(book_name: str) -> str:
    return (f"【系统】已接收指令，正在后台解析《{book_name}》"
            "并提取角色记忆，请留意稍后的完成通知。")


def switch_format() -> str:
    return "【系统】格式：/切换 书名 | 主角名"


def switch_done(work: str, character: str) -> str:
    return f"【系统】已切换至《{work}》的{character}状态，开始调用相关记忆。"


def self_intro(name: str) -> str:
    return f"我叫{name}。"


def rename_format() -> str:
    return "【系统】格式：/改名 新名字（例如 /改名 玄宝）"


def rename_invalid() -> str:
    return "【系统】名字最多 20 个字符，且不能包含换行。"


def rename_no_save() -> str:
    return "【系统】当前没有激活存档，无法改名。"


def rename_done(new_name: str) -> str:
    return f"好，我记住这个名字了：{new_name}。以后就用它自称。"


def persona_list(names: str) -> str:
    return f"可选人设：{names}。发送 /人设 名字 切换"


def identity_updated() -> str:
    return "【系统】性格已更新，我已将这条准则刻入核心。"


# ---------------- 状态面板 ----------------

_OCEAN_LABELS = {
    "openness": "开放性",
    "conscientiousness": "尽责性",
    "extraversion": "外向性",
    "agreeableness": "宜人性",
    "neuroticism": "神经质",
}


def state_panel_markdown(panel: dict) -> str:
    """把 get_state_panel() 的聚合结果排成给用户看的 markdown。"""
    ocean = panel["role"]["ocean"]
    pad = panel["role"]["pad"]
    needs = panel["role"]["needs"]
    aff = panel["role"]["affinity"]
    tags = panel["user"]["tags"]
    ocean_str = "  ".join(
        f"{_OCEAN_LABELS.get(k, k)}={v:.2f}" for k, v in ocean.items())
    pad_str = (f"愉悦(P)={pad['P']:+.2f}  唤醒(A)={pad['A']:+.2f}  "
               f"支配(D)={pad['D']:+.2f}")
    if tags:
        tags_str = "\n".join(f"  📌 {t}" for t in tags)
    else:
        tags_str = "  （暂无记忆，导入聊天记录后会出现）"
    return (
        "【角色状态】\n"
        f"🐱 情绪：{pad_str}\n"
        f"⚡ 精力：{needs['energy']:.1f}   🧩 社交欲：{needs['social']:.2f}\n"
        f"❤️ 亲密度：{aff:.2f}   互动次数：{panel['role']['interactions']}\n"
        f"🧠 人格基线：{ocean_str}\n\n"
        f"【关于你】\n{tags_str}"
    )


# ---------------- 识图 / 音乐 / 动作 / 兜底 ----------------

def image_too_large() -> str:
    return "这张图太大啦，压到 6MB 以内再发我。"


def image_unclear() -> str:
    return "这张图我有点看不清……换一张，或者压小一点再发我？"


def image_reply_prompt(image_summary: str) -> str:
    """识图成功后让角色用自己的口吻回应（给模型看的提示，不给用户看）。"""
    return (
        f"（用户发来一张图片，画面：{image_summary}）"
        "请用你自己的口吻，针对这张图说一两句话，"
        "不要复述参数，不要分点，不超过 60 字。"
    )


def image_fallback(image_summary: str) -> str:
    return f"我看到啦：{image_summary}"


def music_stop() -> str:
    return "好，安静下来～"


def music_play(track: str) -> str:
    if track:
        return f"好呀，给你放《{track}》，跟着节拍动起来～"
    return "好呀，给你放一首，跟着节拍动起来～"


def action_perform(action_name: str) -> str:
    return f"看好了，给你表演{action_name}！"


def action_not_ready(action_name: str) -> str:
    return f"「{action_name}」我还没练好，再试试吧。"


def chat_timeout() -> str:
    return "我好像有点走神了，再说一次好不好？"


# ---------------- 主动消息 ----------------

def proactive_moment(hour: int) -> str:
    if hour < 11:
        return "现在是上午"
    if hour < 14:
        return "现在是中午"
    if hour < 18:
        return "现在是下午"
    if hour < 23:
        return "现在是晚上"
    return "已经很晚了"


def proactive_urge(need_social: float, need_energy: float, moment: str) -> str:
    if need_social >= 60:
        return f"你有点想主人了，{moment}，想主动找她聊两句。"
    if need_energy < 40:
        return f"你有点累，{moment}，想跟主人说句话再休息。"
    return f"{moment}，你突然想起主人，想随口搭一句话。"


PROACTIVE_HINTS = (
    "可以提一句今天/此刻的心情，或者问她在忙什么。",
    "可以说说刚才自己在做什么（发呆、听歌、整理记忆都行）。",
    "可以分享一个很小的、具体的生活碎片。",
)


def proactive_context_note(ctx_text: str) -> str:
    return (
        f"（她电脑当前的情境：{ctx_text}"
        "可以结合这个情境开口，但不要像监控报告，也不要硬猜。）"
    )


def proactive_user_prompt(urge: str) -> str:
    return (f"（系统内心提示，不要提到系统）{urge}。"
            "请主动说一句话，20 字以内，口语化，不要连问多个问题。")
