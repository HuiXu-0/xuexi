/**
 * 前后端契约一致性自检。
 *
 * ## 为什么要有这个
 *
 * 前端接后端之后，接口路径、字段名、错误信封三样东西都靠人记。
 * 记错的后果：
 *  - 路径写错 → 点一下没反应，控制台 404
 *  - 错误信封不匹配 → **后端明明返回了「计划阶段为空」，界面只显示「请求失败（422）」**
 *  - 审计动作前缀不匹配 → 后端写 `llm_provider_activate`，
 *    前端按 `llm_provider.` 匹配 → 记录落到「事项处置」桶里，永远找不到
 *
 * 这三类问题都在 2026-12 的实测里出现过。这脚本把它们变成提交前能查的东西。
 *
 * 用法：node scripts/check-frontend-contract.mjs
 */
import fs from 'node:fs'
import path from 'node:path'

const root = path.resolve(process.cwd())
const read = (p) => fs.readFileSync(path.join(root, p), 'utf8')

const problems = []
const notes = []
const note = (m) => notes.push(m)
const fail = (m) => problems.push(m)

console.log('=== 前后端契约一致性自检 ===\n')

/* ── 1. 后端实际注册的路径 ───────────────────────────── */
const backendApi = read('backend/app/main.py')
const routerFiles = fs
  .readdirSync(path.join(root, 'backend/app/api/v1'))
  .filter((f) => f.endsWith('.py'))
  .map((f) => read(`backend/app/api/v1/${f}`))

/** 从 router 定义里提取 prefix + 路径，拼成完整路径 */
const backendPaths = new Set()
for (const src of routerFiles) {
  // 一个文件里可以有多个 APIRouter（如 account_ops 的 router + admin_router、
  // learning 的 router + agent_router）—— 按变量名逐个取 prefix，再匹配 @<变量名>.<method>
  const decls = [...src.matchAll(/^\s*(\w+)\s*=\s*APIRouter\(\s*prefix\s*=\s*["']([^"']+)["']/gm)]
    .map((m) => ({ name: m[1], prefix: m[2] }))
  if (!decls.length) decls.push({ name: 'router', prefix: '' })
  for (const { name, prefix } of decls) {
    const re = new RegExp(`@${name}\\.(get|post|put|delete|patch)\\(\\s*["']([^"']*)["']`, 'g')
    for (const m of src.matchAll(re)) {
      const method = m[1].toUpperCase()
      let p = prefix + m[2]
      p = p.replace(/\{[^}]+\}/g, '{}')
      backendPaths.add(`${method} ${p}`)
    }
  }
}

/* ── 2. 前端实际调用的路径 ───────────────────────────── */
const frontendDir = path.join(root, 'src')
const frontendFiles = []
;(function walk(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name)
    if (e.isDirectory()) walk(full)
    else if (/\.(vue|js)$/.test(e.name)) frontendFiles.push(full)
  }
})(frontendDir)

/** 直接请求、列表读取和管理员处置接口。 */
const frontendCalls = []
for (const f of frontendFiles) {
  const text = fs.readFileSync(f, 'utf8')
  const rel = path.relative(root, f).replace(/\\/g, '/')
  for (const m of text.matchAll(/\b(apiFetch|useApiList|save)\(\s*[`'"]([^`'"]+)[`'"]/g)) {
    const method = { useApiList: 'GET', save: 'PATCH' }[m[1]]
    frontendCalls.push({ rel, method, raw: m[2] })
  }
}

/* 归一化：去掉查询串，把 ${...} 换成 {}
 *
 * 注意：前端有两种插值写法
 *   /api/resources/${id}          → ${} 是**路径参数**
 *   /api/admin/accounts${q}       → ${q} 是**整段查询串**（q 形如 "?keyword=xx"）
 * 两种都要能对上后端，所以生成多个候选，任意一个匹配即通过。
 */
const candidates = (raw) => {
  const out = new Set()
  const stripped = raw.split('?')[0]
  const withParam = stripped.replace(/\$\{[^}]*\}/g, '{}')
  out.add(withParam)
  // 去掉末尾的插值（查询串场景）
  if (/\$\{[^}]*\}$/.test(stripped)) {
    out.add(stripped.replace(/\$\{[^}]*\}$/, '').replace(/\/+$/, '') || '/')
  }
  // 去掉末尾的 {}（查询串场景的归一化结果）
  if (withParam.endsWith('{}')) {
    out.add(withParam.slice(0, -2).replace(/\/+$/, '') || '/')
  }
  return [...out]
}

/* ── 3. 逐个比对 ───────────────────────────────────── */
let checked = 0
for (const call of frontendCalls) {
  if (!call.raw.startsWith('/api/')) continue
  checked++
  // apiFetch 方法由调用方传入；专用封装还要匹配实际方法。
  const exists = candidates(call.raw).some((cand) =>
    call.method ? backendPaths.has(`${call.method} ${cand}`) :
      [...backendPaths].some((bp) => bp.endsWith(` ${cand}`)),
  )
  if (!exists) {
    fail(`前端调用了后端没有的路径：${call.rel} → ${call.raw}`)
  }
}
note(`已核对 ${checked} 处前端接口调用`)

