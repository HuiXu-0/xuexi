<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminFeedbackViewModel } from '../../viewmodels/views/admin/AdminFeedbackViewModel.js'

const { filter, pending, busy, ask, cancel, loadList, listError, loading, filtered, stats, nextStates, actionDef, confirm, feedbackStates, feedbackStateOrder } = useAdminFeedbackViewModel()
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
