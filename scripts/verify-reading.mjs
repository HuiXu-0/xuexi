import assert from 'node:assert/strict'
import { join } from 'node:path'
import { createServer } from 'vite'
import { chromium } from 'playwright-core'

const port = Number(process.argv[2])
const directory = process.argv[3]
const password = process.env.TEST_LOGIN_PASSWORD
assert(Number.isInteger(port) && port > 0 && password && process.env.APP_ENV === 'test')
const site = await createServer({
  base: '/',
  define: { 'import.meta.env.VITE_API_BASE': JSON.stringify('/backend') },
  server: {
    host: '127.0.0.1', port: 0, hmr: false,
    proxy: { '/backend': { target: `http://127.0.0.1:${port}`, rewrite: p => p.slice(8) } },
  },
})
let browser, base
const errors = []
const button = (page, name) => page.getByRole('button', { name, exact: true })
async function login(role, width) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, reducedMotion: 'reduce' })
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`${base}/login`, { waitUntil: 'networkidle' })
  await page.locator('#authIdentifier').fill(`${role}@campus.test`)
  await page.locator('#authPassword').fill(password)
  await page.locator('.auth-submit').click()
  await page.waitForURL(base + (role === 'student' ? '/' : `/${role}`))
  return page
}
async function capture(page, name) {
  await page.locator('h1').first().waitFor()
  await page.waitForLoadState('networkidle')
  await page.screenshot({ path: join(directory, `${name}-${page.viewportSize().width}.png`), animations: 'disabled' })
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  if (overflow > 1) errors.push(`${name} ${page.viewportSize().width} 横向溢出 ${overflow}px`)
  console.log(name, page.viewportSize().width, 'overflow', overflow)
}
try {
  await site.listen()
  base = `http://127.0.0.1:${site.httpServer.address().port}`
  browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe' })
  const visitor = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' })
  visitor.setDefaultTimeout(8000)
  await visitor.goto(`${base}/login`, { waitUntil: 'networkidle' })
  await visitor.getByText('注册账号', { exact: true }).click()
  await visitor.locator('#authRemember').waitFor({ state: 'detached' })
  await visitor.locator('#authIdentifier').fill('local@example.test')
  await visitor.locator('#authDisplayName').fill('课堂测试')
  await visitor.locator('#authPassword').fill('abc1234')
  await visitor.locator('.auth-submit').click()
  await visitor.locator('#err-password').filter({ hasText: '8 位' }).waitFor()
  assert.equal(await visitor.evaluate(() => document.activeElement.id), 'authPassword')
  await visitor.close()
  const page = await login('student', 390)
  const teacher = await login('teacher', 390)
  const admin = await login('admin', 390)
  const dialog = page.getByRole('dialog')
  const search = page.locator('#globalSearch')
  const result = page.locator('.search-dropdown-item').filter({ hasText: '节点电压法' }).first()
  const offlineOnce = (tab, url) => tab.route(url, route => route.abort('failed'), { times: 1 })
  const focusIs = locator => locator.evaluate(el => el === document.activeElement)
  const viewport = (width) => ({ width, height: width === 390 ? 844 : 900 })
  async function checkReachable(locator) {
    assert.ok(await locator.evaluate(el => {
      const r = el.getBoundingClientRect()
      const x = r.x + r.width / 2, y = r.y + r.height / 2
      return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight &&
        el.contains(document.elementFromPoint(x, y))
    }), `操作被遮挡：${await locator.innerText()}`)
  }
  for (const width of [390, 780, 1020, 1440]) {
    const suffix = width === 390 ? '?device=mobile' : ''
    for (const tab of [page, teacher, admin]) await tab.setViewportSize(viewport(width))
    await page.goto(base + '/' + suffix, { waitUntil: 'networkidle' })
    await capture(page, 'home')
    await search.fill('节点电压法')
    await search.press('Enter')
    await result.waitFor()
    await result.focus()
    if (width === 390) await offlineOnce(page, '**/api/resources/lab')
    await result.press('Enter')
    if (width === 390) {
      await dialog.getByRole('alert').waitFor()
      await button(dialog, '重新读取').click()
    }
    await dialog.getByText(/选择参考节点/).waitFor()
    await button(dialog, width === 390 ? '收藏' : '取消收藏').waitFor()
    await capture(page, 'reader')
    await checkReachable(button(dialog, '关闭'))
    await checkReachable(button(dialog, '关闭详情'))
    if (width === 390) {
      await offlineOnce(page, '**/api/resources/saved/lab')
      await button(dialog, '收藏').click()
      await button(dialog, '刷新收藏').click()
      await button(dialog, '收藏').click()
      await button(dialog, '取消收藏').waitFor()
    }
    await button(dialog, '关闭').focus()
    await page.keyboard.press('Shift+Tab')
    assert.ok(await focusIs(button(dialog, '取消收藏')))
    await page.keyboard.press('Tab')
    assert.ok(await focusIs(button(dialog, '关闭')))
    if (width === 390) await page.goBack()
    else await page.keyboard.press('Escape')
    await dialog.waitFor({ state: 'hidden' })
    assert.equal(await search.inputValue(), '节点电压法')
    assert.ok(await focusIs(result), '关闭详情应回到原搜索结果')
    if (width === 390) {
      await page.goForward()
      await dialog.getByText(/选择参考节点/).waitFor()
      await button(dialog, '关闭详情').click()
      await dialog.waitFor({ state: 'hidden' })
      assert.equal(await search.inputValue(), '节点电压法')
      await search.press('Escape')
      await page.locator('#searchResults').waitFor({ state: 'hidden' })
    }
    await page.goto(`${base}/notes${suffix}`, { waitUntil: 'networkidle' })
    await page.locator('article').filter({ hasText: '节点电压法' }).getByText('许可：保留所有权利', { exact: true }).waitFor()
    await capture(page, 'notes')
    await page.locator('#saved').getByText(/节点电压法/).first().waitFor()
    if (width === 390) {
      const more = page.locator('.more-mine')
      await offlineOnce(page, '**/api/resources?*offset=10')
      await more.click()
      await page.locator('#mine [role=alert]').waitFor()
      assert.equal(await page.locator('.mine-row').count(), 10)
      for (const count of [20, 30, 40, 50, 55]) {
        await more.click()
        await page.locator('.mine-row').nth(count - 1).waitFor()
      }
      assert.equal(await more.count(), 0)
      assert.equal(new Set(await page.locator('.mine-row strong').allTextContents()).size, 55)
      await page.locator('article').filter({ hasText: 'ADC0123456789' }).locator('.open-card').click()
      await dialog.getByText(/测量值/).waitFor()
      await capture(page, 'long-title')
      await checkReachable(button(dialog, '关闭'))
      await button(dialog, '关闭详情').click()
      await dialog.waitFor({ state: 'hidden' })
    }
    await teacher.goto(`${base}/teacher/groups${suffix}`, { waitUntil: 'networkidle' })
    await capture(teacher, 'groups')
    await admin.goto(`${base}/admin/notices${suffix}`, { waitUntil: 'networkidle' })
    await button(admin, '新建官方通知').click()
    await capture(admin, 'notices')
    assert.ok(await focusIs(admin.locator('#anTitle')))
    if (width === 390) await checkReachable(button(admin, '保存为草稿'))
  }
  const second = await login('student', 390)
  await second.locator('.continue-row').filter({ hasText: '节点电压法' }).click()
  await second.getByRole('dialog').getByText(/选择参考节点/).waitFor()
  await second.reload({ waitUntil: 'networkidle' })
  await second.getByRole('dialog').getByText(/选择参考节点/).waitFor()
  await second.keyboard.press('Escape')
  await second.getByRole('dialog').waitFor({ state: 'hidden' })
  await second.locator('.continue-heading a').click()
  await second.locator('#saved').waitFor()
  await second.waitForFunction(() => document.activeElement?.id === 'saved')
  await button(second, '全局搜索').click()
  await second.waitForFunction(() => document.activeElement?.id === 'globalSearch')
  await teacher.locator('#ruleInput').fill('附上实验记录')
  await button(teacher, '编辑信息').click()
  await teacher.waitForFunction(() => document.activeElement?.id === 'groupName')
  await teacher.locator('#groupName').fill('电路实验小组')
  await button(teacher, '保存信息').click()
  await teacher.locator('.group-card').filter({ hasText: '电路实验小组' }).waitFor()
  assert.equal(await teacher.locator('#ruleInput').inputValue(), '附上实验记录')
  await offlineOnce(teacher, '**/api/forum/groups/lab-group')
  await button(teacher, '保存规则').click()
  await teacher.locator('.toast.show').filter({ hasText: '规则保存失败' }).waitFor()
  assert.equal(await teacher.locator('#ruleInput').inputValue(), '附上实验记录')
  await button(teacher, '保存规则').click()
  await teacher.locator('.toast.show').filter({ hasText: '已保存' }).waitFor()
  assert.equal(await teacher.locator('#ruleInput').inputValue(), '附上实验记录')
  await admin.locator('#anTitle').fill('实验室开放时间')
  await admin.locator('#anBody').fill('周三下午开放。')
  await offlineOnce(admin, '**/api/resources')
  await button(admin, '保存为草稿').click()
  await admin.locator('form [role=alert]').waitFor()
  assert.equal(await admin.locator('#anBody').inputValue(), '周三下午开放。')
  await button(admin, '保存为草稿').click()
  await admin.getByText('实验室开放时间', { exact: true }).waitFor()
  assert.deepEqual(errors, [])
  console.log('三端四宽度、长标题、55 篇同时间草稿、断网重试、跨会话收藏、前进后退与焦点检查完成')
} finally {
  await browser?.close()
  await site.close()
}
