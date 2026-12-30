/**
 * RelatedBlock 的 ViewModel —— View: src/components/RelatedBlock.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, watch } from "vue"
import { useRouter } from "vue-router"
import { getRelatedByTitle } from '../../composables/useRelated.js'
import { apiFetch } from '../../models/services/api.js'
import { featureStore } from '../../models/stores/features.js'
import { authStore } from '../../models/stores/auth.js'
import { readResource } from '../shared/resourceActions.js'
import { resourceTypeLabels } from '../../models/services/typeLabels.js'

export function useRelatedBlockViewModel(props) {
  /**
   * 相关内容推荐（设计书 §9.3 / 批次 4）。
   * 传入 resourceId 时由服务端按同一分类/共同标签查询，只返回当前用户可见的已发布条目；
   * 功能开关关闭或请求失败时不显示（不退回静态假数据）。
   */
  const router = useRouter()
  const related = ref([])
  let revision = 0

  async function load() {
    const request = ++revision
    if (!featureStore.related_recommendations) {
      related.value = []
      return
    }
    if (props.resourceId) {
      try {
        const data = await apiFetch(`/api/resources/${encodeURIComponent(props.resourceId)}/related?limit=${props.limit}`, { auth: authStore.loggedIn, timeout: 4000 })
        if (request !== revision) return
        related.value = (data?.items || []).map((card) => ({
          id: card.resource_id,
          resourceId: card.resource_id,
          title: card.title,
          typeLabel: resourceTypeLabels[card.resource_type] || '学习内容',
          tags: (card.tags || []).slice(0, 3),
          reason: card.related_reason || '主题相近',
          route: 'notes',
        }))
      } catch (_) {
        if (request === revision) related.value = []
      }
      return
    }
    if (props.title) {
      related.value = getRelatedByTitle(props.title, props.limit)
    } else {
      related.value = []
    }
  }

  watch(() => [props.resourceId, props.title], load, { immediate: true })

  function open(item) {
    if (item.resourceId) return readResource(item.resourceId)
    router.push({ name: item.route })
  }

  return {
    related,
    open,
  }
}
