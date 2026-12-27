/**
 * AdminAccounts 的 ViewModel —— View: src/views/admin/AdminAccountsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted, ref } from "vue"
import { accountStates, punishmentLevels } from '../../../models/data/admin.js'
import { apiFetch } from '../../../models/services/api.js'
import { showToast } from '../../../composables/useToast.js'

export function useAdminAccountsViewModel() {
  const roleFilter = ref('all')
  const statusFilter = ref('all')
  const keyword = ref('')

  const loading = ref(false)
  const loadError = ref('')
  const remoteUsers = ref([])

  const ROLE_LABELS = {
    student: '学生',
    teacher: '教师',
    admin: '管理员',
  }

  const CAPABILITY_OPTIONS = [
    { code: 'reviewer', label: '内容审核职责 (reviewer)' },
    { code: 'content_admin', label: '校级内容管理 (content_admin)' },
    { code: 'group_owner', label: '学习小组管理 (group_owner)' },
  ]

  function mapRemoteAccount(u) {
    const roleLabels = (u.role_codes || []).map((c) => ROLE_LABELS[c] || c)
    const capLabels = (u.capabilities || []).map((c) =>
      c.scope_label ? `${c.code}（${c.scope_label}）` : c.code
    )
    const status =
      u.status === 'disabled' ? 'banned' : u.restriction ? 'restricted' : 'normal'

    return {
      id: u.user_id,
      name: u.display_name || u.email || u.user_id,
      email: u.email || '',
      role: roleLabels.join('、') || '未分配',
      roleCodes: u.role_codes || [],
      scope: capLabels.join('；') || (u.restriction ? `受限：${u.restriction}` : '基础角色权限'),
      status,
      violations: u.violations ?? 0,
      registeredAt: (u.created_at || '').slice(0, 10) || '—',
      capabilities: u.capabilities || [],
      appealNote: '',
      appealResult: '',
    }
  }

  async function loadAccounts() {
    loading.value = true
    loadError.value = ''
    try {
      const q = keyword.value.trim()
        ? `?keyword=${encodeURIComponent(keyword.value.trim())}`
        : ''
      const data = await apiFetch(`/api/admin/accounts${q}`)
      remoteUsers.value = (data.items || []).map(mapRemoteAccount)
    } catch (err) {
      remoteUsers.value = []
      loadError.value = err?.message || '读取失败，请重试。'
    } finally {
      loading.value = false
    }
  }

  /* ── 待处理申请（V1.0 M16）：密码重置 + 教师资格确认 ──────
   *
   * 密码重置：管理员核验身份后批准 → 生成一次性重置码（只显示一次）。
   * 教师资格确认：批准即授予 teacher 基础角色并通知本人。
   */
  const resetRequests = ref([])
  const teacherConfirms = ref([])
  const requestError = ref('')
  const requestBusy = ref('')
  const issuedResetCode = ref('')

  async function loadRequests() {
    requestError.value = ''
    try {
      const [rs, ts] = await Promise.all([
        apiFetch('/api/admin/password-reset-requests?status=pending'),
        apiFetch('/api/admin/teacher-confirmations?status=pending'),
      ])
      resetRequests.value = rs?.items || []
      teacherConfirms.value = ts?.items || []
    } catch (err) {
      requestError.value = err?.message || '待处理申请读取失败'
    }
  }

  async function approveReset(item) {
    requestBusy.value = item.id
    requestError.value = ''
    try {
      const data = await apiFetch(
        `/api/admin/password-reset-requests/${encodeURIComponent(item.id)}/approve`,
        { method: 'POST' }
      )
      issuedResetCode.value = data?.code || ''
      showToast('已生成一次性重置码，请线下交给本人。')
      await loadRequests()
    } catch (err) {
      requestError.value = err?.message || '批准失败'
    } finally {
      requestBusy.value = ''
    }
  }

  async function rejectReset(item) {
    const reason = window.prompt('拒绝原因（核验未通过的理由）', '核验未通过')
    if (reason === null) return
    requestBusy.value = item.id
    requestError.value = ''
    try {
      await apiFetch(
        `/api/admin/password-reset-requests/${encodeURIComponent(item.id)}/reject`,
        { method: 'POST', body: { reason } }
      )
      showToast('已拒绝该重置申请。')
      await loadRequests()
    } catch (err) {
      requestError.value = err?.message || '操作失败'
    } finally {
      requestBusy.value = ''
    }
  }

  async function approveTeacherConfirm(item) {
    requestBusy.value = item.id
    requestError.value = ''
    try {
      await apiFetch(
        `/api/admin/teacher-confirmations/${encodeURIComponent(item.id)}/approve`,
        { method: 'POST' }
      )
      showToast('已确认教师资格并授予教师角色。')
      await loadRequests()
      await loadAccounts()
    } catch (err) {
      requestError.value = err?.message || '确认失败'
    } finally {
      requestBusy.value = ''
    }
  }

  async function rejectTeacherConfirm(item) {
    const reason = window.prompt('拒绝原因（例如工号核验未通过）', '工号核验未通过')
    if (reason === null) return
    requestBusy.value = item.id
    requestError.value = ''
    try {
      await apiFetch(
        `/api/admin/teacher-confirmations/${encodeURIComponent(item.id)}/reject`,
        { method: 'POST', body: { reason } }
      )
      showToast('已拒绝该教师资格确认申请。')
      await loadRequests()
    } catch (err) {
      requestError.value = err?.message || '操作失败'
    } finally {
      requestBusy.value = ''
    }
  }

  onMounted(() => {
    loadAccounts()
    loadRequests()
  })

  const accounts = remoteUsers

  const filtered = computed(() =>
    accounts.value.filter((a) => {
      const okRole = roleFilter.value === 'all' || a.role.includes(roleFilter.value)
      const okStatus = statusFilter.value === 'all' || a.status === statusFilter.value
      const kw = keyword.value.trim().toLowerCase()
      const okKw =
        !kw ||
        a.name.toLowerCase().includes(kw) ||
        a.id.toLowerCase().includes(kw) ||
        (a.email || '').toLowerCase().includes(kw)
      return okRole && okStatus && okKw
    })
  )

  const stats = computed(() => [
    { label: '账号总数', value: accounts.value.length, note: '含学生 / 教师 / 管理员' },
    { label: '受限中', value: accounts.value.filter((a) => a.status === 'restricted').length, note: '部分功能受限' },
    {
      label: '封禁/申诉中',
      value: accounts.value.filter((a) => a.status === 'banned' || a.status === 'appealing').length,
      note: '需复核或已停用',
    },
  ])

  /* ---------- 操作 ---------- */
  const pending = ref({ id: '', action: '' })
  const selectedCapability = ref('reviewer')

  /**
   * 基础角色（教师 / 平台管理员）的授予与撤销。
   *
   * 注册出来的账号一律是学生（D1 决策）—— 教师与平台管理员的唯一来源就是这里。
   * 早前**没有任何入口**能把账号升为教师或管理员：
   * `UserRole` 的写入点全项目只有 seed 脚本与测试，
   * 于是教师端、管理员端的账号只能从库里手工造。
   */
  const selectedRole = ref('teacher')
  const BASE_ROLE_OPTIONS = [
    { code: 'teacher', label: '教师 (teacher)' },
    { code: 'admin', label: '平台管理员 (admin)' },
  ]

  const actionMeta = {
    assign: { label: '授予能力位/权限', hint: '请说明授予该权限的依据（课程、职责或授权文件）。', danger: false },
    revoke: { label: '撤销能力位/权限', hint: '请说明撤销原因与生效范围。', danger: true },
    assignRole: { label: '授予基础角色', hint: '请说明授予该角色的依据（任职文件、课程安排或审批结论）。', danger: false },
    revokeRole: { label: '撤销基础角色', hint: '请说明撤销原因。撤销后该账号将失去对应角色的全部权限。', danger: true },
    restrict: { label: '限制发布功能', hint: '请说明限制原因与期限。', danger: true },
    release: { label: '解除限制', hint: '可说明解除依据。', danger: false },
    ban: { label: '暂时封禁账号', hint: '请说明封禁依据。单次低风险问题不应直接封禁。', danger: true },
    unban: { label: '解封账号', hint: '请说明解封依据，以及是否恢复原有权限范围。', danger: false },
    appeal: { label: '受理封禁申诉', hint: '请说明复核结论与后续处置。', danger: false },
  }

  function ask(acc, action) {
    pending.value = { id: acc.id, action }
    if (action === 'revoke' && acc.capabilities?.length) {
      selectedCapability.value = acc.capabilities[0].code
    } else {
      selectedCapability.value = 'reviewer'
    }
    if (action === 'revokeRole') {
      // 默认选中该账号已有的、最高的一个基础角色
      const owned = (acc.roleCodes || []).filter((c) => c === 'teacher' || c === 'admin')
      selectedRole.value = owned.length ? owned[owned.length - 1] : 'teacher'
    } else {
      selectedRole.value = 'teacher'
    }
  }

  function cancel() {
    pending.value = { id: '', action: '' }
  }

  async function confirm({ reason, caseNo }) {
    const acc = accounts.value.find((a) => a.id === pending.value.id)
    if (!acc) return
    const action = pending.value.action

    const trimmed = String(reason || '').trim()
    if (!trimmed) {
      showToast('高影响账号操作必须填写处理理由。')
      return
    }
    try {
      const body = { action, reason: trimmed }
      if (action === 'assign' || action === 'revoke') {
        body.capability = selectedCapability.value
      }
      if (action === 'assignRole') {
        body.action = 'assign'
        body.role_code = selectedRole.value
      }
      if (action === 'revokeRole') {
        body.action = 'revoke'
        body.role_code = selectedRole.value
      }
      if (action === 'restrict') {
        body.scope = 'restrict_publish'
      }
      const res = await apiFetch(`/api/admin/accounts/${encodeURIComponent(acc.id)}/action`, {
        method: 'POST',
        body,
      })
      cancel()
      showToast(`${res.result || '操作已执行'}，并已写入审计日志。`)
      await loadAccounts()
    } catch (err) {
      showToast(err?.message || '账号操作失败。')
    }
  }

  return {
    roleFilter,
    statusFilter,
    keyword,
    loading,
    loadError,
    CAPABILITY_OPTIONS,
    loadAccounts,
    resetRequests,
    teacherConfirms,
    requestError,
    requestBusy,
    issuedResetCode,
    loadRequests,
    approveReset,
    rejectReset,
    approveTeacherConfirm,
    rejectTeacherConfirm,
    filtered,
    stats,
    pending,
    selectedCapability,
    selectedRole,
    BASE_ROLE_OPTIONS,
    actionMeta,
    ask,
    cancel,
    confirm,
    accountStates,
    punishmentLevels,
  }
}
