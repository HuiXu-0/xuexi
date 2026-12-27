/**
 * AdminAudit 的 ViewModel —— View: src/views/admin/AdminAuditView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted, ref } from "vue"
import { auditTypes } from '../../../models/data/admin.js'
import { apiFetch } from '../../../models/services/api.js'

export function useAdminAuditViewModel() {
  const typeFilter = ref('all')
  const keyword = ref('')

  const loading = ref(false)
  const loadError = ref('')
  const remoteItems = ref([])

  function inferAuditType(action = '') {
    if (action.startsWith('account.assign') || action.startsWith('account.revoke')) return 'role'
    if (action.startsWith('account.')) return 'account'
    // 账号恢复：密码重置申请审批 / 改密（V1.0 M16）
    if (action.startsWith('auth.')) return 'account'
    if (action.startsWith('moderation.')) return 'content'
    if (action.startsWith('report.')) return 'content'
    if (action.startsWith('rule.')) return 'rule'
    // 后端已统一用点号（llm_provider.upsert）；下划线形式是历史数据，
    // 兼容一下，别让旧记录归不进类
    if (action.startsWith('llm_provider.') || action.startsWith('llm_provider_')) return 'config'
    if (action.startsWith('agent.')) return 'agent'
    if (action.startsWith('admin.')) return 'config'
    if (action.startsWith('notice.')) return 'publish'
    if (action.startsWith('feedback.')) return 'feedback'
    // 教师端的事务：小组的加入申请处置
    if (action.startsWith('group.')) return 'work'
    // 案例展示范围的确认（§6.3.3）—— 属于内容治理
    if (action.startsWith('case.')) return 'content'
    // 论坛：建小组 / 加入 / 发帖 / 回帖 —— 属于内容治理
    if (action.startsWith('forum.')) return 'content'
    return 'work'
  }

  function mapRemoteRecord(e) {
    return {
      id: e.id,
      type: inferAuditType(e.action),
      operator: e.actor_id || e.actor_type || '系统',
      target: `${e.target_type || ''}:${e.target_id || ''}`,
      action: e.action || '',
      reason: e.reason || '（无说明）',
      result: e.result || '已执行',
      caseNo: e.case_no || '',
      traceId: e.trace_id || '',
      at: (e.created_at || '').slice(0, 16).replace('T', ' '),
      isNew: false,
    }
  }

  async function loadAudit() {
    loading.value = true
    loadError.value = ''
    try {
      const data = await apiFetch('/api/admin/audit?limit=100')
      remoteItems.value = (data.items || []).map(mapRemoteRecord)
    } catch (err) {
      remoteItems.value = []
      loadError.value = err?.message || '读取失败，请重试。'
    } finally {
      loading.value = false
    }
  }

  onMounted(loadAudit)

  const typeLabel = computed(() => ({
    ...auditTypes,
    feedback: '反馈处理',
    work: '事项处置',
    config: '平台与模型配置',
  }))

  const baseRecords = remoteItems

  const records = computed(() =>
    baseRecords.value.filter((r) => {
      const okType = typeFilter.value === 'all' || r.type === typeFilter.value
      const kw = keyword.value.trim().toLowerCase()
      const okKw =
        !kw ||
        r.target.toLowerCase().includes(kw) ||
        r.action.toLowerCase().includes(kw) ||
        r.reason.toLowerCase().includes(kw) ||
        r.operator.toLowerCase().includes(kw) ||
        (r.caseNo || '').toLowerCase().includes(kw)
      return okType && okKw
    })
  )

  const types = computed(() => {
    const keys = new Set([
      ...Object.keys(auditTypes),
      'feedback',
      'work',
      'config',
      ...baseRecords.value.map((r) => r.type),
    ])
    return [...keys]
  })

  const stats = computed(() => [
    {
      label: '审计记录总数',
      value: records.value.length,
      note: '来自后端审计表',
    },
    {
      label: '模型/权限相关',
      value: baseRecords.value.filter((r) => ['role', 'account', 'config'].includes(r.type)).length,
      note: '权限、账号与模型切换留痕',
    },
    {
      label: '涉及案件编号',
      value: records.value.filter((r) => r.caseNo).length,
      note: '可回溯到具体事项',
    },
  ])

  return {
    typeFilter,
    keyword,
    loading,
    loadError,
    loadAudit,
    typeLabel,
    records,
    types,
    stats,
  }
}
