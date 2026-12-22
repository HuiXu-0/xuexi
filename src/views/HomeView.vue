<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import HeroCanvas from '../components/HeroCanvas.vue'
import { discoverFilters, heroSuggestions } from '../data/content.js'
import { useApiList } from '../composables/useApiList.js'
import { useSearch, runSearch, clearSearch } from '../composables/useSearch.js'
import { showToast } from '../composables/useToast.js'
import { readResource } from '../services/resourceActions.js'
import { AGENT_KEYS, agentRuntime } from '../services/agentRuntime.js'

const router = useRouter()
const search = useSearch()

const query = ref('')
const discoverFilter = ref('all')
const searchWrapRef = ref(null)

/** 搜索 Agent 的调用状态（供结果浮层显示） */
const agentState = computed(() => agentRuntime[AGENT_KEYS.search])

/** 无结果时的调整建议 */
const emptySuggestions = computed(() => search.suggestions || [])

const { items, loading, error, load } = useApiList('/api/resources?scope=published', { limit: 60 })
onMounted(() => {
  load()
  document.addEventListener('click', onOutsideSearch)
})
onBeforeUnmount(() => {
  clearSearch()
  document.removeEventListener('click', onOutsideSearch)
})

/** 点击搜索区域之外时收起结果浮层 */
function onOutsideSearch(e) {
  if (!search.active) return
  if (searchWrapRef.value && !searchWrapRef.value.contains(e.target)) {
    clearSearch()
    query.value = ''
  }
}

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

function clearOnEscape(e) {
  if (e.key === 'Escape') {
    query.value = ''
    clearSearch()
  }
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

      <div class="hero-grid">
        <div class="hero-copy">
          <div class="eyebrow"><span class="eyebrow-line"></span> FIND YOUR NEXT STEP</div>
          <h1 id="heroTitle">让学习有方向，<br /><span class="highlight">让成果被看见。</span></h1>
          <p class="hero-desc">
            从一份笔记、一个项目案例或一次学习交流开始。连接课程与实践经验，发现适合自己的学习资源和同行者。
          </p>

          <div ref="searchWrapRef">
            <form class="search-shell" @submit.prevent="submitSearch">
              <div class="search-icon">
                <AppIcon name="i-search" class="icon-lg" />
              </div>
              <label class="sr-only" for="globalSearch">搜索学习内容</label>
              <input
                id="globalSearch"
                v-model="query"
                type="search"
                placeholder="搜索笔记、项目案例、竞赛或学习方向…"
                autocomplete="off"
                @keydown="clearOnEscape"
              />
              <button class="search-btn" type="submit">
                开始探索 <AppIcon name="i-arrow" />
              </button>
            </form>

            <!-- 搜索结果浮层：直接在输入框下方展开，不再把结果推到 Hero 之外的下一个区块 -->
            <div v-if="search.active" class="search-dropdown" aria-live="polite">
              <div class="search-dropdown-head">
                <strong>{{ search.title }}</strong>
                <span v-if="!search.error && !search.loading">{{ search.count }} 条平台匹配</span>
              </div>

              <!--
                Agent 承载区：设计书 §8.2 规定搜索结果由「全局搜索与发现 Agent」
                负责组织。现在接的是真实后端，这里如实显示当前结果来自哪一边。
              -->
              <div class="search-agent-bar" :class="agentState.status">
                <AppIcon :name="search.loading ? 'i-clock' : 'i-spark'" />
                <span v-if="search.loading">正在检索平台内容…</span>
                <span v-else-if="search.source === 'remote'">
                  结果来自平台真实条目（按内容类型组织）
                </span>
                <span v-else>{{ search.error }}</span>
              </div>

              <!-- 深度搜索：让模型参与意图理解（更准，但要等模型） -->
              <div class="search-agent-actions">
                <button
                  class="search-deep-btn"
                  type="button"
                  :disabled="search.loading || !query.trim()"
                  @click="deepSearch"
                >
                  <AppIcon name="i-spark" />
                  深度搜索（让模型理解需求）
                </button>
                <span v-if="search.agentStatus" class="search-agent-status">
                  状态：{{ search.agentStatus }}
                </span>
              </div>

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
            </div>
          </div>

          <div class="suggestions">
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

        <div class="hero-art" aria-hidden="true">
          <div class="orbit"></div>
          <div class="orbit-inner"></div>
          <div class="hub"><svg><use href="#i-grid" /></svg></div>
          <div class="float-node node-a">
            <span class="node-icon"><AppIcon name="i-book" /></span>
            <span>学习资源<small>笔记 · 教程 · 导航</small></span>
          </div>
          <div class="float-node node-b">
            <span class="node-icon"><AppIcon name="i-trophy" /></span>
            <span>竞赛实践<small>信息 · 案例 · 经验</small></span>
          </div>
          <div class="float-node node-c">
            <span class="node-icon"><AppIcon name="i-users" /></span>
            <span>学习交流<small>小组 · 讨论 · 答疑</small></span>
          </div>
          <div class="float-node node-d">
            <span class="node-icon"><AppIcon name="i-spark" /></span>
            <span>个人成长<small>方向 · 规划 · 展示</small></span>
          </div>
        </div>
      </div>
    </section>

    <!-- 学习发现 -->
    <section class="section" id="discover">
      <div class="section-head">
        <div class="section-title-wrap">
          <div class="section-kicker">LEARN &amp; MAKE PROGRESS</div>
          <h2>学习发现</h2>
          <div class="section-sub">从他人的笔记、真实实践案例和整理过的外部资源中，找到下一步。</div>
        </div>
        <button class="text-link" @click="discoverAll">
          探索全部内容 <AppIcon name="i-arrow" />
        </button>
      </div>

      <div class="discover-toolbar" role="group" aria-label="筛选学习发现内容">
        <button
          v-for="f in discoverFilters"
          :key="f.value"
          class="filter-btn"
          :class="{ active: discoverFilter === f.value }"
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
