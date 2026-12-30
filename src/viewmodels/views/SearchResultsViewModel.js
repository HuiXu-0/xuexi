/**
 * SearchResults 的 ViewModel —— View: src/views/SearchResultsView.vue
 *
 * 完整搜索结果视图：不建 /search 路由，复用当前路由的 `search=1&q=&type=&page=1`。
 * 面板只做即时预览；这里展示全部结果、类型筛选与分页，可切换深度搜索。
 */
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { agentRequest } from '../../models/services/api.js'
import { AGENT_STATUS } from '../../models/services/agentContract.js'
import { mapEnvelopeItems, uiTypeToBackend } from '../../composables/useSearch.js'
import {
  SEARCH_TYPES,
  updateSearchResultsQuery,
  closeSearchResults,
  openGlobalSearch,
} from '../../composables/useGlobalSearch.js'
import { readResource } from '../shared/resourceActions.js'

const PAGE_SIZE = 10

export function useSearchResultsViewModel() {
  const route = useRoute()
  const router = useRouter()

  const items = ref([])
  const loading = ref(false)
  const deepLoading = ref(false)
  const error = ref('')
  const warnings = ref([])
  const agentStatus = ref('')
  const source = ref('idle')
  const deepUsed = ref(false)
  let revision = 0

  const q = computed(() => (typeof route.query.q === 'string' ? route.query.q.trim() : ''))
  const type = computed(() =>
    SEARCH_TYPES.some((t) => t.value === route.query.type) ? route.query.type : 'all'
  )
  const page = computed(() => {
    const n = Number.parseInt(String(route.query.page || '1'), 10)
    return Number.isFinite(n) && n >= 1 ? n : 1
  })
  const pageCount = computed(() => Math.max(1, Math.ceil(items.value.length / PAGE_SIZE)))
  const currentPage = computed(() => Math.min(page.value, pageCount.value))
  const pagedItems = computed(() =>
    items.value.slice((currentPage.value - 1) * PAGE_SIZE, currentPage.value * PAGE_SIZE)
  )

  async function fetchResults({ deep = false } = {}) {
    const term = q.value
    if (!term) {
      items.value = []
      error.value = ''
      warnings.value = []
      source.value = 'idle'
      return
    }
    const request = ++revision
    const keep = deep && items.value.length > 0
    if (deep) deepLoading.value = true
    loading.value = !keep
    error.value = ''
    if (!keep) warnings.value = []
    try {
      const types = type.value === 'all' ? [] : [uiTypeToBackend[type.value]].filter(Boolean)
      const envelope = await agentRequest('search', {
        query: term,
        limit: 100,
        mode: deep ? 'llm' : 'fast',
        resource_types: types,
      })
      if (request !== revision) return
      items.value = mapEnvelopeItems(envelope)
      warnings.value = envelope?.warnings || []
      agentStatus.value = envelope?.status || ''
      source.value = 'remote'
      deepUsed.value = deep
    } catch (err) {
      if (request !== revision) return
      if (keep) {
        warnings.value = [...warnings.value, `深度搜索暂不可用，已保留普通结果（${err?.message || '请求失败'}）。`]
        agentStatus.value = AGENT_STATUS.SAFE_FALLBACK
      } else {
        source.value = 'error'
        agentStatus.value = AGENT_STATUS.SAFE_FALLBACK
        error.value = err?.message || '搜索暂时不可用，请稍后重试。'
        items.value = []
      }
    } finally {
      if (request === revision) {
        loading.value = false
        deepLoading.value = false
      }
    }
  }

  watch(
    () => [q.value, type.value],
    () => { deepUsed.value = false; fetchResults() },
    { immediate: true },
  )

  function setType(value) {
    if (type.value === value) return
    updateSearchResultsQuery(router, route, { type: value, page: '1' })
  }

  function goPage(next) {
    const target = Math.min(Math.max(1, next), pageCount.value)
    if (target === currentPage.value) return
    updateSearchResultsQuery(router, route, { page: String(target) })
  }

  function deepSearch() {
    if (!q.value || loading.value || deepLoading.value) return
    fetchResults({ deep: true })
  }

  function close() {
    closeSearchResults(router, route)
  }

  function openPanel() {
    openGlobalSearch()
  }

  function openResult(item, event) {
    if (!item?.resourceId) {
      router.push({ name: item.route || 'home' })
      return
    }
    readResource(item.resourceId, event)
  }

  return {
    q,
    type,
    page,
    currentPage,
    pageCount,
    pagedItems,
    total: computed(() => items.value.length),
    items,
    loading,
    deepLoading,
    error,
    warnings,
    agentStatus,
    source,
    deepUsed,
    types: SEARCH_TYPES,
    setType,
    goPage,
    deepSearch,
    close,
    openPanel,
    openResult,
    retry: () => fetchResults(),
  }
}
