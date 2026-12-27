/**
 * TeacherContent 的 ViewModel —— View: src/views/teacher/TeacherContentView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted } from "vue"
import { authStore } from '../../../models/stores/auth.js'
import { useApiList } from '../../../composables/useApiList.js'

export function useTeacherContentViewModel() {
  const allowed = computed(() => authStore.role === 'admin' || authStore.contentAdmin)
  const { loading, items, load, error } = useApiList('/api/teacher/notices')
  onMounted(() => { if (allowed.value) load() })

  return {
    allowed,
    loading,
    items,
    load,
    error,
  }
}
