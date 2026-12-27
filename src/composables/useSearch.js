import { reactive } from 'vue'
import { typeLabels } from '../models/data/content.js'
import { visibilityMeta } from '../models/data/dict.js'
import { agentRequest } from '../models/services/api.js'
import { AGENT_STATUS } from '../models/services/agentContract.js'

const searchState = reactive({
  query: '',
  results: [],
  count: 0,
  title: '搜索结果',
  active: false,
  /** 无结果时的调整建议（由调用方或 Agent 补充） */
  suggestions: [],
  /** 结果来源：remote（后端）/ error（不可用） */
  source: 'idle',
  /** 正在请求后端 */
  loading: false,
  /** 后端返回的提示（降级说明、无结果建议等） */
  warnings: [],
  /** 后端 envelope 的 status */
  agentStatus: '',
  /** 后端不可达时的原因 */
  error: '',
})

/** 后端 resource_type → 前端展示用的 type */
const backendTypeToUi = {
  platform_note: 'note',
  project_case: 'case',
  external_resource: 'resource',
  competition: 'competition',
  official_notice: 'notice',
  learning_group: 'group',
  forum_post: 'post',
}

/** 类型 → 目标路由 */
const routeByType = {
  note: 'notes',
  case: 'cases',
  resource: 'resources',
  competition: 'competitions',
  group: 'forum',
  post: 'forum',
}

let revision = 0

export async function runSearch(query, options = {}) {
  const q = query.trim().toLowerCase()
  searchState.query = query
  if (!q) {
    clearSearch()
    return
  }

  const request = ++revision
  searchState.loading = true
  searchState.active = true
  searchState.results = []
  searchState.suggestions = []
  searchState.title = '正在检索…'
  searchState.count = 0
  searchState.warnings = []
  searchState.error = ''

  try {
    const envelope = await agentRequest('search', {
      query,
      limit: 20,
      mode: options.deep ? 'llm' : 'fast',
    })
    if (request === revision) applyRemoteResults(envelope, query)
  } catch (err) {
    if (request !== revision) return
    searchState.source = 'error'
    searchState.agentStatus = AGENT_STATUS.SAFE_FALLBACK
    searchState.title = '搜索暂时不可用'
    searchState.error = err?.message || '无法读取平台内容'
  } finally {
    if (request === revision) searchState.loading = false
  }
}

/** 深度搜索：让模型参与意图理解。 */
export function runDeepSearch(query) {
  return runSearch(query, { deep: true })
}

/** 后端返回的结果 → 前端展示形状 */
function applyRemoteResults(envelope, query) {
  const groups = envelope?.data?.groups || []
  const items = groups.flatMap((g) => g.items || [])

  searchState.source = 'remote'
  searchState.agentStatus = envelope?.status || ''
  searchState.warnings = envelope?.warnings || []
  searchState.title = `“${query}” 的搜索结果`
  searchState.count = items.length
  searchState.results = items.map((it) => {
    const uiType = backendTypeToUi[it.resource_type] || 'note'
    return {
      heading: it.title || '',
      desc: it.summary || '',
      type: uiType,
      typeLabel: typeLabels[uiType] || '学习内容',
      tags: it.tags || [],
      author: it.author_id ? `作者 ${it.author_id}` : it.source_note || '平台整理',
      updatedAt: (it.updated_at || '').slice(0, 10) || '近期更新',
      scope: it.visibility || 'public',
      scopeLabel: (visibilityMeta(it.visibility || 'public') || {}).label || '公开',
      route: routeByType[uiType] || 'home',
      score: it.score ?? 0,
      channels: it.matched_channels || {},
      resourceId: it.resource_id,
    }
  })
  searchState.suggestions = items.length
    ? []
    : (envelope?.data?.coverage?.missing_types || []).map((t) => ({
        text: `看看「${typeLabels[t] || t}」方向的条目`,
        query: typeLabels[t] || t,
      }))
  searchState.active = true
}

export function clearSearch() {
  revision++
  searchState.active = false
  searchState.query = ''
  searchState.results = []
  searchState.count = 0
  searchState.title = '搜索结果'
  searchState.suggestions = []
  searchState.source = 'idle'
  searchState.loading = false
  searchState.warnings = []
  searchState.agentStatus = ''
  searchState.error = ''
}

export function useSearch() {
  return searchState
}
