"""动作引擎：按时间采样基元与轨道，输出逐帧参数（包络、优先级、参数规格）。"""

import math
from typing import Dict, List, Set, Optional
from motion.easing import Easing
from motion.specs import ParamSpec, STANDARD_PARAMS
from motion.tracks import TrackInstance
from motion.primitives import Primitive

def compute_envelope(t, start, end, enter, exit_):
    if t < start - 1e-9 or t > end + 1e-9: return 0.0
    env = 1.0
    if enter > 1e-9 and t < start + enter: env = min(env, Easing.smoothstep((t - start) / enter))
    if exit_ > 1e-9 and t > end - exit_: env = min(env, Easing.smoothstep((end - t) / exit_))
    return env

class SpringFilter:
    def __init__(self, stiffness=400.0, damping=20.0):
        self.k, self.c = stiffness, damping
        self.x, self.v = None, 0.0
    def reset(self, initial):
        self.x, self.v = initial, 0.0
    def update(self, target, dt):
        if self.x is None:
            self.x = target
            return target
        accel = self.k * (target - self.x) - self.c * self.v
        self.v += accel * dt
        self.x += self.v * dt
        return self.x

class LayeredMotionEngine:
    def __init__(self, library, param_specs=None, idle_ids=None, fps=30, idle_gain=0.3, stiffness=400.0, damping=20.0, default_enter=0.15, default_exit=0.15, exclusions=None):
        self.library = library
        self.specs = param_specs or dict(STANDARD_PARAMS)
        self.idle_ids = idle_ids or []
        self.fps = fps
        self.idle_gain = idle_gain
        self.stiffness = stiffness
        self.damping = damping
        self.default_enter = default_enter
        self.default_exit = default_exit
        self.exclusions = exclusions or {}

    def _resolve_exclusions(self, intents):
        if not self.exclusions or len(intents) < 2: return intents
        def score(it):
            prim = self.library.get(it.get("id"))
            return (it.get("weight", 1.0) * prim.priority) if prim else 0.0
        kept = []
        for intent in intents:
            pid = intent.get("id")
            conflict = False
            for existing in list(kept):
                eid = existing.get("id")
                if pid in self.exclusions.get(eid, set()) or eid in self.exclusions.get(pid, set()):
                    if score(intent) > score(existing):
                        kept.remove(existing)
                    else:
                        conflict = True
                        break
            if not conflict: kept.append(intent)
        return kept

    def _wrap_envelope(self, inst, start, end, enter, exit_):
        orig = inst.sampler
        def wrapped(tg):
            res = orig(tg)
            if res is None: return None
            v, w = res
            env = compute_envelope(tg, start, end, enter, exit_)
            return None if env <= 0 else (v, w * env)
        return TrackInstance(inst.param, inst.blend_mode, inst.priority, wrapped, inst.is_secondary)

    def _resolve_frame(self, spec, t, idle_insts, intent_insts):
        base = spec.default
        intent_samples = []
        for inst in intent_insts:
            res = inst.sampler(t)
            if res is not None and res[1] > 1e-9: intent_samples.append((inst, res[0], res[1]))
        intent_active = len(intent_samples) > 0
        value = base
        for inst in idle_insts:
            res = inst.sampler(t)
            if res is None: continue
            v, w = res
            if inst.is_secondary and intent_active: w *= self.idle_gain
            value = self._blend(value, v, w, inst.blend_mode)
        for inst, v, w in intent_samples:
            value = self._blend(value, v, w, inst.blend_mode)
        return value

    @staticmethod
    def _blend(base, v, w, mode):
        if w <= 0: return base
        if mode == "override": return base * (1 - w) + v * w
        if mode == "add": return base + v * w
        if mode == "multiply": return base * (1 + (v - 1) * w)
        return base

    def compose(self, intents, model_whitelist=None, min_duration=3.0, override_duration=None):
        intents = self._resolve_exclusions(list(intents))
        idle_insts = []
        for iid in self.idle_ids:
            if iid in self.library: idle_insts.extend(self.library[iid].collect(0.0, 1.0, 0, 1.0))
        intent_insts, intent_end_times = [], []
        for intent in intents:
            pid = intent.get("id")
            if pid not in self.library: continue
            prim = self.library[pid]
            w, start = max(0.0, float(intent.get("weight", 1.0))), float(intent.get("start", 0.0))
            ts_scale = max(1e-9, float(intent.get("time_scale", 1.0)))
            enter = float(intent.get("enter", self.default_enter))
            exit_ = float(intent.get("exit", self.default_exit))
            raw = prim.collect(start, w, 0, ts_scale)
            end = start + (prim.duration / ts_scale)
            intent_end_times.append(end)
            for inst in raw: intent_insts.append(self._wrap_envelope(inst, start, end, enter, exit_))
        
        total = override_duration if override_duration is not None else (max(intent_end_times) if intent_end_times else min_duration)
        total = math.ceil(total * self.fps) / self.fps
        n_frames = int(round(total * self.fps)) + 1
        
        all_params = set([inst.param for inst in idle_insts + intent_insts])
        if model_whitelist is not None: all_params = {p for p in all_params if p in model_whitelist}
        
        springs = {}
        for param in all_params:
            spec = self.specs.get(param)
            if spec and spec.use_inertia:
                sf = SpringFilter(self.stiffness, self.damping)
                sf.reset(spec.default)
                springs[param] = sf
        
        idle_by_param, intent_by_param = {}, {}
        for inst in idle_insts: idle_by_param.setdefault(inst.param, []).append(inst)
        for inst in intent_insts: intent_by_param.setdefault(inst.param, []).append(inst)
        for group in idle_by_param.values(): group.sort(key=lambda i: (-i.priority, i.blend_mode))
        for group in intent_by_param.values(): group.sort(key=lambda i: (-i.priority, i.blend_mode))
        
        timeline, dt = {}, 1.0 / self.fps
        fallback_spec = ParamSpec("_fallback", -1e9, 1e9, 0.0)
        for param in sorted(all_params):
            spec = self.specs.get(param, fallback_spec)
            samples, spring = [], springs.get(param)
            for fi in range(n_frames):
                t = fi / self.fps
                v = self._resolve_frame(spec, t, idle_by_param.get(param, []), intent_by_param.get(param, []))
                v = max(spec.min, min(spec.max, v))
                if spring:
                    v = spring.update(v, dt)
                    v = max(spec.min, min(spec.max, v))
                samples.append({"t": round(t, 4), "v": round(v, 4)})
            timeline[param] = samples
            
        params_block = {p: {"min": self.specs.get(p, fallback_spec).min, "max": self.specs.get(p, fallback_spec).max, "default": self.specs.get(p, fallback_spec).default} for p in timeline}
        return {"duration": round(total, 4), "fps": self.fps, "params": params_block, "timeline": timeline}