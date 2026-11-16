【教学实践大作业】智能体（Agent）设计 - 项目说明文档

一、 项目概述
项目名称：Xinxuan Pet（赛博桌面具身智能体）
项目简介：本项目是一个基于大语言模型（LLM）与 Live2D 具身交互的桌面级智能体。除了基础的多轮对话，本项目深度自研了“心理情绪引擎”与“动作合成引擎”，并接入了 Qdrant 向量记忆库，实现了高自由度的 Agentic 规划与执行。系统采用前后端分离架构，桌面端表现力极佳。

二、 硬性功能要求实现对照表

1. 至少实现 3 个工具（自研内部能力引擎）
   在 Agent 架构中，工具（Tool）不仅指外部 API，更包括供大模型调度的内部确定性模块。本项目实现了三大核心工具：
   - 【动作合成工具】：(核心代码：core/motion/engine.py) 接收大模型的语义意图，基于物理弹簧惯性、优先级仲裁，自动计算并合成 Live2D 的逐帧动画时间轴。
   - 【心理状态机工具】：(核心代码：core/psyche_engine.py) 基于 OCC 认知模型与 PAD 三维空间，根据用户发言实时计算并更新角色的情绪值与好感度。
   - 【RAG 记忆检索工具】：(核心代码：core/qdrant_manager.py) 基于语义与情绪多向量检索，从 Qdrant 向量库中精准召回历史记忆。

2. 体现自主规划：模型拆解任务，逐步执行
   - 实现位置：core/services/action_service.py
   - 业务体现：当用户输入复杂指令（如“给我跳个舞”）时，系统并非一次性瞎编。
   - 执行管线：意图路由拆解 -> 查本地动作库 -> (若无) 调 LLM 生成参数图纸 -> 校验并落库 -> 调用动作引擎合成 Timeline -> 前端渲染。整个过程是一条清晰的智能体状态流转管线。

3. 工具返回异常时能自行处理，而非崩溃
   - 实现位置：core/services/chat_service.py 及 core/routers/
   - 处理机制：全链路具备异常捕获与熔断降级。例如，RAG 检索设置了 2 秒超时，若 Qdrant 响应慢，系统自动跳过检索直接对话；若本地 Ollama 未启动或大模型 API 超时，系统自动回退到本地话术或友好提示，保证系统高可用。

4. 记录多轮对话（短期 + 长期持久化记忆）
   - 实现位置：core/db.py 及 core/context_guard.py
   - 处理机制：短期记忆维护最近 N 轮消息；长期记忆利用大模型将历史对话提取摘要写入 SQLite 数据库。Context Guard 模块会在上下文超长时自动压缩，防止 Token 溢出。

5. 使用 RAG 技术，用 Qdrant 存储知识库
   - 实现位置：core/qdrant_manager.py
   - 处理机制：系统使用 bge 中文模型提取向量，存入本地 Qdrant。用户提问时，计算相似度并召回相关记忆片段，拼接进 Prompt，实现基于知识库的准确回答。

6. 界面美观，功能流畅 & 技术栈
   - 界面：采用 Flutter 开发 Windows 透明无边框桌宠，包含 Live2D 动态渲染、毛玻璃弹窗、聊天面板，交互极佳。
   - 技术栈：后端采用 FastAPI；核心流程采用类似 LangGraph 的节点化管线；数据存储采用 SQLite（轻量级关系库）。注：选择 Flutter 替代 Vue 是因为桌面端支持更好，选择 SQLite 替代 MySQL 是因为系统主打本地化轻量部署，但底层实体关系设计完全一致。

三、 核心代码阅读指南（给老师）
- 三大工具/引擎：请查看 core/motion/engine.py、core/psyche_engine.py、core/qdrant_manager.py。
- 自主规划与任务拆解：请查看 core/services/action_service.py 与 chat_service.py。
- 异常捕获降级：请全局搜索 core 目录下的 try-except 结构与超时设置。
- 记忆管理：请查看 core/db.py 与 core/context_guard.py。