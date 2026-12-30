/**
 * 栏目统一的服务端筛选列表（批次 4）。
 *
 * 早前资源导航 / 优秀案例 / 竞赛页都是「先取一批（最多 100 条）再在浏览器里过滤」——
 * 结果超过一页就搜不到，筛选也随刷新丢失。这里统一改成服务端查询：
 * `GET /api/resources?resource_type=…&scope=published&q=&category=&offset=&limit=`，
 * 返回 { rawItems, total, loading, error, hasMore, loadList, loadMore }。
 *
 * 批次 4 末尾补充：
 * - 除 q/category 外可带竞赛属性（edition/stage/certainty），同样走服务端筛选；
 * - 加载更多时记录已加载条数与滚动位置；返回栏目时从内存缓存恢复已加载数据与位置
 *   （过期请求由 revision 拦截，不会覆盖新关键词的结果）。
 *
 * `filters` 是 getter（返回 { q, category, ... }），变化时自动重新查询（关键词防抖 250ms）。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { apiFetch } from '../models/services/api.js'

const SCROLL_CACHE_TTL = 5 * 60 * 1000
const listCache = new Map()

function cacheKeyOf(f) {
  const path = typeof window !== 'undefined' ? window.location.pathname : ''
  return [
    path,
    (f.q || '').trim(),
    f.category || 'all',
    f.edition || 'all',
    f.stage || 'all',
    f.certainty || 'all',
  ].join('|')
}

export function useServerResourceList({ resourceType, filters, limit = 24 }) {
  const rawItems = ref([])
  const total = ref(0)
  const offset = ref(0)
  const loading = ref(false)
  const error = ref('')
  let revision = 0
  let restoredKey = ''
  const hasMore = computed(() => offset.value < total.value)

  function currentFilters() {
    return filters() || {}
  }

  function buildParams(append) {
    const f = currentFilters()
    const p = new URLSearchParams()
    p.set('resource_type', resourceType)
    p.set('scope', 'published')
    const term = (f.q || '').trim()
    if (term) p.set('q', term)
    if (f.category && f.category !== 'all') p.set('category', f.category)
    if (f.edition && f.edition !== 'all') p.set('edition', f.edition)
    if (f.stage && f.stage !== 'all') p.set('stage', f.stage)
    if (f.certainty && f.certainty !== 'all') p.set('certainty', f.certainty)
    p.set('sort', term ? 'relevance' : 'updated')
    p.set('limit', String(limit))
    if (append) p.set('offset', String(offset.value))
    return p
  }

  function saveCache() {
    const key = cacheKeyOf(currentFilters())
    listCache.set(key, {
      items: rawItems.value,
      offset: offset.value,
      total: total.value,
      scrollY: typeof window !== 'undefined' ? window.scrollY : 0,
      ts: Date.now(),
    })
  }

  function restoreFromCache() {
    const key = cacheKeyOf(currentFilters())
    if (restoredKey === key) return false
    const entry = listCache.get(key)
    if (!entry || Date.now() - entry.ts > SCROLL_CACHE_TTL) return false
    restoredKey = key
    rawItems.value = entry.items
    offset.value = entry.offset
    total.value = entry.total
    loading.value = false
    error.value = ''
    nextTick(() => {
      if (typeof window !== 'undefined' && entry.scrollY) {
        window.scrollTo({ top: entry.scrollY, behavior: 'auto' })
      }
    })
    return true
  }

  async function fetchList(append = false) {
    const request = ++revision
    if (!append && restoreFromCache()) return
    loading.value = true
    error.value = ''
    try {
      const data = await apiFetch('/api/resources?' + buildParams(append).toString())
      if (request !== revision) return
      const items = Array.isArray(data?.items) ? data.items : []
      if (append) {
        const seen = new Set(rawItems.value.map((i) => i.resource_id))
        rawItems.value = [...rawItems.value, ...items.filter((i) => !seen.has(i.resource_id))]
      } else {
        rawItems.value = items
        restoredKey = cacheKeyOf(currentFilters())
      }
      offset.value = (append ? offset.value : 0) + items.length
      total.value = Number.isFinite(data?.total) ? data.total : offset.value
      saveCache()
    } catch (err) {
      if (request !== revision) return
      error.value = err?.message || '内容加载失败'
      if (!append) {
        rawItems.value = []
        offset.value = 0
        total.value = 0
      }
    } finally {
      if (request === revision) loading.value = false
    }
  }

  const loadList = () => fetchList(false)
  const loadMore = () => (loading.value || !hasMore.value ? Promise.resolve() : fetchList(true))

  let timer = null
  watch(
    () => {
      const f = currentFilters()
      return [f.q || '', f.category || 'all', f.edition || 'all', f.stage || 'all', f.certainty || 'all']
    },
    (next, prev) => {
      if (timer) clearTimeout(timer)
      const queryChanged = prev && prev[0] !== next[0]
      if (queryChanged) timer = setTimeout(() => { loadList() }, 250)
      else loadList()
    },
  )

  function saveScroll() {
    const key = cacheKeyOf(currentFilters())
    const entry = listCache.get(key)
    if (entry && typeof window !== 'undefined') entry.scrollY = window.scrollY
  }
  if (typeof window !== 'undefined') window.addEventListener('scroll', saveScroll, { passive: true })
  onBeforeUnmount(() => {
    saveCache()
    if (typeof window !== 'undefined') window.removeEventListener('scroll', saveScroll)
  })

  return { rawItems, total, loading, error, hasMore, loadList, loadMore }
}
