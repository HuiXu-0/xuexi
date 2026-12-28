/**
 * Home 的 ViewModel —— View: src/views/HomeView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, onMounted, onBeforeUnmount } from "vue"
import { useRouter, useRoute } from "vue-router"
import { discoverFilters, heroSuggestions } from '../../models/data/content.js'
import { coverForResource } from '../../models/data/covers.js'
import { useApiList } from '../../composables/useApiList.js'
import { useSearch, runSearch, clearSearch } from '../../composables/useSearch.js'
import { showToast } from '../../composables/useToast.js'
import { readResource } from '../shared/resourceActions.js'
import { authStore } from '../../models/stores/auth.js'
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
  }
}
