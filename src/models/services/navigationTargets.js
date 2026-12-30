/**
 * 站内目标解析（Model 层，纯函数，不依赖 router/vue）。
 *
 * 登录回跳、通知点击、分享链接都只接受站内路径：
 * - 必须以 `/` 开头，拒绝 `//host`、`\`、换行等；
 * - 不允许回跳到登录/欢迎页（避免登录循环）；
 * - 查询参数与锚点保留；最终能否访问由调用方用 router + canAccess 校验。
 */

const BLOCKED_PATHS = new Set(['/login', '/welcome'])

export function sanitizeInternalTarget(raw) {
  if (typeof raw !== 'string') return ''
  const value = raw.trim()
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return ''
  if (/[\r\n\t]/.test(value)) return ''
  try {
    const base = 'http://campus.invalid'
    const url = new URL(value, base)
    if (url.origin !== base) return ''
    if (BLOCKED_PATHS.has(url.pathname)) return ''
    return `${url.pathname}${url.search}${url.hash}`
  } catch (_) {
    return ''
  }
}

/** 按后端解析出的角色决定默认落地页 */
export function defaultLandingForRole(role) {
  if (role === 'admin') return 'admin'
  if (role === 'teacher') return 'teacher'
  return 'home'
}

/**
 * 通知点击目标解析。
 * 后端可能返回 target: { available, path, message }；
 * 不可查看时返回安全回退路径 + 提示文案，前端只提示并回到列表。
 */
export function resolveNotificationTarget(notification) {
  const n = notification || {}
  const target = n.target
  if (target && typeof target === 'object') {
    if (target.available === false) {
      return {
        path: sanitizeInternalTarget(n.link) || '/forum',
        message: target.message || '这条内容现已不可查看',
      }
    }
    const path = sanitizeInternalTarget(target.path || n.link || '')
    if (path) return { path, message: '' }
  }
  const fallback = sanitizeInternalTarget(n.link || '')
  return { path: fallback || '/profile', message: '' }
}
