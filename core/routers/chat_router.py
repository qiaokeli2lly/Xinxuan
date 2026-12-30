"""聊天相关路由：/chat（JSON）、/chat/proactive（主动）。

流式 /chat/stream 已删除：前端只用 POST /chat（见 app_state.sendMessage），
保留第二套实现只会造成行为漂移（无 VRM 动作分支、无音乐、无识图、无 TTS）。
"""

from __future__ import annotations

import asyncio
import random

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

import db, llm_provider
from integrations import vision_service, context_awareness
from services import persona_manager, psyche_engine, safety, scheduler as task_scheduler
from integrations import tts_service
from services import action_service, chat_service, memory_service, memory_writer, reply_copy

router = APIRouter()

# 复用 chat_service 里的共享定义
SAFETY_REPLIES = chat_service.SAFETY_REPLIES
emotion_from_pad = chat_service.emotion_from_pad
_ensure_short_sentences = chat_service._ensure_short_sentences
build_messages = chat_service.build_messages
_is_casual_greeting = chat_service._is_casual_greeting
_build_system_prompt_static = chat_service._build_system_prompt_static
_build_system_prompt_dynamic = chat_service._build_system_prompt_dynamic
save_memory_profile = chat_service.save_memory_profile
mark_brain_ingesting = chat_service.mark_brain_ingesting
run_inject_task = memory_service.run_inject_task
latest_upload = memory_service.latest_upload
get_state_panel = chat_service.get_state_panel


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None
    # 前端明确告诉后端当前皮囊：3d 走 VRM 角色窗，live2d 保留旧曲线管线
    character_backend: str = "3d"
    # 随消息附带的一张图片（base64，可带 data URL 前缀）
    image_base64: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    emotion: str = "calm"
    pad_p: float = 0.0
    pad_a: float = 0.0
    # 动作引擎合成的关键帧时间轴；无动作意图时为 null
    action_timeline: dict | None = None
    # 动作生成失败时的降级错误码（如 action_timeout），成功或无动作时为 null
    error: str | None = None
    # 音乐指令：play / stop / ""（空表示不动）
    music: str = ""
    # 指定曲目（用户说“放首 霓虹泡泡”时带上；空表示随机）
    music_track: str = ""
    # 图片理解结果（有图时回填，方便前端显示“她看到了什么”）
    image_summary: str = ""
    # 本轮逐句语音队列 ID；Flutter 用它对齐文字显示和 3D 播放进度。
    speech_turn_id: str = ""
    # 语音合成地址（相对路径）；为空表示本次不朗读，前端回落假口型
    tts_url: str = ""


_MUSIC_PREFIXES = ("放一首", "放首", "来一首", "来首", "听一首",
                   "想听", "播放", "放点", "来点")
_MUSIC_EMPTY_WORDS = {"", "歌", "歌儿", "音乐", "曲子", "歌曲", "点歌"}


