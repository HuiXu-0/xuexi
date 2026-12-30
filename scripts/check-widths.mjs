/**
 * 布局宽度一致性检查（批次 0 重做版）。
 *
 * 旧版的问题：
 *   - 注入的 campus-auth 没有 token → 路由守卫送回 /login；
 *   - 找不到 .main.container 或内容块时 `if (!r) continue` 静默跳过；
 *   - 路由表缺 /admin/models，写死 gap=20，且假设所有块只能等分两栏。
 * 现在：
 *   - 通过真实登录接口取得 token，写入完整身份；
 *   - 校验预期路径/实际路径/标题/测量块数，任何一项没测到都算失败；
 *   - 用计算样式里的 --gap-block，允许并排等宽、网格与 3:1 主辅栏，只查越界、
 *     不齐、单栏缺对与页面级横向溢出。
 *
 * 用法：node scripts/check-widths.mjs [视口宽...]
 */
import { chromium } from 'playwright-core'
import { CHROME_PATH, API_BASE, PREVIEW_BASE, currentPath, normalizePath, signInPage } from './lib/session.mjs'

const viewports = process.argv.slice(2).map(Number)
const widths = viewports.length ? viewports : [1920, 1440, 1280, 1100, 1024]
const onlyPublic = process.env.CHECK_WIDTHS_PUBLIC === '1'

const routes = [
  { name: 'welcome', path: '/welcome', kind: 'welcome' },
  { name: 'login', path: '/login', kind: 'login' },
  { name: 'home', path: '/', kind: 'platform' },
  { name: 'forum', path: '/forum', kind: 'platform' },
  { name: 'notes', path: '/notes', kind: 'platform' },
  { name: 'cases', path: '/cases', kind: 'platform' },
  { name: 'resources', path: '/resources', kind: 'platform' },
  { name: 'competitions', path: '/competitions', kind: 'platform' },
  { name: 'planner', path: '/planner', kind: 'platform' },
  { name: 'profile', path: '/profile', kind: 'platform' },
  { name: 'teacher', path: '/teacher', kind: 'platform' },
  { name: 'groups', path: '/teacher/groups', kind: 'platform' },
  { name: 'reviews', path: '/teacher/reviews', kind: 'platform' },
  { name: 'tasks', path: '/teacher/tasks', kind: 'platform' },
  { name: 'content', path: '/teacher/content', kind: 'platform' },
  { name: 'auth', path: '/teacher/authorizations', kind: 'platform' },
  { name: 'admin', path: '/admin', kind: 'platform' },
  { name: 'admin-accounts', path: '/admin/accounts', kind: 'platform' },
  { name: 'admin-reports', path: '/admin/reports', kind: 'platform' },
  { name: 'admin-notices', path: '/admin/notices', kind: 'platform' },
  { name: 'admin-feedback', path: '/admin/feedback', kind: 'platform' },
  { name: 'admin-rules', path: '/admin/rules', kind: 'platform' },
  { name: 'admin-agents', path: '/admin/agents', kind: 'platform' },
  { name: 'admin-models', path: '/admin/models', kind: 'platform' },
  { name: 'admin-audit', path: '/admin/audit', kind: 'platform' },
  { name: 'admin-config', path: '/admin/config', kind: 'platform' },
]

let failures = 0
let checked = 0
const browser = await chromium.launch({
  executablePath: CHROME_PATH,
  args: ['--no-sandbox', '--disable-dev-shm-usage'],
})

