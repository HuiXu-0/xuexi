<script setup>
import { onMounted, ref, computed, watch, watchEffect } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { forumGroupFilters, forumGroups, forumPostsSeed, forumRules } from '../data/pages.js'
import { demoStore, toggleJoin } from '../stores/demo.js'
import { showToast } from '../composables/useToast.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { apiFetch } from '../services/api.js'
import { forumBus, bumpForumData } from '../stores/forumBus.js'
import { registerCreateSchema } from '../stores/createBus.js'
import { mapForumGroup, mapForumPost, mergeByTitle } from '../services/resourceCard.js'

const groupFilter = ref('all')
const groupQuery = ref('')
const postQuery = ref('')

/** 静态小组 + 本地新建的小组 */
/** 小组与帖子都从后端读 —— 论坛表早前有数据、种子也导入了，却没有任何读接口。 */
const {
  items: backendGroups,
  error: groupListError,
  load: loadGroups,
} = useApiList('/api/forum/groups', { fallback: forumGroups })

const {
  items: backendPosts,
  error: postListError,
  load: loadPosts,
} = useApiList('/api/forum/posts', { fallback: forumPostsSeed })

onMounted(() => {
  loadGroups()
  loadPosts()
})

/**
 * 别的组件（创建小组、发帖、加入小组）改了数据 → 重新拉列表。
 *
 * 提交入口在全局的 `stores/createActions.js`，列表在这里 ——
 * 两边互相拿不到引用，所以用 `forumBus` 的版本号做信号。
 */
watch(
  () => forumBus.dataVersion,
  () => {
    loadGroups()
    loadPosts()
  }
)

const allGroups = computed(() => {
  const local = [
    ...demoStore.groups.map((g) => ({
      id: `local-${g.title}`,
      origin: g.origin || 'student',
      originLabel: g.origin === 'teacher' ? '教师创建' : '学生创建',
      originClass: g.origin === 'teacher' ? 'blue' : 'green',
      visibility: ({ public: '公开组', campus: '校内可见', members: '成员可见' })[g.visibility] || '范围待设置',
      demoLabel: '本地新建',
      title: g.title,
      desc: g.description,
      tags: [g.category || '学习交流'],
      metas: ['本地演示小组', '实际成员数据待接入'],
      detailItem: null,
      detailLabel: '查看详情',
      joinLabel: ({ open: '加入小组', apply: '申请加入', invite: '邀请加入' })[g.joinMode] || '查看小组',
      joinMode: g.joinMode === 'apply' ? '申请' : '',
      keywords: `${g.title} ${g.description} ${g.category || ''}`,
      isLocal: true,
    })),
  ]
  /**
   * 后端优先；后端不可达时退回静态示例数据。
   */
  if (groupListError.value) return [...local, ...forumGroups.map((g) => ({ ...g, isLocal: false }))]
  return mergeByTitle(
    backendGroups.value.map((g) => mapForumGroup(g)),
    local,
  )
})

const visibleGroups = computed(() => {
  const q = groupQuery.value.trim().toLowerCase()
  return allGroups.value.filter((g) => {
    const matchFilter = groupFilter.value === 'all' || g.origin === groupFilter.value
    const matchQuery = !q || `${g.title} ${g.desc} ${g.keywords}`.toLowerCase().includes(q)
    return matchFilter && matchQuery
  })
})

const allPosts = computed(() => {
  const local = [
    ...demoStore.posts.map((p) => ({
      id: `local-${p.title}`,
      icon: 'i-message',
      title: p.title,
      desc: p.content,
      group: ({ embedded: '嵌入式实践学习小组', programming: '编程基础共学小组', project: '项目实践交流' })[p.group] || '学习小组',
      kind: ({ question: '问题求助', discussion: '普通讨论', resource: '资源推荐', activity: '活动信息' })[p.kind] || '普通讨论',
      status: '新建',
      statusClass: 'amber',
      keywords: `${p.title} ${p.content}`,
      isLocal: true,
    })),
  ]
  /**
   * 后端优先；后端不可达时退回静态示例数据。
   */
  if (postListError.value) return [...local, ...forumPostsSeed]
  return mergeByTitle(
    backendPosts.value.map((p) => mapForumPost(p)),
    local,
  )
})

const visiblePosts = computed(() => {
  const q = postQuery.value.trim().toLowerCase()
  return allPosts.value.filter(
    (p) => !q || `${p.title} ${p.desc} ${p.group} ${p.kind} ${p.keywords}`.toLowerCase().includes(q)
  )
})

/**
 * 加入小组。
 *
 * 早前只是往 demoStore 里翻个标记 —— 刷新就没了，服务器上的成员数也没动。
 * 现在真的调后端，由后端按小组的加入方式分流：
 *   open    → 直接加入
 *   approve → 提交申请，等管理者审批
 *   invite  → 需要邀请码
 */
