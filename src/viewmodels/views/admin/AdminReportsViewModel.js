/**
 * AdminReports 的 ViewModel —— View: src/views/admin/AdminReportsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, computed, ref } from "vue"
import { useApiList } from '../../../composables/useApiList.js'
import { useAdminDecision } from '../../../composables/useAdminDecision.js'
import { reportFlow, reportFlowOrder, reportMeta } from '../../../models/data/admin.js'

export function useAdminReportsViewModel() {
  /**
   * ③ 内容与举报管理（设计书 §7.3）。
   *
   * 状态严格对齐 reports 表：submitted → reviewing → resolved/dismissed → closed。
   * 每次状态变更由专用 API 持久化并写入审计。
   */

  const filter = ref('all')
  const { pending, busy, ask, cancel, save } = useAdminDecision()

  function mapRemoteReport(r) {
    const state = r.status
    return {
      id: r.report_id,
      contentType: r.target_type === 'forum_post' ? '论坛帖子' : '学习资源',
      title: r.target_id,
      desc: r.reason || '',
      reporter: r.reporter_id || '匿名',
      submittedAt: (r.created_at || '').replace('T', ' ').slice(0, 16),
      state,
      reason: r.resolution_note || '',
      at: r.reviewed_at ? r.reviewed_at.replace('T', ' ').slice(0, 16) : '',
    }
  }

  const list = useApiList('/api/admin/reports')
  const appeals = useApiList('/api/admin/appeals')
  const { error: listError, load: loadList, loading } = list
  const { items: appealItems, error: appealListError, load: loadAppeals } = appeals
  onMounted(() => {
    loadList()
    loadAppeals()
  })
  const reports = computed(() => list.items.value.map(mapRemoteReport))

  const filtered = computed(() =>
    filter.value === 'all' ? reports.value : reports.value.filter((r) => r.state === filter.value)
  )

  const openCount = computed(
    () => reports.value.filter((r) => !['resolved', 'dismissed', 'closed'].includes(r.state)).length
  )

  /* ---------- 状态机 ---------- */
  /**
   * 每个状态允许的下一步。
   * 「处理并说明理由」「不成立」都需要理由，所以它们走高影响动作。
   */
  const nextStates = {
    submitted: ['reviewing', 'dismissed'],
    reviewing: ['resolved', 'dismissed'],
    resolved: ['closed'],
    dismissed: ['closed'],
    closed: [],
  }

  const actionDef = {
    reviewing: { label: '开始核实', hint: '说明受理依据或核实计划。', danger: false },
    resolved: { label: '处理举报', hint: '请说明核实依据与处理结论。', danger: true },
    dismissed: { label: '判定不成立', hint: '请说明核实过程与不成立的依据。', danger: false },
    closed: { label: '结案', hint: '结案说明只用于审计，不会覆盖已发送的处理结论。', danger: false },
    appeal_accepted: { label: '支持申诉', hint: '说明复核依据与后续安排。', danger: false },
    appeal_rejected: { label: '驳回申诉', hint: '说明复核材料与驳回依据。', danger: true },
  }

  function confirm({ reason }) {
    if (!pending.value) return
    const { id, action } = pending.value
    if (action.startsWith('appeal_')) {
      return save(`/api/admin/appeals/${encodeURIComponent(id)}`, reason, appeals)
    }
    return save(`/api/admin/reports/${encodeURIComponent(id)}`, reason, list)
  }

  return {
    filter,
    pending,
    busy,
    ask,
    cancel,
    listError,
    loadList,
    loading,
    appealItems,
    appealListError,
    loadAppeals,
    reports,
    filtered,
    openCount,
    nextStates,
    actionDef,
    confirm,
    reportFlow,
    reportFlowOrder,
    reportMeta,
  }
}
