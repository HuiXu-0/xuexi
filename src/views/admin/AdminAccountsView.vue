<script setup>
import { computed, onMounted, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { accountStates, punishmentLevels } from '../../data/admin.js'
import { apiFetch } from '../../services/api.js'
import { showToast } from '../../composables/useToast.js'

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
</script>

<template>
  <AdminShell module="accounts" title="账号与权限管理" desc="查看账号基础信息与授权范围，分配或撤销能力位权限，限制功能、封禁与解封，并处理申诉。">
    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>
        处罚应按情节分级，不应仅因一次低风险内容问题就自动实施永久封禁。
        封禁与限制支持申诉；涉及权限变化与封禁解封的操作都会写入操作审计记录。
        <button class="mini-btn" :disabled="loading" @click="loadAccounts">刷新列表</button>
      </div>
    </div>

    <div v-if="loadError" class="page-empty">{{ loadError }}</div>

    <template v-else>
      <div class="page-stats">
        <div v-for="s in stats" :key="s.label" class="page-stat">
          <span>{{ s.label }}</span>
          <strong>{{ s.value }}</strong>
          <small>{{ s.note }}</small>
        </div>
      </div>

      <div class="page-toolbar mt-18">
        <div class="page-toolbar-left">
          <button class="page-filter-btn" :class="{ active: roleFilter === 'all' }" @click="roleFilter = 'all'">
            全部角色
          </button>
          <button
            v-for="r in ['学生', '教师', '管理员']"
            :key="r"
            class="page-filter-btn"
            :class="{ active: roleFilter === r }"
            @click="roleFilter = r"
          >
            {{ r }}
          </button>
        </div>
        <div class="page-toolbar-right">
          <input
            v-model="keyword"
            class="page-input"
            type="search"
            placeholder="搜索姓名、账号或邮箱"
          />
          <select v-model="statusFilter" class="page-select" aria-label="按状态筛选">
            <option value="all">全部状态</option>
            <option v-for="(m, k) in accountStates" :key="k" :value="k">{{ m.label }}</option>
          </select>
        </div>
      </div>

      <div v-for="a in filtered" :key="a.id" class="page-list-row">
        <span class="page-list-icon"><AppIcon name="i-users" /></span>
        <div class="page-list-content">
          <strong>{{ a.name }}</strong>
          <p>角色：{{ a.role }} · 授权范围：{{ a.scope }}</p>
          <div class="admin-item-meta">
            <span class="admin-item-chip">账号编号：{{ a.id }}</span>
            <span v-if="a.email" class="admin-item-chip">{{ a.email }}</span>
            <span class="admin-item-chip" :class="accountStates[a.status]?.tone">
              状态：{{ accountStates[a.status]?.label }}
            </span>
            <span class="admin-item-chip">违规记录：{{ a.violations }} 条</span>
            <span class="admin-item-chip">创建于 {{ a.registeredAt }}</span>
          </div>
          <p v-if="a.appealNote" class="auth-case-note">
            申诉处理说明：{{ a.appealNote }} → {{ a.appealResult }}
          </p>

          <div class="page-actions mt-12">
            <button class="mini-btn" @click="ask(a, 'assign')">授予能力位</button>
            <button class="mini-btn" @click="ask(a, 'revoke')">撤销能力位</button>
            <!--
              基础角色授予 / 撤销。
              注册出来的账号一律是学生 —— 教师与平台管理员的唯一来源就是这里。
            -->
            <button class="mini-btn" @click="ask(a, 'assignRole')">授予基础角色</button>
            <button class="mini-btn" @click="ask(a, 'revokeRole')">撤销基础角色</button>
            <button
              v-if="a.status !== 'restricted'"
              class="mini-btn"
              @click="ask(a, 'restrict')"
            >
              限制功能
            </button>
            <button
              v-if="a.status === 'restricted'"
              class="mini-btn"
              @click="ask(a, 'release')"
            >
              解除限制
            </button>
            <button v-if="a.status !== 'banned'" class="mini-btn" @click="ask(a, 'ban')">暂时封禁</button>
            <button v-if="a.status === 'banned'" class="mini-btn" @click="ask(a, 'unban')">解封</button>
            <button
              v-if="a.status === 'appealing' || a.status === 'restricted'"
              class="mini-btn"
              @click="ask(a, 'appeal')"
            >
              受理申诉
            </button>
          </div>

          <div
            v-if="pending.id === a.id && (pending.action === 'assign' || pending.action === 'revoke')"
            class="form-row mt-10"
          >
            <label :for="`cap-${a.id}`">选择目标能力位</label>
            <select :id="`cap-${a.id}`" v-model="selectedCapability" class="page-select">
              <option v-for="c in CAPABILITY_OPTIONS" :key="c.code" :value="c.code">
                {{ c.label }}
              </option>
            </select>
          </div>

          <div
            v-if="pending.id === a.id && (pending.action === 'assignRole' || pending.action === 'revokeRole')"
            class="form-row mt-10"
          >
            <label :for="`role-${a.id}`">选择基础角色</label>
            <select :id="`role-${a.id}`" v-model="selectedRole" class="page-select">
              <option v-for="r in BASE_ROLE_OPTIONS" :key="r.code" :value="r.code">
                {{ r.label }}
              </option>
            </select>
          </div>

          <AdminReasonForm
            :open="pending.id === a.id"
            :action="actionMeta[pending.action]?.label || ''"
            :hint="actionMeta[pending.action]?.hint || ''"
            :case-no="a.id"
            :danger="actionMeta[pending.action]?.danger"
            :confirm-text="actionMeta[pending.action]?.danger ? '确认执行（高影响）' : '确认执行'"
            @cancel="cancel"
            @confirm="confirm"
          />
        </div>
      </div>

      <div v-if="!filtered.length && !loading" class="page-empty">当前筛选条件下没有账号。</div>
    </template>

    <!-- 待处理申请（V1.0 M16）：密码重置 / 教师资格确认 -->
    <div class="page-section-head mt-18">
      <div>
        <h3>待处理申请</h3>
        <p>密码重置（核验后发一次性码）与教师资格确认。批准 / 拒绝都会写审计并通知本人。</p>
      </div>
      <button class="mini-btn" @click="loadRequests">刷新申请</button>
    </div>

    <p v-if="requestError" class="auth-case-note">{{ requestError }}</p>
    <p v-if="issuedResetCode" class="auth-case-note">
      一次性重置码（只显示这一次，请线下交给本人）：<strong>{{ issuedResetCode }}</strong>
    </p>

    <div v-if="!resetRequests.length && !teacherConfirms.length && !requestError" class="page-empty">
      当前没有待处理的重置申请或教师资格确认。
    </div>

    <div v-for="r in resetRequests" :key="'pr-' + r.id" class="page-list-row">
      <div class="page-list-content">
        <strong>密码重置申请 · {{ r.display_name || r.user_id }}</strong>
        <p>{{ r.email || '—' }} · 申请于 {{ (r.requested_at || '').slice(0, 16).replace('T', ' ') }}</p>
        <div class="page-actions mt-12">
          <button class="mini-btn" :disabled="requestBusy === r.id" @click="approveReset(r)">
            核验通过 · 生成重置码
          </button>
          <button class="mini-btn is-danger" :disabled="requestBusy === r.id" @click="rejectReset(r)">
            拒绝
          </button>
        </div>
      </div>
    </div>

    <div v-for="t in teacherConfirms" :key="'tc-' + t.id" class="page-list-row">
      <div class="page-list-content">
        <strong>教师资格确认 · {{ t.display_name || t.user_id }}</strong>
        <p>
          工号 {{ t.teacher_no }} · {{ t.department || '未填院系' }}
          <span v-if="t.note"> · {{ t.note }}</span>
        </p>
        <div class="page-actions mt-12">
          <button class="mini-btn" :disabled="requestBusy === t.id" @click="approveTeacherConfirm(t)">
            确认并授予教师角色
          </button>
          <button class="mini-btn is-danger" :disabled="requestBusy === t.id" @click="rejectTeacherConfirm(t)">
            拒绝
          </button>
        </div>
      </div>
    </div>

    <div class="page-section-head mt-18">
      <div>
        <h3>处罚层级</h3>
        <p>按情节采用，不应仅因一次低风险内容问题就自动实施永久封禁。</p>
      </div>
    </div>
    <div class="punish-grid">
      <div v-for="p in punishmentLevels" :key="p.key" class="punish-item">
        <strong>{{ p.label }}</strong>
        <small>{{ p.desc }}</small>
      </div>
    </div>
  </AdminShell>
</template>
