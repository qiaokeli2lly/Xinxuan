"""聊天相关路由：/chat（JSON）、/chat/stream（SSE）、/chat/proactive（主动）。"""

from __future__ import annotations

import asyncio
import contextlib
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

try:
    from .. import db, context, citation, persona_manager, psyche_engine, \
        safety, scheduler as task_scheduler, llm_provider
    from ..services import action_service, chat_service, memory_service
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    import db
    import context
    import citation
    import persona_manager
    import psyche_engine
    import safety
    import scheduler as task_scheduler
    import llm_provider
    from services import action_service, chat_service, memory_service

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
_mark_brain_ingesting = chat_service._mark_brain_ingesting
run_inject_task = memory_service.run_inject_task
_latest_upload = memory_service._latest_upload
get_state_panel = chat_service.get_state_panel


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = None


class ChatResponse(BaseModel):
    reply: str
    session_id: str
    citations: list[str] = []
    emotion: str = "calm"
    pad_p: float = 0.0
    pad_a: float = 0.0
    # 动作引擎合成的关键帧时间轴；无动作意图时为 null
    action_timeline: dict | None = None
    # 动作生成失败时的降级错误码（如 action_timeout），成功或无动作时为 null
    error: str | None = None
    # 现场生成的自定义动作标记（普通动作时为 False）
    is_custom: bool = False
    custom_name: str = ""
    custom_config: dict | None = None


# ---------- SSE 流式 ----------
_SSE_CONTENT_TYPE = "text/event-stream; charset=utf-8"
_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

# 流式背压：生产者（LLM 拉取）→ 有界队列 → 消费者（SSE 输出）
_STREAM_QUEUE_MAXSIZE = 64
# 队列空转超过该秒数就发一次 SSE 注释心跳，避免代理/客户端判定连接超时
_STREAM_HEARTBEAT_SEC = 15


