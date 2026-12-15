# VRoid Studio 上手教程（桌宠版）

> 目标：1–2 小时捏出一个能用的“玄宝”，导出 `.vrm`，放进 Electron 角色窗。
> 适用：VRoid Studio 免费版（Windows/macOS）。本文按常见英文界面写，括号里给中文/日文对照，实际以你安装的版本为准。
> 前提：你要的是 3D 动漫风；如果你更想要 2D 插画风，不要用这篇，走 Haru/Hiyori + easy-live2d。

---

## 0. 先记住三件事

1. **VRoid Studio 免费**，捏出来的模型归你，商用/非商用都能用；用了第三方素材/服装，按第三方许可。
2. **VRoid Studio 不能导入 VRM 再编辑**。它保存的是 `.vroid` 工程；`.vrm` 是导出产物。**一定保留 `.vroid`**。
3. **导出前做减面/减材质/降贴图**，否则桌宠窗口只有 420×620，模型再精细也看不出来，只会卡。

---

## 1. 安装与新建

1. 打开 `https://vroid.com/en/studio`，下载 Windows 版，安装。
2. 启动后点 **New / 新規作成 / 新建**。
3. 选一个基础预设（Base / Sample），不用从零捏。
4. 命名：`玄宝`（或 `xuanbao`）。
5. 先 `Save` 一次 `.vroid`，存到 `D:\Xinxuan\assets\vroid\xuanbao.vroid`。

界面六个标签（顶部）：

| 英文 | 中文 | 日文 | 用途 |
|---|---|---|---|
| Face | 脸 | 顔 | 眼睛、眉毛、鼻子、嘴、耳朵、皮肤、表情 |
| Hairstyle | 发型 | 髪型 | 发型、发色、发束、物理 |
| Body | 身体 | 体型 | 身高、体型、比例 |
| Outfit | 服装 | 衣装 | 上衣、下装、鞋子、连体衣 |
| Accessories | 配饰 | アクセサリー | 眼镜、兽耳、发饰 |
| Look | 外观 | ルック | 整体色调、瞳色高光等 |

右侧是参数滑杆；左侧是预设；中间是 3D 预览。鼠标左键旋转、右键平移、滚轮缩放。

---

## 2. 捏脸（10–20 分钟）

进入 **Face**：

1. **脸型**：先调脸宽、下巴、脸颊。桌宠建议“略圆、下巴软”，不要锥子脸。
2. **眼睛**：眼型、眼距、眼角、瞳孔大小。桌宠建议眼睛稍大，瞳孔高光明显。
3. **瞳孔颜色**：选一个和“玄宝”人设一致的颜色；深色头发配亮一点的瞳色更醒目。
4. **眉毛**：细一点、柔和一点；太粗会显凶。
5. **鼻子**：小一点；3D 动漫脸鼻子大了很出戏。
6. **嘴**：小、嘴角略上扬；默认嘴闭合。
7. **耳朵**：普通人耳即可；想加兽耳去 Accessories。
8. **皮肤**：白/暖白；不要过曝。

技巧：

- 每调 2–3 个参数，切到侧面/半侧面看一眼；只看正面容易把脸捏扁。
- 不要把所有滑杆拉到极限；极端值在动画里容易穿模。
- 先定“眼睛 + 脸型”，其他都是微调。

---

## 3. 表情（10 分钟，别跳过）

VRoid Studio 的表情会随 VRM 一起导出，three-vrm 里可以直接调用。

入口：**Face → 左侧列表最下面的“Expression / 表情 / 表情編集”图标**。

1. 左侧预设：`NEUTRAL`、`FUN`、`JOY`、`SORROW`、`ANGRY`、`SURPRISED`、`BLINK` 等。
2. 逐个调：眉毛、眼睛开合、瞳孔位置、嘴角、嘴形。
3. 至少做 6 个：
   - `NEUTRAL`：平静
   - `FUN / JOY`：笑
   - `SORROW`：难过
   - `ANGRY`：生气
   - `SURPRISED`：惊讶
   - `BLINK`：闭眼
4. 去 **Photo Booth / 摄影** 预览，确认不崩。

注意：

- 导出后 VRM 里的表情名可能是 `NEUTRAL/FUN/JOY/SORROW/ANGRY/SURPRISED/BLINK`；three-vrm 会映射到 `neutral/happy/sad/angry/surprised/blink` 等 preset。**以加载后打印的 `vrm.expressionManager.expressions` 为准**。
- 口型 `aa/ih/ou/ee/oh` 是 VRM 标准表情；VRoid 默认会带，导出后检查。

