"""供大模型 Function Calling 调用的工具函数。

只保留真实可用的工具：查天气（get_weather）已删除——它原来返回硬编码假数据，
模型会当成真实天气转述给用户，与提示词里的"不确定就说不确定"直接冲突。
"""

def add_todo(content: str) -> str:
    from db import add_todo as db_add_todo
    db_add_todo(content)
    return f"成功记录待办：{content}"
