// 仅由 test_release_browser.py 在隔离测试库运行；页面与落库结果由 pytest 统一断言。
import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { createServer } from 'vite'
import { chromium } from 'playwright-core'

const port = Number(process.argv[2])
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
const errors = []
const findings = []
const visited = new Set()
let browser, base
const button = (parent, name) => parent.getByRole('button', { name, exact: true })
const card = (page, title) => page.locator('article').filter({ hasText: title })

async function visit(page, path) {
  await page.goto(base + path, { waitUntil: 'networkidle' })
  assert.equal(new URL(page.url()).pathname, path)
  assert.ok((await page.locator('h1').first().textContent()).trim(), path)
  visited.add(path)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  if (overflow > 1) findings.push(`${path} 页面横向溢出 ${overflow}px`)
}

async function session(role, width, register = false) {
  const page = await browser.newPage({ viewport: { width, height: 900 } })
  page.setDefaultTimeout(8000)
  page.on('pageerror', err => errors.push(err.message))
  page.on('response', res => {
    if (res.status() >= 400) errors.push(`${res.status()} ${new URL(res.url()).pathname}`)
  })
  if (register) await visit(page, '/welcome')
  await visit(page, '/login')
  if (register) {
    await page.getByText('注册账号', { exact: true }).click()
    await page.locator('#authRemember').waitFor({ state: 'detached' })
    await page.locator('#authDisplayName').fill('内测新同学')
    await page.locator('#authConfirmPassword').fill(password)
    await page.locator('#authAgreement').check()
  }
  await page.locator('#authIdentifier').fill(register ? 'trial@example.test' : `${role}@campus.test`)
  await page.locator('#authPassword').fill(password)
  await page.locator('.auth-submit').click()
  await page.waitForURL(base + (role === 'student' ? '/' : '/' + role))
  return page
}

async function write(page, method, suffix, trigger) {
  const [response] = await Promise.all([
    page.waitForResponse(res => res.request().method() === method && res.url().endsWith(suffix)),
    trigger(),
  ])
  assert.ok(response.ok(), `${method} ${suffix}: ${response.status()}`)
  return response.json()
}

async function confirmAdmin(page, row, suffix) {
  await row.locator('#adminReason').fill('课程调整，核对历史记录')
  await write(page, 'PATCH', suffix, () => row.locator('.admin-reason button').last().click())
  await row.locator('.admin-reason').waitFor({ state: 'detached' })
  await page.reload({ waitUntil: 'networkidle' })
}