def _extract_music_query(text: str) -> str:
    """从“放首 霓虹泡泡”里抠出歌名；没点名就返回空串（随机）。"""
    t = (text or "").strip()
    for prefix in _MUSIC_PREFIXES:
        idx = t.find(prefix)
        if idx < 0:
            continue
        cand = t[idx + len(prefix):].strip(
            " 《》<>\"'“”‘’。！!？?，,、~")
        for tail in ("听听", "吧", "呀", "啊", "呢"):
            if cand.endswith(tail):
                cand = cand[:-len(tail)].strip()
        cand = cand.strip(" 《》<>\"'“”‘’。！!？?，,、~")
        if cand in _MUSIC_EMPTY_WORDS:
            return ""
        return cand[:20]
    return ""


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, background_tasks: BackgroundTasks):
    if req.session_id is None:
        sid = await db.acreate_session(title=req.message[:20] or "未命名会话")
    else:
        sid = req.session_id
        if await db.aget_session(sid) is None:
            raise HTTPException(404, "session 不存在")
        await db.atouch_session(sid)

    text = req.message.strip()

    # /注入 指令
    if text.startswith("/注入"):
        parts = [p.strip() for p in text[len("/注入"):].split("|")]
        parts = [p for p in parts if p]

        if len(parts) == 1:
            latest = latest_upload()
            if latest is None:
                return ChatResponse(
                    reply=reply_copy.inject_no_upload(),
                    session_id=sid, emotion="认真")
            file_path, book_name, character = str(latest), parts[0], parts[0]
        elif len(parts) == 3:
            file_path, book_name, character = parts
        else:
            return ChatResponse(
                reply=reply_copy.inject_format(),
                session_id=sid, emotion="认真")

        mark_brain_ingesting()
        background_tasks.add_task(
            run_inject_task, file_path, book_name, character, sid)
        return ChatResponse(
            reply=reply_copy.inject_accepted(book_name),
            session_id=sid, emotion="认真")

    # /切换 指令
    if text.startswith("/切换"):
        parts = [p.strip() for p in text[len("/切换"):].split("|")]
        if len(parts) != 2 or not all(parts):
            return ChatResponse(
                reply=reply_copy.switch_format(),
                session_id=sid, emotion="微笑")
        work, character = parts
        save_memory_profile(work, character)
        return ChatResponse(
            reply=reply_copy.switch_done(work, character),
            session_id=sid, emotion="微笑")

    # /名字 /改名 指令：角色名以存档为唯一真相源，改完立即生效
    if text in ("/名字", "/你是谁"):
        active = db.get_active_save() or {}
        name = str(active.get("save_name") or "玄宝").strip()
        return ChatResponse(reply=reply_copy.self_intro(name), session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    if text.startswith("/改名"):
        new_name = text[len("/改名"):].strip()
        if not new_name:
            return ChatResponse(
                reply=reply_copy.rename_format(),
                session_id=sid, emotion="认真")
        if len(new_name) > 20 or any(ch in new_name for ch in "\r\n\t"):
            return ChatResponse(
                reply=reply_copy.rename_invalid(),
                session_id=sid, emotion="认真")
        active = db.get_active_save()
        if active is None:
            return ChatResponse(
                reply=reply_copy.rename_no_save(),
                session_id=sid, emotion="认真")
        await db.aupdate_save_name(active["save_id"], new_name)
        return ChatResponse(
            reply=reply_copy.rename_done(new_name),
            session_id=sid, emotion=emotion_from_pad(db.get_agent_state()))

    # /人设 /剧本 /调教 /面板 指令
    if text == "/人设":
        names = "、".join(persona_manager.PRESETS)
        return ChatResponse(
            reply=reply_copy.persona_list(names),
            session_id=sid, emotion=emotion_from_pad(db.get_agent_state()))

    if text.startswith("/人设 "):
        reply = persona_manager.apply_preset(text[len("/人设 "):])
        return ChatResponse(reply=reply, session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    if text.startswith("/剧本 "):
        script = text[len("/剧本 "):]
        reply = await asyncio.to_thread(
            persona_manager.parse_script_to_personality, script)
        return ChatResponse(reply=reply, session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    if req.message.startswith("/调教 "):
        content = req.message[len("/调教 "):].strip()
        await db.aadd_identity_node("语气规则", content)
        return ChatResponse(
            reply=reply_copy.identity_updated(),
            session_id=sid,
            emotion=emotion_from_pad(db.get_agent_state()))

    if text in ("/面板", "/panel", "/status"):
        panel = get_state_panel()
        return ChatResponse(reply=reply_copy.state_panel_markdown(panel),
                            session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    # 安全前置拦截
    verdict = safety.check_safety(req.message)
    if not verdict["safe"]:
        reply = SAFETY_REPLIES[verdict["action"]]
        await db.aadd_message(sid, "user", req.message)
        await db.aadd_message(sid, "assistant", reply)
        return ChatResponse(reply=reply, session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    stored_user_text = req.message
    if req.image_base64:
        stored_user_text = (stored_user_text + " [图片]").strip()
    user_message_id = await db.aadd_message(sid, "user", stored_user_text)
    if req.message.strip():
        await psyche_engine.update_dynamic_state(req.message, "")

    # 动作指令与普通聊天彻底分流：动作不再依赖聊天回复里的任何标签。
    action_timeline = None
    action_error: str | None = None
    # handled：前面某条分支已经给出回复，后面分支不再重复处理
    handled = False
    reply_raw = ""
    music_cmd = ""
    music_track = ""
    image_summary = ""
    backend_mode = (req.character_backend or "3d").strip().lower()
    use_vrm = backend_mode == "3d"

    # ---- 0a. 图片：先看懂画面，再让角色用自己的口吻回应 ----
    if req.image_base64:
        try:
            image_summary, vision_model = await vision_service.describe_image(
                req.image_base64)
        except vision_service.VisionError as e:
            if e.code == "image_too_large":
                reply_raw = reply_copy.image_too_large()
            else:
                reply_raw = reply_copy.image_unclear()
            print(f"[vision] 识图失败: {e.code} {e.message}")
            handled = True
        else:
            print(f"[vision] {vision_model} 识图完成: {image_summary[:60]}")
            try:
                ask = reply_copy.image_reply_prompt(image_summary)
                messages = await asyncio.to_thread(build_messages, sid, ask)
                reply_raw = await llm_provider.chat(messages, timeout=30.0)
            except Exception as e:
                print(f"[vision] 图片回应生成失败，用描述兜底: {e}")
                reply_raw = reply_copy.image_fallback(image_summary)
            handled = True

    # ---- 0b. 音乐指令：放歌 / 停歌（只在短句里匹配，避免误触） ----
    if not handled and len(req.message.strip()) <= 20:
        text_l = req.message.strip().lower()
        stop_keys = ("别放了", "不要放了", "关掉音乐", "停止音乐", "停音乐",
                     "别唱了", "安静点", "别吵")
        play_keys = ("放首歌", "放首", "来首歌", "放点音乐", "来点音乐",
                     "放音乐", "想听歌", "听歌", "来点歌", "music")
        if any(k in text_l for k in stop_keys):
            music_cmd = "stop"
            reply_raw = reply_copy.music_stop()
            handled = True
        elif any(k in text_l for k in play_keys):
            music_cmd = "play"
            music_track = _extract_music_query(req.message)
            reply_raw = reply_copy.music_play(music_track)
            action_timeline = action_service.compose_action("dance")
            handled = True

    # ---- 1. 预设标准动作（挥手/跳舞/鞠躬等） ----
    if not handled:
        preset = action_service.detect_action_intent(req.message)
        if preset and use_vrm and action_service.is_vrm_only(preset):
            action_timeline = action_service.vrm_only_timeline(preset)
            action_error = None
            aname = action_service.VRM_ONLY_ACTIONS.get(preset, preset)
            reply_raw = reply_copy.action_perform(aname)
            handled = True
        elif preset:
            action_timeline, action_error = await action_service.resolve_action(
                preset)
            aname = action_service.ACTION_NAMES.get(preset, preset)
            if action_timeline is not None:
                reply_raw = reply_copy.action_perform(aname)
            else:
                reply_raw = reply_copy.action_not_ready(aname)
            handled = True

    # ---- 3. 普通聊天 ----
    if not handled:
        try:
            messages = await asyncio.wait_for(
                asyncio.to_thread(build_messages, sid, req.message),
                timeout=2.0,
            )
        except asyncio.TimeoutError:
            print("[chat] RAG 检索超时，降级跳过记忆召回")
            messages = await asyncio.to_thread(
                build_messages, sid, req.message, True)
        try:
            # timeout 直接下传给 provider：整轮（含 429 退避与工具轮次）共享 30s 预算
            reply_raw = await llm_provider.chat(
                messages, tools=chat_service.TOOLS,
                tool_funcs=chat_service.TOOL_FUNCS, timeout=30.0)
        except asyncio.TimeoutError:
            print("[chat] 聊天大模型超时（30s），降级返回")
            reply_raw = reply_copy.chat_timeout()
        # 自然动作：普通聊天回复里提到"害羞/挥手"等词时，角色自动做动作。
        natural_action = action_service.detect_action_in_reply(reply_raw)
        if natural_action:
            action_timeline = action_service.compose_action(natural_action)
        # 情绪驱动动作：开心→微笑、难过→低头、关心→害羞（零成本纯规则）。
        if action_timeline is None:
            emotion_now = emotion_from_pad(await db.aget_agent_state())
            emotion_action = action_service.emotion_to_action(emotion_now)
            if emotion_action:
                action_timeline = action_service.compose_action(emotion_action)

    await db.aadd_message(sid, "assistant", reply_raw)
    background_tasks.add_task(task_scheduler.archive_session_messages, sid)
    final_reply = _ensure_short_sentences(reply_raw.strip())
    # 记忆写入闭环：回复落库后异步抽取用户长期事实，不阻塞接口返回
    background_tasks.add_task(
        memory_writer.write_turn, sid, req.message, final_reply,
        user_message_id)
    state_now = await db.aget_agent_state()
    voice_emotion = emotion_from_pad(state_now)
    speech_turn_id = tts_service.new_turn_id()
    # 语音：响应先返回，后台逐句合成并推送 3D 窗，失败自动回落假口型
    background_tasks.add_task(
        tts_service.speak_reply,
        final_reply,
        voice_emotion,
        speech_turn_id,
        "chat",
    )
    return ChatResponse(reply=final_reply, session_id=sid,
                        emotion=voice_emotion,
                        pad_p=float(state_now.get("pad_p") or 0.0),
                        pad_a=float(state_now.get("pad_a") or 0.0),
                        action_timeline=action_timeline,
                        error=action_error,
                        music=music_cmd,
                        music_track=music_track,
                        image_summary=image_summary,
                        speech_turn_id=speech_turn_id)



@router.get("/chat/proactive")
async def chat_proactive():
    """主动消息：由 compute_speak_desire 连续打分 + 双阈值决定是否开口。"""
    from datetime import datetime

    now = datetime.now()
    state = db.get_agent_state()
    if not state:
        return {"has_message": False}

    sessions = db.list_sessions(limit=1)
    sid = sessions[0]["session_id"] if sessions else None

    last_user_time_str = ""
    if sid:
        for m in db.list_messages(sid, limit=50, order="desc"):
            if m.get("role") == "user":
                last_user_time_str = m.get("create_time") or ""
                break

    should_speak, decision = psyche_engine.compute_speak_desire(
        last_user_time_str, now, state, db.get_personality(),
        last_proactive_time_str=state.get("last_proactive_time"))
    if not should_speak:
        return {"has_message": False, "decision": decision}

    if sid is None:
        sid = db.create_session("主动问候")

    need_social = float(state.get("need_social") or 0.0)
    need_energy = float(state.get("need_energy") or 100.0)
    moment = reply_copy.proactive_moment(now.hour)
    urge = reply_copy.proactive_urge(need_social, need_energy, moment)
    urge += random.choice(reply_copy.PROACTIVE_HINTS)

    ctx_text = context_awareness.monitor.summary()
    if ctx_text:
        urge += reply_copy.proactive_context_note(ctx_text)

    static = _build_system_prompt_static()
    dynamic = _build_system_prompt_dynamic("")
    system_prompt = "\n".join(p for p in (static, dynamic) if p)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": reply_copy.proactive_user_prompt(urge)},
    ]
    reply = await llm_provider.chat(messages)

    await db.aadd_message(sid, "assistant", reply)
    await db.aupdate_agent_state(
        last_proactive_time=now.isoformat(),
        need_social=max(0.0, float(state.get("need_social") or 0.0) / 2),
    )

    new_state = db.get_agent_state()
    proactive_emotion = emotion_from_pad(new_state)
    speech_turn_id = tts_service.new_turn_id()
    # 主动开口时配一个小动作，别只是“弹一行字”
    proactive_action = random.choice(["peek", "wave", "smile", "raise_hand"])
    # 语音合成与推送放后台，不拖慢主动消息接口；按当前情绪调整韵律
    asyncio.create_task(
        tts_service.speak_reply(
            reply,
            proactive_emotion,
            speech_turn_id,
            "proactive",
        ))
    return {
        "has_message": True,
        "reply": reply,
        "emotion": proactive_emotion,
        "pad_p": float(new_state.get("pad_p") or 0.0),
        "pad_a": float(new_state.get("pad_a") or 0.0),
        "session_id": sid,
        "decision": decision,
        "action": proactive_action,
        "speech_turn_id": speech_turn_id,
    }