/* ── 4. 列表页必须读后端 ───────────────────────────── */
/*
 * 每个列表页该读哪个接口是**按内容类型定的**，不能一刀切：
 *   - 笔记 / 外部资源 / 案例 / 竞赛 → 都是 resources 表 → GET /api/resources
 *   - 论坛                          → 是 forum_posts 表 → GET /api/forum/posts
 * 早前这里对五个页面一律要求 `/api/resources` —— 论坛页照做就是拿
 * 资源接口冒充帖子接口，列表里显示的全是学习资源而不是帖子。
 *
 * M21（MVVM）起接口调用与 onMounted 都在 ViewModel 里、不在 .vue 里 ——
 * 所以这里核对的是每个 View 对应的 VM 文件（映射规则见 src/contracts/layers.js）。
 */
const LIST_VIEWS = [
  ['src/viewmodels/views/NotesViewModel.js', '学习笔记', /\/api\/resources/],
  ['src/viewmodels/views/ResourcesViewModel.js', '外部资源', /\/api\/resources/],
  ['src/viewmodels/views/CasesViewModel.js', '实践案例', /\/api\/resources/],
  ['src/viewmodels/views/CompetitionsViewModel.js', '竞赛', /\/api\/resources/],
  ['src/viewmodels/views/ForumViewModel.js', '论坛', /\/api\/forum\//],
]
for (const [file, label, apiPattern] of LIST_VIEWS) {
  const full = path.join(root, file)
  if (!fs.existsSync(full)) {
    fail(`${file} 不存在（路径变了？）`)
    continue
  }
  const text = fs.readFileSync(full, 'utf8')
  // 列表页可通过共用组合式函数 useServerResourceList（内部调 /api/resources）做服务端筛选
  const sharedList = path.join(root, 'src/composables/useServerResourceList.js')
  const viaShared =
    text.includes('useServerResourceList(') &&
    fs.existsSync(sharedList) &&
    /\/api\/resources/.test(fs.readFileSync(sharedList, 'utf8'))
  if (!apiPattern.test(text) && !(apiPattern.source === '\\/api\\/resources' && viaShared)) {
    fail(
      `${label}列表页（${file}）从不调用后端列表接口 ${apiPattern} —— 后端写入的数据读不回来`,
    )
  }
  if (!/onMounted/.test(text)) {
    fail(`${label}列表页（${file}）没有 onMounted —— 即使调了接口也不会在进入页面时拉取`)
  }
}

/* ── 5. 错误信封：前端必须能显示后端的 detail ──────── */
const apiJs = read('src/models/services/api.js')
if (!/data\?\.error/.test(apiJs)) {
  fail('src/models/services/api.js 不读 data.error —— 后端的结构化错误无法呈现')
}
if (!/data\?\.detail|\.detail/.test(apiJs)) {
  fail(
    'src/models/services/api.js 不读 data.detail —— 后端 35 处 HTTPException 的中文说明会全部丢失',
  )
}

/* ── 6. 审计动作前缀：前端分类器必须覆盖后端实际写的值 ── */
const backendActions = new Set()
for (const src of routerFiles) {
  // 字面量：action="llm_provider_upsert"（下划线风格）
  for (const m of src.matchAll(/action\s*=\s*["']([a-z_]+(?:\.[a-z_]+)?)["']/g)) {
    backendActions.add(m[1])
  }
  // f-string 前缀：action=f"moderation.{action}"（点号风格，值是动态的）
  for (const m of src.matchAll(/action\s*=\s*f["']([a-z_]+\.[a-z_]*)\{/g)) {
    backendActions.add(m[1] + '*')
  }
}
// 审计分类器在 AdminAudit 的 ViewModel 里（M21 起 .vue 不再放逻辑）
const auditView = read('src/viewmodels/views/admin/AdminAuditViewModel.js')
const prefixes = [...auditView.matchAll(/startsWith\(['"]([^'"]+)['"]\)/g)].map((m) => m[1])
const uncovered = [...backendActions].filter((a) => {
  if (a.endsWith('*')) {
    const prefix = a.slice(0, -1)
    return !prefixes.some((p) => prefix.startsWith(p))
  }
  return !prefixes.some((p) => a.startsWith(p))
})
if (uncovered.length) {
  fail(
    `审计动作分类器没覆盖后端实际写的 action：${uncovered.join('、')}\n` +
      `    （前端用 startsWith 前缀匹配，后端用的是下划线还是点号必须一致）`,
  )
}
note(`后端审计 action 共 ${backendActions.size} 种，前端分类前缀 ${prefixes.length} 个`)

/* ── 7. 前端不得再有「按角色取演示账号」的假身份 ───── */
if (/DEMO_ACCOUNTS/.test(apiJs)) {
  fail(
    'src/models/services/api.js 仍在用 DEMO_ACCOUNTS 按角色取演示账号 —— ' +
      '真实账号体系下必须换成用户实际登录/注册返回的 token',
  )
}

/* ── 输出 ──────────────────────────────────────────── */
for (const n of notes) console.log(`  · ${n}`)
console.log('')
if (problems.length) {
  for (const p of problems) console.log(`  ✗ ${p}`)
  console.log(`\n${problems.length} 处契约不一致`)
  process.exit(1)
}
console.log('  全部一致 ✓')
