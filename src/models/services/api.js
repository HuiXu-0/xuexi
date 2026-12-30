/**
 * 后端 API 服务层。
 *
 * 设计书 §16「前端与后端的衔接」：前端从「自带静态数据」改为「调后端接口」，
 * 这一层负责把 HTTP 细节收拢，业务代码只关心数据。
 *
 * 只有 Vite 开发服务默认连接本机 API。静态预览未配置后端时不发送凭据。
 *
 * ## 登录态怎么来
 * 用户用**真实账号**登录或注册，后端返回 JWT 与真实身份（角色码 + 能力位）。
 *
 * 早前这里有一张「角色 → 后端演示账号」的映射表：页面按当前选中的角色，
 * 自动去后端换一枚演示账号的 token。那意味着任何人在界面上选一个身份，
 * 就能拿到教师/管理员权限 —— 前端选的角色与后端权限完全是两回事。
 *
 * 2026-12-03 起（D1/D2 决策）：**没有真实 token 就不发请求**。
 * 演示账号仍可用于本地体验 —— 登录页的「演示账号」卡片会把它填进表单，
 * 登录后的身份与权限同样由后端解析。
 */

import { authStore, applyBackendIdentity, signIn, signOut } from '../stores/auth.js'

export const API_BASE =
  (import.meta.env.VITE_API_BASE?.trim() || (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')).replace(/\/$/, '')

/*
 * 会话失效上报（批次 1）：
 * API 层只负责报告「带认证的请求收到 401」，不 import router、不直接跳转。
 * 由应用级 VM 注册的处理器统一提示、清理并跳登录页。
 */
let sessionExpiredHandler = null
export function setSessionExpiredHandler(handler) {
  sessionExpiredHandler = handler
  return () => {
    if (sessionExpiredHandler === handler) sessionExpiredHandler = null
  }
}

/** 后端不可达时的提示（不抛异常，让调用方决定降级） */
export class ApiError extends Error {
  constructor(message, { status = 0, code = '', retryable = false, traceId = '' } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.retryable = retryable
    this.traceId = traceId
  }
}

/** 读响应体；解析失败返回 null */
async function readJson(res) {
  const text = await res.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch (_) {
    return null
  }
}

/**
 * 把后端的错误形状转成 ApiError。
 *
 * 后端有两种错误形状：
 *   AppError       → { error: { message, code, retryable, trace_id } }
 *   HTTPException  → { detail: "中文说明" } 或 { detail: { validation_errors: [...] } }
 * 早前只读 data.error，detail 全丢 —— 用户只看到「请求失败（422）」，
 * 连「计划阶段为空」这种确定性校验结果都看不到。
 */
function requireBackend() {
  if (!API_BASE) throw new ApiError('当前是静态预览，未连接平台服务。')
}

function toApiError(data, status) {
  const err = data?.error || {}
  const detail = data?.detail
  const detailText =
    typeof detail === 'string'
      ? detail
      : Array.isArray(detail?.validation_errors)
        ? detail.validation_errors.join('；')
        : detail && typeof detail === 'object'
          ? Object.values(detail).flat().join('；')
          : ''
  // AppError 的校验明细（Pydantic 422 会挂在 details 上）
  const detailMsgs = Array.isArray(err.details) && err.details.length
    ? err.details.map((d) => d.msg || d.message).filter(Boolean).join('；')
    : ''
  return new ApiError(
    err.message || detailText || detailMsgs || `请求失败（${status}）`,
    {
      status,
      code: err.code || '',
      retryable: !!err.retryable,
      traceId: err.trace_id || '',
    },
  )
}

/**
 * 取当前用户的 token。
 *
 * **没有真实 token 就不发请求** —— 早前这里是「按当前角色去后端换一枚演示账号的
 * token」，于是任何人在界面上选一个身份，就能拿到教师/管理员权限。
 */
export async function ensureToken() {
  if (authStore.token) return authStore.token
  throw new ApiError('请先登录后再使用该功能。', { status: 401 })
}

/**
 * 登录。
 *
 * @param {string} account 邮箱或显示名称
 * @param {string} password 密码
 * @returns {Promise<object>} 后端返回的身份（access_token / role_codes / capabilities）
 */
export async function loginAccount(account, password) {
  requireBackend()
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ account, password }),
  })
  const data = await readJson(res)
  if (!res.ok) throw toApiError(data, res.status)
  signIn(data)
  return data
}

