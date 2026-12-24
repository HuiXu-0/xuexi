<script setup>
import { computed, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { useSavedResources } from '../composables/useSavedResources.js'
import { closeModal } from '../composables/useModal.js'
import { apiFetch } from '../services/api.js'
import { authStore } from '../stores/auth.js'
import { usageLicenseMeta, visibilityMeta, stateMeta } from '../data/dict.js'
import { DATE_CERTAINTY_LABELS } from '../services/resourceCard.js'

const props = defineProps({ id: { type: String, required: true } })
const emit = defineEmits(['title'])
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
</script>

<template>
  <div class="modal-body reading-body" tabindex="0" role="region" aria-label="资料正文">
    <p v-if="failure" role="alert">{{ failure }}</p>
    <p v-else-if="!card" role="status">正在读取，请稍候…</p>
    <template v-else>
      <h3 v-if="card.title.length > 50" class="reading-title">{{ card.title }}</h3>
      <p class="reading-text">{{ card.body || card.summary || '暂无正文' }}</p>
      <a v-if="sourceUrl" class="text-link" :href="sourceUrl" target="_blank" rel="noopener noreferrer">
        打开原始资源（站外） <AppIcon name="i-external" />
      </a>
      <div class="modal-info">
        <div v-for="[label, value] in fields" :key="label" class="info-cell">
          <span>{{ label }}</span><strong>{{ value }}</strong>
        </div>
      </div>
      <div class="form-help">{{ usageLicenseMeta(card.license_code).desc }}</div>
    </template>
  </div>
  <div class="reader-footer">
    <p v-if="card && savedError" role="alert">{{ savedError }}</p>
    <div class="page-actions">
      <button class="outline-btn" @click="closeModal">关闭详情</button>
      <button v-if="failure && !unavailable" class="solid-btn" @click="load">重新读取</button>
      <template v-if="card && authStore.loggedIn && card.status === 'published'">
        <button v-if="savedError" class="solid-btn" @click="refresh">刷新收藏</button>
        <button v-else class="solid-btn" :disabled="busy || !ready" :aria-pressed="saved" @click="toggle(id)">
          <AppIcon :name="saved ? 'i-check' : 'i-bookmark'" />{{ busy ? '同步中…' : saved ? '取消收藏' : '收藏' }}
        </button>
      </template>
    </div>
  </div>
</template>
