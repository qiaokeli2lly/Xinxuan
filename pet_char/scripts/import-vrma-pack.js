#!/usr/bin/env node
'use strict';

// 用法：
//   node scripts/import-vrma-pack.js "E:\path\to\pack" --preset=vroid-official
//   node scripts/import-vrma-pack.js "E:\path\to\pack\vrma" --pack-id=my-pack
//
// 动作复制到当前 Windows 用户的 xinxuan-pet-char userData/motions，
// 不写入项目目录，避免把禁止二次分发的 VRMA 提交到 Git。

const fs = require('fs');
const path = require('path');
const { createMotionLibrary } = require('../motion-library');

function option(name, fallback = null) {
  const hit = process.argv.find((arg) => arg.startsWith(`--${name}=`));
  return hit ? hit.slice(name.length + 3) : fallback;
}

const sourceDir = process.argv[2] && !process.argv[2].startsWith('--')
  ? process.argv[2]
  : null;

if (!sourceDir) {
  console.error('缺少动作包目录。示例：node scripts/import-vrma-pack.js "E:\\VRMA" --preset=vroid-official');
  process.exit(1);
}

const presetName = option('preset');
const category = option('category', 'idle');
const packId = option('pack-id', presetName || 'local_pack');

let preset = {};
if (presetName) {
  const presetFile = path.join(__dirname, '..', 'motion-presets', `${presetName}.json`);
  preset = JSON.parse(fs.readFileSync(presetFile, 'utf8'));
}

const userDataDir = process.env.XINXUAN_USER_DATA
  || path.join(process.env.APPDATA || path.join(require('os').homedir(), 'AppData', 'Roaming'), 'xinxuan-pet-char');

const library = createMotionLibrary({ getUserDataDir: () => userDataDir });

try {
  const result = library.importPack({
    sourceDir,
    category,
    packId,
    packLabel: option('label', preset.packLabel || packId),
    source: preset.source || {},
    clips: preset.clips || {},
    allowedTiers: preset.allowedTiers,
  });
  console.log(JSON.stringify(result, null, 2));
} catch (err) {
  console.error(`导入失败：${err?.message || err}`);
  process.exit(1);
}
