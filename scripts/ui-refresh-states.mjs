/**
 * 关键状态截图（计划 §8.3：另补登录错误、搜索展开、空态、权限失败等状态）。
 * 输出到 tmp-shots/ui-refresh/states/，覆盖 1440 与 390 两个宽度：
 * 搜索面板、完整搜索结果、空搜索结果、无权限提示（管理员页被学生访问）、
 * 长文编辑页、规划试算结果、论坛讨论详情、个人中心最近阅读。
 *
 * 用法：node scripts/ui-refresh-states.mjs
 */
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from 'playwright-core'
import { CHROME_PATH, PREVIEW_BASE, API_BASE, signInPage } from './lib/session.mjs'

const OUT = path.resolve('tmp-shots/ui-refresh/states')
fs.mkdirSync(OUT, { recursive: true })

let browser
let failures = 0
async function shot(page, name) {
  await page.waitForTimeout(600)
  await page.screenshot({ path: path.join(OUT, `${name}.png`) })
  console.log(`✓ ${name}.png`)
}

try {
  browser = await chromium.launch({
    executablePath: CHROME_PATH,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  })
  for (const width of [1440, 390]) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 } })
    const page = await ctx.newPage()
    page.on('pageerror', (e) => { failures++; console.error(`页面异常 ${width}: ${e.message}`) })

    // 搜索面板与完整结果（学生）
    await signInPage(page, 'student')
    await page.goto(`${PREVIEW_BASE}/notes`, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(800)
    await page.keyboard.press('Control+k')
    await page.waitForSelector('.search-panel')
    await page.fill('#globalSearchPanelInput', 'Python')
    await page.waitForTimeout(1100)
    await shot(page, `search-panel-${width}`)
    await page.locator('.search-panel').getByRole('button', { name: /^搜索$/ }).click()
    await page.waitForSelector('.search-results-page')
    await shot(page, `search-results-${width}`)
    await page.goto(`${PREVIEW_BASE}/notes?search=1&q=zzzz_no_such_term_zzzz&type=all&page=1`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('.search-results-page')
    await page.waitForTimeout(900)
    await shot(page, `search-empty-${width}`)

    // 长文编辑页
    await page.goto(`${PREVIEW_BASE}/notes/new`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('#noteEditorTitle')
    await page.fill('#noteEditorTitle', '实验三：节点电压法')
    await page.fill('#noteEditorBody', '## 实验目标\n\n验证节点电压法。\n\n```text\nU1 = 6V\n```')
    await shot(page, `note-editor-${width}`)

    // 规划试算结果
    await page.goto(`${PREVIEW_BASE}/planner`, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(600)
    await page.fill('#planGoal', '学习 C 语言')
    await page.selectOption('#planHours', '3')
    await page.selectOption('#planDuration', '4')
    await page.getByRole('button', { name: /生成学习计划草案/ }).click()
    await page.waitForSelector('#planOutput', { timeout: 8000 })
    await shot(page, `planner-trial-${width}`)

    // 论坛讨论详情
    await page.goto(`${PREVIEW_BASE}/forum`, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(800)
    const detailBtn = page.getByRole('button', { name: '查看讨论' })
    if (await detailBtn.count()) {
      await detailBtn.first().click()
      await page.waitForSelector('.forum-post-body')
      await shot(page, `forum-detail-${width}`)
    }

    // 个人中心最近阅读
    await page.goto(`${PREVIEW_BASE}/profile?tab=learning`, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(700)
    await shot(page, `profile-learning-${width}`)

    // 无权限提示：学生直接访问 /admin 被守卫拦回首页并提示
    await page.goto(`${PREVIEW_BASE}/admin`, { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(700)
    await shot(page, `forbidden-redirect-${width}`)

    // 登录错误状态（游客）
    await page.evaluate(() => localStorage.removeItem('campus-auth'))
    await page.goto(`${PREVIEW_BASE}/login`, { waitUntil: 'domcontentloaded' })
    await page.waitForSelector('input[type="password"]')
    await page.fill('input[type="password"]', 'wrong-password-for-screenshot')
    const accountInput = page.locator('input').first()
    await accountInput.fill('student@campus.test')
    await page.locator('form button[type="submit"]').first().click().catch(() => {})
    await page.waitForTimeout(900)
    await shot(page, `login-error-${width}`)

    await ctx.close()
  }
} catch (err) {
  failures++
  console.error(`✗ 状态截图失败：${err?.message || err}`)
} finally {
  await browser?.close()
}
console.log(failures ? `失败 ${failures} 项` : '状态截图完成')
if (failures) process.exitCode = 1
