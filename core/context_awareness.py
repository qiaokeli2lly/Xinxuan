"""桌面情境感知：当前前台进程、窗口标题、系统空闲时间。

设计原则：
- 只用 Windows 原生 API（ctypes），不引入 pywin32；
- 只保存在本进程内存，不写库、不上传；
- 聊天/密码/银行类程序自动脱敏，只给类别，不给窗口标题；
- 采样在后台守护线程，任何异常都不能影响后端启动和聊天。
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

# ---------- Win32 绑定（显式声明句柄为指针，避免 64 位截断） ----------

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.GetTickCount.restype = wintypes.DWORD

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


# ---------- 进程名 → 人话活动 ----------

_PROCESS_HINTS = {
    "code.exe": ("写代码", "VS Code"),
    "idea64.exe": ("写代码", "IntelliJ IDEA"),
    "pycharm64.exe": ("写代码", "PyCharm"),
    "webstorm64.exe": ("写前端", "WebStorm"),
    "cursor.exe": ("写代码", "Cursor"),
    "devenv.exe": ("写代码", "Visual Studio"),
    "chrome.exe": ("浏览网页", "Chrome"),
    "msedge.exe": ("浏览网页", "Edge"),
    "firefox.exe": ("浏览网页", "Firefox"),
    "explorer.exe": ("整理文件", "文件资源管理器"),
    "wps.exe": ("写文档", "WPS"),
    "winword.exe": ("写文档", "Word"),
    "excel.exe": ("做表格", "Excel"),
    "powerpnt.exe": ("做幻灯片", "PowerPoint"),
    "notepad.exe": ("记笔记", "记事本"),
    "bilibili.exe": ("看视频", "哔哩哔哩"),
    "vlc.exe": ("看视频", "VLC"),
    "cloudmusic.exe": ("听音乐", "网易云音乐"),
    "qqmusic.exe": ("听音乐", "QQ 音乐"),
    "spotify.exe": ("听音乐", "Spotify"),
    "steam.exe": ("玩游戏", "Steam"),
    "yuanbao.exe": ("用 AI 工具", "腾讯元宝"),
    "doubao.exe": ("用 AI 工具", "豆包"),
}

# 这些进程的窗口标题可能是聊天对象/群名/文档隐私，只给活动类别。
_SENSITIVE_PROCESSES = {
    "wechat.exe", "weixin.exe", "qq.exe", "tim.exe", "wxwork.exe",
    "dingtalk.exe", "feishu.exe", "lark.exe", "telegram.exe",
    "passwordmanager.exe", "keepass.exe", "1password.exe",
}

# 即使是浏览器/文档，标题命中这些词也脱敏。
_SENSITIVE_TITLE_KEYWORDS = (
    "密码", "银行卡", "信用卡", "支付", "转账", "验证码", "身份证",
    "password", "bank", "pay", "incognito", "inprivate", "无痕",
)


def _foreground_title(hwnd) -> str:
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return (buf.value or "").strip()


def _foreground_process(hwnd) -> tuple[int, str]:
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    name = ""
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if handle:
        try:
            size = wintypes.DWORD(260)
            buf = ctypes.create_unicode_buffer(260)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                name = (buf.value or "").replace("\\", "/").split("/")[-1].lower()
        finally:
            _kernel32.CloseHandle(handle)
    return pid.value, name


def _idle_seconds() -> float:
    info = _LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    # GetTickCount 约 49 天回绕，用 32 位无符号差值。
    delta = (_kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
    return max(0.0, delta / 1000.0)


def _title_is_sensitive(title: str) -> bool:
    low = (title or "").lower()
    return any(k.lower() in low for k in _SENSITIVE_TITLE_KEYWORDS)


def sample_once(level: str = "title") -> dict:
    """采样一次当前情境。level: process / title / off。"""
    if level == "off":
        return {}

    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return {"idle_seconds": _idle_seconds()}

    _pid, process = _foreground_process(hwnd)
    title = _foreground_title(hwnd) if level == "title" else ""
    idle = _idle_seconds()

    activity, app_label = _PROCESS_HINTS.get(process, ("使用电脑", process or "未知程序"))

    sensitive = process in _SENSITIVE_PROCESSES or _title_is_sensitive(title)
    if sensitive:
        title = ""
        if process in _SENSITIVE_PROCESSES:
            # 聊天/办公软件给一个稳定类别，不暴露具体对象。
            activity = "聊天或处理消息"

    return {
        "process": process,
        "app": app_label,
        "activity": activity,
        "title": title[:60],
        "idle_seconds": idle,
        "sensitive": sensitive,
    }


class ContextMonitor:
    """后台守护线程，每 30 秒采样一次，只保留最新值。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._data: dict = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.level = "title"

    def start(self, level: str = "title", interval: float = 30.0) -> None:
        if self._thread and self._thread.is_alive():
            self.level = level
            return
        self.level = level if level in ("process", "title") else "title"
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(interval,), name="context-awareness", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self, interval: float) -> None:
        while not self._stop.is_set():
            try:
                data = sample_once(self.level)
                with self._lock:
                    self._data = data
            except Exception:
                # 情境采样永远不能影响主进程。
                pass
            self._stop.wait(interval)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._data)

    def summary(self) -> str:
        """转成可直接注入提示词的一句话；无数据返回空串。"""
        d = self.snapshot()
        if not d:
            return ""

        idle = float(d.get("idle_seconds") or 0.0)
        if idle >= 20 * 60:
            return "主人可能已经离开电脑（超过 20 分钟没有操作键鼠）。"
        if idle >= 5 * 60:
            return f"主人已经约 {int(idle // 60)} 分钟没有操作键鼠，可能在看东西或休息。"

        activity = d.get("activity") or "使用电脑"
        app_label = d.get("app") or ""
        title = (d.get("title") or "").strip()

        text = f"主人正在{activity}"
        if app_label and app_label not in activity:
            text += f"（{app_label}）"
        if title and not d.get("sensitive"):
            text += f"，窗口标题：{title}"
        return text + "。"


monitor = ContextMonitor()
