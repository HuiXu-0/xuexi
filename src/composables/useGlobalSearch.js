/**
 * 全站统一搜索（批次 4 · 计划 §4.4「共用一套搜索」）。
 *
 * - 顶部搜索按钮或 Ctrl/Cmd+K 打开面板；输入法组字时不抢键、不提交；
 * - 输入中只做即时预览（不写路由历史），提交后才写
 *   `search=1&q=…&type=…&page=1` 到**当前路由**（不额外建立 /search）；
 * - 面板内筛选（类型）用面板自己的状态；关闭时恢复原栏目查询与未保存输入；
 * - 阅读器等模态框打开时（body.modal-open）不抢焦点、不打开面板。
 */
import { reactive } from 'vue'

export const SEARCH_TYPES = [
  { value: 'all', label: '全部内容' },
  { value: 'note', label: '学习笔记' },
  { value: 'case', label: '优秀案例' },
  { value: 'resource', label: '资源导航' },
  { value: 'competition', label: '竞赛信息' },
]

const RETURN_KEY = 'campus-search-return'

export const globalSearchPanel = reactive({
  open: false,
  q: '',
  type: 'all',
  composing: false,
})

export function isModalOpen() {
  return typeof document !== 'undefined' && document.body.classList.contains('modal-open')
}

export function openGlobalSearch() {
  if (isModalOpen()) return false
  globalSearchPanel.open = true
  globalSearchPanel.composing = false
  return true
}

export function closeGlobalSearch() {
  globalSearchPanel.open = false
  globalSearchPanel.q = ''
  globalSearchPanel.type = 'all'
  globalSearchPanel.composing = false
}

/** 提交完整搜索：把查询写进当前路由（提交才写历史，输入中不写） */
export function submitGlobalSearch(router, route, { q, type } = {}) {
  const term = String(q ?? globalSearchPanel.q ?? '').trim()
  if (!term) return false
  const chosen = SEARCH_TYPES.some((t) => t.value === type) ? type : globalSearchPanel.type
  try {
    const original = `${route.fullPath || route.path}`
    const clean = stripSearchQuery(route)
    sessionStorage.setItem(
      RETURN_KEY,
      JSON.stringify({ path: route.path, target: original === route.fullPath ? original : clean }),
    )
  } catch (_) {}
  router.push({
    path: route.path,
    query: { ...route.query, search: '1', q: term, type: chosen || 'all', page: '1' },
  })
  closeGlobalSearch()
  return true
}

function stripSearchQuery(route) {
  const next = { ...route.query }
  delete next.search
  delete next.q
  delete next.type
  delete next.page
  const keys = Object.keys(next)
  if (!keys.length) return route.path
  const search = new URLSearchParams()
  for (const key of keys) {
    const v = next[key]
    if (Array.isArray(v)) v.forEach((item) => search.append(key, item))
    else if (v !== undefined && v !== null) search.append(key, String(v))
  }
  return `${route.path}?${search.toString()}`
}

/** 关闭完整结果视图：恢复进入搜索前的栏目条件，或仅移除搜索参数 */
export function closeSearchResults(router, route) {
  let saved = null
  try {
    const raw = sessionStorage.getItem(RETURN_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed?.path === route.path && typeof parsed.target === 'string') saved = parsed.target
      sessionStorage.removeItem(RETURN_KEY)
    }
  } catch (_) {}
  if (saved) {
    router.push(saved)
    return
  }
  const next = { ...route.query }
  delete next.search
  delete next.q
  delete next.type
  delete next.page
  router.push({ path: route.path, query: next, hash: route.hash })
}

/** 更新完整结果页的类型/页码（沿用当前查询参数） */
export function updateSearchResultsQuery(router, route, patch) {
  const next = { ...route.query, ...patch, search: '1' }
  router.replace({ path: route.path, query: next })
}
