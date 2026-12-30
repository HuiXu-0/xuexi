/**
 * 验收脚本共用的浏览器登录与站点地址工具。
 *
 * 以前 shot.mjs / check-widths.mjs 往 localStorage 塞的是旧格式（没有 token），
 * 会被路由守卫当成未登录送回 /login，脚本却在“找不到容器就跳过”，
 * 结果全部变绿但什么都没测到。现在统一通过登录接口拿真实 token，
 * 写入与 src/models/stores/auth.js 持久化格式一致的身份对象。
 */
export const PREVIEW_BASE = (process.env.PREVIEW_BASE || 'http://localhost:4173').replace(/\/+$/, '')
export const API_BASE = (
  process.env.API_BASE ||
  process.env.SHOT_API_BASE ||
  process.env.VITE_API_BASE ||
  'http://127.0.0.1:8000'
).replace(/\/+$/, '')

export const CHROME_PATH = process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe'

export const ACCOUNTS = {
  student: { account: 'student@campus.test', password: 'campus2026' },
  teacher: { account: 'teacher@campus.test', password: 'campus2026' },
  admin: { account: 'admin@campus.test', password: 'campus2026' },
}

export function accountFor(role = 'teacher') {
  const fallback = ACCOUNTS[role] || ACCOUNTS.student
  return {
    role,
    account: process.env.SHOT_ACCOUNT || fallback.account,
    password: process.env.SHOT_PASSWORD || fallback.password,
  }
}

function identityFromLogin(data) {
  const roleCodes = Array.isArray(data.role_codes) ? data.role_codes : []
  const capabilities = Array.isArray(data.capabilities) ? data.capabilities : []
  const isAdmin = roleCodes.includes('admin')
  const role = isAdmin ? 'admin' : roleCodes.includes('teacher') ? 'teacher' : 'student'
  return {
    token: data.access_token,
    userId: data.user_id || '',
    role,
    roleCodes,
    capabilities,
    backendSynced: true,
    displayName: data.display_name || '验收账号',
    contentAdmin: isAdmin || capabilities.includes('content_admin'),
    canReview: isAdmin || capabilities.includes('reviewer'),
  }
}

/**
 * 用给定角色正常调用登录接口，拿到有效 token 后写入页面 localStorage。
 * @param {import('playwright-core').Page} page
 * @param {'student'|'teacher'|'admin'} role
 */
export async function signInPage(page, role = 'admin') {
  const { account, password } = accountFor(role)
  const res = await page.request.post(`${API_BASE}/api/auth/login`, {
    data: { account, password },
    headers: { Accept: 'application/json' },
  })
  if (!res.ok()) {
    throw new Error(`登录失败（${role} / ${account}）：HTTP ${res.status()} ${await res.text()}`)
  }
  const data = await res.json()
  const identity = identityFromLogin(data)
  await page.goto(`${PREVIEW_BASE}/login`, { waitUntil: 'domcontentloaded' })
  await page.evaluate((ident) => {
    localStorage.setItem('campus-auth', JSON.stringify(ident))
  }, identity)
  return identity
}

/** 当前 URL 的路径部分（不含查询与锚点） */
export function currentPath(page) {
  return new URL(page.url()).pathname.replace(/\/+$/, '') || '/'
}

export function normalizePath(path) {
  const clean = String(path || '/').split(/[?#]/)[0]
  return clean.replace(/\/+$/, '') || '/'
}

/** 页面是否意外回到了登录页 */
export function landedOnLogin(page) {
  return currentPath(page) === '/login'
}