---

## 4. 发型（10–20 分钟）

进入 **Hairstyle**：

1. 选一个基础发型（前发/后发/侧发）。
2. 调长度、厚度、卷曲、发梢。
3. 发色：选主色，再加一点高光/渐变。
4. 发束：鼠标画几缕，增加层次；不要太多，面数会涨。
5. 物理：VRoid 的头发分组会带 spring bone；导出后 three-vrm 会自动更新。

桌宠建议：

- 头发不要过长到脚；420×620 窗口里会拖地、穿模。
- 发束 8–15 缕够用；太多导出慢、运行卡。
- 如果 three-vrm 里头发抖得厉害：VRoid Studio 里 **General Editor → Spring Bone**，取消 **“Prevent excessive shaking during movement / 防过度摇晃”**，再调 stiffness/drag。

---

## 5. 身体（5–10 分钟）

进入 **Body**：

1. 身高：桌宠建议 1.45–1.60m 的视觉比例；太高压窗口，太矮衣服容易穿。
2. 体型：瘦/标准；不要极端。
3. 头身比：想要 Q 一点，可以略缩身体、保留头；但别缩成大头娃娃，衣服会不合。
4. 手/脚：检查手指、脚底；导出后脚要落在 y=0。

---

## 6. 服装与配饰（10–20 分钟）

进入 **Outfit**：

1. 选基础套装（上衣/下装/鞋）。
2. 想改设计：用模板叠加、调颜色、改长度。
3. 材质越简单越好：桌宠目标 **2–4 个材质**；透明层、蕾丝、纱越多越卡。
4. 鞋子选简单的；高跟/长靴在桌宠窗口里容易被裁。

进入 **Accessories**：

1. 加一个“玄宝”的记号：发卡、眼镜、兽耳、项圈、挂件。
2. 只加 1–2 个；太多会乱。
3. 配饰也走 spring bone 的话，注意别和头发穿模。

---

## 7. 导出 VRM（关键步骤）

### 7.1 打开导出

右上角 **Export / 导出图标 → Export VRM / VRMエクスポート**。

### 7.2 减面/减材质/减骨骼

导出页右侧有三组优化：

**Polygon Reduction / ポリゴンの削減：**

- 勾选 **Change hair cross-section / 髪の断面形状を変更する**：头发面数大降，外观略平，桌宠可接受。
- 勾选 **Delete transparent mesh / 透明メッシュを削除する**：删掉透明无用面。
- 部位滑杆：脸/身体 100，头发/衣服 60–80；别拉太低，会破面。
- 目标：**15k–30k 三角面**。超过 30k 对 420×620 窗口是浪费。

**Material Reduction / マテリアルの削減：**

- 目标 **2–4 个材质**；VRoid 默认可能 6–10 个。
- 合并同材质；不要把透明和 opaque 乱合。

**Bone Reduction / ボーンの削減：**

- 适度减；**不要删头发/衣服的 spring bone 根**，否则物理没了。
- 不确定就保持默认，先导出看效果。

**Texture / テクスチャ：**

- 贴图 2048×2048 足够；低配机 1024。
- 不要 4096；桌宠窗口用不上。

### 7.3 选格式

- **VRM 1.0**：推荐，three-vrm 3.6 支持，面向未来。
- **VRM 0.0**：兼容老工具；如果 1.0 出问题再选 0.0。

### 7.4 填信息

- Title / Avatar Name：`玄宝`
- Author / Creator：你的名字
- 其他：版本、许可、联系方式，按需。
- 点 **Export**，保存为 `xuanbao.vrm`。

### 7.5 保存工程

回到编辑器，`Save` `.vroid`。**不要只留 VRM**；以后改脸/换衣服只能改 `.vroid`。

---

## 8. 在 three-vrm 里验证

最小加载代码：

```js
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const renderer = new THREE.WebGLRenderer({
  alpha: true,
  antialias: true,
  preserveDrawingBuffer: true,
});
renderer.setClearColor(0x000000, 0);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NoToneMapping;

const scene = new THREE.Scene();
scene.background = null;
const camera = new THREE.PerspectiveCamera(30, w / h, 0.1, 20);
camera.position.set(0, 1.35, 2.2);
camera.lookAt(0, 1.1, 0);

const loader = new GLTFLoader();
loader.register((parser) => new VRMLoaderPlugin(parser));
loader.load('/assets/vrm/xuanbao.vrm', (gltf) => {
  const vrm = gltf.userData.vrm;
  VRMUtils.rotateVRM0(vrm); // 仅 VRM0.0 需要；1.0 不用
  scene.add(vrm.scene);

  const clock = new THREE.Clock();
  function loop() {
    requestAnimationFrame(loop);
    const delta = clock.getDelta();
    vrm.update(delta);
    renderer.render(scene, camera);
  }
  loop();
});
```

