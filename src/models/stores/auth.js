import { reactive, computed } from 'vue'
import { navByRole } from '../data/dict.js'

/**
 * 登录态与当前身份。
 *
 * ## 身份从哪来
 *
 * **一律由后端返回**（设计书 §9.1：前端传入的角色不可信）。
 * 登录/注册接口返回 `role_codes` 与 `capabilities`，前端只负责展示，
 * 不再接受「前端声明的角色」——那等于任何人都能一键当管理员。
 *
 * 早前这里 `signIn({ role, displayName, contentAdmin, canReview })`
 * 完全采信前端传进来的角色与能力位；页面只要调一下 signIn 就能拿到管理员身份。
 * 2026-12-03 起改为 `signIn(identity)`，identity 必须是后端返回的那份。
 */
export const authStore = reactive({
  /** 是否已登录 */
  loggedIn: false,
  /** 后端签发的 JWT —— 真实账号体系下不再有「按角色取演示账号」的假映射 */
  token: '',
  /** 后端 user_id */
  userId: '',
  /** 当前角色：student | teacher | admin —— 由 roleCodes 推导，不是前端选的 */
  role: 'student',
  /** 后端返回的真实角色代码列表 */
  roleCodes: [],
  /** 后端返回的真实能力位代码列表 */
  capabilities: [],
  /** 是否已完成与后端 /api/auth/me 的能力同步 */
  backendSynced: false,
  /** 账号显示名 */
  displayName: '',
  /** 是否为内容管理员（教师端「首页内容管理」仅对获授权角色开放，见 §4.2） */
  contentAdmin: false,
  /**
   * 是否被授予内容审核职责（§6.4）。
   * 设计书权限矩阵里「教师」这一档内部还要再分：
   * 有没有审核职责、有没有校级内容管理权 —— 两项权限互不包含。
   */
  canReview: false,
})

/** 由后端返回的角色码推导界面角色 */
export function roleFromCodes(roleCodes = []) {
  if (roleCodes.includes('admin')) return 'admin'
  if (roleCodes.includes('teacher')) return 'teacher'
  return 'student'
}

function persistAuth() {
  try {
    localStorage.setItem(
      'campus-auth',
      JSON.stringify({
        token: authStore.token,
        userId: authStore.userId,
        role: authStore.role,
        roleCodes: authStore.roleCodes,
        capabilities: authStore.capabilities,
        backendSynced: authStore.backendSynced,
        displayName: authStore.displayName,
        contentAdmin: authStore.contentAdmin,
        canReview: authStore.canReview,
      })
    )
  } catch (_) {}
}

export function syncProfileName(profile) {
  if (profile.user_id !== authStore.userId || !profile.display_name) return
  authStore.displayName = profile.display_name
  persistAuth()
}

/** 用后端 /api/auth/login、/api/auth/register 或 /api/auth/me 返回的真实身份覆盖能力状态 */
export function applyBackendIdentity(me) {
  if (!me) return authStore
  const roleCodes = Array.isArray(me.role_codes) ? me.role_codes : []
  const capabilities = Array.isArray(me.capabilities) ? me.capabilities : []
  const isAdmin = roleCodes.includes('admin')

  if (me.access_token) authStore.token = me.access_token
  authStore.userId = me.user_id || authStore.userId || ''
  if (me.display_name) authStore.displayName = me.display_name
  authStore.roleCodes = roleCodes
  authStore.capabilities = capabilities
  authStore.role = roleFromCodes(roleCodes)
  authStore.backendSynced = true
  authStore.contentAdmin = isAdmin || capabilities.includes('content_admin')
  authStore.canReview = isAdmin || capabilities.includes('reviewer')
  persistAuth()
  return authStore
}

/**
 * 登录 / 注册成功后写入身份。
 *
 * @param {object} identity **后端返回的身份**：
 *   { access_token, user_id, display_name, role_codes, capabilities }
 *
 * 不接受前端声明的角色或能力位 —— 一律以 identity 里的后端结果为准。
 */
