import { ref } from 'vue'
import { apiFetch } from '../services/api.js'

/**
 * 列表页读后端。
 *
 * ## 为什么不让每个页面各写一遍
 *
 * 五个列表页要读的东西是同一件事：拉一页、按类型过滤、映射成展示形状、
 * 失败时降级到静态数据。抄五遍就是五个地方会各自腐烂。
 *
 * ## 降级策略
 *
 * 后端不可达（GitHub Pages 上的静态站点访问不到本机 8000 端口）
 * 时**不白屏**，退回前端自带的静态数据 —— 但要在界面上说清楚
 * 「当前展示的是内置示例内容」。
 *
 * 后端可达但返回 0 条时**不退回静态数据** —— 那是「真的没有」，
 * 拿示例数据糊上去是在骗人。
 */
export function useApiList(path, { limit = 100, fallback = [] } = {}) {
  const items = ref([])
  const total = ref(0)
  const loading = ref(false)
  /** '' 表示正常；非空表示后端不可达，页面应退回静态数据 */
  const error = ref('')
  /** 后端可达但没有内容（与「后端不可达」是两回事） */
  const empty = ref(false)

  let revision = 0
  async function load() {
    const request = ++revision
    loading.value = true
    error.value = ''
    try {
      const sep = path.includes('?') ? '&' : '?'
      const data = await apiFetch(`${path}${sep}limit=${limit}`)
      if (request !== revision) return
      const list = Array.isArray(data?.items) ? data.items : []
      items.value = list
      total.value = Number.isFinite(data?.total) ? data.total : list.length
      empty.value = list.length === 0
    } catch (err) {
      if (request !== revision) return
      error.value = err?.message || '内容加载失败'
      items.value = []
      total.value = 0
      empty.value = false
    } finally {
      if (request === revision) loading.value = false
    }
  }

  /** 后端不可达时该显示的东西 */
  function fallbackItems() {
    return fallback
  }

  return { items, total, loading, error, empty, load, fallbackItems }
}