检查清单：

- [ ] 模型朝向：VRM1.0 面朝 +Z；VRM0.0 可能背对，`VRMUtils.rotateVRM0` 修正。
- [ ] 身高/脚底：脚在 y=0，头顶不裁。
- [ ] 材质：MToon 不发黑/发灰；`outputColorSpace` 正确。
- [ ] 表情：打印 `vrm.expressionManager.expressions`，确认有 `blink/happy/sad/angry/surprised/aa/ih/ou/ee/oh`。
- [ ] 头发：`vrm.update(delta)` 后 spring bone 会动；不抖。
- [ ] 描边：MToon outline 是否过粗；可在材质里调。

常用调用：

```js
vrm.expressionManager.setValue('blink', 1.0);
vrm.expressionManager.setValue('happy', 0.8);

// 看向鼠标：target 是一个 Object3D
const target = new THREE.Object3D();
scene.add(target);
vrm.lookAt.target = target;
target.position.set(x, y, z);
```

---

## 9. 放进项目

1. 把 `xuanbao.vrm` 放到：
   `D:\Xinxuan\xinxuan\pet_char\assets\vrm\xuanbao.vrm`
2. 改 `pet_char\models.json`：

```json
{
  "model": "assets/vrm/xuanbao.vrm",
  "scale": 1.0,
  "offset": [0, 0, 0],
  "shadow": "assets/shadow.png"
}
```

3. 在 `VRMAdapter.load()` 里读这个配置；先调 `scale` 和 `offset`，再调相机。
4. 在 About/许可页写：模型名、作者、许可。

---

## 10. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| 导出很慢/卡死 | 面数/贴图太高 | 减面、2048 贴图、少材质 |
| 模型发黑/发灰 | 色彩空间/材质 | `outputColorSpace = SRGBColorSpace`；`NoToneMapping`；检查 MToon |
| 模型背对镜头 | VRM0.0 朝向 | `VRMUtils.rotateVRM0(vrm)` |
| 头发抖/炸 | spring bone 参数 | 取消“防过度摇晃”；调 stiffness/drag |
| 头发/衣服穿模 | 体型/服装不匹配 | 回 VRoid 调身体/服装；减面别太狠 |
| 眼睛发白/无高光 | 材质/贴图 | 检查 MToon、瞳孔贴图、描边 |
| 脚不落地 | 模型原点/偏移 | 调 `offset.y`；脚底对齐 y=0 |
| 加载报错 | VRM 版本/损坏 | 先试 VRM0.0；用 three-vrm 示例验证 |
| 太卡 | 面数/材质/像素比 | 30k 面以下、2–4 材质、`pixelRatio` 封顶 2、关阴影 |
| 想改 VRM 但打不开 | VRoid 不支持导入 VRM | 改 `.vroid` 工程，再导出 |

---

## 11. 1–2 小时速成路线

| 时间 | 做什么 |
|---|---|
| 0–10 min | 安装、新建、选预设、存 `.vroid` |
| 10–30 min | 脸型、眼睛、瞳色、眉毛、鼻子、嘴 |
| 30–45 min | 发型、发色、发束 |
| 45–55 min | 身高、体型 |
| 55–70 min | 服装、鞋子、1 个配饰 |
| 70–85 min | 6 个表情、Photo Booth 预览 |
| 85–100 min | 导出：减面、2–4 材质、2048 贴图、VRM1.0 |
| 100–120 min | three-vrm 加载、调 scale/offset、检查朝向/材质 |

---

## 12. 许可提醒

- 你自己在 VRoid Studio 捏的模型：可商用/非商用，归你；用了第三方服装/配饰，按第三方许可。
- 从 VRoid Hub 下载的模型：看模型页的 **Conditions of Use**：
  - `Avatar Use: Allow` 才能当角色用；
  - `Attribution: Required` 要署名；
  - `Alterations: Allow` 才能改；
  - `Redistribution: Do not allow` 表示不能把 VRM 文件再发出去。
- 个人本地项目一般没问题；要公开分发/打包给别人，优先用你自己捏的 VRM。
