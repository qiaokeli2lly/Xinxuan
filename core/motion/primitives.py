"""动作基元抽象：参数基元、复合基元、程序化基元与子链接。"""

from abc import ABC, abstractmethod
from typing import List, Optional, Callable, Tuple
from motion.tracks import ParamTrack, TrackInstance

class Primitive(ABC):
    def __init__(self, pid, duration, priority=0, is_secondary=False):
        self.id = pid
        self.duration = duration
        self.priority = priority
        self.is_secondary = is_secondary
    @abstractmethod
    def collect(self, t_start, weight, priority_bias, time_scale=1.0) -> List[TrackInstance]: pass

class ParamPrimitive(Primitive):
    def __init__(self, pid, duration, tracks, priority=0, loop=False, is_secondary=False):
        super().__init__(pid, duration, priority, is_secondary)
        self.tracks = tracks
        self.loop = loop
    def collect(self, t_start, weight, priority_bias, time_scale=1.0):
        insts = []
        eff_dur = self.duration / time_scale if time_scale > 1e-9 else self.duration
        for tr in self.tracks:
            def make_sampler(track=tr, dur=eff_dur, ts=t_start, w=weight, lp=self.loop):
                def sampler(tg):
                    if not lp and (tg < ts - 1e-9 or tg > ts + dur + 1e-9): return None
                    lt = 0.0 if dur < 1e-9 else (((tg - ts) % dur) / dur if lp else max(0.0, min(1.0, (tg - ts) / dur)))
                    v = track.sample(lt)
                    return None if v is None else (v, w)
                return sampler
            insts.append(TrackInstance(tr.param, tr.blend_mode, self.priority + priority_bias, make_sampler(), self.is_secondary))
        return insts

class ChildLink:
    def __init__(self, primitive, offset=0.0, weight=1.0, priority_bias=0, time_scale=1.0):
        self.primitive = primitive
        self.offset = offset
        self.weight = weight
        self.priority_bias = priority_bias
        self.time_scale = time_scale

class CompositePrimitive(Primitive):
    def __init__(self, pid, children, priority=0, duration=None, is_secondary=False):
        if duration is None:
            duration = max((c.offset + c.primitive.duration / c.time_scale for c in children), default=0.0)
        super().__init__(pid, duration, priority, is_secondary)
        self.children = children
    def collect(self, t_start, weight, priority_bias, time_scale=1.0):
        insts = []
        for child in self.children:
            child_insts = child.primitive.collect(t_start + child.offset, weight * child.weight, priority_bias + self.priority + child.priority_bias, time_scale * child.time_scale)
            for inst in child_insts:
                if self.is_secondary and not inst.is_secondary:
                    inst = TrackInstance(inst.param, inst.blend_mode, inst.priority, inst.sampler, True)
                insts.append(inst)
        return insts

class ProceduralPrimitive(Primitive):
    def __init__(self, pid, duration, priority=0, is_secondary=False):
        super().__init__(pid, duration, priority, is_secondary)
        self.channels = []
    def add_channel(self, param, fn, blend_mode="override"):
        self.channels.append({"param": param, "fn": fn, "blend_mode": blend_mode})
        return self
    def collect(self, t_start, weight, priority_bias, time_scale=1.0):
        insts = []
        eff_dur = self.duration / time_scale if time_scale > 1e-9 else self.duration
        for ch in self.channels:
            def make_sampler(fn=ch["fn"], dur=eff_dur, ts=t_start, w=weight):
                def sampler(tg):
                    if dur < 1e-9: return (fn(0.0), w)
                    return (fn(((tg - ts) % dur) / dur), w)
                return sampler
            insts.append(TrackInstance(ch["param"], ch["blend_mode"], self.priority + priority_bias, make_sampler(), self.is_secondary))
        return insts