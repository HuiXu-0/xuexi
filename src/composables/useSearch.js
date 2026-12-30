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
  /** 深度搜索进行中（保留已有普通结果） */
  deepLoading: false,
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

/** 前端 UI type → 后端 resource_type（搜索筛选） */
export const uiTypeToBackend = {
  note: 'platform_note',
  case: 'project_case',
  resource: 'external_resource',
  competition: 'competition',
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

/**
 * 调用搜索 Agent。
 * options.deep：深度搜索（模型参与意图理解），进行中保留已有普通结果，
 * 失败时如实说明并保留普通结果，不把界面清空。
 * options.types：资源类型筛选（UI 值数组，如 ['note','case']）。
 */
export async function runSearch(query, options = {}) {
  const raw = String(query || '')
  const q = raw.trim().toLowerCase()
  const types = Array.isArray(options.types) ? options.types.filter((t) => uiTypeToBackend[t]) : []
  const deep = !!options.deep

  if (!q) {
    clearSearch()
    return
  }

  const request = ++revision
  const keepExisting =
    deep && searchState.results.length > 0 && searchState.query === raw && searchState.source === 'remote'

  searchState.query = raw
  searchState.loading = true
  searchState.deepLoading = deep
  if (!keepExisting) {
    searchState.results = []
    searchState.suggestions = []
    searchState.active = true
    searchState.title = '正在检索…'
    searchState.count = 0
    searchState.error = ''
  }
  searchState.warnings = keepExisting ? searchState.warnings : []

  try {
    const envelope = await agentRequest('search', {
      query: raw,
      limit: 20,
      mode: deep ? 'llm' : 'fast',
      resource_types: types.map((t) => uiTypeToBackend[t]),
    })
    if (request === revision) applyRemoteResults(envelope, raw)
  } catch (err) {
    if (request !== revision) return
    const message = err?.message || '无法读取平台内容'
    if (keepExisting) {
      // 深度搜索失败：保留普通结果并说明降级
      searchState.warnings = [...searchState.warnings, `深度搜索暂不可用，已保留普通结果（${message}）。`]
      searchState.agentStatus = AGENT_STATUS.SAFE_FALLBACK
      searchState.error = ''
    } else {
      searchState.source = 'error'
      searchState.agentStatus = AGENT_STATUS.SAFE_FALLBACK
      searchState.title = '搜索暂时不可用'
      searchState.error = message
      searchState.active = true
    }
  } finally {
    if (request === revision) {
      searchState.loading = false
      searchState.deepLoading = false
    }
  }
}

/** 深度搜索：让模型参与意图理解。 */
export function runDeepSearch(query, options = {}) {
  return runSearch(query, { ...options, deep: true })
}

/** 后端返回结果 → 前端展示形状（首页预览、全局面板、完整结果页共用） */
export function mapEnvelopeItems(envelope) {
  const groups = envelope?.data?.groups || []
  const items = groups.flatMap((g) => g.items || [])
  return items.map((it) => {
    const uiType = backendTypeToUi[it.resource_type] || 'note'
    return {
      heading: it.title || '',
      desc: it.summary || '',
      type: uiType,
      backendType: it.resource_type,
      typeLabel: typeLabels[uiType] || '学习内容',
      tags: it.tags || [],
      author: it.author_name || (it.source_note ? it.source_note : it.author_id ? '作者未公开' : '平台整理'),
      updatedAt: (it.updated_at || '').slice(0, 10) || '近期更新',
      scope: it.visibility || 'public',
      scopeLabel: (visibilityMeta(it.visibility || 'public') || {}).label || '公开',
      route: routeByType[uiType] || 'home',
      score: it.score ?? 0,
      channels: it.matched_channels || {},
      resourceId: it.resource_id,
      categoryId: it.category_id || '',
      coverTitle: it.cover_title || '',
      coverTemplate: it.cover_template || '',
      coverUrl: it.cover_url || '',
    }
  })
}

/** 后端返回的结果 → 前端展示形状 */
function applyRemoteResults(envelope, query) {
  const items = mapEnvelopeItems(envelope)

  searchState.source = 'remote'
  searchState.agentStatus = envelope?.status || ''
  searchState.warnings = envelope?.warnings || []
  searchState.title = `“${query}” 的搜索结果`
  searchState.count = items.length
  searchState.results = items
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
  searchState.deepLoading = false
  searchState.warnings = []
  searchState.agentStatus = ''
  searchState.error = ''
}

export function useSearch() {
  return searchState
}
