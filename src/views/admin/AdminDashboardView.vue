<script setup>
import AdminShell from '../../components/AdminShell.vue'
import { useAdminDashboardViewModel } from '../../viewmodels/views/admin/AdminDashboardViewModel.js'

const { overview, overviewError, loadOverview, stats } = useAdminDashboardViewModel()
</script>

<template>
  <AdminShell module="dashboard" title="管理工作台" desc="查看平台概览，进入对应队列处理待办。">
    <p v-if="overviewError" role="alert">读取失败：{{ overviewError }} <button class="mini-btn" @click="loadOverview">重试</button></p>
    <p v-else-if="!overview" role="status">正在加载概览…</p>
    <template v-else>
      <div class="page-stats">
        <div v-for="s in stats" :key="s.label" class="page-stat">
          <span>{{ s.label }}</span><strong>{{ s.value }}</strong><small>{{ s.note }}</small>
        </div>
      </div>
      <div class="page-actions">
        <button class="solid-btn" data-route="teacherTasks">审核待发布内容</button>
        <button class="outline-btn" data-route="adminReports">查看举报与申诉</button>
        <button class="outline-btn" data-route="adminFeedback">处理反馈</button>
        <button class="outline-btn" data-route="adminAudit">查看审计记录</button>
      </div>
    </template>
  </AdminShell>
</template>
