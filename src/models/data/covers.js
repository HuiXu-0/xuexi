/**
 * 资源封面：内置插画模板 + 上传封面 + 创作者自定义封面标题。
 *
 * 四张插画由项目提供，压缩为 960×540 WebP 放在 assets/ 下；
 * 这里用 `new URL(..., import.meta.url)` 交给 Vite 处理（带 hash 输出，适配 BASE_PATH）。
 * 上传封面（cover_url）优先，加载失败时由页面回退到内置模板。
 */

import { API_BASE } from '../services/api.js'

const COVER_IMAGES = {
  notes: new URL('../../../assets/cover-notes.webp', import.meta.url).href,
  eda: new URL('../../../assets/cover-eda.webp', import.meta.url).href,
  hardware: new URL('../../../assets/cover-hardware.webp', import.meta.url).href,
  python: new URL('../../../assets/cover-python.webp', import.meta.url).href,
}

/** 内置封面模板（key 与后端 COVER_TEMPLATES 一致） */
export const COVER_TEMPLATES = [
  { key: 'notes', label: '电路笔记', desc: '青色 · 适合学习笔记 / 实验记录', image: COVER_IMAGES.notes },
  { key: 'eda', label: '电子元件', desc: '暖黄 · 适合硬件资源 / 电子工艺', image: COVER_IMAGES.eda },
  { key: 'hardware', label: '智能硬件', desc: '绿色 · 适合项目案例 / 实践复盘', image: COVER_IMAGES.hardware },
  { key: 'python', label: '编程入门', desc: '橙色 · 适合编程资源 / 算法学习', image: COVER_IMAGES.python },
]

const TEMPLATE_KEYS = new Set(COVER_TEMPLATES.map((t) => t.key))

/** 按资源类型 / 分类 / 标题给一个默认模板 */
export function defaultCoverTemplate(resourceType = '', category = '', title = '') {
  if (resourceType === 'platform_note') return 'notes'
  if (resourceType === 'project_case') return 'hardware'
  if (resourceType === 'competition' || resourceType === 'official_notice') return 'eda'
  // 外部资源：硬件方向用电子元件，其余编程 / AI / 数学用编程入门
  const text = String(title || '').toLowerCase()
  if (category === 'hardware' || /eda|电路|电子|硬件|嵌入式|元件|单片机|esp32|传感器/.test(text)) return 'eda'
  return 'python'
}

export function resolveCoverTemplate(templateKey, resourceType = '', category = '', title = '') {
  return TEMPLATE_KEYS.has(templateKey) ? templateKey : defaultCoverTemplate(resourceType, category, title)
}

export function coverTemplateImage(templateKey) {
  return COVER_IMAGES[templateKey] || COVER_IMAGES.notes
}

/**
 * 上传封面地址是相对后端的 `/api/uploads/covers/...`：
 * 生产同源可直接用，本地开发（Vite 5173 无 /api 代理）需要补上 API_BASE 才加载得出来。
 */
export function resolveCoverUrl(url) {
  const raw = (url || '').trim()
  if (!raw) return ''
  if (raw.startsWith('/api/') && API_BASE) return `${API_BASE}${raw}`
  return raw
}

const TYPE_FROM_KIND = { note: 'platform_note', case: 'project_case', resource: 'external_resource' }

/**
 * 把后端资源卡片转成首页封面展示所需的字段。
 *
 * 封面标题：创作者填写的 cover_title 优先；未填写（旧数据）时退回资源标题，
 * 由 CSS 限制最多两行，不自动截词。
 */
export function coverForResource(card = {}, kind = 'resource') {
  const resourceType = card.resource_type || TYPE_FROM_KIND[kind] || ''
  const templateKey = resolveCoverTemplate(card.cover_template, resourceType, card.category_id, card.title)
  const uploaded = typeof card.cover_url === 'string' ? card.cover_url.trim() : ''
  const fallback = coverTemplateImage(templateKey)
  return {
    templateKey,
    templateClass: `cover-template-${templateKey}`,
    uploaded: !!uploaded,
    image: uploaded ? resolveCoverUrl(uploaded) : fallback,
    fallbackImage: fallback,
    title: (card.cover_title || '').trim() || card.title || '未命名内容',
  }
}
