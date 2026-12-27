import { ref } from 'vue'
import { apiFetch } from '../models/services/api.js'
import { showToast } from './useToast.js'

/** 专用处置接口在同一事务写业务与审计，无需再调用通用审计接口。 */
export function useAdminDecision() {
  const pending = ref(null)
  const busy = ref(false)

  function ask(id, action) {
    if (!busy.value) pending.value = { id, action }
  }

  function cancel() {
    if (!busy.value) pending.value = null
  }

  async function save(path, reason, list) {
    if (!pending.value || busy.value || list.error.value) return
    busy.value = true
    try {
      await apiFetch(path, {
        method: 'PATCH',
        body: { status: pending.value.action, resolution_note: reason },
      })
      pending.value = null
      await list.load()
      showToast(list.error.value ? '处理结果已保存，但列表刷新失败，请重新加载。' : '处理结果已保存。')
    } catch (err) {
      if (err.status === 409) {
        pending.value = null
        await list.load()
      }
      showToast(err.message || '未能确认处理结果，请刷新后重试。')
    } finally {
      busy.value = false
    }
  }

  return { pending, busy, ask, cancel, save }
}
