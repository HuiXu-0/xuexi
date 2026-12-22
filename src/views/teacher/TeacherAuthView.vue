<script setup>
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../../components/AppIcon.vue'
import { recommendStates, caseSections, sectionStates } from '../../stores/caseAuth.js'
import { useApiList } from '../../composables/useApiList.js'

/**
 * 授权确认状态（设计书 §4.2 教师端导航第 4 项）。
 *
 * §6.3.3 原文：「平台应保存学生对具体展示范围的确认记录。」
 * §6.3.4：「学生授权范围是最终公开范围的上限。」
 *
 * 所以这里展示的是**学生侧的确认记录**，教师只能查看，
 * 不能代替学生确认或扩大范围 —— 也没有任何可以点的处置按钮。
 *
 * 之前它是「学生案例推荐」页面底部的一个区块，但导航里却是独立的
 * 一级子项，两者指向同一个路由，导致下拉菜单里两项同时高亮。
 * 现拆成独立路由。
 */

const router = useRouter()

/** 学生对展示范围的确认记录 */
/**
 * 案例展示范围的确认记录：后端优先。
 *
 * §6.3.3「平台应保存学生对具体展示范围的确认记录」——
 * 这些记录必须来自服务器，不能只活在某个人的浏览器内存里。
 */
const authApi = useApiList('/api/teacher/authorizations')
const authRecords = computed(() => authApi.items.value.map(r => ({ ...r, title: r.caseTitle || r.caseId })))

/** 后端不可达的提示 */
const authError = computed(() => authApi.error.value)

onMounted(() => authApi.load())

/** 待学生确认的（教师视角下最需要关注的状态） */
const pendingCount = computed(
  () => authRecords.value.filter((r) => r.state === 'pending').length
)

/** 确认范围（§5.6.5 分项公开） */
const sectionLabels = Object.fromEntries(caseSections.map(s => [s.key, s.label]))
</script>

<template>
  <section class="subpage">

    <p v-if="authError" role="alert">读取失败：{{ authError }} <button class="mini-btn" @click="authApi.load">重试</button></p>
    <div class="page-heading">
      <div>
        <div class="page-kicker">AUTHORIZATION RECORD</div>
        <h1>授权确认状态</h1>
        <p>学生对具体展示范围的确认记录。教师只能查看，不能代替学生确认或扩大授权范围。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" @click="router.push({ name: 'teacherReviews' })">返回案例推荐</button>
        <button class="outline-btn" @click="router.push({ name: 'teacher' })">返回工作台</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>
        <strong>学生授权范围是最终公开范围的上限。</strong>
        教师推荐的展示范围不能超出学生已确认的范围；未获完整授权前，
        原理文档、源代码、联系方式与成员名单不会默认公开。
      </div>
    </div>

    <div class="page-stats">
      <div class="page-stat">
        <span>确认记录</span>
        <strong>{{ authRecords.length }}</strong>
        <small>当前可查阅的记录</small>
      </div>
      <div class="page-stat">
        <span>待学生确认</span>
        <strong>{{ pendingCount }}</strong>
        <small>等待学生逐项确认展示范围</small>
      </div>
      <div class="page-stat">
        <span>已确认</span>
        <strong>{{ authRecords.filter(a => ['accepted', 'modified'].includes(a.state)).length }}</strong>
        <small>可进入平台审核环节</small>
      </div>
    </div>

    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>确认记录</h2>
            <p>每条记录保留学生确认的范围与时间。</p>
          </div>
        </div>

        <div v-for="a in authRecords" :key="a.id" class="review-card">
          <div class="review-head">
            <span class="page-list-icon"><AppIcon name="i-shield" /></span>
            <div class="page-list-content">
              <strong>{{ a.title || a.caseId }}</strong>
              <p>{{ a.caseId }} · 更新于 {{ a.updatedAt }}</p>
            </div>
            <span class="page-badge" :class="recommendStates[a.state]?.tone || 'gray'">
              {{ recommendStates[a.state]?.label || a.state }}
            </span>
          </div>

          <!-- 学生逐项确认的范围 -->
          <div v-if="a.sections && Object.keys(a.sections).length" class="auth-flow">
            <div v-for="(v, k) in a.sections" :key="k" class="auth-section">
              <div class="auth-section-text">
                <strong>{{ sectionLabels[k] || k }}</strong>
                <small>{{ sectionStates[v]?.label || '待确认' }}</small>
              </div>
            </div>
          </div>
          <p v-else class="auth-case-note">学生尚未逐项确认展示范围。</p>

          <p v-if="a.note" class="auth-case-note">备注：{{ a.note }}</p>

        </div>

        <div v-if="!authError && !authApi.loading.value && !authRecords.length" class="page-empty">
          还没有授权确认记录。学生在案例页确认展示范围后，记录会出现在这里。
        </div>
      </div>
    </div>
  </section>
</template>
