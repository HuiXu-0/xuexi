<script setup>
import { useTeacherReviewsViewModel } from '../../viewmodels/views/teacher/TeacherReviewsViewModel.js'

const { items, loading, error, load, states } = useTeacherReviewsViewModel()
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">CASE RECOMMENDATION</div>
        <h1>学生案例推荐</h1>
        <p>查看我发起的推荐及作者授权进度。新推荐暂未开放。</p>
      </div>
      <button class="outline-btn" :disabled="loading" @click="load">刷新记录</button>
    </div>
    <p v-if="loading" role="status">正在读取推荐记录…</p>
    <p v-else-if="error" role="alert">读取失败：{{ error }}</p>
    <p v-else-if="!items.length" class="page-callout">暂无推荐记录。</p>
    <div v-else class="page-list">
      <article v-for="item in items" :key="item.id" class="page-list-row">
        <div class="page-list-content">
          <strong>{{ item.caseTitle || item.caseId }}</strong>
          <p>{{ item.note }}</p>
          <small>{{ item.studentName }} · {{ item.updatedAt }}</small>
        </div>
        <span class="page-badge">{{ states[item.state] || item.state }}</span>
      </article>
    </div>
  </section>
</template>
