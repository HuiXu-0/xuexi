<script setup>
import { onMounted, computed, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import { apiFetch } from '../../services/api.js'
const overview = ref(null)
const overviewError = ref('')

async function loadOverview() {
  overviewError.value = ''
  try {
    overview.value = await apiFetch('/api/admin/overview')
  } catch (err) {
    overviewError.value = err?.message || '概览加载失败'
  }
}

onMounted(loadOverview)

const stats = computed(() => {
  const o = overview.value
  if (!o) return []
  return [
    {
      label: '待处理事项',
      value:
        (o.moderation?.pending || 0) +
        (o.moderation?.open_reports || 0) +
        (o.moderation?.open_appeals || 0) +
        (o.moderation?.open_feedback || 0),
      note: '待审案件、举报、申诉和未结反馈',
    },
    {
      label: '已发布内容',
      value: o.resources?.published || 0,
      note: `草稿 ${o.resources?.draft || 0} 条`,
    },
    {
      label: '平台用户',
      value: o.users?.total || 0,
      note: `受限 ${o.users?.restricted || 0} 人 · 停用 ${o.users?.disabled || 0} 人`,
    },
  ]
})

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
