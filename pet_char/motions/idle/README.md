# 心玄待机小动作（VRMA）目录

这个目录用于存放经过授权的 `.vrma` 小动作片段，例如低头、左右看、摸头发、捂脸笑等。

## 为什么和旧动作分开

旧的 `renderer/actions.json` 骨骼曲线是按固定骨骼轴向手写的，在部分 PMX 转换模型上出现过手脚反向、膝盖反折和头身分离。VRM Animation（`.vrma`）使用 VRM 标准 Humanoid 映射，理论上可跨标准 VRM 模型复用；但 PMX 转换模型仍可能存在 Humanoid 映射、IK、约束和追加骨不完整的问题，因此不能默认对所有模型开放。

## 文件组织

```text
motions/idle/
├── manifest.json
├── README.md
└── *.vrma
```

`manifest.json` 中每个片段示例：

```json
{
  "id": "shy_facepalm",
  "file": "shy-facepalm.vrma",
  "label": "捂脸笑",
  "duration": 4.2,
  "loop": false,
  "weight": 2,
  "cooldownSeconds": 90,
  "idleEligible": true,
  "idleWeight": 2,
  "idleCooldownSeconds": 120,
  "allowedTiers": ["vroid-native", "vroid-derived"],
  "allowedStems": [],
  "blockedStems": [],
  "source": {
    "name": "素材作者/商店",
    "url": "https://example.com/motion",
    "license": "许可名称或购买授权说明",
    "credit": "需要展示的署名文本"
  }
}
```

字段约定：

- `id`：程序内唯一 ID，只允许英文、数字、下划线和短横线。
- `file`：相对于本目录的文件名，不能使用 `..` 跨目录。
- `duration`：可选；未知时由 VRMA 片段时长决定。
- `loop`：待机一次性小动作通常为 `false`。
- `weight`：手动/互动等调度场景的基础权重。
- `cooldownSeconds`：同一动作的通用最小间隔。
- `idleEligible`：是否允许闲置导演自动选择；未显式设为 `true` 时只保留手动或事件触发。
- `idleWeight`：闲置随机池权重，缺省时回退到 `weight`。
- `idleCooldownSeconds`：闲置自动播放的单片冷却，缺省时回退到 `cooldownSeconds`。
- `trigger` / `tags`：动作来源、触发场景和检索标签。
- `allowedTiers`：允许的模型分批：`vroid-native`、`vroid-derived`、`pmx-converted`、`unknown`。
- `allowedStems` / `blockedStems`：按模型文件名做灰度或禁用。
- `source`：授权和署名信息；没有明确授权的文件不要提交、打包或分发。

## 接入状态

仓库内目录只保留空清单和接入说明，不内置来源不清或许可禁止再分发的动作二进制。实际动作包通过导入脚本安装到当前用户的 `%APPDATA%\xinxuan-pet-char\motions\idle`，运行时由 `/__user_motions__/idle/` 只读路由提供。

已接入 `VrmaMotionLibrary`、`VrmaIdleDirector` 和 `GET/POST /vrma/list|play|stop`。只有标记 `idleEligible: true`、通过模型批次校验且已完成基础验收的片段才进入自动闲置池；存在开头异常下蹲、穿模或转换模型兼容问题的片段先保留为手动触发。

新增 `.vrma` 并补全清单后，应先通过固定 ID 手动触发，在以下模型上截图/录屏验收：

1. VRoid 原生模型；
2. 当前常用的 VRoid 美化衍生模型；
3. 若计划开放，再单独验收 PMX/Blender 转换模型。

验收重点：脚底是否滑动、膝盖/手肘方向是否正常、手是否穿脸或穿发、结束后能否平滑回到待机、说话和拖拽时是否能立即打断。
