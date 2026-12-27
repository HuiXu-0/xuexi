#!/usr/bin/env node
/**
 * MVVM 分层与契约守卫（npm run check:layers）。
 *
 * 检查四件事：
 *   1. **依赖方向**：import 只能沿 View → ViewModel → Model 往下走
 *      （规则来自 src/contracts/layers.js，唯一规则源）
 *   2. **View 必须经由 ViewModel**：每个视图/组件/布局都有自己的 VM 文件并已接入
 *   3. **模板绑定契约**：模板里用到的每个标识符都能从 View 脚本解析到
 *      （= VM 返回的键 / 组件导入 / 本地 props），改 VM 返回键没同步视图会在这里报错
 *   4. **解构 ⊆ VM 契约键**：View 解构的名字必须出现在 VM return 的对象里
 *
 * 用法：node scripts/check-layers.mjs        （也接在 npm run check:all / build 里）
 */
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import {
  LAYER,
  ALLOWED_LAYER_IMPORTS,
  ALLOWED_EXTERNAL_IMPORTS,
  expectedViewModelFor,
  layerOf,
} from '../src/contracts/layers.js'

const require = createRequire(import.meta.url)
const { compileTemplate, parse: parseSfc } = require('@vue/compiler-sfc')

const ROOT = path.resolve(fileURLToPath(new URL('..', import.meta.url)))
const SRC = path.join(ROOT, 'src')
const posix = (p) => p.replace(/\\/g, '/')
const rel = (abs) => posix(path.relative(ROOT, abs))

const BUILTIN = new Set(['Math', 'Date', 'Number', 'String', 'Boolean', 'Array', 'Object', 'JSON',
  'parseInt', 'parseFloat', 'isNaN', 'NaN', 'Infinity', 'undefined', 'true', 'false', 'null', 'console'])

const problems = []
const notes = []

function walk(d, out = []) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, e.name)
    if (e.isDirectory()) walk(p, out)
    else if (/\.(js|vue)$/.test(e.name)) out.push(p)
  }
  return out
}

/** 提取一个文件里所有 import / export-from 的模块说明符（只看行首的 import/export） */
function importSpecifiers(text) {
  const specs = []
  const lines = text.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]
    if (!/^\s*import\s/.test(l) && !/^\s*export\s/.test(l)) continue
    if (/^\s*export\s+(const|let|var|function|class|default)\b/.test(l)) continue
    const side = /^\s*import\s+['"]([^'"]+)['"]/.exec(l)
    if (side) { specs.push(side[1]); continue }
    let block = l
    let j = i
    while (!/from\s*['"][^'"]+['"]/.test(block) && j + 1 < lines.length) {
      j++
      block += '\n' + lines[j]
    }
    const m = /from\s*['"]([^'"]+)['"]/.exec(block)
    if (m) specs.push(m[1])
    i = j
  }
  return specs
}

/** 取 <script setup> 的内容 */
function scriptOf(vueText) {
  const m = /<script\s+setup[^>]*>([\s\S]*?)<\/script>/.exec(vueText)
  return m ? m[1] : ''
}

/** 从 defineProps({...}) 里取 prop 键名 */
function propKeysOf(script) {
  const idx = script.indexOf('defineProps')
  if (idx < 0) return []
  const end = script.indexOf(')', idx)
  const chunk = script.slice(idx, end > 0 ? end + 1 : script.length)
  const keys = []
  for (const m of chunk.matchAll(/([A-Za-z_$][\w$]*)\s*:\s*\{/g)) {
    keys.push(m[1])
  }
  return keys
}

/** 解析 import 语块的本地绑定名 */
function importLocals(text) {
  const names = []
  const lines = text.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]
    if (!/^\s*import\s/.test(l)) continue
    let block = l
    let j = i
    while (!/from\s*['"][^'"]+['"]/.test(block) && j + 1 < lines.length) {
      j++
      block += '\n' + lines[j]
    }
    const m = /^\s*import\s+([\s\S]*?)\s+from\s+['"]([^'"]+)['"]/.exec(block)
    if (m) {
      const spec = m[1]
      const def = /^([A-Za-z_$][\w$]*)\s*(?:,|$)/.exec(spec.trim())
      if (def) names.push(def[1])
      const ns = /\*\s+as\s+([A-Za-z_$][\w$]*)/.exec(spec)
      if (ns) names.push(ns[1])
      const braces = /\{([\s\S]*)\}/.exec(spec)
      if (braces) {
        for (const part of braces[1].split(',')) {
          const p = part.trim()
          if (!p) continue
          const [, alias] = p.split(/\s+as\s+/)
          names.push((alias || p).trim())
        }
      }
    }
    i = j
  }
  return names
}