async function onJoin(group) {
  const groupId = group.groupId || ''
  /* 本地演示小组没有真实 id，只能记在本地 */
  if (!groupId) {
    const { joined, joinedLabel } = toggleJoin(group.title, group.joinMode)
    showToast(
      joined
        ? `已记录本地演示加入：${group.title}`
        : `已撤销本地演示加入状态：${group.title}`
    )
    void joinedLabel
    return
  }

  try {
    const res = await apiFetch(`/api/forum/groups/${groupId}/members`, {
      method: 'POST',
      body: { reason: '' },
    })
    bumpForumData()
    showToast(res.message || '已加入小组。')
  } catch (err) {
    showToast(`加入失败：${err?.message || '后端不可达'}`)
  }
}

/** 空状态的操作：清掉筛选与关键词，回到完整列表 */
function resetGroupFilter() {
  groupFilter.value = 'all'
  groupQuery.value = ''
  showToast('已清除筛选条件，显示全部学习小组。')
}

/**
 * 发帖表单的动态 schema ——「所属小组」的选项来自后端的真实小组列表。
 *
 * 早前这里写死了三个（嵌入式 / 编程基础 / 项目实践），于是新建的小组
 * 在表单里根本选不到。
 *
 * 注意：论坛页工具栏上的「发布讨论」按钮走的是 App.vue 的**全局委托**，
 * 不经过这里 —— 所以动态 schema 同时挂到 `forumBus.postSchema`，
 * 由全局委托取用（否则那条主路径还用着写死的选项）。
 */
function buildPostSchema() {
  const base = createSchemas.post
  const options = [
    ['', '不指定小组（站内讨论）'],
    ...allGroups.value.filter((g) => g.groupId).map((g) => [g.groupId, g.title]),
  ]
  return {
    ...base,
    fields: base.fields.map((f) => (f.name === 'group' ? { ...f, options } : f)),
  }
}

/* 小组列表变化 → 更新动态 schema */
watchEffect(() => {
  registerCreateSchema('post', buildPostSchema())
})

function openCreatePost(event) {
  openCreateForm('post', { post: buildPostSchema() }, event)
}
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
        <button class="outline-btn" data-create="post">发布讨论</button>
        <button class="solid-btn" data-create="group">创建学习小组</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-info" />
      <div>原型演示数据。真实平台中的公开、校内可见和成员可见内容必须经过权限校验；小组创建者不能因此获得全站管理权限。</div>
    </div>

    <!-- 后端不可达时退回静态示例数据 —— 必须说清楚，否则用户以为看到的是真实数据 -->
    <div v-if="groupListError || postListError" class="page-callout">
      <AppIcon name="i-info" />
      <div>
        当前展示的是<strong>内置示例内容</strong> —— 后端未连接，读取失败：{{ groupListError || postListError }}。
        启动本机后端后，本页会自动改为显示数据库中的真实内容。
      </div>
    </div>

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
          <span class="demo-label">{{ g.demoLabel }}</span>
        </div>
        <h3>{{ g.title }}</h3>
        <p>{{ g.desc }}</p>
        <div class="tag-row">
          <span v-for="t in g.tags" :key="t" class="tag">{{ t }}</span>
        </div>
        <div class="page-card-meta">
          <span v-for="m in g.metas" :key="m">{{ m }}</span>
        </div>
        <div class="page-card-footer">
          <button
            v-if="g.detailItem"
            class="open-card"
            :data-item="g.detailItem"
          >
            {{ g.detailLabel }}
          </button>
          <button v-else class="mini-btn" :data-page-item="g.title">{{ g.detailLabel }}</button>
          <button
            class="mini-btn primary"
            @click="onJoin(g)"
          >
            {{ demoStore.joinedGroups[g.title] ? (g.joinMode === '申请' ? '已提交申请' : '已加入') : g.joinLabel }}
          </button>
        </div>
      </article>

      <EmptyState
        v-if="!visibleGroups.length"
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
          <p>问题求助可标记待回答、讨论中或已解决；真实平台需要保存作者、更新时间和解决状态。</p>
        </div>
        <button class="text-link" data-create="post">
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
              <small>{{ p.group }} · {{ p.kind }} · 状态示例：{{ p.status }}</small>
            </div>
            <span class="page-badge" :class="p.statusClass">{{ p.status }}</span>
          </div>
          <EmptyState
            v-if="!visiblePosts.length"
            icon="i-message"
            message="没有找到匹配的讨论"
            hint="换个关键词，或发起一条新讨论。"
            action-text="发起新讨论"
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

