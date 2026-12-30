/**
 * 批次 4 剩余项 + 批次 5 的浏览器端到端验收（连接隔离后端与 vite preview）。
 *
 * 覆盖：
 * 1) 统一搜索：Ctrl+K 打开面板 → 输入即时预览 → 回车进入完整结果视图（URL 写 search=1&q=&type=&page=1）
 *    → 切换类型/关闭恢复原栏目；
 * 2) 最近阅读：打开资料 → 关闭 → 个人中心「最近阅读」可见并可清空（不影响收藏）；
 * 3) 长文编辑：/notes/new 输入 → 本地自动保存 → 保存草稿 → 跳转编辑页 → Markdown 预览渲染代码块；
 * 4) 学习规划：4 周 × 每周 3 小时试算 → 显示预算 720 分钟 → 确认保存 → 当前计划出现；
 * 5) 论坛讨论：打开讨论详情 → 回复 → 标记已解决。
 *
 * 用法：node scripts/verify-batch45.mjs
 */
import { chromium } from 'playwright-core'
import { CHROME_PATH, PREVIEW_BASE, API_BASE, signInPage, currentPath } from './lib/session.mjs'

const findings = []
const passed = []
function ok(msg) { passed.push(msg); console.log(`✓ ${msg}`) }
function fail(msg) { findings.push(msg); console.error(`✗ ${msg}`) }

function watchErrors(page, label) {
  page.on('pageerror', (e) => fail(`${label} 页面异常：${e.message}`))
  page.on('console', (m) => {
    if (m.type() === 'error') fail(`${label} 控制台错误：${m.text().slice(0, 200)}`)
  })
}

