<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import HeroCanvas from '../components/HeroCanvas.vue'
import { discoverFilters, heroSuggestions } from '../data/content.js'
import { useApiList } from '../composables/useApiList.js'
import { useSearch, runSearch, clearSearch } from '../composables/useSearch.js'
import { showToast } from '../composables/useToast.js'
import { readResource } from '../services/resourceActions.js'
import { authStore } from '../stores/auth.js'
import { useSavedResources } from '../composables/useSavedResources.js'

const router = useRouter()
const search = useSearch()

const query = ref('')
const discoverFilter = ref('all')
const route = useRoute()
const { saved, busy, error: savedError, refresh } = useSavedResources()

/** 无结果时的调整建议 */
const emptySuggestions = computed(() => search.suggestions || [])

const { items, loading, error, load } = useApiList('/api/resources?scope=published', { limit: 60 })
onMounted(() => {
  load()
  refresh()
  if (route.hash === '#globalSearch') document.getElementById('globalSearch')?.focus()
})
onBeforeUnmount(clearSearch)

const types = { platform_note: 'note', project_case: 'case', external_resource: 'resource' }
const icons = { note: 'i-file', case: 'i-circuit', resource: 'i-lightbulb' }
const filteredDiscover = computed(() => items.value
  .filter(item => types[item.resource_type] && (discoverFilter.value === 'all' || types[item.resource_type] === discoverFilter.value))
  .slice(0, 6).map(item => {
    const kind = types[item.resource_type]
    const author = item.source_note || item.author_id || '来源待补充'
    return {
      id: item.resource_id, title: item.title, desc: item.summary,
      tags: item.tags || [], coverClass: `cover-${kind}`, coverIcon: icons[kind],
      coverLabel: discoverFilters.find(f => f.value === kind)?.label,
      authorName: author, authorAvatar: author.slice(0, 1),
    }
  }))

async function submitSearch(options = {}) {
  const q = query.value.trim()
  if (!q) {
    showToast('先输入关键词或描述你的学习目标。')
    document.getElementById('globalSearch')?.focus()
    return
  }
  /*
   * 搜索走真实后端（设计书 §16.2）。
   * 默认 fast 模式：规则解析意图，瞬时返回。
   * 深度搜索才让模型参与理解意图（慢一些，但更准）。
   */
  const deep = !!options.deep
  if (deep) showToast('正在用模型理解你的需求，可能需要十几秒…')
  await runSearch(q, { deep })
}

/** 深度搜索：模型参与意图理解 */
function deepSearch() {
  submitSearch({ deep: true })
}

function applySuggestion(q) {
  query.value = q
  submitSearch()
}

function collapseSearch() {
  clearSearch()
  document.getElementById('globalSearch')?.focus()
}

async function openResult(result, ev) {
  if (!result?.resourceId) {
    router.push({ name: result.route })
    return
  }
  await readResource(result.resourceId, ev)
}

function discoverAll() {
  discoverFilter.value = 'all'
  document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' })
}
</script>

