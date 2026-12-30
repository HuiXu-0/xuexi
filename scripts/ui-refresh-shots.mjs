/**
 * 批次 4 视觉验收留图：26 个路由 + 公共阅读器共 86 张基础截图。
 *
 * - 8 个样板（欢迎、登录、首页、小组、笔记、教师工作台、管理工作台、阅读器）
 *   在 390 / 780 / 1020 / 1440px 各一张亮色（32 张）+ 390 / 1440px 暗色（16 张）；
 * - 其余 19 个路由在 390 / 1440px 各一张亮色（38 张）；
 * - 合计 86 张，输出到 tmp-shots/ui-refresh/。
 * 任一页面出现控制台错误、被重定向到登录页、阅读器未打开均判失败。
 *
 * 用法：node scripts/ui-refresh-shots.mjs
 * 依赖：本地后端（API_BASE）+ 已构建的 vite preview（PREVIEW_BASE）。
 */
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from 'playwright-core'
import {
  CHROME_PATH,
  PREVIEW_BASE,
  API_BASE,
  currentPath,
  normalizePath,
  signInPage,
} from './lib/session.mjs'

const OUT_DIR = path.resolve('tmp-shots/ui-refresh')
fs.mkdirSync(OUT_DIR, { recursive: true })

const PAGES = [
  { key: 'welcome', path: '/welcome', role: 'guest', sample: true },
  { key: 'login', path: '/login', role: 'guest', sample: true },
  { key: 'home', path: '/', role: 'student', sample: true },
  { key: 'forum', path: '/forum', role: 'student', sample: true },
  { key: 'notes', path: '/notes', role: 'student', sample: true },
  { key: 'competitions', path: '/competitions', role: 'student' },
  { key: 'resources', path: '/resources', role: 'student' },
  { key: 'cases', path: '/cases', role: 'student' },
  { key: 'profile', path: '/profile', role: 'student' },
  { key: 'planner', path: '/planner', role: 'student' },
  { key: 'teacher', path: '/teacher', role: 'teacher', sample: true },
  { key: 'teacher-groups', path: '/teacher/groups', role: 'teacher' },
  { key: 'teacher-reviews', path: '/teacher/reviews', role: 'teacher' },
  { key: 'teacher-authorizations', path: '/teacher/authorizations', role: 'teacher' },
  { key: 'teacher-tasks', path: '/teacher/tasks', role: 'teacher' },
  { key: 'teacher-content', path: '/teacher/content', role: 'teacher' },
  { key: 'admin', path: '/admin', role: 'admin', sample: true },
  { key: 'admin-accounts', path: '/admin/accounts', role: 'admin' },
  { key: 'admin-reports', path: '/admin/reports', role: 'admin' },
  { key: 'admin-notices', path: '/admin/notices', role: 'admin' },
  { key: 'admin-feedback', path: '/admin/feedback', role: 'admin' },
  { key: 'admin-rules', path: '/admin/rules', role: 'admin' },
  { key: 'admin-agents', path: '/admin/agents', role: 'admin' },
  { key: 'admin-models', path: '/admin/models', role: 'admin' },
  { key: 'admin-audit', path: '/admin/audit', role: 'admin' },
  { key: 'admin-config', path: '/admin/config', role: 'admin' },
]

const SAMPLE_WIDTHS = [390, 780, 1020, 1440]
const OTHER_WIDTHS = [390, 1440]
const DARK_WIDTHS = [390, 1440]

let browser
let failures = 0
let saved = 0

async function getReaderId(request) {
  const login = await request.post(`${API_BASE}/api/auth/login`, {
    data: { account: 'student@campus.test', password: 'campus2026' },
  })
  if (!login.ok()) throw new Error('无法登录学生账号获取阅读器样本')
  const token = (await login.json()).access_token
  const res = await request.get(`${API_BASE}/api/resources?scope=published&limit=1`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!res.ok()) throw new Error('无法读取已发布资源列表')
  const data = await res.json()
  const id = data?.items?.[0]?.resource_id
  if (!id) throw new Error('已发布资源为空，无法生成阅读器截图')
  return id
}

