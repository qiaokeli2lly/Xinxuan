#!/usr/bin/env node
'use strict';

// 音乐库离线自检（不启动 Electron）：
//   node scripts/check-music-library.cjs [额外音乐目录...]
//
// 默认读取 %APPDATA%/xinxuan-pet-char（可用 XINXUAN_USER_DATA 覆盖）与
// PET_MUSIC_DIRS；命令行传入的目录会作为额外外部源临时加入（不写配置文件）。
// 打印来源、曲目数、id 唯一性，并抽样校验 resolve 与非法 id 拒绝。

const path = require('path');
const { createMusicLibrary } = require('../music-library');

const userDataDir = process.env.XINXUAN_USER_DATA
  || path.join(process.env.APPDATA || process.env.HOME || '.', 'xinxuan-pet-char');

const cliDirs = process.argv.slice(2).join(path.delimiter);
const envDirs = [process.env.PET_MUSIC_DIRS, cliDirs].filter(Boolean).join(path.delimiter);

const lib = createMusicLibrary({ userDataDir, envDirs });

let failed = false;
const fail = (msg) => { failed = true; console.error(`FAIL: ${msg}`); };

console.log(`userData: ${userDataDir}`);
for (const s of lib.listSources()) {
  console.log(`source ${s.id} | ${s.label} | exists=${s.exists} | ${s.dir}`);
}

const tracks = lib.list();
const ids = tracks.map((t) => t.id);
console.log(`tracks=${tracks.length} uniqueIds=${new Set(ids).size}`);
if (new Set(ids).size !== ids.length) fail('存在重复 id');

const bySource = {};
for (const t of tracks) bySource[t.sourceLabel] = (bySource[t.sourceLabel] || 0) + 1;
console.log(`bySource=${JSON.stringify(bySource)}`);

for (const t of tracks.slice(0, 50)) {
  console.log(`  [${t.external ? 'EXT' : 'LOC'}] ${(t.size / 1048576).toFixed(2)}MB  ${t.title}`);
}

const sample = tracks.find((t) => t.external) || tracks[0];
if (sample) {
  const resolved = lib.resolve(sample.id);
  if (!resolved) fail(`无法解析 id: ${sample.id}`);
  else console.log(`resolve ok: ${sample.title} -> ${resolved.mime} ${resolved.size}B`);
}

if (lib.resolve('../../etc/passwd') || lib.resolve('not-an-id')) {
  fail('非法 id 未被拒绝');
} else {
  console.log('traversal/unknown id rejected: ok');
}

process.exit(failed ? 1 : 0);