/** 视图脚本里声明的名字（解构 / 常量 / 函数 / defineProps 变量） */
function declarationsOf(script) {
  const names = []
  const lines = script.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (!line || /^\s/.test(line)) continue
    let m = /^(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=/.exec(line)
    if (m) { names.push(m[1]); continue }
    if (/^(?:const|let|var)\s*\{/.test(line)) {
      let block = line
      let j = i
      while (!/\}\s*=/.test(block) && j + 1 < lines.length) { j++; block += '\n' + lines[j] }
      const mm = /\{([\s\S]*?)\}\s*=/.exec(block)
      if (mm) {
        for (const part of mm[1].split(',')) {
          const p = part.trim()
          if (!p) continue
          if (p.startsWith('...')) { names.push(p.slice(3).trim().split(/[:\s]/)[0]); continue }
          const [, alias] = p.split(':')
          names.push((alias || p).trim())
        }
      }
      i = j
      continue
    }
    m = /^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)/.exec(line)
    if (m) names.push(m[1])
  }
  return names
}

/** 模板里引用的标识符（编译后 _ctx.xxx；外加字符串 ref="xxx"） */
function templateIds(sfc, fileRel, text) {
  const parsed = parseSfc(text, { filename: fileRel })
  if (!parsed.descriptor.template) return new Set()
  const res = compileTemplate({ source: parsed.descriptor.template.content, filename: fileRel, id: 'chk' })
  if (res.errors && res.errors.length) {
    problems.push(`${fileRel}: 模板编译失败 → ${String(res.errors[0].message || res.errors[0])}`)
    return new Set()
  }
  const ids = new Set()
  for (const m of res.code.matchAll(/_ctx\.([A-Za-z_$][\w$]*)/g)) ids.add(m[1])
  for (const m of parsed.descriptor.template.content.matchAll(/(?:^|\s)ref="([A-Za-z_$][\w$]*)"/g)) ids.add(m[1])
  return ids
}

/** 取 VM `return { ... }` 的键集合（括号配平，支持多行） */
function vmReturnKeys(vmText) {
  const idx = vmText.lastIndexOf('return')
  if (idx < 0) return new Set()
  const braceStart = vmText.indexOf('{', idx)
  if (braceStart < 0) return new Set()
  let depth = 0
  let end = -1
  for (let i = braceStart; i < vmText.length; i++) {
    if (vmText[i] === '{') depth++
    else if (vmText[i] === '}') { depth--; if (depth === 0) { end = i; break } }
  }
  if (end < 0) return new Set()
  const inner = vmText.slice(braceStart + 1, end)
  const keys = new Set()
  for (const part of inner.split(',')) {
    const p = part.trim()
    if (!p) continue
    const m = /^(?:\.\.\.)?([A-Za-z_$][\w$]*)(?:\s*:|\s*$)/.exec(p)
    if (m) keys.add(m[1])
  }
  return keys
}

/** 从 View 脚本里取 `const { ... } = useXxxViewModel(` 的解构名字 */
function viewDestructure(script) {
  const m = /const\s*\{([^}]*)\}\s*=\s*(use[A-Za-z0-9_]*ViewModel)\s*\(/.exec(script)
  if (!m) return { names: [], fn: null }
  const names = m[1].split(',').map((x) => x.trim()).filter(Boolean)
  return { names, fn: m[2] }
}

/* ── 遍历 ── */
const files = walk(SRC).sort()
const matrix = new Map() // "from → to" -> count

