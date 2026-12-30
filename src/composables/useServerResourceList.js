/**
 * 栏目统一的服务端筛选列表（批次 4）。
 *
 * 早前资源导航 / 优秀案例 / 竞赛页都是「先取一批（最多 100 条）再在浏览器里过滤」——
 * 结果超过一页就搜不到，筛选也随刷新丢失。这里统一改成服务端查询：
 * `GET /api/resources?resource_type=…&scope=published&q=&category=&offset=&limit=`，
 * 返回 { rawItems, total, loading, error, hasMore, loadList, loadMore }。
 *
 * `filters` 是 getter（返回 { q, category }），变化时自动重新查询（关键词输入防抖 250ms）。
 */
import { computed, ref, watch } from 'vue'
import { apiFetch } from '../models/services/api.js'

export function useServerResourceList({ resourceType, filters, limit = 24 }) {
  const rawItems = ref([])
  const total = ref(0)
  const offset = ref(0)
  const loading = ref(false)
  const error = ref('')
  let revision = 0
  const hasMore = computed(() => offset.value < total.value)

  function buildParams(append) {
    const f = filters() || {}
    const p = new URLSearchParams()
    p.set('resource_type', resourceType)
    p.set('scope', 'published')
    const term = (f.q || '').trim()
    if (term) p.set('q', term)
    if (f.category && f.category !== 'all') p.set('category', f.category)
    p.set('sort', term ? 'relevance' : 'updated')
    p.set('limit', String(limit))
    if (append) p.set('offset', String(offset.value))
    return p
  }

  async function fetchList(append = false) {
    const request = ++revision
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
      }
      offset.value = (append ? offset.value : 0) + items.length
      total.value = Number.isFinite(data?.total) ? data.total : offset.value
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
      const f = filters() || {}
      return [f.q || '', f.category || 'all']
    },
    (next, prev) => {
      if (timer) clearTimeout(timer)
      const queryChanged = prev && prev[0] !== next[0]
      if (queryChanged) timer = setTimeout(() => { loadList() }, 250)
      else loadList()
    },
  )

  return { rawItems, total, loading, error, hasMore, loadList, loadMore }
}
