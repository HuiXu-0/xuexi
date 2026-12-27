/**
 * SiteFooter 的 ViewModel —— View: src/components/SiteFooter.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { footerLinks } from '../../models/data/content.js'

export function useSiteFooterViewModel() {
  return {
    footerLinks,
  }
}
