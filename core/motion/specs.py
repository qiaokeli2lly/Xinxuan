"""动作参数规格：每个参数名允许的取值范围与默认值（STANDARD_PARAMS）。"""

from dataclasses import dataclass
from typing import Dict


@dataclass
class ParamSpec:
    name: str
    min: float = 0.0
    max: float = 1.0
    default: float = 0.0
    is_bipolar: bool = False
    use_inertia: bool = False


STANDARD_PARAMS: Dict[str, ParamSpec] = {
    "ParamAngleX": ParamSpec("ParamAngleX", -30, 30, 0, True, True),
    "ParamAngleY": ParamSpec("ParamAngleY", -30, 30, 0, True, True),
    "ParamAngleZ": ParamSpec("ParamAngleZ", -30, 30, 0, True, True),
    "ParamEyeLOpen": ParamSpec("ParamEyeLOpen", 0, 1, 1),
    "ParamEyeROpen": ParamSpec("ParamEyeROpen", 0, 1, 1),
    "ParamEyeBallX": ParamSpec("ParamEyeBallX", -1, 1, 0, True),
    "ParamEyeBallY": ParamSpec("ParamEyeBallY", -1, 1, 0, True),
    "ParamMouthOpenY": ParamSpec("ParamMouthOpenY", 0, 1, 0),
    "ParamMouthForm": ParamSpec("ParamMouthForm", -1, 1, 0, True),
    "ParamCheek": ParamSpec("ParamCheek", 0, 1, 0),
    "ParamBrowLY": ParamSpec("ParamBrowLY", -1, 1, 0, True),
    "ParamBrowRY": ParamSpec("ParamBrowRY", -1, 1, 0, True),
    "ParamBodyAngleX": ParamSpec("ParamBodyAngleX", -10, 10, 0, True, True),
    "ParamBodyAngleY": ParamSpec("ParamBodyAngleY", -10, 10, 0, True, True),
    "ParamBodyAngleZ": ParamSpec("ParamBodyAngleZ", -10, 10, 0, True, True),
    "ParamBreath": ParamSpec("ParamBreath", 0, 1, 0),
    "ParamHairFront": ParamSpec("ParamHairFront", -1, 1, 0, True),
    "ParamHairSide": ParamSpec("ParamHairSide", -1, 1, 0, True),
    "ParamHairBack": ParamSpec("ParamHairBack", -1, 1, 0, True),
}
