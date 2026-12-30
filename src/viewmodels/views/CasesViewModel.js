/**
 * Cases 的 ViewModel —— View: src/views/CasesView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { readResource } from '../shared/resourceActions.js'
import { resourceRevision } from '../../models/services/resourceActions.js'
import { onMounted, ref, computed, watch, watchEffect } from "vue"
import { featureStore } from '../../models/stores/features.js'
import { caseFilters } from '../../models/data/pages.js'
import { openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { showToast } from '../../composables/useToast.js'
import {
  caseSections,
  sectionStates,
  recommendStates,
} from '../../models/stores/caseAuth.js'
import { useApiList } from '../../composables/useApiList.js'
import { useServerResourceList } from '../../composables/useServerResourceList.js'
import { useRouteFilters } from '../../composables/useRouteFilters.js'
import { apiFetch } from '../../models/services/api.js'
import { registerCreateSchema } from '../../models/stores/createBus.js'
import { authStore } from '../../models/stores/auth.js'
import { mapResourceCard } from '../../models/services/resourceCard.js'

export function useCasesViewModel() {

  const localMode = computed(() => featureStore.case_submission)

  /** 分项公开状态的可选项 */
  const sectionOptions = [
    { value: 'show', label: '公开' },
    { value: 'hidden', label: '不公开' },
    { value: 'ask', label: '待确认' },
  ]

  // 筛选与路由查询同步：刷新、后退、分享链接都能恢复
  const { category, query } = useRouteFilters({
    categories: caseFilters.map((f) => f.value).filter((v) => v !== 'all'),
  })

  // 服务端筛选：q / category 走接口，超过一页的案例也能找到
  const {
    rawItems: backendItems,
    loading: listLoading,
    error: listError,
    hasMore,
    loadList,
    loadMore,
  } = useServerResourceList({
    resourceType: 'project_case',
    filters: () => ({ q: query.value, category: category.value }),
  })

  /**
   * 我收到的推荐申请（案例作者视角）。
   *
   * §6.3.3：「平台应保存学生对具体展示范围的确认记录。」——
   * 这些记录必须来自服务器，不能只活在某个人的浏览器内存里。
   */
  const {
    items: authItems,
    error: authListError,
    load: loadAuths,
  } = useApiList('/api/case-authorizations/mine', { fallback: [] })

  onMounted(() => {
    loadList()
    loadAuths()
  })

  watch(resourceRevision, loadList)
  const allCases = computed(() => backendItems.value.map(card => mapResourceCard(card, 'case')))

  const visible = computed(() => allCases.value)

  /** 空状态操作：清掉筛选与关键词 */
  function resetFilter() {
    category.value = 'all'
    query.value = ''
    showToast('已清除筛选条件，显示全部实践案例。')
  }

  /** 空状态操作：直接打开发布案例表单 */
  function openCreateCase(event) {
    openCreateForm('case', createSchemas, event)
  }

  /**
   * 推荐表单的动态 schema ——「项目名称」改成**从已发布案例里选**。
   *
   * 早前是让用户手填项目名称和作者，于是：
   *   - 名字填错就找不到对应的案例
   *   - 作者名只是个文本，没有 student_id，授权记录挂不到人身上
   * 改成下拉选择后，提交的是真实的 case_id，
   * 授权记录能准确地落到案例作者名下。
   */
  function buildRecommendSchema() {
    const base = createSchemas.recommendation
    const options = (allCases.value || [])
      .filter((c) => c.id)
      .map((c) => [c.id, c.title || c.name || c.id])
    return {
      ...base,
      fields: base.fields.map((f) => {
        if (f.name === 'title') {
          return { ...f, type: 'select', label: '选择项目案例', options, required: true }
        }
        if (f.name === 'author') {
          /* 作者由案例决定，不再手填 */
          return { ...f, type: 'hidden', required: false, default: '' }
        }
        return f
      }),
    }
  }

  watchEffect(() => {
    registerCreateSchema('recommendation', buildRecommendSchema())
  })

  /** 能不能发起推荐（教师 / 管理员） */
  const canRecommend = computed(() => authStore.role === 'teacher' || authStore.role === 'admin')

  /* ---------- 分项公开与推荐授权（设计书 §5.6.5 / §5.6.6） ---------- */

  const selectedCaseId = ref('')

  /** 后端授权记录：case_id → 记录 */
  const authMap = computed(() => {
    const map = {}
    for (const a of authItems.value || []) {
      /*
       * 列表按 `updated_at desc` 排（最新的在前），所以**只填第一次遇到的**。
       *
       * 早前是无条件 `map[a.case_id] = a` —— 那会把 map 里留成**最旧**的那条：
       * 一个案例可能有多条记录（推荐过两次、被确认过），
       * 页面显示的状态于是比实际旧，点「接受」会拿到已处理的记录 → 409。
       */
      if (!map[a.case_id]) map[a.case_id] = a
    }
    return map
  })

  function authOf(caseId) {
    return authMap.value[caseId] || { state: 'none' }
  }

  const pendingCase = computed(() => authMap.value[selectedCaseId.value] || authItems.value[0] || null)
  const pendingAuth = pendingCase
  watch(authItems, () => {
    if (!authMap.value[selectedCaseId.value]) selectedCaseId.value = authItems.value[0]?.case_id || ''
  })

  /** 草稿：逐项公开状态 */
  const draftSections = ref({})

  /* 切换案例时载入该案例的当前授权状态作为草稿 */
  watch(
    pendingCase,
    () => {
      if (pendingAuth.value) {
        draftSections.value = { ...pendingAuth.value.sections }
      }
    },
    { immediate: true }
  )

  /**
   * 接受推荐。
   *
   * **决定权在案例作者手里**（§6.3.3）—— 后端会校验调用者是不是作者本人，
   * 教师也代确认不了。
   */
  async function onAcceptAuth() {
    if (!pendingCase.value) return
    const auth = pendingAuth.value
    if (!auth.id) {
      showToast('该案例没有待确认的推荐申请。')
      return
    }
    try {
      const res = await apiFetch(`/api/case-authorizations/${auth.id}/decide`, {
        method: 'POST',
        body: { decision: 'accepted', sections: draftSections.value },
      })
      loadAuths()
      showToast(res.message || '已接受推荐。')
    } catch (err) {
      showToast(`确认失败：${err?.message || '后端不可达'}`)
    }
  }

  /** 拒绝推荐申请 */
  async function onRejectAuth() {
    if (!pendingCase.value) return
    const auth = pendingAuth.value
    if (!auth.id) {
      showToast('该案例没有待确认的推荐申请。')
      return
    }
    try {
      const res = await apiFetch(`/api/case-authorizations/${auth.id}/decide`, {
        method: 'POST',
        body: { decision: 'rejected', sections: draftSections.value },
      })
      loadAuths()
      showToast(res.message || '已拒绝本次推荐申请。')
    } catch (err) {
      showToast(`操作失败：${err?.message || '后端不可达'}`)
    }
  }

  /** 撤回尚未授权继续展示的内容（§5.6.6 第 7 步） */
  async function onRevokeAuth() {
    if (!pendingCase.value) return
    const auth = pendingAuth.value
    if (!auth.id) {
      showToast('该案例没有可撤回的授权记录。')
      return
    }
    try {
      const res = await apiFetch(`/api/case-authorizations/${auth.id}/revoke`, {
        method: 'POST',
        body: { sections: ['detail', 'doc', 'code'] },
      })
      loadAuths()
      showToast(res.message || '已撤回未授权继续展示的内容。')
    } catch (err) {
      showToast(`撤回失败：${err?.message || '后端不可达'}`)
    }
  }

  return {
    localMode,
    sectionOptions,
    category,
    query,
    listError,
    listLoading,
    loadList,
    authItems,
    authListError,
    loadAuths,
    visible,
    resetFilter,
    openCreateCase,
    canRecommend,
    selectedCaseId,
    authMap,
    authOf,
    pendingCase,
    pendingAuth,
    draftSections,
    onAcceptAuth,
    onRejectAuth,
    onRevokeAuth,
    readResource,
    caseFilters,
    caseSections,
    recommendStates,
  }
}
