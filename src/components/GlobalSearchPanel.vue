<script setup>
import AppIcon from './AppIcon.vue'
import { useGlobalSearchPanelViewModel } from '../viewmodels/components/GlobalSearchPanelViewModel.js'

const { panel, search, inputRef, types, emptySuggestions, closePanel, submit, chooseType, deepSearch, applySuggestion, openResult, onCompositionStart, onCompositionEnd } = useGlobalSearchPanelViewModel()
</script>

<template>
  <Teleport to="body">
    <div v-if="panel.open" class="search-panel-backdrop" @click.self="closePanel">
      <div class="search-panel" role="dialog" aria-modal="true" aria-label="全站搜索">
        <form class="search-panel-form" @submit.prevent="submit">
          <span class="search-icon"><AppIcon name="i-search" class="icon-lg" /></span>
          <label class="sr-only" for="globalSearchPanelInput">搜索学习内容</label>
          <input
            id="globalSearchPanelInput"
            ref="inputRef"
            v-model="panel.q"
            type="search"
            placeholder="搜索课程、实验、笔记或项目案例（Ctrl + K）"
            autocomplete="off"
            enterkeyhint="search"
            aria-controls="globalSearchPanelResults"
            @compositionstart="onCompositionStart"
            @compositionend="onCompositionEnd"
            @keydown.enter="panel.composing && $event.preventDefault()"
          />
          <button class="solid-btn" type="submit">搜索</button>
          <button class="icon-btn" type="button" aria-label="关闭搜索面板" @click="closePanel">
            <AppIcon name="i-x" />
          </button>
        </form>

        <div class="search-panel-types" role="group" aria-label="按内容类型筛选">
          <button
            v-for="t in types"
            :key="t.value"
            type="button"
            class="filter-btn"
            :class="{ active: panel.type === t.value }"
            :aria-pressed="panel.type === t.value"
            @click="chooseType(t.value)"
          >
            {{ t.label }}
          </button>
        </div>

        <div id="globalSearchPanelResults" class="search-panel-results" aria-live="polite">
          <p v-if="!panel.q.trim()" class="search-panel-hint">输入关键词查看即时预览；按回车进入完整结果页。</p>
          <p v-else-if="search.error" role="alert">{{ search.error }}</p>
          <template v-else>
            <div v-if="search.warnings?.length" class="search-agent-warnings">
              <span v-for="(w, i) in search.warnings" :key="i">{{ w }}</span>
            </div>
            <div v-if="search.results.length" class="search-dropdown-list">
              <button
                v-for="(r, i) in search.results"
                :key="r.resourceId || i"
                class="search-dropdown-item"
                type="button"
                @click="openResult(r, $event)"
              >
                <span class="result-type">{{ r.typeLabel }}</span>
                <span class="search-dropdown-text">
                  <strong>{{ r.heading }}</strong>
                  <small>{{ r.desc.slice(0, 72) }}</small>
                  <span class="search-dropdown-meta">
                    <span v-for="t in r.tags.slice(0, 3)" :key="t" class="search-meta-tag">{{ t }}</span>
                    <span class="search-meta-item"><AppIcon name="i-users" />{{ r.author }}</span>
                    <span class="search-meta-item"><AppIcon name="i-clock" />{{ r.updatedAt }}</span>
                  </span>
                </span>
                <AppIcon name="i-arrow" />
              </button>
            </div>
            <div v-else-if="search.loading" role="status" class="search-panel-hint">正在检索…</div>
            <div v-else class="search-dropdown-empty">
              <AppIcon name="i-info" />
              <div class="search-empty-body">
                <strong>没有找到匹配的内容</strong>
                <p>当前权限范围内没有匹配条目，请尝试其他关键词。</p>
                <div class="search-empty-actions">
                  <button
                    v-for="s in emptySuggestions"
                    :key="s.text"
                    class="mini-btn"
                    type="button"
                    @click="applySuggestion(s)"
                  >
                    {{ s.text }}
                  </button>
                </div>
              </div>
            </div>
          </template>
        </div>

        <div class="search-panel-foot">
          <button type="button" class="text-link" :disabled="search.loading || !panel.q.trim()" @click="deepSearch">
            <AppIcon name="i-spark" />{{ search.deepLoading ? '深度搜索中…' : '深度搜索（模型理解意图）' }}
          </button>
          <span class="search-panel-tip">回车进入完整结果页，关闭后回到原栏目</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>
