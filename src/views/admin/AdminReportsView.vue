<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminReportsViewModel } from '../../viewmodels/views/admin/AdminReportsViewModel.js'

const { filter, pending, busy, ask, cancel, listError, loadList, loading, appealItems, appealListError, loadAppeals, reports, filtered, openCount, nextStates, actionDef, confirm, reportFlow, reportFlowOrder, reportMeta } = useAdminReportsViewModel()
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
