/**
 * 安全 Markdown 渲染（批次 5 · 长文编辑）。
 *
 * 规则：先整体转义 HTML，再还原受支持的 Markdown 子集 ——
 * 标题、段落、列表、引用、代码块、行内代码、粗体/斜体、http(s) 链接。
 * 预览、送审快照与公开阅读使用同一个函数，保证三处内容一致。
 * 不支持原始 HTML、图片外链或 javascript: 链接。
 */

function escapeHtml(input) {
  return String(input ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function safeUrl(raw) {
  const url = String(raw || '').trim()
  if (!/^https?:\/\//i.test(url)) return ''
  return url.replace(/"/g, '%22').replace(/</g, '%3C').replace(/>/g, '%3E')
}

function inline(text) {
  let out = escapeHtml(text)
  // 行内代码先抽出来，避免内部符号被当作格式
  const codes = []
  out = out.replace(/`([^`]+)`/g, (_m, code) => {
    codes.push(`<code>${code}</code>`)
    return `\u0000${codes.length - 1}\u0000`
  })
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/gi, (_m, label, url) => {
    const href = safeUrl(url)
    return href ? `<a href="${href}" target="_blank" rel="noopener noreferrer">${label}</a>` : label
  })
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  out = out.replace(/\u0000(\d+)\u0000/g, (_m, i) => codes[Number(i)] || '')
  return out
}

export function renderMarkdown(source) {
  const lines = String(source ?? '').replace(/\r\n?/g, '\n').split('\n')
  const html = []
  let i = 0
  let para = []
  let list = null
  let quote = []

  const flushPara = () => {
    if (!para.length) return
    html.push(`<p>${para.map(inline).join('<br>')}</p>`)
    para = []
  }
  const flushList = () => {
    if (!list) return
    html.push(`<${list.type}>${list.items.map((it) => `<li>${inline(it)}</li>`).join('')}</${list.type}>`)
    list = null
  }
  const flushQuote = () => {
    if (!quote.length) return
    html.push(`<blockquote>${quote.map(inline).join('<br>')}</blockquote>`)
    quote = []
  }
  const flushAll = () => {
    flushPara()
    flushList()
    flushQuote()
  }

  while (i < lines.length) {
    const line = lines[i]
    // 代码块
    const fence = line.match(/^\s*```(\w*)\s*$/)
    if (fence) {
      flushAll()
      const lang = fence[1] ? ` class="language-${escapeHtml(fence[1])}"` : ''
      const body = []
      i++
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        body.push(lines[i])
        i++
      }
      i++ // 跳过结束围栏
      html.push(`<pre><code${lang}>${escapeHtml(body.join('\n'))}</code></pre>`)
      continue
    }
    if (!line.trim()) {
      flushAll()
      i++
      continue
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/)
    if (heading) {
      flushAll()
      const level = Math.min(4, heading[1].length) + 1
      html.push(`<h${level}>${inline(heading[2].trim())}</h${level}>`)
      i++
      continue
    }
    const quoteLine = line.match(/^\s*>\s?(.*)$/)
    if (quoteLine) {
      flushPara()
      flushList()
      quote.push(quoteLine[1])
      i++
      continue
    }
    flushQuote()
    const ul = line.match(/^\s*[-*+]\s+(.*)$/)
    const ol = line.match(/^\s*\d+[.)]\s+(.*)$/)
    if (ul || ol) {
      flushPara()
      const type = ul ? 'ul' : 'ol'
      if (!list || list.type !== type) {
        flushList()
        list = { type, items: [] }
      }
      list.items.push((ul ? ul[1] : ol[1]).trim())
      i++
      continue
    }
    flushList()
    para.push(line.trim())
    i++
  }
  flushAll()
  return html.join('\n')
}

/** 去掉 Markdown 标记得到纯文本摘要（用于列表摘要/搜索） */
export function markdownToPlain(source) {
  return String(source ?? '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/^#{1,4}\s+/gm, '')
    .replace(/^\s*[-*+]\s+/gm, '')
    .replace(/^\s*\d+[.)]\s+/gm, '')
    .replace(/^\s*>\s?/gm, '')
    .replace(/[*_`]/g, '')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/\s+/g, ' ')
    .trim()
}