try {
  await site.listen()
  base = `http://127.0.0.1:${site.httpServer.address().port}`
  browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  })
  const trial = await session('student', 390, true)
  await visit(trial, '/profile')
  await button(trial, '退出登录').click()
  await trial.waitForURL(base + '/login')
  await trial.close()

  const student = await session('student', 390)
  await visit(student, '/')
  await student.locator('#globalSearch').fill('基尔霍夫')
  await student.locator('.search-btn').click()
  await student.locator('.search-dropdown-item').filter({ hasText: '基尔霍夫定律笔记' }).click()
  await student.locator('.modal').getByText('节点电流实验正文').waitFor()
  await visit(student, '/profile')
  await student.locator('#profileDirection').fill('电路设计')
  await student.locator('#profileBio').fill('记录实验过程')
  await student.locator('#profileDisplayName').fill('电路同学')
  await write(student, 'PUT', '/learning/profile', () => button(student, '保存资料').click())
  for (const [path, title] of [
    ['/resources', '电路教材入口'], ['/cases', '课程案例样本'],
    ['/forum', '电路研习组'], ['/notes', '基尔霍夫定律笔记'],
  ]) {
    await visit(student, path)
    const detail = card(student, title).locator('.open-card')
    await detail.click()
    try {
      await student.getByRole('dialog').filter({ hasText: title }).waitFor({ timeout: 2000 })
      if (path === '/resources') {
        assert.equal(await student.locator('.modal a').getAttribute('href'), 'https://example.test/course')
      }
      if (path === '/notes') await student.locator('.modal').getByText('节点电流实验正文').waitFor()
      await student.keyboard.press('Escape')
    } catch (err) {
      if (err.name !== 'TimeoutError') throw err
      findings.push(`${path} 详情未显示：${await detail.getAttribute('data-item')}`)
    }
  }
  await write(student, 'PUT', '/saved/note', () => button(card(student, '基尔霍夫定律笔记'), '收藏').click())
  const second = await session('student', 1440)
  await visit(second, '/profile')
  assert.equal(await second.locator('#profileDisplayName').inputValue(), '电路同学')
  assert.equal(await second.locator('#profileDirection').inputValue(), '电路设计')
  assert.equal(await second.locator('#profileBio').inputValue(), '记录实验过程')
  await visit(second, '/notes')
  await button(card(second, '基尔霍夫定律笔记'), '已收藏').waitFor()
  await write(second, 'DELETE', '/saved/note', () => button(second, '取消收藏').click())
  await student.reload({ waitUntil: 'networkidle' })
  await button(card(student, '基尔霍夫定律笔记'), '收藏').waitFor()
  console.log('注册、退出、搜索读正文、资料与收藏跨会话回读完成')

  const mine = student.locator('.page-list-row').filter({ hasText: '我的课堂笔记' })
  await write(student, 'POST', '/mine/withdraw', () => button(mine, '下架').click())
  await student.reload({ waitUntil: 'networkidle' })
  await mine.getByText('已下架').waitFor()
  await button(mine, '编辑并重新审核').click()
  await student.locator('#editNoteBody').fill('修改后的课堂笔记')
  // 仅模拟第二步送审未送达，草稿保存仍走真实 MySQL。
  await student.route('**/api/moderation/check', route => route.abort('failed'))
  await write(student, 'PATCH', '/mine/note', () => button(student, '保存并重新提交审核').click())
  await student.locator('.toast.show').filter({ hasText: /笔记|送审|审核/ }).waitFor()
  const message = await student.locator('.toast').textContent()
  if (!/失败|未送审|未提交|未能|重试/.test(message)) findings.push(`送审断网：${message}`)
  await student.reload({ waitUntil: 'networkidle' })
  await mine.getByText('草稿', { exact: true }).waitFor()

  // 独立新稿测试，不改变上方断网样本；后者依然需要在数据库里保持零案件。
  await student.unroute('**/api/moderation/check')
  await student.locator('[data-create="note"]').first().click()
  const dialog = student.getByRole('dialog')
  await dialog.locator('[name=title]').fill('独立存稿实验')
  await dialog.locator('[name=content]').fill('新建断网后正文仍在')
  await student.route('**/api/resources', route => route.abort('failed'), { times: 1 })
  await button(dialog, '仅保存草稿').click()
  await dialog.getByRole('alert').waitFor()
  assert.equal(await dialog.locator('[name=title]').inputValue(), '独立存稿实验')
  assert.equal(await dialog.locator('[name=content]').inputValue(), '新建断网后正文仍在')
  const draft = await write(student, 'POST', '/api/resources', () => button(dialog, '仅保存草稿').click())
  assert.equal(draft.status, 'draft')
  await dialog.waitFor({ state: 'hidden' })
  const saved = student.locator('.page-list-row').filter({ hasText: '独立存稿实验' })
  await saved.getByText('草稿', { exact: true }).waitFor()
  await button(saved, '编辑并重新审核').click()
  await student.locator('#editNoteBody').fill('重新编辑后保留的正文')
  await student.route(`**/api/resources/${draft.resource_id}/note`, route => route.abort('failed'), { times: 1 })
  await button(student, '仅保存草稿').click()
  await student.locator('.toast.show').filter({ hasText: '保存失败' }).waitFor()
  assert.equal(await student.locator('#editNoteBody').inputValue(), '重新编辑后保留的正文')
  const updated = await write(student, 'PATCH', `/${draft.resource_id}/note`, () => button(student, '仅保存草稿').click())
  assert.equal(updated.version, 2)
  await student.reload({ waitUntil: 'networkidle' })
  await student.route('**/api/moderation/check', route => route.abort('failed'), { times: 1 })
  await button(saved, '提交当前草稿').click()
  await student.locator('.toast.show').filter({ hasText: '送审未能确认' }).waitFor()
  const retry = await write(student, 'POST', '/moderation/check', () => button(saved, '提交当前草稿').click())
  assert.ok(retry.data.case_id)
  await student.reload({ waitUntil: 'networkidle' })
  await saved.getByText('审核中', { exact: true }).waitFor()
  console.log('断网保留新建和编辑输入、仅存草稿、原版本送审重试通过')

  await visit(student, '/competitions')
  await student.getByText('竞赛样本', { exact: true }).waitFor()
  await visit(student, '/planner')
  await visit(student, '/forum')
  const request = await write(student, 'POST', '/lab/members',
    () => button(card(student, '电路研习组'), '申请加入').click())
  assert.equal(request.status, 'pending')
  const teacher = await session('teacher', 1440)
  for (const path of ['/teacher', '/teacher/authorizations', '/teacher/tasks', '/teacher/content',
    '/teacher/reviews', '/teacher/groups']) {
    await visit(teacher, path)
    if (path === '/teacher/content') await teacher.getByText('当前身份没有校级内容管理权限').waitFor()
    if (path === '/teacher/reviews' && await teacher.getByText('智能硬件项目实践复盘').first().isVisible()) {
      findings.push('空推荐队列显示内置案例')
    }
  }
  const decision = await write(teacher, 'POST', `/${request.request_id}/handle`,
    () => button(teacher.locator('.page-list-row').filter({ hasText: '电路同学' }), '通过').click())
  assert.equal(decision.status, 'approved')
  await teacher.reload({ waitUntil: 'networkidle' })
  await teacher.locator('#ruleInput').fill('先读教材\n附实验记录')
  await write(teacher, 'PATCH', '/groups/lab', () => button(teacher, '保存规则').click())
  await teacher.locator('#pinnedTitle').fill('周五实验课')
  await teacher.locator('#pinnedBody').fill('带实验板')
  await write(teacher, 'POST', '/lab/notices', () => button(teacher, '发布置顶通知').click())
  await teacher.reload({ waitUntil: 'networkidle' })
  await teacher.getByText('周五实验课', { exact: true }).waitFor()
  assert.equal(await teacher.locator('#ruleInput').inputValue(), '先读教材\n附实验记录')
  await student.reload({ waitUntil: 'networkidle' })
  if (await button(card(student, '电路研习组'), '申请加入').isVisible()) findings.push('批准后仍显示申请加入')
  if (!await student.getByText('周五实验课').first().isVisible()) findings.push('论坛列表未展示组公告')
  await card(student, '电路研习组').getByText('带实验板', { exact: true }).waitFor()
  await card(student, '电路研习组').locator('.open-card').click()
  await student.getByRole('dialog').getByText('先读教材', { exact: true }).waitFor()
  await student.keyboard.press('Escape')
  console.log('跨角色申请、审批、组规与公告刷新回读完成')

  const admin = await session('admin', 1440)
  for (const path of ['/admin', '/admin/accounts', '/admin/reports', '/admin/feedback',
    '/admin/agents', '/admin/models', '/admin/audit', '/admin/notices']) await visit(admin, path)
  await button(admin, '新建官方通知').click()
  await admin.locator('#anTitle').fill('内测通知草稿')
  await admin.locator('#anBody').fill('只在测试库使用')
  await button(admin, '保存为草稿').click()
  await admin.locator('#anTitle').waitFor({ state: 'hidden' })
  await admin.reload({ waitUntil: 'networkidle' })
  if (!await admin.getByText('内测通知草稿').first().isVisible()) findings.push('管理员通知草稿刷新后未显示')
  await visit(admin, '/admin')
  await button(admin, '审核待发布内容').click()
  const review = admin.locator('.review-card').filter({ hasText: '实验读数复核' })
  await button(review, '查看送审稿 v1').click()
  await review.getByText('复核后的电压记录', { exact: true }).waitFor()
  await button(review, '通过').click()
  await write(admin, 'POST', '/review-note/review', () => button(review, '确认通过').click())
  await visit(second, '/notes')
  await card(second, '实验读数复核').locator('.open-card').click()
  await second.getByRole('dialog').getByText('复核后的电压记录', { exact: true }).waitFor()
  console.log('管理员核对送审全文并通过、学生新会话读取发布正文通过')
  await visit(admin, '/admin/rules')
  const rule = admin.locator('.review-card').filter({ hasText: '内容长度超限' })
  await button(rule, '修改规则').click()
  await rule.locator('#ruleBody-length').fill('limit = 9000')
  await confirmAdmin(admin, rule, '/rules/length')
  assert.equal(await rule.locator('pre').textContent(), 'limit = 9000')
  await button(rule, '回滚到上一版本').click()
  await confirmAdmin(admin, rule, '/rules/length')
  assert.equal(await rule.locator('pre').textContent(), 'limit = 20000')
  await visit(admin, '/admin/config')
  for (const [name, action, target, suffix] of [
    ['实验课', '停用并迁移', 'new', '/category/old'], ['电工', '停用并合并', 'b', '/tag/a'],
  ]) {
    const row = admin.locator('.page-list-row').filter({ hasText: name })
    await button(row, action).click()
    if (target === 'new') await row.getByText('迁移到替代分类', { exact: true }).click()
    await row.locator('select').selectOption(target)
    await confirmAdmin(admin, row, suffix)
    await button(row, '重新启用').waitFor()
  }
  console.log(`规则修改与回滚、分类迁移、标签去重合并完成；访问 ${visited.size} 个路由`)
  console.log('待复核项：', findings)
  assert.deepEqual(errors, [])
  await writeFile(process.argv[3], JSON.stringify(findings), { flag: 'wx' })
} finally {
  await browser?.close()
  await site.close()
}
