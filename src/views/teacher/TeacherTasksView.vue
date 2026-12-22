<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../../components/AppIcon.vue'
import AgentSlot from '../../components/AgentSlot.vue'
import { authStore } from '../../stores/auth.js'
import {
  reviewActions,
  reviewActionOrder,
  reviewTaskStates,
  riskCategories,
} from '../../data/dict.js'
import { AGENT_KEYS } from '../../services/agentContract.js'
import { apiFetch } from '../../services/api.js'
import { showToast } from '../../composables/useToast.js'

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
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">REVIEW QUEUE</div>
        <h1>被分配的审核事项</h1>
        <p>在授权范围内处理待审核内容。每项任务都会说明风险提示与审核理由。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" :disabled="loading" @click="loadQueue">刷新队列</button>
        <button class="outline-btn" @click="router.push({ name: 'teacher' })">返回工作台</button>
      </div>
    </div>

    <p v-if="queueError" role="alert">读取失败：{{ queueError }}</p>
    <div v-else-if="!canReview || permissionDeniedMsg" class="page-section">
      <div class="page-panel">
        <div class="permission-gate">
          <span class="permission-gate-icon"><AppIcon name="i-shield" /></span>
          <div>
            <strong>{{ permissionDeniedMsg || '当前身份没有被授予内容审核职责' }}</strong>
            <p>
              审核任务队列只对被授予审核职责的教师开放。
              普通教师可以处理自己小组内的初步管理事项，但不能查看全站待审核队列。
            </p>
            <p class="permission-gate-how">
              如需使用，请由平台管理员在「账号与权限」中为你授予 `reviewer` 能力位；
              授权通过后刷新或重新登录即可看到审核队列。
            </p>
          </div>
        </div>
      </div>
    </div>

    <template v-else>
      <div class="page-callout">
        <AppIcon name="i-info" />
        <div>
          你只能处理<strong>分配给你且在授权范围内</strong>的审核事项。
          不能处理全站账号、平台规则或其他部门的官方通知 —— 这些不在教师审核职责内。
          所有处置都会记录原因、执行主体与时间，并写入后端审计日志。
        </div>
      </div>

      <div class="page-stats">
        <div class="page-stat">
          <span>待处理</span>
          <strong>{{ pendingTasks.length }}</strong>
          <small>按分配时间进入队列</small>
        </div>
        <div class="page-stat">
          <span>待人工复核</span>
          <strong>{{ tasks.filter((t) => t.status === 'needHuman').length }}</strong>
          <small>Agent 置信不足或存在争议</small>
        </div>
        <div class="page-stat">
          <span>已完成</span>
          <strong>{{ doneTasks.length }}</strong>
          <small>含转交其他处理人</small>
        </div>
      </div>

      <!-- Agent 承载区：审核 Agent 只做初筛与建议 -->
      <div class="page-section">
        <AgentSlot :agent-key="AGENT_KEYS.moderation" title="内容审核 Agent（发布前风险初筛）">
          <div class="review-agent-note">
            <AppIcon name="i-info" />
            <span>
              Agent 只做初筛并提出建议，不直接执行处置。
              <template v-if="agentNote">
                <br />当前队列首条任务的 Agent 标记：{{ agentNote }}
              </template>
              <br />
              Agent 不可用时，任务会按安全策略进入人工审核队列，不会默认放行。
            </span>
          </div>
        </AgentSlot>
      </div>

      <!-- 待处理队列 -->
      <div class="page-section">
        <div class="page-panel">
          <div class="page-section-head">
            <div>
              <h2>待审核队列</h2>
              <p>{{ loading ? '正在加载队列…' : '按风险优先级与创建时间排列。' }}</p>
            </div>
            <button class="mini-btn" type="button" :disabled="loading" @click="loadQueue">刷新队列</button>
          </div>

          <div v-for="t in pendingTasks" :key="t.id" class="review-card">
            <div class="review-head">
              <span class="page-list-icon"><AppIcon :name="t.typeIcon" /></span>
              <div class="page-list-content">
                <strong>{{ t.title }}</strong>
                <p>内容作者：{{ t.author }}</p>
              </div>
              <span class="page-badge" :class="t.stateMeta.tone">{{ t.stateMeta.label }}</span>
            </div>

            <div class="admin-item-meta">
              <span class="admin-item-chip">案件：{{ t.id }}</span>
              <span class="admin-item-chip">{{ t.type }}</span>
              <span class="admin-item-chip high">{{ t.riskMeta.label }}</span>
              <span class="admin-item-chip">{{ t.scope }}</span>
              <span class="admin-item-chip">进入于 {{ t.assignedAt }}</span>
            </div>

            <div class="review-snippet">
              <strong>审核依据：</strong>{{ t.reason }}
              <br /><span style="opacity: .75">内容片段：{{ t.snippet }}</span>
            </div>

            <div class="review-agent-note">
              <AppIcon name="i-shield" />
              <span>{{ t.agentNote }}</span>
            </div>

            <button v-if="!snapshots[t.id]" class="outline-btn" @click="readSnapshot(t)">查看送审稿 v{{ t.version }}</button>
            <div v-else class="review-snippet" style="white-space: pre-wrap; overflow-wrap: anywhere">
              <strong>送审版本 v{{ t.version }}</strong>
              <p>{{ snapshots[t.id].body || snapshots[t.id].summary }}</p>
              <p v-if="snapshots[t.id].url">链接：{{ snapshots[t.id].url }}</p>
              <p v-if="snapshots[t.id].source_note">来源：{{ snapshots[t.id].source_note }}</p>
            </div>
            <div v-if="snapshots[t.id]" class="review-actions">
              <button
                v-for="key in reviewActionOrder"
                :key="key"
                class="mini-btn"
                :class="{ 'is-active': acting?.taskId === t.id && acting?.action === key }"
                @click="openAction(t, key)"
              >
                {{ reviewActions[key].label }}
              </button>
            </div>

            <div v-if="acting?.taskId === t.id" class="review-action-panel">
              <p class="text-soft-12">{{ reviewActions[acting.action].desc }}</p>
              <div v-if="reviewActions[acting.action].needsReason" class="auth-field mt-9">
                <label :for="`reason-${t.id}`">处理说明</label>
                <div class="auth-input-wrap">
                  <AppIcon name="i-file" />
                  <input
                    :id="`reason-${t.id}`"
                    v-model="reasonText"
                    type="text"
                    :placeholder="reviewActions[acting.action].reasonHint"
                  />
                </div>
              </div>
              <p class="auth-case-note">
                处理原因、执行主体与时间会被写入后端审计日志。误判可由作者反馈申诉。
              </p>
              <div class="page-actions mt-9">
                <button
                  class="solid-btn"
                  :disabled="submitting"
                  @click="submitAction(t, acting.action)"
                >
                  {{ submitting ? '正在提交…' : `确认${reviewActions[acting.action].label}` }}
                </button>
                <button class="outline-btn" @click="closeAction">取消</button>
              </div>
            </div>

            <div v-if="t.history?.length" class="review-history">
              <div class="review-history-row" v-for="(h, i) in t.history" :key="i">
                <strong>{{ h.time }}</strong>
                <span>{{ h.actor }} · {{ h.action }}{{ h.detail ? ' — ' + h.detail : '' }}</span>
              </div>
            </div>
          </div>

          <div v-if="!pendingTasks.length && !loading" class="page-empty">
            当前没有待处理的审核事项。新的提交会出现在这里。
          </div>
        </div>
      </div>

      <!-- 已处理 -->
      <div v-if="doneTasks.length" class="page-section">
        <div class="page-panel">
          <div class="page-section-head">
            <div>
              <h2>处理记录</h2>
              <p>已完成处置、Agent 建议放行或转交的事项，含原因、执行主体与时间。</p>
            </div>
          </div>
          <div v-for="t in doneTasks" :key="t.id" class="page-list-row">
            <span class="page-list-icon"><AppIcon :name="t.typeIcon" /></span>
            <div class="page-list-content">
              <strong>{{ t.title }}</strong>
              <p>{{ t.doneReason || t.reason || '（未填写说明）' }}</p>
              <small>
                {{ t.doneAction ? (reviewActions[t.doneAction]?.label || t.doneAction) : t.rawStatus || '已处理' }}
                · {{ t.type }} · {{ t.doneAt || t.assignedAt }}
              </small>
            </div>
            <span class="page-badge" :class="t.stateMeta.tone">{{ t.stateMeta.label }}</span>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>
