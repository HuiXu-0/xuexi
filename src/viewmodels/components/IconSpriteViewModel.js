/**
 * IconSprite 的 ViewModel —— View: src/components/IconSprite.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */

export function useIconSpriteViewModel() {

  // 全站 SVG 图标精灵，App.vue 中渲染一次即可

  return {}
}
