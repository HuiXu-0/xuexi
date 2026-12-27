/**
 * AdminFeedback 的 ViewModel —— View: src/views/admin/AdminFeedbackView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, computed, ref } from "vue"
import { feedbackLabel } from '../../../models/data/dict.js'
import { useApiList } from '../../../composables/useApiList.js'
import { useAdminDecision } from '../../../composables/useAdminDecision.js'
import { feedbackStates, feedbackStateOrder, feedbackMeta } from '../../../models/data/admin.js'

export function useAdminFeedbackViewModel() {
  /**
   * ⑤ 反馈与创新建议管理（设计书 §7.5、§12.3）。
   *
   * 状态严格跟随后端 `agent_feedback.status`：
   *   new → triaged → resolved
   *    └────────────→ rejected
   * 每次变更通过专用接口持久化，不能仅更新浏览器内存并另写一条审计。
   */

  const filter = ref('all')
  const { pending, busy, ask, cancel, save } = useAdminDecision()

  function mapRemoteFeedback(f) {
    const state = f.status
    return {
      id: f.feedback_id,
      title: feedbackLabel(f),
      target: f.target_id !== '-' ? f.target_id : '',
      desc: f.reason_text || '',
      submitter: f.user_id || '匿名用户',
      submittedAt: (f.created_at || '').replace('T', ' ').slice(0, 16),
      severity: f.severity || 'low',
      state,
      owner: f.triaged_by || '',
      reply: f.resolution_note || '',
      at: (f.triaged_at || '').replace('T', ' ').slice(0, 16),
      meta: feedbackMeta(state),
    }
  }

  const list = useApiList('/api/admin/feedback')
  const { load: loadList, error: listError, loading } = list
  onMounted(loadList)
  const feedbacks = computed(() => list.items.value.map(mapRemoteFeedback))

  const filtered = computed(() =>
    filter.value === 'all' ? feedbacks.value : feedbacks.value.filter((f) => f.state === filter.value)
  )

  const stats = computed(() => [
    { label: '本页反馈', value: feedbacks.value.length, note: '内容、建议与 Agent 反馈' },
    {
      label: '处理中',
      value: feedbacks.value.filter((f) => f.state === 'triaged').length,
      note: '已受理，待回复',
    },
    {
      label: '待分诊',
      value: feedbacks.value.filter((f) => f.state === 'new').length,
      note: '尚未受理',
    },
  ])

  /* ---------- 状态机 ---------- */
  const nextStates = {
    new: ['triaged', 'rejected'],
    triaged: ['resolved', 'rejected'],
    resolved: [],
    rejected: [],
  }

  const actionDef = {
    triaged: { label: '开始处理', hint: '说明受理依据或下一步处理安排。', danger: false },
    resolved: { label: '标记已处理', hint: '请说明验证结果与给提交者的回复内容。', danger: false },
    rejected: { label: '不采纳', hint: '请说明不采纳的原因，提交者会看到这段说明。', danger: true },
  }

  function confirm({ reason }) {
    if (!pending.value) return
    return save(`/api/admin/feedback/${encodeURIComponent(pending.value.id)}`, reason, list)
  }

  return {
    filter,
    pending,
    busy,
    ask,
    cancel,
    loadList,
    listError,
    loading,
    filtered,
    stats,
    nextStates,
    actionDef,
    confirm,
    feedbackStates,
    feedbackStateOrder,
  }
}