for (const file of files) {
  const r = rel(file)
  const fromLayer = layerOf(r)
  const text = fs.readFileSync(file, 'utf8')
  const specs = importSpecifiers(text)

  for (const spec of specs) {
    if (spec.startsWith('.')) {
      const targetAbs = path.resolve(path.dirname(file), spec)
      let targetRel = rel(targetAbs)
      if (!path.extname(targetAbs)) targetRel = targetRel.replace(/\/$/, '') + '/index.js'
      const toLayer = layerOf(targetRel)
      const k = `${fromLayer} → ${toLayer}`
      matrix.set(k, (matrix.get(k) || 0) + 1)
      if (!ALLOWED_LAYER_IMPORTS[fromLayer].includes(toLayer)) {
        problems.push(
          `[依赖方向] ${r} 导入了 ${spec}（${fromLayer} → ${toLayer} 不允许；只允许 ${fromLayer} → ${ALLOWED_LAYER_IMPORTS[fromLayer].join('/')}）`
        )
      }
    } else {
      const allowed = ALLOWED_EXTERNAL_IMPORTS[fromLayer] || []
      if (!allowed.includes(spec)) {
        problems.push(`[外部依赖] ${r} 导入了 "${spec}"，${fromLayer} 层只允许：${allowed.join(', ') || '（无外部依赖）'}`)
      }
    }
  }

  if (fromLayer !== LAYER.VIEW || !r.endsWith('.vue')) continue

  /* ── View：VM 接入 + 模板绑定 + 契约键 ── */
  const script = scriptOf(text)
  const expVm = expectedViewModelFor(r)
  const vmExists = expVm && fs.existsSync(path.join(ROOT, expVm))

  if (r.startsWith('src/views/') && !vmExists) {
    problems.push(`[VM 缺失] ${r} 必须有 ViewModel 文件：${expVm}`)
  }
  if (vmExists) {
    const vmAbs = path.join(ROOT, expVm)
    const vmText = fs.readFileSync(vmAbs, 'utf8')
    const imported = specs.some((s) => s.startsWith('.') && rel(path.resolve(path.dirname(file), s)) === expVm)
    if (!imported) {
      problems.push(`[VM 接入] ${r} 没有接入自己的 ViewModel（${expVm}）`)
    } else {
      const { names, fn } = viewDestructure(script)
      if (fn && !new RegExp(`export\\s+function\\s+${fn}\\s*\\(`).test(vmText)) {
        problems.push(`[VM 契约] ${r} 调用 ${fn}，但 ${expVm} 没有 export function ${fn}`)
      }
      const keys = vmReturnKeys(vmText)
      const missing = names.filter((n) => !keys.has(n))
      if (missing.length) {
        problems.push(`[VM 契约] ${r} 解构了 ${expVm} 未返回的键：${missing.join(', ')}`)
      }
    }
  }

  const ids = templateIds(r, r, text)
  const allowedNames = new Set([
    ...importLocals(script),
    ...declarationsOf(script),
    ...propKeysOf(script),
  ])
  const unresolved = [...ids].filter((n) => !n.startsWith('$') && !BUILTIN.has(n) && !allowedNames.has(n))
  if (unresolved.length) {
    problems.push(`[模板绑定] ${r} 模板用到但 View 脚本解析不到的标识符：${unresolved.join(', ')}`)
  }
}

/* ── 报告 ── */
console.log('=== MVVM 分层守卫（View → ViewModel → Model）===\n')
console.log('  依赖矩阵（跨层引用数量）：')
for (const k of [...matrix.keys()].sort()) {
  console.log(`    ${k.padEnd(28)} ${matrix.get(k)}`)
}
notes.push(`扫描 ${files.length} 个源文件`)

console.log('')
for (const n of notes) console.log(`  · ${n}`)
console.log('')

if (problems.length) {
  for (const p of problems) console.log(`  ✗ ${p}`)
  console.log(`\n${problems.length} 处分层/契约违规`)
  process.exit(1)
}
console.log('  分层与契约检查通过 ✓')
