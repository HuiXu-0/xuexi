/**
 * AdminNotices 的 ViewModel —— View: src/views/admin/AdminNoticesView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { nextTick, onMounted, ref } from "vue"
import { useApiList } from '../../../composables/useApiList.js'
import { apiFetch } from '../../../models/services/api.js'
import { showToast } from '../../../composables/useToast.js'

export function useAdminNoticesViewModel() {
  const { items, loading, error, load } = useApiList('/api/admin/notices')
  const showForm = ref(false)
  const saving = ref(false)
  const title = ref('')
  const body = ref('')
  const saveError = ref('')
  onMounted(load)
  const toggleButton = ref(null)
  const titleField = ref(null)
  function toggleForm() {
    showForm.value = !showForm.value
    nextTick(() => (showForm.value ? titleField : toggleButton).value?.focus())
  }

  async function saveDraft() {
    if (saving.value || !title.value.trim() || !body.value.trim()) return
    saving.value = true
    saveError.value = ''
    try {
      await apiFetch('/api/resources', {
        method: 'POST',
        body: {
          resource_type: 'official_notice', title: title.value.trim(), body: body.value.trim(),
          visibility: 'campus', source_type: 'official',
        },
      })
      title.value = ''
      body.value = ''
      toggleForm()
      showToast('已保存为草稿，尚未发布。')
      await load()
    } catch (err) {
      saveError.value = err?.message || '保存结果未确认，请核对列表后重试。'
    } finally {
      saving.value = false
      if (!showForm.value) nextTick(() => toggleButton.value?.focus())
    }
  }

  return {
    items,
    loading,
    error,
    load,
    showForm,
    saving,
    title,
    body,
    saveError,
    toggleButton,
    titleField,
    toggleForm,
    saveDraft,
  }
}
