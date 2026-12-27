/**
 * AdminShell 的 ViewModel —— View: src/components/AdminShell.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { useRouter } from "vue-router"
import { adminNav } from '../../models/data/adminNav.js'

export function useAdminShellViewModel(props) {
  /**
   * 管理员端页面外壳。
   *
   * 设计书 §4.3：管理员端主导航是 9 个模块。
   * 拆成 9 个独立路由后，每个页面仍需要一致的标题、说明与模块切换，
   * 这部分抽到本组件里，避免 9 份重复。
   *
   * 模块切换用路由跳转而不是本地 activeModule ——
   * 这样地址栏能反映当前位置，刷新也不会回到第一个模块。
   */

  const router = useRouter()

  function go(key) {
    if (key === props.module) return
    router.push({ name: adminNav.find((m) => m.key === key)?.route || 'admin' })
  }

  return {
    go,
    adminNav,
  }
}