async function shootPage(context, { key, url, role, width, theme, expectReader = false, expectPath = '' }) {
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text())
  })
  try {
    if (role === 'guest') {
      await page.goto(PREVIEW_BASE + '/welcome', { waitUntil: 'domcontentloaded' })
      await page.evaluate(() => localStorage.removeItem('campus-auth'))
    } else {
      await signInPage(page, role)
      await page.evaluate(() => {
        const raw = localStorage.getItem('campus-auth')
        if (raw) localStorage.setItem('campus-auth', raw)
      })
    }
    await page.goto(PREVIEW_BASE + url, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(900)

    if (role !== 'guest' && currentPath(page) === '/login' && normalizePath(expectPath || url) !== '/login') {
      throw new Error(`被重定向到登录页：${url}`)
    }
    if (expectPath && currentPath(page) !== normalizePath(expectPath)) {
      throw new Error(`路径不符：期望 ${expectPath} 实际 ${currentPath(page)}`)
    }
    if (expectReader) {
      const hasReader = await page.locator('.modal-body.reading-body, .modal [role="dialog"], [role="dialog"]').count()
      if (!hasReader) throw new Error('阅读器未打开')
      await page.waitForTimeout(500)
    }
    if (errors.length) throw new Error(`页面错误：${errors.slice(0, 2).join(' | ')}`)

    const file = path.join(OUT_DIR, `${key}-${width}-${theme}.png`)
    await page.screenshot({ path: file })
    saved++
    console.log(`✓ ${path.basename(file)}`)
  } catch (err) {
    failures++
    console.error(`✗ ${key}-${width}-${theme}: ${err.message}`)
  } finally {
    await page.close()
  }
}

try {
  browser = await chromium.launch({
    executablePath: CHROME_PATH,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  })
  const readerProbe = await browser.newContext()
  const readerId = await getReaderId(readerProbe.request)
  await readerProbe.close()

  const shots = []
  for (const p of PAGES) {
    const widths = p.sample ? SAMPLE_WIDTHS : OTHER_WIDTHS
    for (const width of widths) shots.push({ page: p, width, theme: 'light' })
    if (p.sample) {
      for (const width of DARK_WIDTHS) shots.push({ page: p, width, theme: 'dark' })
    }
  }
  for (const width of SAMPLE_WIDTHS) shots.push({ page: { key: 'reader', url: `/?read=${readerId}`, role: 'student', expectPath: '/', expectReader: true }, width, theme: 'light' })
  for (const width of DARK_WIDTHS) shots.push({ page: { key: 'reader', url: `/?read=${readerId}`, role: 'student', expectPath: '/', expectReader: true }, width, theme: 'dark' })

  console.log(`计划截图 ${shots.length} 张（样板 8 × 4 宽亮 + 8 × 2 宽暗 + 其余 19 × 2 宽亮）`)

  // 同一 (role, width, theme) 复用一个上下文，减少登录次数
  const contexts = new Map()
  async function contextFor(role, width, theme) {
    const key = `${role}|${width}|${theme}`
    if (contexts.has(key)) return contexts.get(key)
    const context = await browser.newContext({ viewport: { width, height: 900 }, deviceScaleFactor: 1 })
    await context.addInitScript((t) => {
      try { localStorage.setItem('campus-theme', t) } catch (_) {}
    }, theme)
    contexts.set(key, context)
    return context
  }

  for (const { page: p, width, theme } of shots) {
    const context = await contextFor(p.role, width, theme)
    await shootPage(context, {
      key: p.key,
      url: p.url || p.path,
      role: p.role,
      width,
      theme,
      expectReader: !!p.expectReader,
      expectPath: p.expectPath || p.path,
    })
  }
  for (const ctx of contexts.values()) await ctx.close()
} catch (err) {
  console.error(`✗ 截图任务失败：${err?.message || err}`)
  failures++
} finally {
  await browser?.close()
}

console.log(`\n完成：成功 ${saved} 张，失败 ${failures} 项`)
if (failures) process.exitCode = 1
