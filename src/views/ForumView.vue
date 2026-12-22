<script setup>
const localMode = import.meta.env.DEV
import { onMounted, ref, computed, watch, watchEffect } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { forumGroupFilters, forumRules } from '../data/pages.js'
import { showToast } from '../composables/useToast.js'
import { openCustomDetail, openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { useApiList } from '../composables/useApiList.js'
import { apiFetch } from '../services/api.js'
import { forumBus } from '../stores/forumBus.js'
import { registerCreateSchema } from '../stores/createBus.js'
import { mapForumGroup, mapForumPost } from '../services/resourceCard.js'

const groupFilter = ref('all')
const groupQuery = ref('')
const postQuery = ref('')

/** 小组与帖子都从后端读 —— 论坛表早前有数据、种子也导入了，却没有任何读接口。 */
const {
  items: backendGroups,
  error: groupListError, loading: groupsLoading,
  load: loadGroups,
} = useApiList('/api/forum/groups')

const {
  items: backendPosts,
  error: postListError, loading: postsLoading,
  load: loadPosts,
} = useApiList('/api/forum/posts')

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

const allGroups = computed(() => backendGroups.value.map(mapForumGroup))

const visibleGroups = computed(() => {
  const q = groupQuery.value.trim().toLowerCase()
  return allGroups.value.filter((g) => {
    const matchFilter = groupFilter.value === 'all' || g.origin === groupFilter.value
    const matchQuery = !q || `${g.title} ${g.desc} ${g.keywords}`.toLowerCase().includes(q)
    return matchFilter && matchQuery
  })
})

const allPosts = computed(() => backendPosts.value.map(mapForumPost))

const visiblePosts = computed(() => {
  const q = postQuery.value.trim().toLowerCase()
  return allPosts.value.filter(
    (p) => !q || `${p.title} ${p.desc} ${p.group} ${p.kind} ${p.keywords}`.toLowerCase().includes(q)
  )
})

const changing = ref(false)
function showGroup(group, event) {
  openCustomDetail({
    title: group.title, subtitle: `${group.originLabel} · ${group.visibility}`,
    body: group.desc,
    fields: group.rules.map((rule, i) => [`组规 ${i + 1}`, rule]),
    note: group.notices.map(n => `${n.title}：${n.body}`).join('\n'),
  }, event)
}
async function changeMembership(group, leave = false) {
  if (changing.value || (leave && !window.confirm(`确定退出「${group.title}」吗？`))) return
  changing.value = true
  try {
    const path = `/api/forum/groups/${encodeURIComponent(group.groupId)}/members`
    const res = await apiFetch(leave ? `${path}/me` : path,
      leave ? { method: 'DELETE' } : { method: 'POST', body: { reason: '' } })
    showToast(res.message || (leave ? '已退出小组' : '已提交'))
  } catch (err) {
    showToast(err?.message || '操作未确认，请刷新后查看')
  } finally {
    await Promise.all([loadGroups(), loadPosts()])
    changing.value = false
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

