// 内置语义动作。
// 数据独立在 actions.json，主进程也能读取同一份白名单，避免两边各写一份。
// 角度单位是弧度；axis: 'x' | 'y' | 'z'；values 与 times 一一对应。

import recipes from './actions.json';

export const ACTION_RECIPES = { ...recipes };

export function getRecipe(actionId) {
  return ACTION_RECIPES[actionId] || null;
}