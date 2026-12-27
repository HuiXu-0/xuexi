/**
 * AdminDashboard 的 ViewModel —— View: src/views/admin/AdminDashboardView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, computed, ref } from "vue"
import { apiFetch } from '../../../models/services/api.js'

export function useAdminDashboardViewModel() {

  const overview = ref(null)
  const overviewError = ref('')

  async function loadOverview() {
    overviewError.value = ''
    try {
      overview.value = await apiFetch('/api/admin/overview')
    } catch (err) {
      overviewError.value = err?.message || '概览加载失败'
    }
  }

  onMounted(loadOverview)

  const stats = computed(() => {
    const o = overview.value
    if (!o) return []
    return [
      {
        label: '待处理事项',
        value:
          (o.moderation?.pending || 0) +
          (o.moderation?.open_reports || 0) +
          (o.moderation?.open_appeals || 0) +
          (o.moderation?.open_feedback || 0),
        note: '待审案件、举报、申诉和未结反馈',
      },
      {
        label: '已发布内容',
        value: o.resources?.published || 0,
        note: `草稿 ${o.resources?.draft || 0} 条`,
      },
      {
        label: '平台用户',
        value: o.users?.total || 0,
        note: `受限 ${o.users?.restricted || 0} 人 · 停用 ${o.users?.disabled || 0} 人`,
      },
    ]
  })

  return {
    overview,
    overviewError,
    loadOverview,
    stats,
  }
}
