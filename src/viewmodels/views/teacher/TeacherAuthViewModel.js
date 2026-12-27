/**
 * TeacherAuth 的 ViewModel —— View: src/views/teacher/TeacherAuthView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted } from "vue"
import { useRouter } from "vue-router"
import { recommendStates, caseSections, sectionStates } from '../../../models/stores/caseAuth.js'
import { useApiList } from '../../../composables/useApiList.js'

export function useTeacherAuthViewModel() {
  /**
   * 授权确认状态（设计书 §4.2 教师端导航第 4 项）。
   *
   * §6.3.3 原文：「平台应保存学生对具体展示范围的确认记录。」
   * §6.3.4：「学生授权范围是最终公开范围的上限。」
   *
   * 所以这里展示的是**学生侧的确认记录**，教师只能查看，
   * 不能代替学生确认或扩大范围 —— 也没有任何可以点的处置按钮。
   *
   * 之前它是「学生案例推荐」页面底部的一个区块，但导航里却是独立的
   * 一级子项，两者指向同一个路由，导致下拉菜单里两项同时高亮。
   * 现拆成独立路由。
   */

  const router = useRouter()

  /** 学生对展示范围的确认记录 */
  /**
   * 案例展示范围的确认记录：后端优先。
   *
   * §6.3.3「平台应保存学生对具体展示范围的确认记录」——
   * 这些记录必须来自服务器，不能只活在某个人的浏览器内存里。
   */
  const authApi = useApiList('/api/teacher/authorizations')
  const authRecords = computed(() => authApi.items.value.map(r => ({ ...r, title: r.caseTitle || r.caseId })))

  /** 后端不可达的提示 */
  const authError = computed(() => authApi.error.value)

  onMounted(() => authApi.load())

  /** 待学生确认的（教师视角下最需要关注的状态） */
  const pendingCount = computed(
    () => authRecords.value.filter((r) => r.state === 'pending').length
  )

  /** 确认范围（§5.6.5 分项公开） */
  const sectionLabels = Object.fromEntries(caseSections.map(s => [s.key, s.label]))

  return {
    router,
    authApi,
    authRecords,
    authError,
    pendingCount,
    sectionLabels,
    recommendStates,
    sectionStates,
  }
}