export function signIn(identity = {}) {
  const roleCodes = Array.isArray(identity.role_codes) ? identity.role_codes : []
  const capabilities = Array.isArray(identity.capabilities) ? identity.capabilities : []
  const isAdmin = roleCodes.includes('admin')

  authStore.loggedIn = true
  authStore.token = identity.access_token || ''
  authStore.userId = identity.user_id || ''
  authStore.roleCodes = roleCodes
  authStore.capabilities = capabilities
  authStore.role = roleFromCodes(roleCodes)
  authStore.backendSynced = true
  authStore.displayName = identity.display_name || '账号'
  authStore.contentAdmin = isAdmin || capabilities.includes('content_admin')
  authStore.canReview = isAdmin || capabilities.includes('reviewer')
  persistAuth()
  return authStore
}

/** 退出登录，回到登录界面 */
export function signOut() {
  authStore.loggedIn = false
  authStore.token = ''
  authStore.userId = ''
  authStore.role = 'student'
  authStore.roleCodes = []
  authStore.capabilities = []
  authStore.backendSynced = false
  authStore.displayName = ''
  authStore.contentAdmin = false
  authStore.canReview = false
  try {
    localStorage.removeItem('campus-auth')
  } catch (_) {}
}

/** 恢复上次的登录态（刷新页面不丢失身份） */
export function restoreAuth() {
  try {
    const raw = localStorage.getItem('campus-auth')
    if (!raw) return
    const saved = JSON.parse(raw)
    if (saved?.token) {
      authStore.loggedIn = true
      authStore.token = saved.token
      authStore.userId = saved.userId || ''
      authStore.roleCodes = Array.isArray(saved.roleCodes) ? saved.roleCodes : []
      authStore.capabilities = Array.isArray(saved.capabilities) ? saved.capabilities : []
      authStore.role = roleFromCodes(authStore.roleCodes)
      authStore.backendSynced = !!saved.backendSynced
      authStore.displayName = saved.displayName || '账号'
      authStore.contentAdmin = !!saved.contentAdmin
      authStore.canReview = !!saved.canReview
    }
  } catch (_) {}
}

/** 当前角色的导航配置 */
export const currentNav = computed(() => navByRole[authStore.role] || navByRole.student)

/**
 * 角色是否有权访问某个路由。
 * 学生端页面全部可访问；教师端与管理员端只对对应角色开放。
 * 管理员拥有全部模块权限（含教师端的审核任务），符合最小权限前提下的职责范围。
 */
export function canAccess(routeName) {
  if (!routeName) return true
  const studentRoutes = ['home', 'forum', 'notes', 'noteCreate', 'noteEdit', 'competitions', 'resources', 'cases', 'planner', 'profile']
  const teacherRoutes = ['teacher', 'teacherGroups', 'teacherReviews', 'teacherAuthorizations', 'teacherTasks', 'teacherContent']
  const adminRoutes = [
    'admin',
    'adminAccounts',
    'adminReports',
    'adminNotices',
    'adminFeedback',
    'adminRules',
    'adminAgents',
    'adminModels',
    'adminAudit',
    'adminConfig',
  ]

  if (teacherRoutes.includes(routeName)) return authStore.role === 'teacher' || authStore.role === 'admin'
  if (adminRoutes.includes(routeName)) return authStore.role === 'admin'
  return studentRoutes.includes(routeName)
}

/** 权限不足时的说明，用于路由守卫与页面内提示 */
export function denyReason(routeName) {
  if (routeName === 'noteCreate' || routeName === 'noteEdit') return '编写学习笔记需要登录账号。'
  if (routeName?.startsWith('admin')) return '这是平台管理员端，需要账号具备相应授权才能访问。'
  if (routeName === 'teacherTasks') return '审核任务队列需要被授予内容审核职责后才能查看。'
  if (routeName === 'teacherContent') return '校级首页内容管理仅对获授权的学校内容管理员开放。'
  if (routeName?.startsWith('teacher')) return '这是教师端页面，需要教师角色才能访问。'
  return '当前角色没有访问该页面的权限。'
}
