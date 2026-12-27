/**
 * TeacherTasks 的 ViewModel —— View: src/views/teacher/TeacherTasksView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted, ref, watch } from "vue"
import { useRouter } from "vue-router"
import { authStore } from '../../../models/stores/auth.js'
import {
  reviewActions,
  reviewActionOrder,
  reviewTaskStates,
  riskCategories,
} from '../../../models/data/dict.js'
import { AGENT_KEYS } from '../../../models/services/agentContract.js'
import { apiFetch } from '../../../models/services/api.js'
import { showToast } from '../../../composables/useToast.js'

export function useTeacherTasksViewModel() {
  const router = useRouter()

  /** 是否有审核职责 */
  const canReview = computed(() => authStore.role === 'admin' || authStore.canReview)

  const queueError = ref('')
  const loading = ref(false)
  const submitting = ref(false)
  const permissionDeniedMsg = ref('')
  const remoteItems = ref([])
  const remoteScope = ref(null)

  const CONTENT_TYPE_LABELS = {
    platform_note: { label: '学习笔记', icon: 'i-file' },
    external_resource: { label: '外部资源', icon: 'i-lightbulb' },
    project_case: { label: '优秀案例', icon: 'i-spark' },
    competition: { label: '竞赛条目', icon: 'i-trophy' },
    official_notice: { label: '官方通知', icon: 'i-bellring' },
    forum_post: { label: '论坛帖子', icon: 'i-message' },
    learning_group: { label: '学习小组', icon: 'i-users' },
    note: { label: '学习笔记', icon: 'i-file' },
  }

  function mapRemoteItem(item) {
    const ct = CONTENT_TYPE_LABELS[item.content_type] || {
      label: item.content_type || '内容',
      icon: 'i-file',
    }
    const pendingStatuses = ['created', 'analyzing', 'pending_human_review']
    const uiStatus =
      item.status === 'pending_human_review'
        ? 'needHuman'
        : item.status === 'analyzing'
          ? 'agentReview'
          : item.status === 'created'
            ? 'pending'
            : item.status === 'transferred'
              ? 'deferred'
              : 'done'

    const riskKey = (item.risk_categories && item.risk_categories[0]) || 'judgment'
    const lastHistory = item.history?.[item.history.length - 1]
    return {
      id: item.case_id,
      version: item.content_version,
      title: item.title || item.content_id,
      author: item.submitter_id || '匿名/未知作者',
      type: ct.label,
      typeIcon: ct.icon,
      risk: riskKey,
      scope: remoteScope.value?.label || item.content_type,
      assignedAt: (item.created_at || '').slice(0, 16).replace('T', ' '),
      dueAt: '按队列优先级',
      reason: item.reasoning || '待审核内容流转入队列',
      snippet: item.snippet || '（无正文片段）',
      agentNote: item.agent_decision
        ? `审核 Agent 建议：${item.agent_decision}（风险等级：${item.risk_level || 'low'}，来源：${item.produced_by || 'agent'}）`
        : '等待审核分析或人工复核',
      rawStatus: item.status,
      isPending: pendingStatuses.includes(item.status),
      status: uiStatus,
      stateMeta: reviewTaskStates[uiStatus] || reviewTaskStates.pending,
      riskMeta: riskCategories[riskKey] || { label: riskKey || '需人工判断' },
      history: item.history || [],
      doneAction: lastHistory?.action,
      doneReason: lastHistory?.detail,
      doneAt: lastHistory?.time,
    }
  }

  async function loadQueue() {
    if (!canReview.value) return
    closeAction()
    snapshots.value = {}
    loading.value = true
    permissionDeniedMsg.value = ''
    const endpoint =
      authStore.role === 'admin' ? '/api/moderation/admin/queue' : '/api/moderation/teacher/queue'
    try {
      const data = await apiFetch(endpoint)
      queueError.value = ''
      remoteScope.value = data.scope || null
      remoteItems.value = (data.items || []).map(mapRemoteItem)
    } catch (err) {
      remoteItems.value = []
      if (err?.status === 403) permissionDeniedMsg.value = err.message || '无审核权限。'
      else queueError.value = err?.message || '审核队列读取失败。'
    } finally {
      loading.value = false
    }
  }

  onMounted(loadQueue)
  watch(canReview, (val) => {
    if (val) loadQueue()
  })

  /* ---------- 任务列表 ---------- */
  const tasks = remoteItems
  const pendingTasks = computed(() => tasks.value.filter((t) => t.isPending))
  const doneTasks = computed(() => tasks.value.filter((t) => !t.isPending))

  /* ---------- 处置 ---------- */
  const snapshots = ref({})
  async function readSnapshot(task) {
    try {
      const data = await apiFetch(`/api/moderation/cases/${encodeURIComponent(task.id)}`)
      if (data.content_version !== task.version || data.status !== task.rawStatus) {
        showToast('案件已变化，请刷新队列。')
        return
      }
      snapshots.value[task.id] = data.snapshot
    } catch (err) {
      showToast(`送审稿读取失败：${err.message}`)
    }
  }

  const acting = ref(null)
  const reasonText = ref('')

  function openAction(task, action) {
    if (acting.value?.taskId === task.id && acting.value?.action === action) {
      acting.value = null
      reasonText.value = ''
      return
    }
    acting.value = { taskId: task.id, action }
    reasonText.value = ''
  }

  function closeAction() {
    acting.value = null
    reasonText.value = ''
  }

  async function submitAction(task, action) {
    const a = reviewActions[action]
    if (a.needsReason && !reasonText.value.trim()) {
      showToast(a.reasonHint)
      return
    }
    const reason = reasonText.value.trim()

    if (submitting.value) return
    submitting.value = true
    try {
      const res = await apiFetch(`/api/moderation/cases/${encodeURIComponent(task.id)}/review`, {
        method: 'POST',
        body: { action, reason },
      })
      closeAction()
      showToast(
        `已${res.action_label || a.label}：${task.title}（案件 ${res.case_status}，内容 ${res.content_status || '未变更'}）。`
      )
      await loadQueue()
    } catch (err) {
      showToast(err?.message || '审核处置提交失败。')
    } finally {
      submitting.value = false
    }
  }

  const agentNote = computed(() => {
    const t = pendingTasks.value[0]
    return t?.agentNote || ''
  })

  return {
    router,
    canReview,
    queueError,
    loading,
    submitting,
    permissionDeniedMsg,
    loadQueue,
    tasks,
    pendingTasks,
    doneTasks,
    snapshots,
    readSnapshot,
    acting,
    reasonText,
    openAction,
    closeAction,
    submitAction,
    agentNote,
    reviewActions,
    reviewActionOrder,
    AGENT_KEYS,
  }
}
