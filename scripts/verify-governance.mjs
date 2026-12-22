// 仅由 backend/tests/test_governance_browser.py 提供临时的本机测试后端。
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { chromium } from 'playwright-core'

const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && process.env.TEST_LOGIN_PASSWORD)
const site = await createServer({
  base: '/',
  define: { 'import.meta.env.VITE_API_BASE': JSON.stringify('/backend') },
  server: {
    host: '127.0.0.1', port: 0, hmr: false,
    proxy: { '/backend': { target: `http://127.0.0.1:${port}`, rewrite: p => p.slice(8) } },
  },
})
const errors = []
let browser
try {
  await site.listen()
  const base = `http://127.0.0.1:${site.httpServer.address().port}`
  browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  })
  async function login(role, width) {
    const page = await browser.newPage({ viewport: { width, height: 950 } })
    page.setDefaultTimeout(8000)
    page.on('pageerror', e => errors.push(e.message))
    page.on('response', res => {
      if (res.status() >= 400 && !(res.status() === 409 && res.url().endsWith('/api/reports'))) {
        errors.push(`${res.status()} ${res.url()}`)
      }
    })
    await page.goto(`${base}/login`)
    await page.locator('#authIdentifier').fill(role)
    await page.locator('#authPassword').fill(process.env.TEST_LOGIN_PASSWORD)
    await page.locator('.auth-submit').click()
    try {
      await page.waitForURL(base + (role === 'student' ? '/' : '/admin'))
    } catch (err) {
      console.error('登录未完成', role, errors, await page.locator('.auth-notice, .auth-error').allTextContents())
      throw err
    }
    return page
  }

  const student = await login('student', 390)
  const form = student.locator('.modal form')
  async function submit(reason) {
    await form.locator('[name=reasonText]').fill(reason)
    await form.locator('[type=submit]').click()
  }
  await student.locator('[data-create=feedbackBug]').click()
  await submit('首页实验步骤无法显示')
  await form.waitFor({ state: 'detached' })
  await student.goto(`${base}/profile`)
  await student.getByText('首页实验步骤无法显示').waitFor()
  await student.getByText('审核说明：请补充作品授权').waitFor()
  for (const duplicate of [false, true]) {
    await student.locator('[data-create=reportContent]').click()
    await form.locator('[name=targetId]').fill('实验记录')
    await submit('实验资料页码错误')
    if (duplicate) {
      await form.getByRole('alert').waitFor()
      assert.equal(await form.locator('[name=reasonText]').inputValue(), '实验资料页码错误')
      await form.getByText('取消').click()
    }
    await form.waitFor({ state: 'detached' })
  }
  await student.getByText('对此申诉').click()
  assert.equal(await form.locator('[name=caseId]').inputValue(), 'e2e-case')
  await submit('作品授权已经补充')
  await form.waitFor({ state: 'detached' })
  await student.getByText('作品授权已经补充').waitFor()

  const admin = await login('admin', 1440)
  async function decide(text, action, reason) {
    const card = admin.locator('.review-card').filter({ hasText: text })
    await card.getByRole('button', { name: action, exact: true }).click()
    await card.locator('#adminReason').fill(reason)
    await card.locator('.admin-reason button').last().click()
    await card.locator('.admin-reason').waitFor({ state: 'detached' })
  }
  await admin.goto(`${base}/admin/feedback`)
  await decide('首页实验步骤无法显示', '开始处理', '核对演示材料')
  await admin.reload()
  await decide('首页实验步骤无法显示', '标记已处理', '已恢复步骤')
  await admin.goto(`${base}/admin/reports`)
  await decide('实验资料页码错误', '开始核实', '正在核对页码')
  await decide('实验资料页码错误', '处理举报', '已更正页码')
  await decide('实验资料页码错误', '结案', '归档记录')
  await decide('作品授权已经补充', '支持申诉', '授权材料齐全')
  await student.reload()
  for (const text of ['已恢复步骤', '已更正页码', '授权材料齐全', '待人工复核']) {
    await student.getByText(text).first().waitFor()
  }
  assert.equal(await student.getByText('归档记录').count(), 0)
  await student.goto(`${base}/planner`)
  await student.getByText('开始任务', { exact: true }).click()
  await student.getByText('标记已完成', { exact: true }).click()
  const completed = student.locator('.plan-step .admin-item-chip').filter({ hasText: '已完成' })
  await completed.waitFor()
  await student.reload()
  await completed.waitFor()
  assert.deepEqual(errors, [])
  console.log('学生移动端 → 管理员桌面端 → 刷新回读：反馈、举报、申诉、任务进度通过')
} finally {
  await browser?.close()
  await site.close()
}
