// 24 个内置语义动作 + 运行时自定义 VRM 动作。
// 数据独立在 actions.json，主进程也能读取同一份白名单，避免两边各写一份。
// 角度单位是弧度；axis: 'x' | 'y' | 'z'；values 与 times 一一对应。

import recipes from './actions.json';

// 内置动作只读；运行时安装的自定义动作写入这个副本，不污染 JSON 原文件。
export const ACTION_RECIPES = { ...recipes };
export const BUILTIN_ACTION_IDS = new Set(Object.keys(recipes));

export function getRecipe(actionId) {
  return ACTION_RECIPES[actionId] || null;
}

/** 把一个后端生成的 VRM recipe 注册到当前渲染进程。 */
export function registerRecipe(actionId, recipe) {
  const id = String(actionId || recipe?.motion_id || '').trim();
  if (!id || !recipe || !Array.isArray(recipe.tracks) || !recipe.tracks.length) {
    return false;
  }
  if (BUILTIN_ACTION_IDS.has(id)) return false;
  ACTION_RECIPES[id] = recipe;
  return true;
}

export function unregisterRecipe(actionId) {
  const id = String(actionId || '').trim();
  if (!id || BUILTIN_ACTION_IDS.has(id)) return false;
  delete ACTION_RECIPES[id];
  return true;
}
