/**
 * RelatedBlock 的 ViewModel —— View: src/components/RelatedBlock.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed } from "vue"
import { useRouter } from "vue-router"
import { getRelatedByTitle } from '../../composables/useRelated.js'

export function useRelatedBlockViewModel(props) {
  /**
   * 相关内容推荐（设计书 §9.3）。
   *
   * 关联只提供导航，不改变被关联对象的可见性和使用许可 ——
   * 点击时仍按普通条目的权限规则处理。
   *
   * 关联结果由真实数据的标签交集与关键词重叠算出，不是静态列表。
   */

  const router = useRouter()
  const related = computed(() => getRelatedByTitle(props.title, props.limit))

  function open(item) {
    router.push({ name: item.route })
  }

  return {
    related,
    open,
  }
}
