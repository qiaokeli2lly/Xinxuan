"""供大模型 Function Calling 调用的工具函数。"""


def get_weather(location: str) -> str:
    # 目前先用模拟数据，以后可以接真实API
    return f"{location}: 晴, 25度, 微风。"


def add_todo(content: str) -> str:
    try:
        from .db import add_todo as db_add_todo
    except ImportError:  # 允许在 core 目录下以脚本方式直接运行
        from db import add_todo as db_add_todo
    db_add_todo(content)
    return f"成功记录待办：{content}"
