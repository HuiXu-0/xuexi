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
import { useApiList } from '../../composables/useApiList.js'
import { mapResourceCard } from '../../models/services/resourceCard.js'

export function useResourcesViewModel() {
  const category = ref('all')
  const query = ref('')

  const {
    items: backendItems,
    error: listError,
    loading: listLoading,
    load: loadList,
  } = useApiList('/api/resources?resource_type=external_resource&scope=published')

  onMounted(loadList)

  watch(resourceRevision, loadList)
  const allResources = computed(() => backendItems.value.map(card => mapResourceCard(card, 'resource')))

  const visible = computed(() => {
    const q = query.value.trim().toLowerCase()
    return allResources.value.filter((r) => {
      const matchCat = category.value === 'all' || r.category === category.value
      const matchQuery = !q || `${r.title} ${r.desc} ${r.keywords}`.toLowerCase().includes(q)
      return matchCat && matchQuery
    })
  })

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