<template>
  <div>
    <section class="hero" aria-labelledby="heroTitle">
      <HeroCanvas />
      <span class="dot-orbit d1" aria-hidden="true"></span>
      <span class="dot-orbit d2" aria-hidden="true"></span>
      <span class="dot-orbit d3" aria-hidden="true"></span>
      <span class="dot-orbit d4" aria-hidden="true"></span>

      <div class="hero-grid" :class="{ searching: search.active }">
        <div class="hero-copy">
          <div class="eyebrow"><span class="eyebrow-line"></span> LEARNING LIBRARY</div>
          <h1 id="heroTitle">今天想学<span class="highlight">什么？</span></h1>
          <p class="hero-desc">
            查找课程笔记、实验资料和项目案例。收藏后，换设备也能接着读。
          </p>

          <div @keydown.esc.prevent="collapseSearch">
            <form class="search-shell" @submit.prevent="submitSearch">
              <div class="search-icon">
                <AppIcon name="i-search" class="icon-lg" />
              </div>
              <label class="sr-only" for="globalSearch">搜索学习内容</label>
              <input
                id="globalSearch"
                v-model="query"
                type="search"
                placeholder="搜索笔记、资源或案例"
                autocomplete="off"
                aria-controls="searchResults"
                enterkeyhint="search"
              />
              <button class="search-btn" type="submit">
                搜索 <AppIcon name="i-arrow" />
              </button>
            </form>

            <!-- 搜索结果浮层：直接在输入框下方展开，不再把结果推到 Hero 之外的下一个区块 -->
            <div v-show="search.active" id="searchResults" class="search-dropdown" aria-live="polite">
              <div class="search-dropdown-head">
                <strong>{{ search.title }}</strong>
                <span v-if="!search.error && !search.loading">{{ search.count }} 条平台匹配</span>
              </div>

              <div v-if="search.error" class="search-agent-bar" role="alert">{{ search.error }}</div>
              <!-- 后端的降级/提示说明，如实展示，不隐藏 -->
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
                    <!-- 设计书 §13.2：结果需展示标签、作者/来源、更新时间与可见范围 -->
                    <span class="search-dropdown-meta">
                      <span v-for="t in r.tags" :key="t" class="search-meta-tag">{{ t }}</span>
                      <span class="search-meta-item"><AppIcon name="i-users" />{{ r.author }}</span>
                      <span class="search-meta-item"><AppIcon name="i-clock" />{{ r.updatedAt }}</span>
                      <span class="search-meta-scope">{{ r.scopeLabel }}</span>
                    </span>
                  </span>
                  <AppIcon name="i-arrow" />
                </button>
              </div>

              <!-- 设计书 §8.2.4：无结果时给调整建议，不编造结果 -->
              <button v-else-if="search.error" class="mini-btn" @click="submitSearch()">重新搜索</button>
              <div v-else-if="!search.loading" class="search-dropdown-empty">
                <AppIcon name="i-info" />
                <div class="search-empty-body">
                  <strong>没有找到匹配的内容</strong>
                  <p>当前权限范围内没有匹配条目，请尝试其他关键词。</p>
                  <div class="search-empty-actions">
                    <button
                      v-for="s in emptySuggestions"
                      :key="s.text"
                      class="mini-btn"
                      @click="applySuggestion(s.query)"
                    >
                      {{ s.text }}
                    </button>
                  </div>
                </div>
              </div>
              <div class="search-agent-actions">
                <button type="button" class="text-link" :disabled="search.loading || !query.trim()" @click="deepSearch"><AppIcon name="i-spark" />深度搜索</button>
                <button class="text-link" type="button" @click="collapseSearch">收起结果</button>
              </div>
            </div>
          </div>

          <div v-if="!search.active" class="suggestions">
            <span>试试：</span>
            <button
              v-for="s in heroSuggestions"
              :key="s.query"
              type="button"
              @click="applySuggestion(s.query)"
            >
              {{ s.query }}
            </button>
            <button type="button" data-route="planner">制定学习计划</button>
          </div>

        </div>

        <aside v-if="authStore.loggedIn" class="continue-panel" aria-labelledby="continueTitle">
          <div class="continue-heading">
            <h2 id="continueTitle"><AppIcon name="i-bookmark" />继续学习</h2>
            <RouterLink class="text-link" :to="{ name: 'notes', hash: '#saved' }">我的收藏 <AppIcon name="i-arrow" /></RouterLink>
          </div>
          <p v-if="savedError" role="alert">{{ savedError }} <button class="mini-btn" @click="refresh">重试</button></p>
          <p v-else-if="busy && !saved.length" role="status">正在读取收藏…</p>
          <template v-else-if="saved.length">
            <button v-for="item in saved.slice(0, 3)" :key="item.resource_id" class="continue-row" @click="readResource(item.resource_id, $event)">
              <AppIcon :name="icons[types[item.resource_type]] || 'i-book'" />
              <span>{{ item.title }}</span><AppIcon name="i-arrow" />
            </button>
          </template>
          <template v-else>
            <p>还没有收藏。打开一份资料，点击「收藏」，这里就能找到它。</p>
            <div class="page-actions">
              <RouterLink class="outline-btn" to="/notes#library">浏览笔记</RouterLink>
              <RouterLink class="outline-btn" to="/resources">找学习资源</RouterLink>
            </div>
          </template>
        </aside>
      </div>
    </section>

    <!-- 学习发现 -->
    <section class="section" id="discover">
      <div class="section-head">
        <div class="section-title-wrap">
          <div class="section-kicker">LEARN &amp; MAKE PROGRESS</div>
          <h2>最近更新</h2>
          <div class="section-sub">从他人的笔记、真实实践案例和整理过的外部资源中，找到下一步。</div>
        </div>
        <button v-if="discoverFilter !== 'all'" class="text-link" @click="discoverAll">
          全部分类 <AppIcon name="i-arrow" />
        </button>
      </div>

      <div class="discover-toolbar" role="group" aria-label="筛选学习发现内容">
        <button
          v-for="f in discoverFilters"
          :key="f.value"
          class="filter-btn"
          :class="{ active: discoverFilter === f.value }"
          :aria-pressed="discoverFilter === f.value"
          @click="discoverFilter = f.value"
        >
          {{ f.label }}
        </button>
      </div>

      <div class="discover-grid">
        <article v-for="d in filteredDiscover" :key="d.id" class="discover-card">
          <div class="cover" :class="d.coverClass">
            <AppIcon :name="d.coverIcon" />
            <span class="cover-label">{{ d.coverLabel }}</span>
            <div class="cover-illustration"></div>
          </div>
          <div class="discover-body">
            <h3>{{ d.title }}</h3>
            <p class="card-desc">{{ d.desc }}</p>
            <div class="tag-row">
              <span v-for="t in d.tags" :key="t" class="tag">{{ t }}</span>
            </div>
            <div class="discover-footer">
              <div class="author">
                <span class="author-avatar">{{ d.authorAvatar }}</span>
                <span>{{ d.authorName }}</span>
              </div>
              <button class="open-card" @click="readResource(d.id, $event)">
                查看详情 <AppIcon name="i-arrow" />
              </button>
            </div>
          </div>
        </article>

        <p v-if="loading" role="status">正在读取学习资料…</p>
        <p v-else-if="error" role="alert">{{ error }} <button class="mini-btn" @click="load">重试</button></p>
        <div v-else-if="!filteredDiscover.length" class="no-results">
          暂时没有可查看的资料。
        </div>
      </div>
    </section>

    <!-- 学习小组动态 -->
    <section class="section" id="groups">
      <div class="section-head">
        <div class="section-title-wrap"><h2>学习小组</h2><div class="section-sub">查看加入进度、组规和最新公告。</div></div>
        <button class="text-link" data-route="forum">进入学习论坛 <AppIcon name="i-arrow" /></button>
      </div>
    </section>

    <section class="feedback-band">
      <div class="feedback-copy">
        <div class="feedback-symbol">
          <AppIcon name="i-message" class="icon-lg" />
        </div>
        <div>
          <h3>让平台更贴近真实的学习需求</h3>
          <p>遇到问题，或有值得尝试的新功能？可以通过反馈入口告诉平台维护者。</p>
        </div>
      </div>
      <div class="feedback-actions">
        <button class="outline-btn" data-create="feedbackBug">提交 Bug 反馈</button>
        <button class="solid-btn" data-create="feedbackSuggest">
          提出功能建议 <AppIcon name="i-arrow" />
        </button>
      </div>
    </section>
  </div>
</template>