try {
  for (const vw of widths) {
    const ctx = await browser.newContext({ viewport: { width: vw, height: 1000 } })
    const page = await ctx.newPage()
    const pageErrors = []
    page.on('pageerror', (e) => pageErrors.push(e.message))
    page.on('console', (m) => {
      if (m.type() === 'error') pageErrors.push(m.text())
    })

    let token = ''
    if (!onlyPublic) {
      const identity = await signInPage(page, process.env.SHOT_ROLE || 'admin')
      token = identity.token
    }

    // 阅读器验收：取一条可见的已发布资源，直接走 ?read= 弹层
    const testRoutes = [...routes]
    if (!onlyPublic && token) {
      try {
        const res = await page.request.get(`${API_BASE}/api/resources?scope=published&limit=1`, {
          headers: { Authorization: `Bearer ${token}` },
        })
        if (res.ok()) {
          const data = await res.json()
          const id = data?.items?.[0]?.resource_id
          if (id) testRoutes.push({ name: 'reader', path: `/?read=${id}`, kind: 'reader' })
        }
      } catch (_) {
        /* 下面会把 reader 缺失计为未覆盖 */
      }
      if (!testRoutes.some((r) => r.kind === 'reader')) {
        failures++
        console.log('  ✗ reader             无法取得已发布资源，阅读器宽度未测')
      }
    }

    if (onlyPublic) {
      const publicRoutes = testRoutes.filter((r) => r.kind === 'login' || r.kind === 'welcome')
      testRoutes.length = 0
      testRoutes.push(...publicRoutes)
    }

    console.log(`\n=== ${vw}px ===`)
    for (const route of testRoutes) {
      pageErrors.length = 0
      let verdict
      try {
        await page.goto(PREVIEW_BASE + route.path, { waitUntil: 'domcontentloaded' })
        await page.waitForTimeout(route.kind === 'reader' ? 700 : 400)
        const actual = currentPath(page)
        if (actual !== normalizePath(route.path)) {
          verdict = { ok: false, message: `路径不符：期望 ${normalizePath(route.path)}，实际 ${actual}` }
        } else if (pageErrors.length) {
          verdict = { ok: false, message: `页面错误：${pageErrors.slice(0, 2).join(' | ')}` }
        } else {
          verdict = await page.evaluate(
            ({ kind }) => {
              const problems = []
              const doc = document.documentElement
              if (doc.scrollWidth > doc.clientWidth + 1) {
                problems.push(`页面横向溢出 ${doc.scrollWidth - doc.clientWidth}px`)
              }
              const rounded = (n) => Math.round(n * 10) / 10
              const within = (b, c, tol = 2) =>
                b.left >= c.left - tol && b.right <= c.right + tol && b.top >= -1

              if (kind === 'login') {
                const screen = document.querySelector('.login-screen')
                const card = document.querySelector('.auth-card')
                if (!screen) return { ok: false, message: '未找到 .login-screen（登录外壳）' }
                if (!card) return { ok: false, message: '未找到 .auth-card' }
                const cb = card.getBoundingClientRect()
                if (cb.width < 300 || cb.width > 520) problems.push(`登录面板宽 ${rounded(cb.width)}px 超出 300–520`)
                if (cb.right > doc.clientWidth + 1 || cb.left < -1) problems.push('登录面板超出视口')
                if (!document.querySelector('.login-intro')) problems.push('未找到 .login-intro')
                return {
                  ok: problems.length === 0,
                  message: problems.join('；'),
                  count: 2,
                  heading: document.querySelector('h1')?.textContent?.trim().slice(0, 30) || '',
                }
              }

              if (kind === 'welcome') {
                const screen = document.querySelector('.welcome-screen')
                if (!screen) return { ok: false, message: '未找到 .welcome-screen' }
                if (!document.querySelector('.welcome-header')) problems.push('未找到欢迎页页头')
                return {
                  ok: problems.length === 0,
                  message: problems.join('；'),
                  count: 1,
                  heading: document.querySelector('h1')?.textContent?.trim().slice(0, 30) || '',
                }
              }

              if (kind === 'reader') {
                const modal = document.querySelector('.modal.reader')
                if (!modal) return { ok: false, message: '打开 ?read= 后未找到 .modal.reader' }
                const mb = modal.getBoundingClientRect()
                if (mb.width > 902) problems.push(`阅读器宽 ${rounded(mb.width)}px 超过 900px`)
                if (mb.height > doc.clientHeight + 1) problems.push('阅读器高度超出视口')
                const body = modal.querySelector('.reading-body')
                if (!body) problems.push('未找到阅读器正文区')
                return {
                  ok: problems.length === 0,
                  message: problems.join('；'),
                  count: 1,
                  heading: modal.querySelector('.modal-head h3')?.textContent?.trim().slice(0, 30) || '',
                }
              }

              const cont = document.querySelector('.main.container')
              if (!cont) return { ok: false, message: '未找到 .main.container（可能被重定向或页面未渲染）' }
              const cr = cont.getBoundingClientRect()
              const cw = Math.round(cr.width)
              const rootStyle = getComputedStyle(document.documentElement)
              const gap = parseFloat(rootStyle.getPropertyValue('--gap-block')) || 24

              const selector = [
                '.subpage > .page-heading',
                '.subpage .page-panel',
                '.subpage .page-list',
                '.subpage .page-card-grid',
                '.subpage .page-layout-two',
                '.subpage .page-stats',
                '.hero',
                '.section',
                '.feedback-band',
              ].join(', ')
              const all = [...cont.querySelectorAll(selector)]
              // 只取最外层匹配块，避免父块与嵌套子块重复计数
              const blocks = all.filter((el) => !all.some((other) => other !== el && other.contains(el)))
              if (!blocks.length) return { ok: false, message: '没有匹配到可测量的内容块' }

              const measured = []
              for (const el of blocks) {
                const b = el.getBoundingClientRect()
                if (b.width < 40) continue
                const title =
                  el.querySelector('h1, h2, h3')?.textContent?.trim().slice(0, 12) ||
                  (el.className && String(el.className).split(/\s+/)[0]) ||
                  el.tagName.toLowerCase()
                measured.push({ el, b, title })
                if (!within(b, cr)) {
                  problems.push(
                    `「${title}」越出容器边界（left=${rounded(b.left)} right=${rounded(b.right)} 容器 ${rounded(cr.left)}–${rounded(cr.right)}）`
                  )
                }
              }
              if (!measured.length) return { ok: false, message: '内容块宽度全部异常（<40px）' }

              const isLayoutCell = (el) => !!el.closest('.page-layout-two, .page-card-grid, .page-layout-grid')
              for (const { el, b, title } of measured) {
                if (isLayoutCell(el)) continue
                if (Math.abs(b.width - cw) > 2) {
                  problems.push(`「${title}」宽 ${rounded(b.width)}px，未铺满容器 ${cw}px（非网格子项）`)
                }
              }

              for (const grid of cont.querySelectorAll('.page-layout-two, .page-card-grid')) {
                const kids = [...grid.children].filter((k) => k.getBoundingClientRect().width >= 40)
                if (!kids.length) continue
                const widthList = kids.map((k) => Math.round(k.getBoundingClientRect().width))
                if (Math.max(...widthList) - Math.min(...widthList) > 2) {
                  problems.push(`并排栏宽不等：${widthList.join(' / ')}`)
                }
                const gb = grid.getBoundingClientRect()
                const gs = getComputedStyle(grid)
                const colGap = parseFloat(gs.columnGap) || gap
                // 网格会换行（如 7 张卡片 3 列排两行）：按行核对每行总宽，不能把所有子项宽度相加
                const rows = new Map()
                for (const k of kids) {
                  const r = k.getBoundingClientRect()
                  const key = Math.round(r.top / 4)
                  if (!rows.has(key)) rows.set(key, [])
                  rows.get(key).push(r)
                }
                for (const row of rows.values()) {
                  if (row.length < 2) continue
                  const cols = row.length
                  const expected = cols * widthList[0] + colGap * (cols - 1)
                  if (Math.abs(expected - gb.width) > 3) {
                    problems.push(`${cols} 列总宽 ${Math.round(expected)} 与网格宽 ${Math.round(gb.width)} 不一致（gap=${colGap}）`)
                  }
                }
              }

              return {
                ok: problems.length === 0,
                message: [...new Set(problems)].join('；'),
                count: measured.length,
                heading: document.querySelector('h1')?.textContent?.trim().slice(0, 30) || '',
              }
            },
            { kind: route.kind }
          )
        }
      } catch (err) {
        verdict = { ok: false, message: `执行异常：${err?.message || err}` }
      }

      checked++
      const label = route.name.padEnd(18)
      if (verdict.ok) {
        console.log(`  ✓ ${label} 块=${verdict.count}  标题=${verdict.heading || '—'}`)
      } else {
        failures++
        console.log(`  ✗ ${label} ${verdict.message}`)
      }
    }
    await ctx.close()
  }
} finally {
  await browser.close()
}

console.log(
  failures
    ? `\n${failures} 项布局检查未通过（共检查 ${checked} 项）`
    : `\n布局检查通过：${checked} 项（${widths.length} 个视口）`
)
process.exit(failures ? 1 : 0)
