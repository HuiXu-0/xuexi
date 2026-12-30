/**
 * 栏目筛选与路由查询同步（批次 4 · 计划 §4.4「筛选可恢复」）。
 *
 * q / category（可选 status 与竞赛的 certainty/stage）写进路由查询，
 * 刷新、后退/前进、分享链接都能恢复筛选；受控值非法时回落为 all。
 * 用法：
 *   `const { category, query, status, certainty, stage } = useRouteFilters({
 *      categories, statuses, extras: { certainty: [...], stage: [...] } })`
 */
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export function useRouteFilters({ categories = [], statuses = null, extras = null } = {}) {
  const route = useRoute()
  const router = useRouter()
  const validCategory = (v) => v === 'all' || categories.includes(v)
  const validStatus = (v) => v === 'all' || (statuses || []).includes(v)
  const extraKeys = Object.keys(extras || {})

  const category = ref(validCategory(route.query.category) ? route.query.category : 'all')
  const query = ref(typeof route.query.q === 'string' ? route.query.q : '')
  const status = ref(
    statuses ? (validStatus(route.query.status) ? route.query.status : 'all') : 'all'
  )
  const extraRefs = {}
  for (const key of extraKeys) {
    const allowed = extras[key] || []
    const raw = route.query[key]
    extraRefs[key] = ref(typeof raw === 'string' && allowed.includes(raw) ? raw : 'all')
  }

  function pushQuery() {
    const next = { ...route.query }
    const term = query.value.trim()
    if (term) next.q = term
    else delete next.q
    if (category.value !== 'all') next.category = category.value
    else delete next.category
    if (statuses) {
      if (status.value !== 'all') next.status = status.value
      else delete next.status
    }
    for (const key of extraKeys) {
      const value = extraRefs[key].value
      if (value !== 'all') next[key] = value
      else delete next[key]
    }
    const same =
      (route.query.q || '') === (next.q || '') &&
      (route.query.category || '') === (next.category || '') &&
      (!statuses || (route.query.status || '') === (next.status || '')) &&
      extraKeys.every((key) => (route.query[key] || '') === (next[key] || ''))
    if (same) return
    router.replace({ path: route.path, query: next, hash: route.hash })
  }

  watch([category, query, status, ...extraKeys.map((k) => extraRefs[k])], pushQuery)

  // 浏览器后退/前进或从分享链接进入：把路由查询还原成当前筛选
  watch(
    () => [route.query.q, route.query.category, route.query.status, ...extraKeys.map((k) => route.query[k])],
    ([rq, rc, rs, ...rest]) => {
      const nq = typeof rq === 'string' ? rq : ''
      const nc = typeof rc === 'string' && validCategory(rc) ? rc : 'all'
      const ns = statuses ? (typeof rs === 'string' && validStatus(rs) ? rs : 'all') : 'all'
      if (nq === query.value.trim() && nc === category.value && ns === status.value) {
        let extraSame = true
        extraKeys.forEach((key, idx) => {
          const allowed = extras[key] || []
          const val = typeof rest[idx] === 'string' && allowed.includes(rest[idx]) ? rest[idx] : 'all'
          if (val !== extraRefs[key].value) extraSame = false
        })
        if (extraSame) return
      }
      query.value = nq
      category.value = nc
      if (statuses) status.value = ns
      extraKeys.forEach((key, idx) => {
        const allowed = extras[key] || []
        extraRefs[key].value =
          typeof rest[idx] === 'string' && allowed.includes(rest[idx]) ? rest[idx] : 'all'
      })
    },
  )

  const result = { category, query, status }
  for (const key of extraKeys) result[key] = extraRefs[key]
  return result
}
