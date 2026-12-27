<script setup>
import AppIcon from '../../components/AppIcon.vue'
import { useTeacherViewModel } from '../../viewmodels/views/teacher/TeacherViewModel.js'

const { canReview, hasContentAdmin, myGroups, humanReviewTasks, publishedItems, openQuestions, groupsError, refreshWorkspace, stateStats, todoItems, stats, go, replyQuestion } = useTeacherViewModel()
</script>

<template>
  <section class="subpage">

    <p v-if="groupsError" role="alert">部分内容读取失败：{{ groupsError }} <button class="mini-btn" @click="refreshWorkspace">重试</button></p>
    <div class="page-heading">
      <div>
        <div class="page-kicker">TEACHER WORKSPACE</div>
        <h1>教师工作台</h1>
        <p>集中处理待办事项、近期小组动态与审核推荐状态。只展示你有权查看的内容。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-route="profile">返回个人中心</button>
        <button class="solid-btn" data-route="teacherGroups">管理我的小组</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>
        正式平台需要验证教师身份，并按课程、小组或明确授权限制管理范围。
        普通教师默认无权发布校级官方通知或管理全站账号；
        内容审核任务也需要单独授权才会出现在待办中。
      </div>
    </div>

    <div class="page-stats">
      <div v-for="s in stats" :key="s.label" class="page-stat">
        <span>{{ s.label }}</span>
        <strong>{{ s.value }}</strong>
        <small>{{ s.note }}</small>
      </div>
    </div>

    <!--
      §6.1.2 的核心：待处理事项。
      「避免教师进入后台后仍需要在多个页面寻找待办事项」——
      所以待办集中在这里，每条直接给操作入口。
    -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>待处理事项</h2>
            <p>按优先级与截止时间排序，处理结果会同步到对应模块。</p>
          </div>
          <span class="page-badge amber">{{ todoItems.length }} 项待办</span>
        </div>

        <div v-if="todoItems.length" class="todo-list">
          <div v-for="t in todoItems" :key="t.id" class="todo-item">
            <span class="page-list-icon"><AppIcon :name="t.kindIcon" /></span>
            <div class="page-list-content">
              <strong>{{ t.title }}</strong>
              <p>{{ t.detail }}</p>
              <div class="admin-item-meta">
                <span class="admin-item-chip">{{ t.kind }}</span>
                <span
                  class="admin-item-chip"
                  :class="t.priority === 'high' ? 'high' : t.priority === 'normal' ? 'medium' : 'green'"
                >
                  {{ t.priority === 'high' ? '高优先级' : t.priority === 'normal' ? '常规优先级' : '低优先级' }}
                </span>
                <span v-if="t.dueAt" class="admin-item-chip red">截止 {{ t.dueAt }}</span>
              </div>
            </div>
            <button
              class="mini-btn"
              @click="t.self ? replyQuestion(openQuestions.find((q) => t.id === `todo-q-${q.id}`)) : go(t.route)"
            >
              {{ t.action }}
            </button>
          </div>
        </div>

        <div v-else class="page-empty">
          当前没有待处理事项。新的推荐申请、审核任务与学生问题会出现在这里。
        </div>
      </div>
    </div>

    <!--
      下面几个区块一律通栏。
      之前「我管理的学习小组」与「近期发布」并排，左块 667px、右块 493px，
      和上下方的通栏面板（1180px）对不齐 —— 同一页里出现三种宽度。
      通栏后所有区块宽度一致，左右边缘对齐到同一条基准线。
    -->
    <div class="page-section">
      <!-- §6.1.2 我管理的学习小组 -->
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>我管理的学习小组</h2>
            <p>小组管理权限仅作用于对应小组。</p>
          </div>
          <button class="mini-btn" @click="go('teacherGroups')">全部小组</button>
        </div>

        <div v-for="g in myGroups" :key="g.id" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="g.icon" /></span>
          <div class="page-list-content">
            <strong>{{ g.title }}</strong>
            <p>{{ g.desc }}</p>
            <div class="admin-item-meta">
              <span class="admin-item-chip">成员 {{ g.members }} 人</span>
              <span class="admin-item-chip">频道 {{ g.channels.filter((c) => c.enabled).length }} 个</span>
              <span v-if="g.pending" class="admin-item-chip amber">
                待处理加入申请 {{ g.pending }}
              </span>
              <span class="admin-item-chip">更新于 {{ g.updatedAt }}</span>
            </div>
          </div>
          <span class="page-badge" :class="g.status === 'active' ? 'green' : 'gray'">
            {{ g.status === 'active' ? '进行中' : '已归档' }}
          </span>
        </div>
      </div>
    </div>

    <!-- §6.1.2 等待人工复核的内容（仅审核权限时显示） -->
    <div v-if="canReview" class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>等待人工复核</h2>
            <p>仅显示你被分配的审核事项。</p>
          </div>
          <button class="mini-btn" @click="go('teacherTasks')">审核队列</button>
        </div>
        <div v-for="t in humanReviewTasks" :key="t.id" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="t.typeIcon" /></span>
          <div class="page-list-content">
            <strong>{{ t.title }}</strong>
            <p>{{ t.reason }}</p>
            <small>{{ t.type }} · {{ t.riskLabel }}</small>
          </div>
          <span class="page-badge" :class="t.stateMeta?.tone">{{ t.stateMeta?.label }}</span>
        </div>
      </div>
    </div>

    <!-- §6.1.2 近期发布的推荐资源或公告 -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>近期发布</h2>
            <p>你发布的推荐资源与公告。</p>
          </div>
        </div>
        <div v-for="p in publishedItems" :key="p.id" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="p.kindIcon" /></span>
          <div class="page-list-content">
            <strong>{{ p.title }}</strong>
            <p>{{ p.desc }}</p>
            <small>{{ p.kind }} · {{ p.scope }} · {{ p.publishedAt }}</small>
          </div>
          <span class="page-badge" :class="p.stateMeta.tone">{{ p.stateMeta.label }}</span>
        </div>
      </div>
    </div>

    <!-- §6.1.2 需要回复的学生问题 / 反馈 -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>需要回复的学生问题</h2>
            <p>仅限有权限的范围。</p>
          </div>
        </div>
        <div v-for="q in openQuestions" :key="q.id" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="q.kindIcon" /></span>
          <div class="page-list-content">
            <strong>{{ q.title }}</strong>
            <p>{{ q.excerpt }}</p>
            <small>{{ q.from }} · {{ q.group }} · {{ q.askedAt }}</small>
          </div>
          <button class="mini-btn" @click="replyQuestion(q)">回复</button>
        </div>
        <div v-if="!openQuestions.length" class="page-empty">没有待回复的问题。</div>
      </div>
    </div>

    <!-- §6.1.2 相关内容状态统计 -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>内容状态统计</h2>
            <p>与你相关的内容当前所处的状态。</p>
          </div>
        </div>
        <div class="state-stat-grid">
          <div v-for="s in stateStats" :key="s.key" class="state-stat">
            <strong>{{ s.count }}</strong>
            <span>{{ s.meta.label }}</span>
            <small>{{ s.meta.desc }}</small>
          </div>
        </div>
      </div>
    </div>

    <!-- §6.5 首页内容管理入口（仅授权角色可见） -->
    <div v-if="hasContentAdmin" class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>校级首页内容管理</h2>
            <p>可查阅既有校级通知，发布及更正暂未开放。</p>
          </div>
          <button class="mini-btn" @click="go('teacherContent')">进入管理</button>
        </div>
      </div>
    </div>
  </section>
</template>
