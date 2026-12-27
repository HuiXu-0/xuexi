import { computed, ref } from 'vue'
import { apiFetch } from '../models/services/api.js'

// 刷新会取消旧请求的界面更新；追加失败不丢掉之前已读到的页。
export function useApiList(path, { limit = 100 } = {}) {
  const items = ref([])
  const total = ref(0)
  const loading = ref(false)
  const error = ref('')
  const offset = ref(0)
  const hasMore = computed(() => offset.value < total.value)
  const empty = computed(() => !loading.value && !error.value && items.value.length === 0)
  let revision = 0

  async function fetchPage(append) {
    if (append && (loading.value || !hasMore.value)) return
    const request = ++revision
    loading.value = true
    error.value = ''
    try {
      const sep = path.includes('?') ? '&' : '?'
      const start = append ? offset.value : 0
      const data = await apiFetch(`${path}${sep}limit=${limit}${start ? `&offset=${start}` : ''}`)
      if (request !== revision) return
      const list = Array.isArray(data?.items) ? data.items : []
      if (append) {
        // 资源按 ID 去重，不能按标题合并同名内容。
        const seen = new Set(items.value.map(item => item.resource_id))
        items.value.push(...list.filter(item => !item.resource_id || !seen.has(item.resource_id)))
      } else {
        items.value = list
      }
      offset.value = start + list.length
      total.value = list.length && Number.isFinite(data?.total) ? data.total : offset.value
    } catch (err) {
      if (request !== revision) return
      error.value = err?.message || '内容加载失败'
      if (!append) {
        items.value = []
        offset.value = total.value = 0
      }
    } finally {
      if (request === revision) loading.value = false
    }
  }
  const load = () => fetchPage(false)
  const loadMore = () => fetchPage(true)
  return { items, total, loading, error, empty, load, hasMore, loadMore }
}
