<script setup>
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { useSearchResultsViewModel } from '../viewmodels/views/SearchResultsViewModel.js'

const { q, type, currentPage, pageCount, pagedItems, total, loading, deepLoading, error, warnings, deepUsed, types, setType, goPage, deepSearch, close, openPanel, openResult, retry } = useSearchResultsViewModel()
</script>

<template>
  <section class="subpage search-results-page">
    <div class="page-heading">
      <div>
        <div class="page-kicker">SEARCH RESULTS</div>
        <h1>搜索结果</h1>
        <p v-if="q">“{{ q }}” 在当前账号权限范围内的匹配内容，共 {{ total }} 条。</p>
        <p v-else>还没有输入关键词。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" type="button" @click="openPanel"><AppIcon name="i-search" /> 修改搜索</button>
        <button class="solid-btn" type="button" @click="close">关闭结果，返回原栏目</button>
      </div>
    </div>

    <div class="page-toolbar">
      <div class="page-toolbar-left" role="group" aria-label="按内容类型筛选">
        <button
          v-for="t in types"
          :key="t.value"
          type="button"
          class="filter-btn"
          :class="{ active: type === t.value }"
          :aria-pressed="type === t.value"
          @click="setType(t.value)"
        >
          {{ t.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <button class="text-link" type="button" :disabled="loading || deepLoading || !q" @click="deepSearch">
          <AppIcon name="i-spark" />{{ deepLoading ? '深度搜索中…' : deepUsed ? '已使用深度搜索 · 再试一次' : '深度搜索（模型理解意图）' }}
        </button>
      </div>
    </div>

    <div v-if="warnings.length" class="page-callout" role="status">
      <AppIcon name="i-info" />
      <div>
        <span v-for="(w, i) in warnings" :key="i">{{ w }}</span>
      </div>
    </div>

    <p v-if="loading" role="status">正在检索…</p>
    <div v-else-if="error" class="page-callout" role="alert">
      搜索失败：{{ error }} <button class="mini-btn" type="button" @click="retry">重试</button>
    </div>
    <template v-else-if="pagedItems.length">
      <div class="page-list">
        <button
          v-for="(r, i) in pagedItems"
          :key="r.resourceId || i"
          class="page-list-row search-result-row"
          type="button"
          @click="openResult(r, $event)"
        >
          <span class="result-type">{{ r.typeLabel }}</span>
          <span class="page-list-content">
            <strong>{{ r.heading }}</strong>
            <p>{{ r.desc || '暂无摘要。' }}</p>
            <span class="search-dropdown-meta">
              <span v-for="t in r.tags.slice(0, 4)" :key="t" class="search-meta-tag">{{ t }}</span>
              <span class="search-meta-item"><AppIcon name="i-users" />{{ r.author }}</span>
              <span class="search-meta-item"><AppIcon name="i-clock" />{{ r.updatedAt }}</span>
              <span class="search-meta-scope">{{ r.scopeLabel }}</span>
            </span>
          </span>
          <AppIcon name="i-arrow" />
        </button>
      </div>

      <nav v-if="pageCount > 1" class="search-pagination" aria-label="搜索结果分页">
        <button class="outline-btn" type="button" :disabled="currentPage <= 1" @click="goPage(currentPage - 1)">上一页</button>
        <span>第 {{ currentPage }} / {{ pageCount }} 页</span>
        <button class="outline-btn" type="button" :disabled="currentPage >= pageCount" @click="goPage(currentPage + 1)">下一页</button>
      </nav>
    </template>
    <EmptyState
      v-else
      icon="i-search"
      :message="q ? '没有找到匹配的内容' : '还没有输入关键词'"
      :hint="q ? '可以尝试放宽关键词、切换内容类型，或使用深度搜索。' : '点击「修改搜索」输入关键词。'"
      action-text="修改搜索"
      @action="openPanel"
    />
  </section>
</template>
