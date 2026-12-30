<script setup>
import EmptyState from '../components/EmptyState.vue'
import { useNotesViewModel } from '../viewmodels/views/NotesViewModel.js'

const { category, query, savedResourceIds, savedBusy, savedReady, toggle, listError, listLoading, loadList, hasMore, loadMore, visible, resetFilter, openCreateNote, noteFilters, authStore, readResource, openNewEditor, featureStore } = useNotesViewModel()
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">NOTES &amp; KNOWLEDGE</div>
        <h1>学习笔记</h1>
        <p>
          查看收藏、继续写草稿，或在公开笔记中寻找答案。
        </p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-route="resources">浏览外部资源</button>
        <button v-if="featureStore.long_form_editor" class="solid-btn" type="button" @click="openNewEditor">写一篇长文</button>
        <button v-else class="solid-btn" data-create="note">发布学习笔记</button>
        <RouterLink v-if="authStore.loggedIn" class="outline-btn" :to="{ name: 'profile', query: { tab: 'works' } }">我的作品</RouterLink>
      </div>
    </div>

    <h2 id="library" tabindex="-1">浏览笔记</h2>
    <p v-if="authStore.loggedIn" class="page-section-sub">我的收藏与作品已合并到「个人中心」对应分区；这里只浏览公开笔记。</p>
    <div v-if="listError" class="page-callout" role="alert">
      笔记加载失败：{{ listError }} <button class="mini-btn" @click="hasMore ? loadMore() : loadList()">重试</button>
    </div>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <button
          v-for="f in noteFilters"
          :key="f.value"
          class="page-filter-btn"
          :class="{ active: category === f.value }"
          :aria-pressed="category === f.value"
          @click="category = f.value"
        >
          {{ f.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <input
          v-model="query"
          class="page-input"
          placeholder="搜索笔记标题或标签…"
          aria-label="搜索学习笔记"
        />
      </div>
    </div>

    <p v-if="listLoading" role="status">正在读取笔记…</p>
    <p v-if="!listLoading && hasMore && !visible.length" role="status">已加载的笔记中没有匹配项，可继续加载或调整筛选。</p>
    <div class="page-card-grid">
      <article v-for="n in visible" :key="n.id" class="page-content-card">
        <div class="page-card-meta">
          <span
            v-for="(b, i) in n.badges"
            :key="i"
            class="page-badge"
            :class="b[0] || ''"
          >{{ b[1] }}</span>

        </div>
        <h3>{{ n.title }}</h3>
        <p>{{ n.desc }}</p>
        <div class="tag-row">
          <span v-for="t in n.tags" :key="t" class="tag">{{ t }}</span>
        </div>
        <div class="page-card-meta">
          <span v-for="m in n.metas" :key="m">{{ m }}</span>
        </div>
        <div class="page-card-footer">
          <button class="open-card" @click="readResource(n.resourceId, $event)">阅读详情</button>
          <button v-if="authStore.loggedIn" class="mini-btn" :disabled="savedBusy || !savedReady" @click="toggle(n.resourceId)">
            {{ savedResourceIds.has(n.resourceId) ? '已收藏' : '收藏' }}
          </button>
        </div>

      </article>

      <EmptyState
        v-if="!listError && !listLoading && !hasMore && !visible.length"
        icon="i-book"
        message="没有找到匹配的学习笔记"
        hint="可尝试更短的关键词、切换到「全部」分类，或发布一篇你自己的笔记。"
        action-text="清除筛选条件"
        @action="resetFilter"
      >
        <button class="mini-btn" @click="openCreateNote">发布学习笔记</button>
      </EmptyState>
    </div>
    <button v-if="hasMore" class="outline-btn mt-12" :disabled="listLoading" @click="loadMore">加载更多公开笔记</button>
  </section>
</template>

