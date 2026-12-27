<script setup>
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { useForumViewModel } from '../viewmodels/views/ForumViewModel.js'

const { localMode, groupFilter, groupQuery, postQuery, groupListError, groupsLoading, loadGroups, postListError, postsLoading, loadPosts, visibleGroups, visiblePosts, changing, showGroup, changeMembership, resetGroupFilter, openCreatePost, forumGroupFilters, forumRules } = useForumViewModel()
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">LEARN TOGETHER</div>
        <h1>学习论坛</h1>
        <p>
          围绕技术方向、课程、竞赛和项目实践开展持续交流。小组权限只作用于对应小组，有价值的问题与答案可以逐步沉淀为可检索知识。
        </p>
      </div>
      <div class="page-heading-actions">
        <button v-if="localMode" class="outline-btn" data-create="post">发布讨论</button>
        <button class="solid-btn" data-create="group">创建学习小组</button>
      </div>
    </div>

    <div v-if="groupListError || postListError" class="page-callout" role="alert">
      {{ groupListError || postListError }}
      <button class="mini-btn" @click="loadGroups(); loadPosts()">重新加载</button>
    </div>
    <p v-if="groupsLoading || postsLoading" role="status">正在更新小组和讨论…</p>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <button
          v-for="f in forumGroupFilters"
          :key="f.value"
          class="page-filter-btn"
          :class="{ active: groupFilter === f.value }"
          @click="groupFilter = f.value"
        >
          {{ f.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <input
          v-model="groupQuery"
          class="page-input"
          placeholder="搜索小组或学习方向…"
          aria-label="搜索学习小组"
        />
      </div>
    </div>

    <div class="page-section-head">
      <div>
        <h2>发现学习小组</h2>
        <p>按兴趣、技术方向或学习目标寻找同行者。</p>
      </div>
      <span class="page-badge">加入方式与可见范围由小组设置</span>
    </div>

    <div class="page-card-grid">
      <article v-for="g in visibleGroups" :key="g.id" class="page-content-card">
        <div class="page-card-meta">
          <span class="page-badge" :class="g.originClass">{{ g.originLabel }}</span>
          <span class="page-badge">{{ g.visibility }}</span>
        </div>
        <h3>{{ g.title }}</h3>
        <p>{{ g.desc }}</p>
        <div class="tag-row">
          <span v-for="t in g.tags" :key="t" class="tag">{{ t }}</span>
        </div>
        <div class="page-card-meta">
          <span v-for="m in g.metas" :key="m">{{ m }}</span>
        </div>
        <div v-for="n in g.notices" :key="n.id" class="page-callout">
          <div><strong>{{ n.title }}</strong><p>{{ n.body }}</p></div>
        </div>
        <div class="page-card-footer">
          <button class="open-card" @click.stop="showGroup(g, $event)">{{ g.detailLabel }}</button>
          <template v-if="g.membership === 'joined'">
            <span class="page-badge green">已加入</span>
            <button v-if="g.canLeave" class="mini-btn" :disabled="changing" @click="changeMembership(g, true)">退出小组</button>
          </template>
          <span v-else-if="g.membership === 'pending'" class="page-badge">等待审批</span>
          <button v-else-if="g.canJoin" class="mini-btn primary" :disabled="changing" @click="changeMembership(g)">{{ g.joinLabel }}</button>
          <span v-else class="page-badge">请联系管理者</span>
        </div>
      </article>

      <EmptyState
        v-if="!groupsLoading && !groupListError && !visibleGroups.length"
        icon="i-users"
        message="没有找到匹配的学习小组"
        hint="可尝试更短的关键词、切换到「全部」筛选，或在正式平台提交资源建议。"
        action-text="清除筛选条件"
        @action="resetGroupFilter"
      />
    </div>

    <div class="page-section">
      <div class="page-section-head">
        <div>
          <h2>近期讨论</h2>
          <p>浏览你有权阅读的讨论。</p>
        </div>
        <button v-if="localMode" class="text-link" data-create="post">
          发起新讨论 <AppIcon name="i-arrow" />
        </button>
      </div>

      <div class="page-layout-two">
        <div class="page-list">
          <input
            v-model="postQuery"
            class="page-input mb-12"
            placeholder="搜索讨论标题或小组…"
            aria-label="搜索近期讨论"
          />
          <div v-for="p in visiblePosts" :key="p.id" class="page-list-row">
            <span class="page-list-icon"><AppIcon :name="p.icon" /></span>
            <div class="page-list-content">
              <strong>{{ p.title }}</strong>
              <p>{{ p.desc }}</p>
              <small>{{ p.group }} · {{ p.kind }} · 状态：{{ p.status }}</small>
            </div>
            <span class="page-badge" :class="p.statusClass">{{ p.status }}</span>
          </div>
          <EmptyState
            v-if="!postsLoading && !postListError && !visiblePosts.length"
            icon="i-message"
            message="没有找到匹配的讨论"
            hint="请尝试其他关键词。"
            :action-text="localMode ? '发起新讨论' : ''"
            @action="openCreatePost"
          />
        </div>

        <aside class="page-panel">
          <div class="page-section-head">
            <div>
              <h2>小组规则</h2>
              <p>帮助交流保持清晰和可复用。</p>
            </div>
          </div>
          <ul class="rules-list">
            <li v-for="r in forumRules" :key="r">{{ r }}</li>
          </ul>
          <div class="page-callout">
            <AppIcon name="i-shield" />
            <div>自动审核只能辅助识别风险，争议或高影响处理需由有权限的人员决定。</div>
          </div>
        </aside>
      </div>
    </div>
  </section>
</template>