def _sse_pack(obj) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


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
            latest = _latest_upload()
            if latest is None:
                return ChatResponse(
                    reply="【系统】还没有上传文件，请先把 txt 拖拽到窗口里。",
                    session_id=sid, emotion="认真")
            file_path, book_name, character = str(latest), parts[0], parts[0]
        elif len(parts) == 3:
            file_path, book_name, character = parts
        else:
            return ChatResponse(
                reply="【系统】格式：/注入 书名（使用最新上传文件）"
                      "，或 /注入 文件绝对路径 | 书名 | 主角名",
                session_id=sid, emotion="认真")

        _mark_brain_ingesting()
        background_tasks.add_task(
            run_inject_task, file_path, book_name, character, sid)
        return ChatResponse(
            reply=f"【系统】已接收指令，正在后台解析《{book_name}》"
                  "并提取角色记忆，请留意稍后的完成通知。",
            session_id=sid, emotion="认真")

    # /切换 指令
    if text.startswith("/切换"):
        parts = [p.strip() for p in text[len("/切换"):].split("|")]
        if len(parts) != 2 or not all(parts):
            return ChatResponse(
                reply="【系统】格式：/切换 书名 | 主角名",
                session_id=sid, emotion="微笑")
        work, character = parts
        save_memory_profile(work, character)
        return ChatResponse(
            reply=f"【系统】已切换至《{work}》的{character}状态，开始调用相关记忆。",
            session_id=sid, emotion="微笑")

    # /人设 /剧本 /调教 /面板 指令
    if text == "/人设":
        names = "、".join(persona_manager.PRESETS)
        return ChatResponse(
            reply=f"可选人设：{names}。发送 /人设 名字 切换",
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
        db.add_identity_node("语气规则", content)
        return ChatResponse(
            reply="【系统】性格已更新，我已将这条准则刻入核心。",
            session_id=sid, citations=[],
            emotion=emotion_from_pad(db.get_agent_state()))

    if text in ("/面板", "/panel", "/status"):
        panel = get_state_panel()
        ocean = panel["role"]["ocean"]
        pad = panel["role"]["pad"]
        needs = panel["role"]["needs"]
        aff = panel["role"]["affinity"]
        tags = panel["user"]["tags"]
        ocean_labels = {
            "openness": "开放性",
            "conscientiousness": "尽责性",
            "extraversion": "外向性",
            "agreeableness": "宜人性",
            "neuroticism": "神经质",
        }
        ocean_str = "  ".join(
            f"{ocean_labels.get(k,k)}={v:.2f}" for k, v in ocean.items())
        pad_str = f"愉悦(P)={pad['P']:+.2f}  唤醒(A)={pad['A']:+.2f}  支配(D)={pad['D']:+.2f}"
        if tags:
            tags_str = "\n".join(f"  📌 {t}" for t in tags)
        else:
            tags_str = "  （暂无记忆，导入聊天记录后会出现）"
        md = (
            "【角色状态】\n"
            f"🐱 情绪：{pad_str}\n"
            f"⚡ 精力：{needs['energy']:.1f}   🧩 社交欲：{needs['social']:.2f}\n"
            f"❤️ 亲密度：{aff:.2f}   互动次数：{panel['role']['interactions']}\n"
            f"🧠 人格基线：{ocean_str}\n\n"
            f"【关于你】\n{tags_str}"
        )
        return ChatResponse(reply=md, session_id=sid,
                            emotion=emotion_from_pad(db.get_agent_state()))

    # 安全前置拦截
    verdict = safety.check_safety(req.message)
    if not verdict["safe"]:
        reply = SAFETY_REPLIES[verdict["action"]]
        await db.aadd_message(sid, "user", req.message)
        await db.aadd_message(sid, "assistant", reply)
        return ChatResponse(reply=reply, session_id=sid, citations=[],
                            emotion=emotion_from_pad(db.get_agent_state()))

    await db.aadd_message(sid, "user", req.message)
    await psyche_engine.update_dynamic_state(req.message, "")

    # 动作指令与普通聊天彻底分流：动作不再依赖聊天回复里的任何标签。
    action_timeline = None
    action_error: str | None = None
    cited: dict | None = None

    # ---- 1. 待确认动作：用户对「要我学吗」的回复 ----
    pending = action_service.get_pending_action(sid)
    if pending:
        confirm = action_service.is_confirmation(req.message)
        if confirm is True:
            # 用户肯定 → 生成 + 播放
            aid = pending["action_id"]
            aname = pending["action_name"]
            action_timeline, action_error = await action_service.resolve_action(
                aid, aname)
            action_service.clear_pending_action(sid)
            if action_timeline is not None:
                reply_raw = f"好嘞，我学会「{aname}」啦，看好了！"
            else:
                reply_raw = f"「{aname}」有点难，我还没学会，再练练吧。"
            cited = {"clean_reply": reply_raw, "citations": []}
        elif confirm is False:
            # 用户否定 → 不生成，走正常聊天
            action_service.clear_pending_action(sid)

    # ---- 2. 动作请求识别（预设关键词 / 自由动作描述） ----
    if cited is None:
        intent = action_service.detect_action_request(req.message)
        if intent:
            aid = intent["action_id"]
            aname = intent["action_name"]
            if action_service.has_action(aid):
                # 库里有 → 直接播放
                action_timeline, action_error = await action_service.resolve_action(
                    aid, aname)
                if action_timeline is not None:
                    reply_raw = f"看好了，给你表演{aname}！"
                else:
                    reply_raw = f"「{aname}」我还没练好，再试试吧。"
            else:
                # 库里没有 → 询问用户，确认后由 LLM 自由生成图纸
                action_service.set_pending_action(sid, intent)
                reply_raw = f"「{aname}」这个动作我还没学过，要我学着做吗？"
            cited = {"clean_reply": reply_raw, "citations": []}
        else:
            # 普通聊天才走 RAG 检索与正常聊天大模型。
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
                reply_raw = await asyncio.wait_for(
                    llm_provider.chat(
                        messages, tools=chat_service.TOOLS,
                        tool_funcs=chat_service.TOOL_FUNCS),
                    timeout=30.0,
                )
            except asyncio.TimeoutError:
                print("[chat] 聊天大模型超时（30s），降级返回")
                reply_raw = "我好像有点走神了，再说一次好不好？"
            ctx = context.retrieve_context(sid, req.message)
            cited = citation.extract_citations(reply_raw, ctx["memories"])
            # 自然动作：普通聊天回复里提到"害羞/挥手"等词时，角色自动做动作。
            natural_action = action_service.detect_action_in_reply(cited["clean_reply"])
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
    final_reply = _ensure_short_sentences(cited["clean_reply"])
    state_now = await db.aget_agent_state()
    return ChatResponse(reply=final_reply, session_id=sid,
                        citations=cited["citations"],
                        emotion=emotion_from_pad(state_now),
                        pad_p=float(state_now.get("pad_p") or 0.0),
                        pad_a=float(state_now.get("pad_a") or 0.0),
                        action_timeline=action_timeline,
                        error=action_error,
                        custom_name=(action_timeline or {}).get(
                            "action_name", ""))


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest, background_tasks: BackgroundTasks,
                      request: Request):
    """SSE 流式对话接口。"""
    if req.session_id is None:
        sid = await db.acreate_session(title=req.message[:20] or "未命名会话")
    else:
        sid = req.session_id
        if await db.aget_session(sid) is None:
            raise HTTPException(404, "session 不存在")
        await db.atouch_session(sid)

    text = req.message.strip()

    if text.startswith("/注入"):
        async def _inject_hint():
            msg = "【系统】流式接口暂不支持 /注入，请用 /chat 或前端手动触发。"
            yield _sse_pack({"text": msg})
            yield "data: [DONE]\n\n"
        return StreamingResponse(_inject_hint(), media_type=_SSE_CONTENT_TYPE,
                                 headers=_SSE_HEADERS)

    if text.startswith("/切换"):
        parts = [p.strip() for p in text[len("/切换"):].split("|")]
        if len(parts) == 2 and all(parts):
            work, character = parts
            save_memory_profile(work, character)
            reply = f"【系统】已切换至《{work}》的{character}状态。"
        else:
            reply = "【系统】格式：/切换 书名 | 主角名"

        async def _hint(reply: str):
            yield _sse_pack({"text": reply})
            yield "data: [DONE]\n\n"
        return StreamingResponse(_hint(reply), media_type=_SSE_CONTENT_TYPE,
                                 headers=_SSE_HEADERS)

    if text in ("/人设", "/panel", "/status") or text.startswith("/人设 ") \
            or text.startswith("/剧本 ") or text.startswith("/调教 "):
        if text == "/人设":
            names = "、".join(persona_manager.PRESETS)
            reply = f"可选人设：{names}。发送 /人设 名字 切换"
        elif text.startswith("/人设 "):
            reply = persona_manager.apply_preset(text[len("/人设 "):])
        elif text.startswith("/剧本 "):
            reply = await asyncio.to_thread(
                persona_manager.parse_script_to_personality,
                text[len("/剧本 "):])
        elif text.startswith("/调教 "):
            content = text[len("/调教 "):].strip()
            db.add_identity_node("语气规则", content)
            reply = "【系统】性格已更新，我已将这条准则刻入核心。"
        else:
            panel = get_state_panel()
            ocean = panel["role"]["ocean"]
            pad = panel["role"]["pad"]
            ocean_labels = {"openness": "开放性", "conscientiousness": "尽责性",
                            "extraversion": "外向性", "agreeableness": "宜人性",
                            "neuroticism": "神经质"}
            ocean_str = "  ".join(
                f"{ocean_labels.get(k,k)}={v:.2f}" for k, v in ocean.items())
            pad_str = f"P={pad['P']:+.2f} A={pad['A']:+.2f} D={pad['D']:+.2f}"
            reply = (f"【角色状态】\n情绪：{pad_str}\n"
                     f"人格基线：{ocean_str}")

        async def _hint2(reply: str):
            yield _sse_pack({"text": reply})
            yield "data: [DONE]\n\n"
        return StreamingResponse(_hint2(reply), media_type=_SSE_CONTENT_TYPE,
                                 headers=_SSE_HEADERS)

    verdict = safety.check_safety(req.message)
    if not verdict["safe"]:
        reply = SAFETY_REPLIES[verdict["action"]]
        await db.aadd_message(sid, "user", req.message)
        await db.aadd_message(sid, "assistant", reply)

        async def _unsafe(reply: str):
            yield _sse_pack({"text": reply})
            yield "data: [DONE]\n\n"
        return StreamingResponse(_unsafe(reply), media_type=_SSE_CONTENT_TYPE,
                                 headers=_SSE_HEADERS)

    await db.aadd_message(sid, "user", req.message)
    await psyche_engine.update_dynamic_state(req.message, "")
    try:
        messages = await asyncio.wait_for(
            asyncio.to_thread(build_messages, sid, req.message),
            timeout=2.0,
        )
    except asyncio.TimeoutError:
        print("[chat/stream] RAG 检索超时，降级跳过记忆召回")
        messages = await asyncio.to_thread(
            build_messages, sid, req.message, True)

    # 系统级动作意图路由（流式接口同样生效）
    action_id = action_service.detect_action_intent(req.message)
    action_timeline, action_error = (
        await action_service.resolve_action(action_id)
        if action_id else (None, None))

    async def _stream_out():
        full_reply_chunks: list[str] = []
        # 有界队列：消费者慢（客户端网络差）时 queue.put 阻塞，把背压传导给 LLM 拉取
        queue: asyncio.Queue = asyncio.Queue(maxsize=_STREAM_QUEUE_MAXSIZE)

        async def _produce():
            try:
                async for chunk in llm_provider.chat_stream(
                        messages, out_full=full_reply_chunks):
                    await queue.put(("text", chunk))
            except HTTPException as e:
                await queue.put(("text", f"【系统错误】{e.detail}"))
            except Exception as e:
                await queue.put(("text", f"【系统错误】{e}"))
            finally:
                # 队列已满且消费者已断开时 await 会永久挂起，改为非阻塞投递
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    pass

        producer = asyncio.create_task(_produce())
        disconnected = False
        try:
            while True:
                if await request.is_disconnected():
                    disconnected = True
                    break
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=_STREAM_HEARTBEAT_SEC)
                except asyncio.TimeoutError:
                    # SSE 注释帧：不产生事件，只保活
                    yield ":\n\n"
                    continue
                if item is None:
                    break
                yield _sse_pack({"text": item[1]})
        finally:
            # 客户端断开或正常结束都要停掉生产者，避免继续拉取 LLM
            if not producer.done():
                producer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await producer

        if disconnected:
            return

        raw_reply = "".join(full_reply_chunks)
        final_reply = raw_reply
        if raw_reply:
            final_reply = _ensure_short_sentences(raw_reply)
            await db.aadd_message(sid, "assistant", final_reply)
            background_tasks.add_task(
                task_scheduler.archive_session_messages, sid)

        state_now = await db.aget_agent_state()
        yield _sse_pack({
            "meta": {
                "session_id": sid,
                "reply": final_reply,
                "emotion": emotion_from_pad(state_now),
                "pad_p": float(state_now.get("pad_p") or 0.0),
                "pad_a": float(state_now.get("pad_a") or 0.0),
                "skipping_rag": _is_casual_greeting(req.message),
                "action_timeline": action_timeline,
                "error": action_error,
            }
        })
        yield "data: [DONE]\n\n"

    return StreamingResponse(_stream_out(), media_type=_SSE_CONTENT_TYPE,
                             headers=_SSE_HEADERS)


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
        last_user_time_str, now, state, db.get_personality())
    if not should_speak:
        return {"has_message": False, "decision": decision}

    if sid is None:
        sid = db.create_session("主动问候")

    need_social = float(state.get("need_social") or 0.0)
    need_energy = float(state.get("need_energy") or 100.0)
    if need_social >= 60:
        urge = "你现在感到孤独，非常想主动找主人聊两句。"
    elif need_energy < 40:
        urge = "你现在有些疲惫，想跟主人说句话再休息。"
    else:
        urge = "你突然有点想念主人，想随口搭一句话。"

    static = _build_system_prompt_static()
    dynamic = _build_system_prompt_dynamic("")
    system_prompt = "\n".join(p for p in (static, dynamic) if p)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user",
         "content": f"（系统内心提示，不要提到系统）{urge}。"
                    "请主动说一句话，20 字以内，口语化，不要连问多个问题。"},
    ]
    reply = await llm_provider.chat(messages)

    db.add_message(sid, "assistant", reply)
    db.update_agent_state(
        last_proactive_time=now.isoformat(),
        need_social=max(0.0, float(state.get("need_social") or 0.0) / 2),
    )

    new_state = db.get_agent_state()
    return {
        "has_message": True,
        "reply": reply,
        "emotion": emotion_from_pad(new_state),
        "pad_p": float(new_state.get("pad_p") or 0.0),
        "pad_a": float(new_state.get("pad_a") or 0.0),
        "session_id": sid,
        "decision": decision,
    }
