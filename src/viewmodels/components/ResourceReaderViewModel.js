/**
 * ResourceReader 的 ViewModel —— View: src/components/ResourceReader.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, ref, watch } from "vue"
import { useSavedResources } from '../../composables/useSavedResources.js'
import { closeModal } from '../../composables/useModal.js'
import { apiFetch } from '../../models/services/api.js'
import { authStore } from '../../models/stores/auth.js'
import { usageLicenseMeta, visibilityMeta, stateMeta } from '../../models/data/dict.js'
import { DATE_CERTAINTY_LABELS } from '../../models/services/resourceCard.js'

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
      ['作者 / 来源', item.source_note || item.source_platform || item.author_id || '未提供'],
      ['可见范围', visibilityMeta(item.visibility).label],
      ['使用许可', usageLicenseMeta(item.license_code).label],
      ['状态', stateMeta(item.status).label],
      ['更新时间', item.updated_at?.slice(0, 10) || '未提供'],
    ]
    if (item.organizer) facts.push(['主办方', item.organizer])
    if (item.date_certainty) facts.push(['日期状态', DATE_CERTAINTY_LABELS[item.date_certainty] || '待核实'])
    if (item.tags?.length) facts.push(['标签', item.tags.join('、')])
    return facts
  })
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

  return {
    busy,
    ready,
    savedError,
    refresh,
    toggle,
    card,
    paragraphs,
    failure,
    unavailable,
    saved,
    sourceUrl,
    fields,
    load,
    closeModal,
    authStore,
    usageLicenseMeta,
  }
}
