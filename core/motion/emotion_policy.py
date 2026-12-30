"""情绪策略映射：PAD + OCC 标签 → 响应策略令牌与动作建议。"""

def clamp(val, min_v, max_v):
    return max(min_v, min(max_v, val))

def select_policy_token(pad: dict, occ_label: str) -> str:
    p, a = pad.get("p", 0), pad.get("a", 0)
    if occ_label == "anger" and a > 0.7:
        return "deflate"
    if p < -0.5 and a < 0:
        return "hold"
    if p < -0.3 and a > 0.2:
        return "validate_redirect"
    if p > 0.3 and a > 0.3:
        return "mirror"
    if abs(p) < 0.1 and abs(a) < 0.1:
        return "direct"
    return "neutral_chat"

def compute_factored_controls(pad: dict, needs: dict, personality: dict) -> dict:
    p, d = pad.get("p", 0), pad.get("d", 0)
    energy = needs.get("energy", 50)
    social = needs.get("social_need", 50)
    affinity = 0.5 # 后续可接入好感度

    verbosity = round(1 + 4 * (energy / 100.0))
    warmth = clamp(p * 0.6 + affinity * 0.4, -1.0, 1.0)
    directness = clamp(0.5 + d * 0.5, 0.0, 1.0)
    initiative = clamp(social / 100.0, 0.0, 1.0)

    return {
        "verbosity": verbosity,
        "warmth": round(warmth, 2),
        "directness": round(directness, 2),
        "initiative": round(initiative, 2)
    }

def build_policy_payload(pad: dict, occ_label: str, needs: dict, personality: dict) -> dict:
    policy = select_policy_token(pad, occ_label)
    controls = compute_factored_controls(pad, needs, personality)
    return {"policy": policy, **controls}