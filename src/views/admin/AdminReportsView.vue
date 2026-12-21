<script setup>
import { onMounted, computed, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import { useApiList } from '../../composables/useApiList.js'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminDecision } from '../../composables/useAdminDecision.js'
import { reportFlow, reportFlowOrder, reportMeta } from '../../data/admin.js'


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
</script>

<template>
  <AdminShell module="reports" title="内容与举报管理" desc="处理笔记、案例、帖子、资源与竞赛信息的举报，核实后给出处理结果与理由。">
    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>
        当前举报可进入核实、处理或不成立状态；每次处置会保存状态、理由并写入审计。
        当事人可在个人中心查看自己提交的举报和处理结论。内容隐藏和通知投递尚未接入此举报流程。
      </div>
    </div>

    <div v-if="listError" class="page-callout" role="alert">
      举报读取失败：{{ listError }}
      <button class="mini-btn" @click="loadList">重新加载</button>
    </div>
    <div class="page-stats">
      <div class="page-stat">
        <span>本页举报案件</span>
        <strong>{{ reports.length }}</strong>
        <small>含各类用户提交内容</small>
      </div>
      <div class="page-stat">
        <span>待处理</span>
        <strong>{{ openCount }}</strong>
        <small>待受理或核实中</small>
      </div>
      <div class="page-stat">
        <span>涉及内容类型</span>
        <strong>{{ new Set(reports.map((r) => r.contentType)).size }}</strong>
        <small>笔记 / 案例 / 帖子 / 资源 / 竞赛</small>
      </div>
    </div>

    <div class="page-toolbar mt-18">
      <div class="page-toolbar-left">
        <button class="page-filter-btn" :class="{ active: filter === 'all' }" @click="filter = 'all'">
          全部
        </button>
        <button
          v-for="s in reportFlowOrder"
          :key="s"
          class="page-filter-btn"
          :class="{ active: filter === s }"
          @click="filter = s"
        >
          {{ reportFlow[s].label }}
        </button>
      </div>
    </div>

    <div v-for="r in filtered" :key="r.id" class="review-card">
      <div class="review-head">
        <span class="page-list-icon"><AppIcon name="i-bellring" /></span>
        <div class="page-list-content">
          <strong>{{ r.title }}</strong>
          <p>{{ r.desc }}</p>
        </div>
        <span class="page-badge" :class="reportMeta(r.state).tone">{{ reportMeta(r.state).label }}</span>
      </div>

      <div class="admin-item-meta">
        <span class="admin-item-chip">案件编号：{{ r.id }}</span>
        <span class="admin-item-chip">内容类型：{{ r.contentType }}</span>
        <span class="admin-item-chip">举报人：{{ r.reporter }}</span>
        <span class="admin-item-chip">提交时间：{{ r.submittedAt }}</span>
        <span v-if="r.at" class="admin-item-chip amber">最近处置：{{ r.at }}</span>
      </div>

      <p v-if="r.reason" class="review-snippet">处理说明：{{ r.reason }}</p>

      <div class="review-actions">
        <button
          v-for="nx in nextStates[r.state] || []"
          :key="nx"
          class="mini-btn"
          :disabled="busy"
          :class="{ 'is-danger': actionDef[nx]?.danger }"
          @click="ask(r.id, nx)"
        >
          {{ actionDef[nx]?.label || reportFlow[nx].label }}
        </button>
      </div>

      <AdminReasonForm fixed-case :busy="busy"
        :open="pending?.id === r.id"
        :action="actionDef[pending?.action]?.label || ''"
        :hint="actionDef[pending?.action]?.hint || ''"
        :case-no="r.id"
        :danger="actionDef[pending?.action]?.danger"
        :confirm-text="actionDef[pending?.action]?.danger ? '确认处置（高影响）' : '确认'"
        @cancel="cancel"
        @confirm="confirm"
      />
    </div>

    <div v-if="!listError && !loading && !filtered.length" class="page-empty">当前筛选条件下没有举报案件。</div>

    <div class="page-section mt-24">
      <div class="page-section-head">
        <div>
          <h2>审核申诉</h2>
          <p>支持申诉后，内容会重新进入人工审核队列，不会自动发布。</p>
        </div>
      </div>
      <p v-if="appealListError" class="auth-case-note">
        申诉列表读取失败：{{ appealListError }}
        <button class="mini-btn" @click="loadAppeals">重新加载</button>
      </p>
      <div v-else-if="!appealItems.length" class="page-empty">当前没有审核申诉。</div>
      <div v-else v-for="a in appealItems" :key="a.appeal_id" class="review-card">
        <div class="review-head">
          <span class="page-list-icon"><AppIcon name="i-shield" /></span>
          <div class="page-list-content">
            <strong>案件 {{ a.case_id }}</strong>
            <p>{{ a.reason }}</p>
          </div>
          <span class="page-badge" :class="a.status === 'submitted' ? 'amber' : 'green'">
            {{ a.status === 'submitted' ? '待复核' : a.status === 'appeal_accepted' ? '支持申诉' : '驳回申诉' }}
          </span>
        </div>
        <p v-if="a.resolution_note" class="review-snippet">复核结论：{{ a.resolution_note }}</p>
        <div v-if="a.status === 'submitted'" class="review-actions">
          <button class="mini-btn" :disabled="busy" @click="ask(a.appeal_id, 'appeal_accepted')">
            支持申诉
          </button>
          <button class="mini-btn is-danger" :disabled="busy" @click="ask(a.appeal_id, 'appeal_rejected')">
            驳回申诉
          </button>
        </div>
        <AdminReasonForm fixed-case :busy="busy"
          :open="pending?.id === a.appeal_id"
          :action="actionDef[pending?.action]?.label || ''"
          :hint="actionDef[pending?.action]?.hint || ''"
          :case-no="a.case_id"
          :danger="actionDef[pending?.action]?.danger"
          :confirm-text="actionDef[pending?.action]?.danger ? '确认（高影响）' : '确认'"
          @cancel="cancel"
          @confirm="confirm"
        />
      </div>
    </div>
  </AdminShell>
</template>
