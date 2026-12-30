<script setup>
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { useForumViewModel } from '../viewmodels/views/ForumViewModel.js'

const { localMode, discussionEnabled, viewMode, mineRelation, mineRelations, groupFilter, groupQuery, postQuery, myGroups, myGroupCounts, myGroupsLoading, myGroupsError, loadMine, groupListError, groupsLoading, loadGroups, postListError, postsLoading, loadPosts, visibleGroups, visiblePosts, activeGroup, activeNoticeId, activeNotices, noticesLoading, noticesError, activeRequests, requestsError, transferTarget, handlingId, isActiveOwner, transferCandidates, changing, pendingStatusLabel, selectGroup, closeGroupSpace, changeMembership, handleRequest, togglePause, transferOwner, resetGroupFilter, openCreatePost, activePost, postDetailLoading, postDetailError, replyBody, replying, resolving, openPost, closePost, submitReply, toggleResolved, forumGroupFilters, forumRules } = useForumViewModel()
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

    <div v-if="groupListError || postListError || myGroupsError" class="page-callout" role="alert">
      {{ myGroupsError || groupListError || postListError }}
      <button class="mini-btn" @click="loadGroups(); loadMine(); loadPosts()">重新加载</button>
    </div>
    <p v-if="groupsLoading || postsLoading" role="status">正在更新小组和讨论…</p>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <button class="page-filter-btn" :class="{ active: viewMode === 'mine' }" @click="viewMode = 'mine'">我的小组</button>
        <button class="page-filter-btn" :class="{ active: viewMode === 'discover' }" @click="viewMode = 'discover'">发现小组</button>
      </div>
      <div v-if="viewMode === 'discover'" class="page-toolbar-right">
        <input
          v-model="groupQuery"
          class="page-input"
          placeholder="搜索小组或学习方向…"
          aria-label="搜索学习小组"
        />
      </div>
    </div>

    <!-- 我的小组：按本人关系独立查询，不受发现列表排名影响 -->
    <template v-if="viewMode === 'mine'">
      <div class="page-section-head">
        <div>
          <h2>我的小组</h2>
          <p>按本人关系查看：已加入的小组、正在等待处理的申请、我负责管理的小组。</p>
        </div>
        <span class="page-badge">同组可在不同筛选出现</span>
      </div>

      <div class="page-toolbar">
        <div class="page-toolbar-left">
          <button
            v-for="r in mineRelations"
            :key="r.value"
            class="page-filter-btn"
            :class="{ active: mineRelation === r.value }"
            @click="mineRelation = r.value"
          >
            {{ r.label }}（{{ myGroupCounts[r.value] }}）
          </button>
        </div>
      </div>

      <p v-if="myGroupsLoading" role="status">正在加载我的小组…</p>
      <EmptyState
        v-if="!myGroupsLoading && !myGroupsError && !myGroups.length"
        icon="i-users"
        message="这里还没有小组"
        hint="可以到「发现小组」加入，或创建一个新的学习小组。"
      />

      <div v-else class="page-card-grid">
        <article v-for="g in myGroups" :key="'mine-' + g.id" class="page-content-card">
          <div class="page-card-meta">
            <span class="page-badge" :class="g.originClass">{{ g.originLabel }}</span>
            <span class="page-badge">{{ g.visibility }}</span>
            <span v-if="mineRelation === 'managing'" class="page-badge amber">我管理</span>
            <span v-if="g.applicationsPaused" class="page-badge">已暂停接收申请</span>
          </div>
          <h3>{{ g.title }}</h3>
          <p>{{ g.desc }}</p>
          <div class="tag-row">
            <span v-for="t in g.tags" :key="t" class="tag">{{ t }}</span>
          </div>
          <div class="page-card-meta">
            <span>成员 {{ g.memberCount }} 人</span>
            <span v-if="g.canManage && g.pendingCount">待处理申请 {{ g.pendingCount }} 条</span>
          </div>
          <div v-if="g.membership === 'pending'" class="page-callout">
            <AppIcon name="i-clock" />
            <div>申请进度：{{ pendingStatusLabel(g) }}</div>
          </div>
          <div class="page-card-footer">
            <button class="open-card" @click.stop="selectGroup(g)">进入小组</button>
            <template v-if="g.membership === 'joined'">
              <span class="page-badge green">{{ g.myRole === 'owner' ? '负责人' : g.myRole === 'co_manager' ? '共同管理员' : '已加入' }}</span>
              <button v-if="g.canLeave" class="mini-btn" :disabled="changing" @click="changeMembership(g, true)">退出小组</button>
            </template>
          </div>
        </article>
      </div>
    </template>

    <!-- 发现小组 -->
    <template v-else>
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
            <button class="open-card" @click.stop="selectGroup(g)">查看详情</button>
            <template v-if="g.membership === 'joined'">
              <span class="page-badge green">已加入</span>
              <button v-if="g.canLeave" class="mini-btn" :disabled="changing" @click="changeMembership(g, true)">退出小组</button>
            </template>
            <template v-else-if="g.membership === 'pending'">
              <span class="page-badge">{{ pendingStatusLabel(g) }}</span>
            </template>
            <span v-else-if="g.applicationsPaused" class="page-badge">已暂停接收申请</span>
            <button v-else-if="g.canJoin" class="mini-btn primary" :disabled="changing" @click="changeMembership(g)">{{ g.joinLabel }}</button>
            <span v-else class="page-badge">请联系管理者</span>
          </div>
        </article>

        <EmptyState
          v-if="!groupsLoading && !groupListError && !visibleGroups.length"
          icon="i-users"
          message="没有找到匹配的学习小组"
          hint="可尝试更短的关键词、切换到「全部」筛选，或回到「我的小组」查看已加入的小组。"
          action-text="清除筛选条件"
          @action="resetGroupFilter"
        />
      </div>
    </template>

    <!-- 小组空间：公告、组规、本人关系与本组审批 -->
    <div v-if="activeGroup" id="groupSpace" class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>{{ activeGroup.title }}</h2>
            <p>{{ activeGroup.desc }}</p>
          </div>
          <div class="page-heading-actions">
            <span class="page-badge" :class="activeGroup.originClass">{{ activeGroup.originLabel }}</span>
            <span class="page-badge">{{ activeGroup.visibility }}</span>
            <button class="mini-btn" @click="closeGroupSpace">收起</button>
          </div>
        </div>

        <div v-if="activeGroup.goal" class="group-goal">
          <strong>学习目标</strong>
          {{ activeGroup.goal }}
        </div>

        <div class="page-card-meta mt-12">
          <span>成员 {{ activeGroup.memberCount }} 人</span>
          <span v-if="activeGroup.myRole === 'owner'">我的身份：负责人</span>
          <span v-else-if="activeGroup.myRole === 'co_manager'">我的身份：共同管理员</span>
          <span v-else-if="activeGroup.membership === 'joined'">我的身份：成员</span>
        </div>

        <div v-if="activeGroup.membership === 'joined'" class="page-actions mt-12">
          <span class="page-badge green">已加入</span>
          <button v-if="activeGroup.canLeave" class="mini-btn" :disabled="changing" @click="changeMembership(activeGroup, true)">退出小组</button>
        </div>
        <div v-else-if="activeGroup.membership === 'pending'" class="page-callout mt-12">
          <AppIcon name="i-clock" />
          <div>申请进度：{{ pendingStatusLabel(activeGroup) }}。审批通过后会收到站内通知。</div>
        </div>
        <div v-else class="page-actions mt-12">
          <button v-if="activeGroup.canJoin" class="mini-btn primary" :disabled="changing" @click="changeMembership(activeGroup)">{{ activeGroup.joinLabel }}</button>
          <span v-if="activeGroup.applicationsPaused" class="page-badge">已暂停接收申请</span>
          <span v-else-if="!activeGroup.canJoin" class="page-badge">暂不支持自助加入</span>
        </div>

        <div v-if="activeGroup.rules.length" class="mt-18">
          <h3>组规</h3>
          <ul class="rules-list">
            <li v-for="(rule, index) in activeGroup.rules" :key="index">{{ rule }}</li>
          </ul>
        </div>
      </div>

      <div class="page-panel mt-18">
        <div class="page-section-head">
          <div>
            <h2>小组公告</h2>
            <p>只有本组成员可以看到公告内容；退组后历史通知也不会再展示受限内容。</p>
          </div>
        </div>
        <p v-if="noticesLoading" role="status">正在读取公告…</p>
        <div v-if="noticesError" class="page-callout" role="alert">{{ noticesError }}</div>
        <p v-else-if="!noticesLoading && !activeNotices.length">这个小组还没有发布公告。</p>
        <div
          v-for="n in activeNotices"
          :id="'notice-' + n.id"
          :key="n.id"
          class="page-list-row"
          :class="{ 'notice-focus': n.id === activeNoticeId }"
        >
          <span class="page-list-icon"><AppIcon name="i-bell" /></span>
          <div class="page-list-content">
            <strong>{{ n.title }}</strong>
            <p>{{ n.body || '暂无正文' }}</p>
            <small>{{ n.pinned ? '置顶 · ' : '' }}{{ n.published_at ? n.published_at.slice(0, 10) : '' }}</small>
          </div>
        </div>
      </div>

      <div v-if="activeGroup.canManage" class="page-panel mt-18">
        <div class="page-section-head">
          <div>
            <h2>成员加入申请</h2>
            <p>由本组负责人处理（学生组长无需教师代办）；审批通过后对方成为成员并收到通知。</p>
          </div>
          <button class="mini-btn" :disabled="changing" @click="togglePause(activeGroup)">
            {{ activeGroup.applicationsPaused ? '恢复接收新申请' : '暂停接收新申请' }}
          </button>
        </div>
        <p v-if="activeGroup.applicationsPaused">已暂停接收新的加入申请，存量申请仍可处理。</p>
        <div v-if="requestsError" class="page-callout" role="alert">{{ requestsError }}</div>
        <p v-else-if="!activeRequests.length">当前没有加入申请。</p>
        <div v-for="r in activeRequests" :key="r.id" class="page-list-row">
          <div class="page-list-content">
            <strong>{{ r.applicant }}</strong>
            <p>{{ r.reason || '未填写申请说明' }}</p>
            <small>{{ r.appliedAt || '' }} · {{ r.status === 'pending' ? '等待处理' : r.status === 'approved' ? '已通过' : '已拒绝' }}</small>
          </div>
          <template v-if="r.status === 'pending'">
            <button class="mini-btn primary" :disabled="handlingId === r.id" @click="handleRequest(r, true)">批准</button>
            <button class="mini-btn" :disabled="handlingId === r.id" @click="handleRequest(r, false)">拒绝</button>
          </template>
        </div>

        <div v-if="isActiveOwner" class="mt-18">
          <h3>移交负责人</h3>
          <p>退出或不再负责前，请把负责人移交给组内其他成员，避免待处理申请无人审批。</p>
          <div class="page-actions">
            <select v-model="transferTarget" class="page-select" aria-label="选择接手负责人的成员">
              <option value="">选择成员</option>
              <option v-for="m in transferCandidates" :key="m.user_id" :value="m.user_id">{{ m.display_name }}</option>
            </select>
            <button class="mini-btn" :disabled="!transferTarget || changing" @click="transferOwner(activeGroup)">移交负责人</button>
          </div>
        </div>
      </div>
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

      <div v-if="postDetailLoading" role="status">正在读取讨论…</div>
      <p v-if="postDetailError" class="page-callout" role="alert">{{ postDetailError }} <button class="mini-btn" @click="closePost">返回讨论列表</button></p>
      <div v-if="activePost" class="page-panel mb-18" aria-live="polite">
        <div class="page-section-head">
          <div>
            <h2>{{ activePost.title }}</h2>
            <p>
              {{ activePost.author_name || '作者未公开' }} · {{ activePost.group_name || '站内讨论' }} ·
              {{ (activePost.created_at || '').slice(0, 10) }} · 版本 v{{ activePost.version || 1 }}
            </p>
          </div>
          <div class="page-actions">
            <span v-if="activePost.resolved" class="page-badge green">已解决</span>
            <button class="mini-btn" type="button" @click="closePost">关闭讨论</button>
          </div>
        </div>
        <p class="forum-post-body">{{ activePost.body }}</p>
        <div class="page-actions">
          <button
            v-if="activePost.can_resolve && discussionEnabled"
            class="outline-btn"
            type="button"
            :disabled="resolving"
            @click="toggleResolved"
          >
            {{ activePost.resolved ? '还原为未解决' : '标记为已解决' }}
          </button>
        </div>

        <h3 class="mt-12">回复（{{ (activePost.replies || []).length }}）</h3>
        <p v-if="!(activePost.replies || []).length" class="text-soft-12">还没有回复。</p>
        <div v-for="r in activePost.replies || []" :key="r.post_id" class="page-list-row">
          <div class="page-list-content">
            <strong>{{ r.author_name || '作者未公开' }}</strong>
            <p>{{ r.body }}</p>
            <small>{{ (r.created_at || '').slice(0, 16).replace('T', ' ') }}</small>
          </div>
        </div>
        <template v-if="discussionEnabled">
          <div class="form-row mt-12">
            <label for="forumReplyBody">回复这条讨论</label>
            <textarea id="forumReplyBody" v-model="replyBody" rows="3" maxlength="20000" placeholder="写下你的回复…" />
          </div>
          <button class="solid-btn" type="button" :disabled="replying" @click="submitReply">
            {{ replying ? '发送中…' : '发布回复' }}
          </button>
        </template>
        <p v-else class="text-soft-12 mt-12">回复与解决标记在试点审核流程验收前保持关闭；你仍可阅读已发布的讨论。</p>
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
              <small>{{ p.group }} · {{ p.kind }} · 状态：{{ p.status }} · {{ p.author }}</small>
            </div>
            <button class="mini-btn" type="button" @click="openPost(p)">查看讨论</button>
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