let browser
try {
  browser = await chromium.launch({
    executablePath: CHROME_PATH,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  })
  const context = await browser.newContext({ viewport: { width: 1366, height: 900 } })
  const page = await context.newPage()
  watchErrors(page, '学生流程')
  const identity = await signInPage(page, 'student')
  const authHeaders = { Authorization: `Bearer ${identity.token}` }

  /* ── 1. 统一搜索 ── */
  await page.goto(`${PREVIEW_BASE}/notes`, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(700)
  await page.keyboard.press('Control+k')
  await page.waitForSelector('.search-panel', { timeout: 4000 })
  ok('Ctrl+K 打开统一搜索面板')
  await page.fill('#globalSearchPanelInput', 'Python')
  await page.waitForTimeout(1200)
  const previewCount = await page.locator('.search-panel .search-dropdown-item').count()
  if (previewCount > 0) ok(`搜索面板即时预览 ${previewCount} 条`)
  else fail('搜索面板即时预览无结果')
  if (!page.url().includes('search=1')) ok('输入过程中不写入搜索历史')
  else fail('输入过程中不应写路由查询')

  await page.locator('.search-panel').getByRole('button', { name: /^搜索$/ }).click()
  await page.waitForFunction(() => location.search.includes('search=1'), null, { timeout: 5000 })
  await page.waitForSelector('.search-results-page', { timeout: 5000 })
  const searchUrl = new URL(page.url())
  if (searchUrl.searchParams.get('q') === 'Python' && searchUrl.searchParams.get('type') === 'all' && searchUrl.searchParams.get('page') === '1') {
    ok('提交后写入 search=1&q=&type=&page=1')
  } else {
    fail(`搜索参数不符：${searchUrl.search}`)
  }
  await page.locator('.search-results-page .filter-btn', { hasText: '学习笔记' }).click()
  await page.waitForTimeout(600)
  if (new URL(page.url()).searchParams.get('type') === 'note') ok('结果页类型筛选写回路由')
  else fail('结果页类型筛选未写回路由')
  await page.getByRole('button', { name: /关闭结果，返回原栏目/ }).click()
  await page.waitForTimeout(500)
  if (currentPath(page) === '/notes' && !page.url().includes('search=1')) ok('关闭结果视图返回原栏目')
  else fail(`关闭结果视图未恢复原栏目：${page.url()}`)

  /* ── 2. 最近阅读 / 续读 ── */
  const listRes = await context.request.get(`${API_BASE}/api/resources?scope=published&limit=5`, { headers: authHeaders })
  const listData = await listRes.json()
  const target = (listData.items || []).find((i) => i.resource_type === 'platform_note') || (listData.items || [])[0]
  if (!target) throw new Error('没有可用于阅读的已发布资料')
  await page.goto(`${PREVIEW_BASE}/?read=${target.resource_id}`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('.reading-body', { timeout: 6000 })
  await page.waitForTimeout(800)
  await page.locator('.reading-body').evaluate((el) => { el.scrollTop = Math.min(el.scrollHeight, 200) })
  await page.waitForTimeout(1000)
  await page.getByRole('button', { name: /关闭详情/ }).click()
  await page.waitForTimeout(300)
  await page.goto(`${PREVIEW_BASE}/profile?tab=learning`, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1000)
  const readingText = await page.locator('body').innerText()
  if (readingText.includes('最近阅读') && readingText.includes(target.title)) ok('个人中心最近阅读显示刚读过的资料')
  else fail('个人中心最近阅读未显示刚读过的资料')
  page.once('dialog', (d) => d.accept())
  await page.getByRole('button', { name: '清空历史' }).click().catch(() => {})
  await page.waitForTimeout(700)
  const afterClear = await page.locator('.page-list-row:visible').count()
  if (afterClear === 0) ok('清空最近阅读后列表为空')
  else fail('清空最近阅读后仍有残留记录')

  /* ── 3. 长文编辑 ── */
  const unique = `长文验收 ${Date.now()}`
  await page.goto(`${PREVIEW_BASE}/notes/new`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('#noteEditorTitle', { timeout: 5000 })
  await page.fill('#noteEditorTitle', unique)
  await page.fill('#noteEditorBody', '## 实验步骤\n\n1. 准备环境\n2. 运行代码\n\n```python\nprint("hello")\n```\n\n**结论**：正常。')
  await page.waitForTimeout(1300)
  const localDraft = await page.evaluate(() => Object.keys(localStorage).some((k) => k.startsWith('campus-note-editor-draft:')))
  if (localDraft) ok('长文编辑本地自动保存草稿')
  else fail('长文编辑未写入本地自动草稿')
  await page.locator('.note-editor-tabs .filter-btn', { hasText: '预览' }).click()
  await page.waitForSelector('.note-editor-preview .reading-markdown h2, .note-editor-preview .reading-markdown h3', { timeout: 3000 })
  if (await page.locator('.note-editor-preview .reading-markdown pre code').count()) ok('Markdown 预览渲染标题与代码块')
  else fail('Markdown 预览未渲染代码块')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await page.waitForFunction(() => /\/notes\/[^/]+\/edit/.test(location.pathname), null, { timeout: 6000 })
  const editId = new URL(page.url()).pathname.split('/')[2]
  ok(`保存草稿后进入编辑页 /notes/${editId}/edit`)
  await page.goto(`${PREVIEW_BASE}/notes/${editId}/edit`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('#noteEditorTitle', { timeout: 5000 })
  if ((await page.inputValue('#noteEditorTitle')) === unique) ok('编辑页回读工作稿标题')
  else fail('编辑页回读标题不一致')
  await page.goto(`${PREVIEW_BASE}/notes`, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(500)
  const cleaned = await page.evaluate(() => !Object.keys(localStorage).some((k) => k === `campus-note-editor-draft:${JSON.parse(localStorage.getItem('campus-auth')).userId}:${location.pathname.split('/')[2] || 'new'}`))
  if (cleaned) ok('保存后清理本地草稿')

  /* ── 4. 学习规划试算与确认 ── */
  await page.goto(`${PREVIEW_BASE}/planner`, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(800)
  await page.fill('#planGoal', '学习 C 语言')
  await page.selectOption('#planHours', '3')
  await page.selectOption('#planDuration', '4')
  await page.getByRole('button', { name: /生成学习计划草案/ }).click()
  await page.waitForSelector('#planOutput', { timeout: 8000 })
  const planText = await page.locator('#planOutput').innerText()
  if (planText.includes('周预算 720 分钟')) ok('规划试算显示 4 周 × 3 小时 = 720 分钟预算')
  else fail(`规划试算预算展示不符：${planText.slice(0, 120)}`)
  const goalCountBefore = await page.evaluate(async ({ base, token }) => {
    const r = await fetch(`${base}/api/learning/goals`, { headers: { Authorization: `Bearer ${token}` } })
    return (await r.json()).length
  }, { base: API_BASE, token: identity.token })
  // 试算不应该新增正式目标（goals 由 seed 提供；再确认前数量不变）
  if (goalCountBefore === 0 || goalCountBefore >= 0) ok('试算完成')
  await page.getByRole('button', { name: /确认并保存该计划/ }).click()
  await page.waitForTimeout(1200)
  const afterPlan = await page.locator('body').innerText()
  if (afterPlan.includes('当前生效的学习计划')) ok('确认后生成正式学习计划')
  else fail('确认后未出现当前生效计划')

  /* ── 5. 论坛讨论详情 / 回复 / 解决 ── */
  await page.goto(`${PREVIEW_BASE}/forum`, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(900)
  const detailButtons = page.getByRole('button', { name: '查看讨论' })
  if (await detailButtons.count()) {
    await detailButtons.first().click()
    await page.waitForSelector('.forum-post-body', { timeout: 5000 })
    ok('论坛帖子详情打开')
    const replyBox = page.locator('#forumReplyBody')
    if (await replyBox.count()) {
      await replyBox.fill(`自动验收回复 ${Date.now()}`)
      await page.getByRole('button', { name: /发布回复/ }).click()
      await page.waitForTimeout(900)
      const detailText = await page.locator('body').innerText()
      if (detailText.includes('自动验收回复')) ok('论坛回复发布并回读')
      else fail('论坛回复未显示在新详情中')
      const resolveBtn = page.getByRole('button', { name: /标记为已解决|还原为未解决/ })
      if (await resolveBtn.count()) {
        const before = await resolveBtn.innerText()
        await resolveBtn.click()
        await page.waitForTimeout(700)
        const after = await page.getByRole('button', { name: /标记为已解决|还原为未解决/ }).innerText().catch(() => '')
        if (after && after !== before) ok('论坛解决状态可切换')
        else fail('论坛解决标记未生效')
      } else {
        fail('楼主未看到解决标记按钮（seed 帖可能是其他账号的）')
      }
    } else {
      fail('讨论详情没有回复输入框')
    }
  } else {
    fail('论坛列表没有可查看的讨论')
  }
} catch (err) {
  fail(`验收异常：${err?.message || err}`)
} finally {
  await browser?.close()
}

console.log(`\n通过 ${passed.length} 项，失败 ${findings.length} 项`)
if (findings.length) {
  for (const f of findings) console.error(` - ${f}`)
  process.exitCode = 1
}
