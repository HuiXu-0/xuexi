/**
 * TeacherReviews 的 ViewModel —— View: src/views/teacher/TeacherReviewsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted } from "vue"
import { useApiList } from '../../../composables/useApiList.js'

export function useTeacherReviewsViewModel() {

  const { items, loading, error, load } = useApiList('/api/teacher/authorizations')
  const states = { accepted: '已接受', modified: '已调整授权范围', pending: '等待作者确认', confirmed: '已确认', approved: '已同意', rejected: '已拒绝', revoked: '已撤回', withdrawn: '已撤回', changes_requested: '需要修改' }
  onMounted(load)

  return {
    items,
    loading,
    error,
    load,
    states,
  }
}
