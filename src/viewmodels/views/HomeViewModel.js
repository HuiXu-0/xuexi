/**
 * Home 的 ViewModel —— View: src/views/HomeView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, watch, onMounted, onBeforeUnmount } from "vue"
import { useRouter, useRoute } from "vue-router"
import { discoverFilters, heroSuggestions } from '../../models/data/content.js'
import { coverForResource } from '../../models/data/covers.js'
import { useSearch, runSearch, clearSearch } from '../../composables/useSearch.js'
import { submitGlobalSearch, globalSearchPanel } from '../../composables/useGlobalSearch.js'
import { showToast } from '../../composables/useToast.js'
import { readResource } from '../shared/resourceActions.js'
import { authStore } from '../../models/stores/auth.js'
import { apiFetch } from '../../models/services/api.js'
import { featureStore } from '../../models/stores/features.js'
import { useSavedResources } from '../../composables/useSavedResources.js'

export function useHomeViewModel() {
  const router = useRouter()
  const search = useSearch()

  const query = ref('')
  const discoverFilter = ref('all')
  const route = useRoute()
  const { saved, busy, error: savedError, refresh } = useSavedResources()

  /** 无结果时的调整建议 */
  const emptySuggestions = computed(() => search.suggestions || [])

  // 首页默认按最近更新显示学习笔记：直接按 resource_type 请求 6 条（不先取混合 60 条再过滤）；
  // 切换「全部内容 / 案例 / 资源导航」时按对应类型重新请求
  const discoverItems = ref([])
  const loading = ref(false)
  const error = ref('')
  let discoverRevision = 0
  const discoverTypeParam = { note: 'platform_note', case: 'project_case', resource: 'external_resource' }
  async function load() {
    const request = ++discoverRevision
    loading.value = true
    error.value = ''
    try {
      const params = new URLSearchParams({ scope: 'published', limit: '6' })
      const rtype = discoverTypeParam[discoverFilter.value]
      if (rtype) params.set('resource_type', rtype)
      const data = await apiFetch('/api/resources?' + params.toString())
      if (request !== discoverRevision) return
      discoverItems.value = Array.isArray(data?.items) ? data.items : []
    } catch (err) {
      if (request !== discoverRevision) return
      error.value = err?.message || '内容加载失败'
      discoverItems.value = []
    } finally {
      if (request === discoverRevision) loading.value = false
    }
  }
  watch(discoverFilter, load)
  onMounted(() => {
    load()
    refresh()
    if (route.hash === '#globalSearch') document.getElementById('globalSearch')?.focus()
  })
  onBeforeUnmount(() => {
    if (previewTimer) clearTimeout(previewTimer)
    clearSearch()
  })

  /* ── 搜索框即时预览（输入中防抖；组字期间不触发；提交才进入完整结果视图）── */
  const composing = ref(false)
  let previewTimer = null
  watch(query, () => {
    if (previewTimer) clearTimeout(previewTimer)
    const term = query.value.trim()
    if (!term) {
      clearSearch()
      return
    }
    previewTimer = setTimeout(() => {
      previewTimer = null
      if (composing.value) return
      runSearch(term)
    }, 350)
  })
  function onCompositionStart() {
    composing.value = true
    globalSearchPanel.composing = true
  }
  function onCompositionEnd(event) {
    composing.value = false
    globalSearchPanel.composing = false
    if (event?.target) query.value = event.target.value
  }

  /* 最近阅读 / 继续阅读（批次 5）：有本人阅读记录后才出现；不虚构进度 */
  const readingItems = ref([])
  async function loadReading() {
    if (!authStore.loggedIn || featureStore.reading_history === false) {
      readingItems.value = []
      return
    }
    try {
      const data = await apiFetch('/api/reading-history?limit=3', { timeout: 4000 })
      readingItems.value = Array.isArray(data?.items) ? data.items : []
    } catch (_) {
      readingItems.value = []
    }
  }
  watch(() => authStore.loggedIn, loadReading)
  watch(() => featureStore.reading_history, loadReading)
  onMounted(loadReading)

  const types = { platform_note: 'note', project_case: 'case', external_resource: 'resource' }
  const icons = { note: 'i-file', case: 'i-circuit', resource: 'i-lightbulb' }
  const filteredDiscover = computed(() => discoverItems.value
    .filter(item => types[item.resource_type] && (discoverFilter.value === 'all' || types[item.resource_type] === discoverFilter.value))
    .slice(0, 6).map(item => {
      const kind = types[item.resource_type]
      const author = item.author_name || item.source_note || item.author_id || '作者未公开'
      const cover = coverForResource(item, kind)
      return {
        id: item.resource_id, title: item.title, desc: item.summary,
        tags: item.tags || [], coverClass: `${cover.templateClass}${cover.uploaded ? ' cover-uploaded' : ''}`,
        coverIcon: icons[kind],
        coverLabel: discoverFilters.find(f => f.value === kind)?.label,
        coverImage: cover.image,
        coverFallback: cover.fallbackImage,
        coverTitle: cover.title,
        authorName: author, authorAvatar: author.slice(0, 1),
      }
    }))

  /** 上传封面加载失败（或内置图失效）时回退到内置模板图，避免空白 */
  function onCoverError(event, item) {
    const img = event?.target
    if (!img || img.dataset.fallback === '1') return
    img.dataset.fallback = '1'
    img.src = item.coverFallback
  }

  async function submitSearch(options = {}) {
    const q = query.value.trim()
    if (!q) {
      showToast('先输入关键词或描述你的学习目标。')
      document.getElementById('globalSearch')?.focus()
      return
    }
    /*
     * 默认：提交完整搜索 → 进入同一路由下的结果视图（search=1&q=&type=&page=1）。
     * 深度搜索：在预览浮层里用模型理解意图，进行中保留普通结果并说明降级。
     */
    if (options.deep) {
      showToast('正在用模型理解你的需求，可能需要十几秒…')
      await runSearch(q, { deep: true })
      return
    }
    clearSearch()
    submitGlobalSearch(router, route, { q, type: 'all' })
  }

  /** 深度搜索：模型参与意图理解 */
  function deepSearch() {
    submitSearch({ deep: true })
  }

  function applySuggestion(q) {
    query.value = q
    clearSearch()
    submitGlobalSearch(router, route, { q: String(q).trim(), type: 'all' })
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
    clearSearch()
    await readResource(result.resourceId, ev)
  }

  function discoverAll() {
    discoverFilter.value = 'all'
    document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' })
  }

  return {
    search,
    query,
    discoverFilter,
    saved,
    busy,
    savedError,
    refresh,
    emptySuggestions,
    loading,
    error,
    load,
    types,
    icons,
    filteredDiscover,
    submitSearch,
    deepSearch,
    applySuggestion,
    collapseSearch,
    openResult,
    discoverAll,
    discoverFilters,
    heroSuggestions,
    readResource,
    onCoverError,
    authStore,
    composing,
    onCompositionStart,
    onCompositionEnd,
    readingItems,
    loadReading,
  }
}
