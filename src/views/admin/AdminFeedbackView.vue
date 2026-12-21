<script setup>
import { onMounted, computed, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import { feedbackLabel } from '../../data/dict.js'
import { useApiList } from '../../composables/useApiList.js'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminDecision } from '../../composables/useAdminDecision.js'
import { feedbackStates, feedbackStateOrder, feedbackMeta } from '../../data/admin.js'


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
</script>

<template>
  <AdminShell module="feedback" title="反馈与创新建议管理" desc="受理反馈、核实问题，并向提交者回复处理结果。">
    <div v-if="listError" class="page-callout" role="alert">
      反馈读取失败：{{ listError }}
      <button class="mini-btn" @click="loadList">重新加载</button>
    </div>
    <div v-else class="page-callout">
      <AppIcon name="i-send" />
      <div>受理说明和最终回复都对提交者可见。不采纳时请说明原因。</div>
    </div>

    <div class="page-stats">
      <div v-for="s in stats" :key="s.label" class="page-stat">
        <span>{{ s.label }}</span>
        <strong>{{ s.value }}</strong>
        <small>{{ s.note }}</small>
      </div>
    </div>

    <div class="page-toolbar mt-18">
      <div class="page-toolbar-left">
        <button class="page-filter-btn" :class="{ active: filter === 'all' }" @click="filter = 'all'">
          全部
        </button>
        <button
          v-for="s in feedbackStateOrder"
          :key="s"
          class="page-filter-btn"
          :class="{ active: filter === s }"
          @click="filter = s"
        >
          {{ feedbackStates[s].label }}
        </button>
      </div>
    </div>

    <div v-for="f in filtered" :key="f.id" class="review-card">
      <div class="review-head">
        <span class="page-list-icon"><AppIcon name="i-send" /></span>
        <div class="page-list-content">
          <strong>{{ f.title }}</strong>
          <p>{{ f.desc }}</p>
        </div>
        <span class="page-badge" :class="f.meta.tone">{{ f.meta.label }}</span>
      </div>

      <div class="admin-item-meta">
        <span class="admin-item-chip">编号：{{ f.id }}</span>
        <span v-if="f.target" class="admin-item-chip">相关条目：{{ f.target }}</span>
        <span class="admin-item-chip">提交者：{{ f.submitter }}</span>
        <span class="admin-item-chip">提交时间：{{ f.submittedAt }}</span>
        <span class="admin-item-chip" :class="f.severity === 'high' ? 'high' : f.severity === 'medium' ? 'medium' : ''">
          严重程度：{{ f.severity === 'high' ? '高' : f.severity === 'medium' ? '中' : '低' }}
        </span>
        <span class="admin-item-chip">处理人：{{ f.owner || '待分诊' }}</span>
      </div>

      <p v-if="f.reply" class="review-snippet">给提交者的回复：{{ f.reply }}</p>

      <div class="page-actions mt-12">
        <button
          v-for="nx in nextStates[f.state] || []"
          :key="nx"
          class="mini-btn"
          :disabled="busy"
          :class="{ 'is-danger': actionDef[nx]?.danger }"
          @click="ask(f.id, nx)"
        >
          {{ actionDef[nx]?.label || feedbackStates[nx].label }}
        </button>
      </div>

      <p v-if="f.at" class="auth-case-note">最近处理：{{ f.at }}</p>

      <AdminReasonForm fixed-case :busy="busy"
        :open="pending?.id === f.id"
        :action="actionDef[pending?.action]?.label || ''"
        :hint="actionDef[pending?.action]?.hint || ''"
        :case-no="f.id"
        :danger="actionDef[pending?.action]?.danger"
        :confirm-text="actionDef[pending?.action]?.danger ? '确认（高影响）' : '确认'"
        @cancel="cancel"
        @confirm="confirm"
      />
    </div>

    <div v-if="!listError && !loading && !filtered.length" class="page-empty">当前筛选条件下没有反馈。</div>
  </AdminShell>
</template>
