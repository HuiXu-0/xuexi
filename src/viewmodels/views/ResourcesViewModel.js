/**
 * Resources 的 ViewModel —— View: src/views/ResourcesView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { readResource } from '../shared/resourceActions.js'
import { resourceRevision } from '../../models/services/resourceActions.js'
import { onMounted, ref, computed, watch } from "vue"
import { resourceFilters } from '../../models/data/pages.js'
import { openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { showToast } from '../../composables/useToast.js'
import { useServerResourceList } from '../../composables/useServerResourceList.js'
import { useRouteFilters } from '../../composables/useRouteFilters.js'
import { mapResourceCard } from '../../models/services/resourceCard.js'

export function useResourcesViewModel() {
  // 筛选与路由查询同步：刷新、后退、分享链接都能恢复
  const { category, query } = useRouteFilters({
    categories: resourceFilters.map((f) => f.value).filter((v) => v !== 'all'),
  })

  // 服务端筛选：关键词覆盖描述/来源，超过一页的数据也能找到
  const {
    rawItems: backendItems,
    loading: listLoading,
    error: listError,
    hasMore,
    loadList,
    loadMore,
  } = useServerResourceList({
    resourceType: 'external_resource',
    filters: () => ({ q: query.value, category: category.value }),
  })

  onMounted(loadList)

  watch(resourceRevision, loadList)
  const allResources = computed(() => backendItems.value.map(card => mapResourceCard(card, 'resource')))
  const visible = computed(() => allResources.value)

  /** 空状态操作：清掉筛选与关键词 */
  function resetFilter() {
    category.value = 'all'
    query.value = ''
    showToast('已清除筛选条件，显示全部资源条目。')
  }

  /** 空状态操作：直接打开提交资源表单 */
  function openCreateResource(event) {
    openCreateForm('resource', createSchemas, event)
  }

  return {
    category,
    query,
    listError,
    listLoading,
    loadList,
    visible,
    resetFilter,
    openCreateResource,
    readResource,
    resourceFilters,
  }
}
