"""关键帧与参数轨道：Keyframe / ParamTrack / TrackInstance。"""

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple
from motion.easing import Easing

@dataclass
class Keyframe:
    t: float
    v: float
    ease: Callable[[float], float] = field(default=Easing.smoothstep)

@dataclass
class ParamTrack:
    param: str
    keys: List[Keyframe]
    blend_mode: str = "override"

    def sample(self, tn: float) -> Optional[float]:
        if not self.keys: return None
        if tn <= self.keys[0].t: return self.keys[0].v
        if tn >= self.keys[-1].t: return self.keys[-1].v
        for i in range(len(self.keys) - 1):
            a, b = self.keys[i], self.keys[i + 1]
            if a.t <= tn <= b.t:
                span = b.t - a.t
                if span < 1e-9: return b.v
                local = a.ease((tn - a.t) / span)
                return a.v + (b.v - a.v) * local
        return self.keys[-1].v

@dataclass
class TrackInstance:
    param: str
    blend_mode: str
    priority: int
    sampler: Callable[[float], Optional[Tuple[float, float]]]
    is_secondary: bool = False