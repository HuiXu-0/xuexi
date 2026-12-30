/**
 * Competitions 的 ViewModel —— View: src/views/CompetitionsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { readResource } from '../shared/resourceActions.js'
import { resourceRevision } from '../../models/services/resourceActions.js'
import { onMounted, ref, computed, watch } from "vue"
import { featureStore } from '../../models/stores/features.js'
import {
  competitionFilters,
  competitionStatusOptions,
  competitionChecklist,
} from '../../models/data/pages.js'
import { showToast } from '../../composables/useToast.js'
import { openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { useServerResourceList } from '../../composables/useServerResourceList.js'
import { useRouteFilters } from '../../composables/useRouteFilters.js'
import { mapResourceCard } from '../../models/services/resourceCard.js'

export function useCompetitionsViewModel() {

  const localMode = computed(() => featureStore.competition_submission)

  // 筛选与路由查询同步（含信息状态）：刷新、后退、分享链接都能恢复
  const { category, query, status } = useRouteFilters({
    categories: competitionFilters.map((f) => f.value).filter((v) => v !== 'all'),
    statuses: competitionStatusOptions.map((o) => o.value).filter((v) => v !== 'all'),
  })

  // 服务端筛选 q / category；信息状态（可信度）仍在本地按返回结果筛
  const {
    rawItems: backendItems,
    loading: listLoading,
    error: listError,
    hasMore,
    loadList,
    loadMore,
  } = useServerResourceList({
    resourceType: 'competition',
    filters: () => ({ q: query.value, category: category.value }),
    limit: 100,
  })

  onMounted(loadList)

  watch(resourceRevision, loadList)
  const allItems = computed(() => backendItems.value.map(card => mapResourceCard(card, 'competition')))

  const visible = computed(() => {
    const st = status.value
    return allItems.value.filter((c) => st === 'all' || c.status === st)
  })

  /** 空状态操作：清掉全部筛选条件 */
  function resetFilter() {
    category.value = 'all'
    status.value = 'all'
    query.value = ''
    showToast('已清除筛选条件，显示全部竞赛线索。')
  }

  /** 空状态操作：直接打开提交竞赛线索表单 */
  function openCreateCompetition(event) {
    openCreateForm('competition', createSchemas, event)
  }

  return {
    localMode,
    category,
    status,
    query,
    listError,
    listLoading,
    loadList,
    visible,
    resetFilter,
    openCreateCompetition,
    readResource,
    competitionFilters,
    competitionStatusOptions,
    competitionChecklist,
  }
}
