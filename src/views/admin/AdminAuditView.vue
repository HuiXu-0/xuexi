<script setup>
import { computed, onMounted, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import { adminStore } from '../../stores/admin.js'
import { auditRecords as seedRecords, auditTypes } from '../../data/admin.js'
import { apiFetch } from '../../services/api.js'

const typeFilter = ref('all')
const keyword = ref('')

const source = ref('local') // 'remote' | 'local'
const loading = ref(false)
const loadError = ref('')
const remoteItems = ref([])

function inferAuditType(action = '') {
  if (action.startsWith('account.assign') || action.startsWith('account.revoke')) return 'role'
  if (action.startsWith('account.')) return 'account'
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
    source.value = 'remote'
    remoteItems.value = (data.items || []).map(mapRemoteRecord)
  } catch (err) {
    if (err?.status === 403) {
      source.value = 'remote'
      remoteItems.value = []
      loadError.value = err.message || '仅平台管理员可查看完整操作审计。'
    } else {
      source.value = 'local'
    }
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

const baseRecords = computed(() => {
  if (source.value === 'remote') return remoteItems.value
  return [...adminStore.auditRecords, ...seedRecords]
})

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
    note: source.value === 'remote' ? '来自后端审计表' : '含演示基线与本次会话',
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
</script>

<template>
  <AdminShell module="audit" title="操作审计记录" desc="记录角色变化、内容删除恢复、封禁解封、规则更新等操作的操作者、时间、对象、原因与结果。">
    <div class="page-callout">
      <AppIcon name="i-file" />
      <div>
        记录操作者、时间、操作对象、操作类型、原因、处理结果及必要的关联案件编号。
        普通用户不应看到内部敏感审计信息，但应能查看与自己有关的处理决定和理由。
        <span class="page-badge ml-8" :class="source === 'remote' ? 'green' : 'amber'">
          {{ source === 'remote' ? '实时后端审计日志' : '本地演示记录' }}
        </span>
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
          <button class="page-filter-btn" :class="{ active: typeFilter === 'all' }" @click="typeFilter = 'all'">
            全部类型
          </button>
          <button
            v-for="t in types"
            :key="t"
            class="page-filter-btn"
            :class="{ active: typeFilter === t }"
            @click="typeFilter = t"
          >
            {{ typeLabel[t] || t }}
          </button>
        </div>
        <div class="page-toolbar-right">
          <input
            v-model="keyword"
            class="page-input"
            type="search"
            placeholder="搜索对象、原因、操作者或案件编号"
          />
          <button class="mini-btn" type="button" :disabled="loading" @click="loadAudit">刷新</button>
        </div>
      </div>

      <div v-for="r in records" :key="r.id" class="page-list-row">
        <span class="page-list-icon"><AppIcon name="i-file" /></span>
        <div class="page-list-content">
          <strong>{{ r.action }} · {{ r.target }}</strong>
          <p>原因：{{ r.reason }}</p>
          <small>结果：{{ r.result }}</small>
          <div class="admin-item-meta">
            <span class="admin-item-chip">编号：{{ r.id }}</span>
            <span class="admin-item-chip">类型：{{ typeLabel[r.type] || r.type }}</span>
            <span class="admin-item-chip">操作者：{{ r.operator }}</span>
            <span class="admin-item-chip">时间：{{ r.at }}</span>
            <span v-if="r.caseNo" class="admin-item-chip amber">关联案件：{{ r.caseNo }}</span>
            <span v-if="r.isNew" class="admin-item-chip green">本次会话</span>
          </div>
        </div>
      </div>

      <div v-if="!records.length && !loading" class="page-empty">当前筛选条件下没有审计记录。</div>
    </template>
  </AdminShell>
</template>
