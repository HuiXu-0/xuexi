// 针对已构建的静态预览（无 VITE_API_BASE），不访问任何后端或真实账号。
import assert from 'node:assert/strict'
import { preview } from 'vite'
import { chromium } from 'playwright-core'

const server = await preview({ preview: { host: '127.0.0.1', port: 0 } })
let browser
try {
  browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  })
  const page = await browser.newPage({ viewport: { width: 390, height: 900 } })
  const base = server.resolvedUrls.local[0].replace(/\/?$/, '/')
  const requests = []
  const errors = []
  page.on('pageerror', err => errors.push(err.message))
  await page.route('**/*', route => {
    const url = route.request().url()
    if (url.startsWith(base) && !url.includes('/api/')) return route.continue()
    if (url.includes('/api/') || ['fetch', 'xhr'].includes(route.request().resourceType())) requests.push(url)
    return route.abort()
  })
  await page.goto(new URL('login', base).href, { waitUntil: 'networkidle' })
  assert.match(await page.locator('body').innerText(), /静态预览，未连接平台服务/)
  assert.equal(await page.locator('input[type=password],.auth-role,.auth-demo-enter,.auth-tabs').count(), 0)
  assert.deepEqual(requests, [])
  assert.deepEqual(errors, [])
  console.log('静态预览：无密码表单、演示登录、注册或后端请求。')
} finally {
  await browser?.close()
  await server.close()
}
