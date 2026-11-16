"""底图 -> 6 表情素材。调 DashScope 图像编辑（异步任务模式）。

只手动调用，不进 /chat 链路。验收前不会真实调用 DashScope。
"""
import base64
import os
import time

import httpx

try:
    from .config import settings
    from . import db
except ImportError:  # 允许在 core 目录下以脚本方式直接运行
    from config import settings
    import db

EMOTIONS = {
    "calm": "保持平静表情",
    "happy": "微笑，嘴角上扬",
    "confused": "微微皱眉，疑惑",
    "caring": "温柔关切的表情",
    "tired": "略显疲惫，眼睑下垂",
    "focused": "认真专注的表情",
}

_SUBMIT_URL = ("https://dashscope.aliyuncs.com/api/v1/services/aigc/"
               "image2image/image-synthesis")
_TASK_URL = "https://dashscope.aliyuncs.com/api/v1/tasks/{}"


def _submit_task(image_b64: str, prompt: str) -> str:
    """提交异步图像编辑任务，返回 task_id。"""
    payload = {
        "model": "wanx2.1-imageedit",
        "input": {
            "function": "description_edit",
            "prompt": prompt,
            "base_image_url": f"data:image/png;base64,{image_b64}",
        },
    }
    r = httpx.post(
        _SUBMIT_URL,
        headers={
            "Authorization": f"Bearer {settings.aliyun_api_key}",
            "X-DashScope-Async": "enable",
        },
        json=payload,
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["output"]["task_id"]


def _wait_task(task_id: str, timeout: int = 300) -> str:
    """轮询任务直到成功，返回结果图 URL。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = httpx.get(
            _TASK_URL.format(task_id),
            headers={"Authorization": f"Bearer {settings.aliyun_api_key}"},
            timeout=30,
        )
        r.raise_for_status()
        out = r.json()["output"]
        status = out["task_status"]
        if status == "SUCCEEDED":
            return out["results"][0]["url"]
        if status in ("FAILED", "CANCELED"):
            raise RuntimeError(f"DashScope task {status}: {out}")
        time.sleep(3)
    raise TimeoutError(f"DashScope task {task_id} 超时")


def _generate_one(source_image_path: str, emotion_desc: str,
                  out_path: str) -> None:
    """输入一张图 + 表情描述，输出改面部的新图并保存。"""
    with open(source_image_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()
    prompt = f"只改面部表情为{emotion_desc}，保持构图、光照、背景完全不变"
    task_id = _submit_task(image_b64, prompt)
    url = _wait_task(task_id)
    img = httpx.get(url, timeout=120)
    img.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(img.content)


def _next_free_path(output_dir: str, emotion: str) -> str:
    """不覆盖已有文件：avatar_{emotion}.png 已存在则 _v{n} 递增另存。"""
    base = os.path.join(output_dir, f"avatar_{emotion}.png")
    if not os.path.exists(base):
        return base
    n = 2
    while os.path.exists(os.path.join(output_dir,
                                      f"avatar_{emotion}_v{n}.png")):
        n += 1
    return os.path.join(output_dir, f"avatar_{emotion}_v{n}.png")


def generate_avatars(source_image_path: str,
                     output_dir: str | None = None) -> dict:
    if output_dir is None:
        output_dir = os.path.join(settings.pet_data_dir, "avatars")
    os.makedirs(output_dir, exist_ok=True)
    db.init_db()

    generated, failed = [], []
    source_id = os.path.basename(source_image_path)
    for emotion, desc in EMOTIONS.items():
        out_path = _next_free_path(output_dir, emotion)
        try:
            _generate_one(source_image_path, desc, out_path)
            avatar_id = db.add_avatar(emotion, out_path,
                                      source_image_id=source_id)
            generated.append({"emotion": emotion, "avatar_id": avatar_id,
                              "path": out_path})
        except Exception as e:  # 单表情失败不阻塞其他
            failed.append({"emotion": emotion, "error": str(e)})
    return {"generated": generated, "failed": failed}
