/**
 * Competitions 的 ViewModel —— View: src/views/CompetitionsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { readResource } from '../shared/resourceActions.js'
import { resourceRevision } from '../../models/services/resourceActions.js'
import { onMounted, computed, watch } from "vue"
import { featureStore } from '../../models/stores/features.js'
import {
  competitionFilters,
  competitionStatusOptions,
  competitionStageOptions,
  competitionCertaintyOptions,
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

  // 分类 + 往届属性（status）+ 报名阶段（stage）+ 日期可信度（certainty）同步路由
  const { category, query, status, stage, certainty } = useRouteFilters({
    categories: competitionFilters.map((f) => f.value).filter((v) => v !== 'all'),
    statuses: competitionStatusOptions.map((o) => o.value).filter((v) => v !== 'all'),
    extras: {
      stage: competitionStageOptions.map((o) => o.value).filter((v) => v !== 'all'),
      certainty: competitionCertaintyOptions.map((o) => o.value).filter((v) => v !== 'all'),
    },
  })

  // 全部条件走服务端筛选（分类、往届属性、报名阶段、日期可信度、关键词）
  const {
    rawItems: backendItems,
    loading: listLoading,
    error: listError,
    hasMore,
    loadList,
    loadMore,
  } = useServerResourceList({
    resourceType: 'competition',
    filters: () => ({
      q: query.value,
      category: category.value,
      edition: status.value,
      stage: stage.value,
      certainty: certainty.value,
    }),
    limit: 24,
  })

  onMounted(loadList)

  watch(resourceRevision, loadList)
  const visible = computed(() => backendItems.value.map(card => mapResourceCard(card, 'competition')))

  /** 空状态操作：清掉全部筛选条件 */
  function resetFilter() {
    category.value = 'all'
    status.value = 'all'
    stage.value = 'all'
    certainty.value = 'all'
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
    stage,
    certainty,
    query,
    listError,
    listLoading,
    hasMore,
    loadMore,
    loadList,
    visible,
    resetFilter,
    openCreateCompetition,
    readResource,
    competitionFilters,
    competitionStatusOptions,
    competitionStageOptions,
    competitionCertaintyOptions,
    competitionChecklist,
  }
}