/**
 * 注册。
 *
 * 注册出来的账号一律是学生（D1）—— 教师与平台管理员由管理员在
 * 「账号与权限」里授予基础角色。
 *
 * @param {{email: string, display_name: string, password: string, agreement: boolean}} payload
 * @returns {Promise<object>} 后端返回的身份（注册成功即已登录）
 */
export async function registerAccount(payload) {
  requireBackend()
  const res = await fetch(`${API_BASE}/api/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await readJson(res)
  if (!res.ok) throw toApiError(data, res.status)
  signIn(data)
  return data
}

/** 同步后端 /api/auth/me 的真实角色与能力位 */
export async function syncAuthMe({ timeout = 4000 } = {}) {
  if (!authStore.loggedIn) return null
  const me = await apiFetch('/api/auth/me', { timeout })
  applyBackendIdentity(me)
  return me
}

/** 清掉当前 token（退出登录、后端改了密钥或撤销权限时用） */
export function resetToken() {
  signOut()
}

/**
 * 调后端接口。
 *
 * @param {string} path 以 / 开头的路径
 * @param {object} options { method, body, auth, timeout }
 */
export async function apiFetch(path, options = {}) {
  requireBackend()
  const { method = 'GET', body = null, auth = true, timeout = 30000 } = options

  const headers = { Accept: 'application/json' }
  // FormData（如封面图上传）由浏览器自己带 multipart boundary，不能手动设 Content-Type
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData
  if (body !== null && !isFormData) headers['Content-Type'] = 'application/json'
  if (auth) {
    const token = await ensureToken()
    headers.Authorization = `Bearer ${token}`
  }

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)

  let res
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body === null ? undefined : isFormData ? body : JSON.stringify(body),
      signal: controller.signal,
    })
  } catch (err) {
    clearTimeout(timer)
    if (err?.name === 'AbortError') {
      throw new ApiError('请求超时', { retryable: true })
    }
    throw new ApiError('无法连接后端服务', { retryable: true })
  }
  clearTimeout(timer)

  const data = await readJson(res)
  if (!res.ok) {
    const error = toApiError(data, res.status)
    if (res.status === 401 && auth) {
      try {
        sessionExpiredHandler?.({ path, status: 401 })
      } catch (_) {
        /* VM 处理器异常不能吞掉原始 API 错误 */
      }
    }
    throw error
  }
  return data
}

/**
 * 调 Agent 接口。
 *
 * 后端统一返回设计书 §8.2 的 envelope：
 *   { request_id, agent, status, data, warnings, trace_id }
 *
 * @param {string} agentKey search | moderation | planner
 * @param {object} payload 业务参数
 */
export async function agentRequest(agentKey, payload = {}) {
  const routes = {
    search: { path: '/api/agents/search', method: 'POST' },
    moderation: { path: '/api/moderation/check', method: 'POST' },
    planner: { path: '/api/agents/learning-plans/generate', method: 'POST' },
  }
  const route = routes[agentKey]
  if (!route) throw new ApiError(`未知的 Agent：${agentKey}`)

  const body = agentKey === 'planner' ? payload : { query: '', ...payload }
  return apiFetch(route.path, { method: route.method, body })
}

/** 后端是否可用（管理端「模型服务」页用它显示连接状态） */
export async function pingBackend() {
  if (!API_BASE) return { ok: false, message: '静态预览未配置后端' }
  try {
    const res = await fetch(`${API_BASE}/api/health`)
    if (!res.ok) return { ok: false, message: `后端返回 ${res.status}` }
    const data = await res.json()
    return { ok: true, ...data }
  } catch (_) {
    return { ok: false, message: '无法连接后端服务' }
  }
}
