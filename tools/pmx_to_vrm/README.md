# PMX → VRM 转换工具

仅用于转换用户有权在本机使用的模型。第三方模型的版权、商用、二次配布和再分发限制以原模型 readme 为准；转换产物不要提交 Git 或打进公开源码包。

## 环境

- Blender 4.5+
- MMD Tools 扩展
- VRM Add-on for Blender 扩展

本机路径示例：

```powershell
$blender = 'E:\3DAPP\blender-4.5\blender.exe'
```

## 1. 检查结构

```powershell
& $blender --background --python `
  "D:\Xinxuan\xinxuan\tools\pmx_to_vrm\inspect_pmx.py" -- `
  --pmx "X:\path\model.pmx" `
  --report "D:\Xinxuan\xinxuan\tmp\pmx-convert\model\inspect.json"
```

检查报告用于确认：

- MMD root 与 group morph 名称；
- 主网格和 shape key；
- Humanoid 自动映射数量；
- 弹簧骨、碰撞体和材质情况。

## 2. 转换

```powershell
& $blender --background --python `
  "D:\Xinxuan\xinxuan\tools\pmx_to_vrm\convert_pmx_to_vrm.py" -- `
  --pmx "X:\path\model.pmx" `
  --output "D:\Xinxuan\xinxuan\tmp\pmx-convert\model\model-local.vrm" `
  --save-blend "D:\Xinxuan\xinxuan\tmp\pmx-convert\model\model-vrm.blend" `
  --report "D:\Xinxuan\xinxuan\tmp\pmx-convert\model\convert.json" `
  --name "Model Local"
```

脚本会自动完成 Humanoid、弹簧骨、标准 group morph 表情烘焙、冗余 shape key 裁剪和 VRM1 导出。

## 3. 接入玄宝

把生成的 `.vrm` 复制到：

```text
%APPDATA%\xinxuan-pet-char\models\
```

如需校准身高、表情别名或弹簧骨，在同目录放同名 `.json` profile，然后在玄宝形象面板选择，或调用：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8011/vrm/select' `
  -Method Post -ContentType 'application/json' `
  -Body '{"source":"user","file":"model-local.vrm"}'
```

## 4. 骨骼姿势诊断与清理

对照 PMX 当前姿势、Rest、自动 T-pose 和静音约束后的渲染：

```powershell
& $blender --background --python `
  "D:\Xinxuan\xinxuan\tools\pmx_to_vrm\diagnose_pmx_rig.py" -- `
  --pmx "X:\path\model.pmx" --out-dir "D:\tmp\rig-diag\model" --label model
```

转换时可用 `--humanoid-pose auto|rest|current` 选择 VRM 导出姿势；`rest/current` 适合自动 T-pose 会让独立袖骨/装饰骨分离的模型，但不自动转换 MMD 追加变换约束。

清理已安装模型和可重新生成的 `.vrm/.blend/.blend1` 前先 dry-run：

```powershell
python cleanup_generated.py --id model_id --installed-name 模型名
python cleanup_generated.py --id model_id --installed-name 模型名 --apply
```

清理脚本不删除 E 盘原始压缩包/解压源，也保留 JSON、日志和截图。

## 已知限制

- 脚本支持两条表情路径：存在受支持 MMD group morph 时递归烘焙；只有直接 vertex morph 时保留 VRM Add-on 自动绑定。新模型名称不同需先看 `inspect.json`，再扩展 `EXPRESSION_SOURCES` 或自动映射。
- MMD 追加变换、特殊父级和 IK 不会自动等价转换为 VRM1 Node Constraint；宽袖、飘带、复杂辅助骨模型可能需要约束转换或手工修骨。
- 裁剪 shape key 前会保留 VRM 表情和视线引用的 morph；若受保护绑定过少会跳过裁剪，避免误删。
- 多网格模型目前只烘焙顶点最多且带 shape key 的主网格。
- 材质、描边、透明发梢、宽袖穿模和夸张表情仍可能需要在保存的 `.blend` 中手工修。
- Blender 删除 shape key 必须使用 `Object.shape_key_remove(block)`，不能直接操作 `key_blocks.remove()`。
