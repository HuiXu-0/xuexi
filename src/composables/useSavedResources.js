import { computed, ref, watch } from 'vue'
import { authStore } from '../models/stores/auth.js'
import { apiFetch } from '../models/services/api.js'
import { showToast } from './useToast.js'

// 同一会话的首页、笔记和阅读器共用一个收藏列表。切换身份立即丢弃旧响应。
const saved = ref([])
const ids = computed(() => new Set(saved.value.map(item => item.resource_id)))
const reading = ref(false)
const writing = ref(false)
const error = ref('')
const ready = ref(false)
const busy = computed(() => reading.value || writing.value)
let revision = 0
watch(() => authStore.token, () => {
  revision++
  saved.value = []
  error.value = ''
  reading.value = writing.value = ready.value = false
}, { flush: 'sync' })

async function refresh() {
  if (!authStore.loggedIn) return
  const request = ++revision
  reading.value = true
  error.value = ''
  try {
    const result = await apiFetch('/api/resources/saved')
    if (request !== revision) return
    saved.value = result.items
    ready.value = true
  } catch (err) {
    if (request !== revision) return
    saved.value = []
    ready.value = false
    error.value = err.message || '无法读取收藏'
  } finally {
    if (request === revision) reading.value = false
  }
}

async function toggle(id) {
  if (!id || busy.value || !ready.value || !authStore.loggedIn) return
  const token = authStore.token
  const removing = ids.value.has(id)
  writing.value = true
  try {
    await apiFetch(`/api/resources/saved/${encodeURIComponent(id)}`, { method: removing ? 'DELETE' : 'PUT' })
    if (token !== authStore.token) return
    await refresh()
    if (token !== authStore.token) return
    if (!ready.value || ids.value.has(id) === removing) {
      showToast('操作已提交，请刷新收藏核对结果。')
      return
    }
    showToast(removing ? '已取消收藏。' : '已收藏，下次可从首页「最近收藏」继续阅读。')
  } catch (err) {
    if (token !== authStore.token) return
    error.value = `操作未确认：${err.message}，请重新读取收藏。`
    ready.value = false
    showToast(error.value)
  } finally {
    if (token === authStore.token) writing.value = false
  }
}

export function useSavedResources() {
  return { saved, ids, ready, busy, error, refresh, toggle }
}
