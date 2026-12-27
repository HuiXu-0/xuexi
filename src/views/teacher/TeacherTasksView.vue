<script setup>
import AppIcon from '../../components/AppIcon.vue'
import AgentSlot from '../../components/AgentSlot.vue'
import { useTeacherTasksViewModel } from '../../viewmodels/views/teacher/TeacherTasksViewModel.js'

const { router, canReview, queueError, loading, submitting, permissionDeniedMsg, loadQueue, tasks, pendingTasks, doneTasks, snapshots, readSnapshot, acting, reasonText, openAction, closeAction, submitAction, agentNote, reviewActions, reviewActionOrder, AGENT_KEYS } = useTeacherTasksViewModel()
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
