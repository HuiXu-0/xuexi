<script setup>
import { useTeacherContentViewModel } from '../../viewmodels/views/teacher/TeacherContentViewModel.js'

const { allowed, loading, items, load, error } = useTeacherContentViewModel()
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">CAMPUS NOTICES</div>
        <h1>校级通知</h1>
        <p>仅供授权人员查阅已有校级通知。发布和更正暂未开放。</p>
      </div>
      <button class="outline-btn" data-route="teacher">返回工作台</button>
    </div>
    <div v-if="!allowed" class="page-callout">当前身份没有校级内容管理权限</div>
    <p v-else-if="loading" role="status">正在读取通知…</p>
    <p v-else-if="error" role="alert">{{ error }} <button class="mini-btn" @click="load">重试</button></p>
    <p v-else-if="!items.length">暂无校级通知。</p>
    <div v-else class="page-list">
      <article v-for="n in items" :key="n.id" class="page-list-row">
        <div class="page-list-content">
          <strong>{{ n.title }}</strong><p>{{ n.body }}</p><small>{{ n.publisherUnit }} · {{ n.publishedAt }}</small>
        </div>
      </article>
    </div>
  </section>
</template>
