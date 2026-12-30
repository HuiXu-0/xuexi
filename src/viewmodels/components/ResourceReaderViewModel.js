/**
 * ResourceReader 的 ViewModel —— View: src/components/ResourceReader.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue"
import { useSavedResources } from '../../composables/useSavedResources.js'
import { closeModal } from '../../composables/useModal.js'
import { showToast } from '../../composables/useToast.js'
import { apiFetch } from '../../models/services/api.js'
import { authStore } from '../../models/stores/auth.js'
import { featureStore } from '../../models/stores/features.js'
import { usageLicenseMeta, visibilityMeta, stateMeta } from '../../models/data/dict.js'
import { categoryLabel } from '../../models/data/categories.js'
import {
  DATE_CERTAINTY_LABELS,
  EDITION_LABELS,
  REGISTRATION_STAGE_LABELS,
} from '../../models/services/resourceCard.js'
import { renderMarkdown } from '../../models/services/markdown.js'

export function useResourceReaderViewModel(props, emit) {
  const { ids, busy, ready, error: savedError, refresh, toggle } = useSavedResources()
  const card = ref(null)
  const failure = ref('')
  const unavailable = ref(false)
  const saved = computed(() => ids.value.has(props.id))
  const sourceUrl = computed(() => {
    try {
      const url = new URL(card.value?.url)
      return ['http:', 'https:'].includes(url.protocol) ? url.href : ''
    } catch { return '' }
  })
  const isMarkdown = computed(() => card.value?.content_format === 'markdown')
  const markdownHtml = computed(() => (isMarkdown.value ? renderMarkdown(card.value?.body || '') : ''))
  /** 把正文按空行拆成段落，保留段落内部换行；空内容保留占位文案。 */
  const paragraphs = computed(() => {
    const text = String(card.value?.body || card.value?.summary || '暂无正文')
    const parts = text.split(/\n\s*\n+/).map((p) => p.replace(/^\s+|\s+$/g, '')).filter(Boolean)
    return parts.length ? parts : ['暂无正文']
  })
  const fields = computed(() => {
    const item = card.value
    if (!item) return []
    const facts = [
      ['作者 / 来源', item.author_name || item.source_note || item.source_platform || '作者未公开'],
      ['分类', categoryLabel(item.category_id)],
      ['可见范围', visibilityMeta(item.visibility).label],
      ['使用许可', usageLicenseMeta(item.license_code).label],
      ['状态', stateMeta(item.status).label],
      ['更新时间', item.updated_at?.slice(0, 10) || '未提供'],
    ]
    if (item.organizer) facts.push(['主办方', item.organizer])
    if (item.edition_status) facts.push(['往届属性', EDITION_LABELS[item.edition_status] || '待确认'])
    if (item.registration_stage) facts.push(['报名阶段', REGISTRATION_STAGE_LABELS[item.registration_stage] || '待核实'])
    if (item.date_certainty) facts.push(['日期可信度', DATE_CERTAINTY_LABELS[item.date_certainty] || '待核实'])
    if (item.tags?.length) facts.push(['标签', item.tags.join('、')])
    return facts
  })

  /* ── 最近阅读 / 续读（批次 5）──────────────────────────── */
  const historyEnabled = () => featureStore.reading_history && authStore.loggedIn
  let historyTimer = 0
  let pendingPosition = null

  function readerVersion() {
    return card.value?.published_version || card.value?.version || 1
  }

  function positionFromContainer(container) {
    if (!container) return pendingPosition ? { paragraph: pendingPosition.paragraph, progress: pendingPosition.progress } : { paragraph: 0, progress: 0 }
    const blocks = Array.from(container.querySelectorAll('[data-reading-block]'))
    let paragraph = 0
    const anchor = container.getBoundingClientRect().top + 120
    blocks.forEach((el, idx) => {
      if (el.getBoundingClientRect().top <= anchor) paragraph = idx
    })
    const max = container.scrollHeight - container.clientHeight
    const progress = max > 0 ? Math.min(1, Math.max(0, container.scrollTop / max)) : 0
    return { paragraph, progress: Math.round(progress * 1000) / 1000 }
  }

  async function persistPosition(container) {
    if (!historyEnabled() || !card.value || card.value.status !== 'published') return
    const position = positionFromContainer(container)
    pendingPosition = position
    try {
      await apiFetch(`/api/reading-history/${encodeURIComponent(props.id)}`, {
        method: 'PUT',
        body: {
          version: readerVersion(),
          paragraph: position.paragraph,
          progress: position.progress,
        },
      })
    } catch (_) {
      /* 记录失败不打断阅读；下次打开重新记录 */
    }
  }

  function onReadingScroll(event) {
    if (!historyEnabled()) return
    const container = event?.currentTarget
    pendingPosition = positionFromContainer(container)
    if (historyTimer) clearTimeout(historyTimer)
    historyTimer = setTimeout(() => {
      historyTimer = 0
      persistPosition(container)
    }, 800)
  }

  async function restoreReading() {
    if (!historyEnabled() || !card.value || card.value.status !== 'published') return
    let record = null
    try {
      record = await apiFetch(`/api/reading-history/${encodeURIComponent(props.id)}`, { timeout: 4000 })
    } catch (_) {
      record = null
    }
    const container = await nextTick().then(() => document.querySelector('.reading-body'))
    if (record?.found) {
      if (record.version_changed) {
        showToast('资料已更新，已回到开头。')
      } else if (record.paragraph > 0 || record.progress > 0) {
        pendingPosition = { paragraph: record.paragraph, progress: record.progress }
        const target = container?.querySelector(`[data-reading-block="${record.paragraph}"]`)
        await nextTick()
        if (target && typeof target.scrollIntoView === 'function') {
          target.scrollIntoView({ block: 'start', behavior: 'auto' })
        }
        if (record.paragraph > 0) showToast('已回到上次阅读位置。')
      }
    }
    persistPosition(container)
  }

  let revision = 0
  async function load() {
    const request = ++revision
    card.value = null
    failure.value = ''
    unavailable.value = false
    emit('title', '正在读取资料…')
    try {
      const item = await apiFetch(`/api/resources/${encodeURIComponent(props.id)}`, { auth: authStore.loggedIn })
      if (request !== revision) return
      card.value = item
      emit('title', item.title.length > 50 ? '资料详情' : item.title)
      restoreReading()
    } catch (err) {
      if (request !== revision) return
      unavailable.value = [403, 404].includes(err.status)
      failure.value = unavailable.value ? '资料已下架或当前账号无权查看。' : err.message
      emit('title', '无法打开资料')
      if (unavailable.value && ids.value.has(props.id)) refresh()
    }
  }
  watch(() => [props.id, authStore.token], () => {
    load()
    if (!busy.value) refresh()
  }, { immediate: true })

  onBeforeUnmount(() => {
    if (historyTimer) {
      clearTimeout(historyTimer)
      historyTimer = 0
      const container = document.querySelector('.reading-body')
      persistPosition(container)
    } else if (pendingPosition && historyEnabled()) {
      const container = document.querySelector('.reading-body')
      persistPosition(container)
    }
  })

  return {
    busy,
    ready,
    savedError,
    refresh,
    toggle,
    card,
    paragraphs,
    isMarkdown,
    markdownHtml,
    failure,
    unavailable,
    saved,
    sourceUrl,
    fields,
    load,
    closeModal,
    authStore,
    usageLicenseMeta,
    onReadingScroll,
  }
}
