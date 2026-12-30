/**
 * 视口级截图（不缩放），用于人工核对排版观感与验收留图。
 *
 * 用法：
 *   node scripts/shot.mjs <path> <out.png> [scrollY] [width] [height] [role]
 *   role: student | teacher | admin | guest（默认取 SHOT_ROLE，未设置时 teacher）
 *
 * 环境变量：PREVIEW_BASE（默认 http://localhost:4173）、API_BASE（默认 http://127.0.0.1:8000）、
 *           SHOT_ACCOUNT / SHOT_PASSWORD 可覆盖默认种子账号、CHROME_PATH 可覆盖浏览器路径。
 * 截图前会用对应角色真实登录并校验最终路径，不会再把登录页误当目标页保存。
 */
import fs from 'node:fs'
import path from 'node:path'
import { chromium } from 'playwright-core'
import { CHROME_PATH, PREVIEW_BASE, currentPath, landedOnLogin, normalizePath, signInPage } from './lib/session.mjs'

const [
  ,
  ,
  targetPath = '/teacher',
  out = 'tmp-shots/shot.png',
  scrollY = '0',
  w = '1440',
  h = '950',
  roleArg = '',
] = process.argv

const role = roleArg || process.env.SHOT_ROLE || 'teacher'
let browser
try {
  browser = await chromium.launch({
    executablePath: CHROME_PATH,
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  })
  const ctx = await browser.newContext({
    viewport: { width: Number(w), height: Number(h) },
    deviceScaleFactor: 2,
  })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text())
  })

  if (role !== 'guest') await signInPage(page, role)

  await page.goto(PREVIEW_BASE + targetPath, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(900)

  const actual = currentPath(page)
  if (actual !== normalizePath(targetPath)) {
    if (landedOnLogin(page)) {
      throw new Error(`页面被重定向到登录页：${targetPath} → ${actual}（登录会话无效）`)
    }
    throw new Error(`页面路径不符：期望 ${normalizePath(targetPath)}，实际 ${actual}`)
  }
  if (errors.length) {
    throw new Error(`页面出现错误：${errors.slice(0, 3).join(' | ')}`)
  }

  const heading = await page.evaluate(() => {
    const el = document.querySelector('h1, [role="heading"]')
    return el?.textContent?.trim().slice(0, 40) || document.title || ''
  })

  if (Number(scrollY)) {
    await page.evaluate((y) => window.scrollTo(0, y), Number(scrollY))
    await page.waitForTimeout(500)
  }
  fs.mkdirSync(path.dirname(out), { recursive: true })
  await page.screenshot({ path: out })
  console.log(`saved ${out} role=${role} path=${targetPath} actual=${actual} heading=${heading}`)
} catch (err) {
  console.error(`✗ ${err?.message || err}`)
  process.exitCode = 1
} finally {
  await browser?.close()
}
