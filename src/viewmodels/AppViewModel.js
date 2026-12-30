/**
 * App 的 ViewModel —— View: src/App.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, onBeforeUnmount } from "vue"
import { useRouter, useRoute } from "vue-router"
import { detailContent, policyContent, feedbackSchemas } from '../models/data/details.js'
import { createSchemas } from '../models/data/createSchemas.js'
import { createBus } from '../models/stores/createBus.js'
import { authStore, signOut } from '../models/stores/auth.js'
import { loadFeatures } from '../models/stores/features.js'
import { setSessionExpiredHandler } from '../models/services/api.js'
import { sanitizeInternalTarget } from '../models/services/navigationTargets.js'
import { showToast } from '../composables/useToast.js'
import {
  openDetail,
  openPolicy,
  openFeedbackForm,
  openCreateForm,
  openPageItem,
  closeModal,
} from '../composables/useModal.js'

export function useAppViewModel() {
  const router = useRouter()
  const route = useRoute()
  let expiring = false
  let offSessionExpired = null

  /**
   * 会话过期统一处理（单飞）：API 层报告后由应用级 VM 提示、清状态并回登录页。
   * 多个请求同时 401 只触发一次；登录失败/403/断网不经过这里。
   */
  function handleSessionExpired() {
    if (expiring || !authStore.loggedIn) return
    if (route.name === 'login' || route.name === 'welcome') return
    expiring = true
    const redirect = sanitizeInternalTarget(route.fullPath)
    closeModal()
    signOut()
    showToast('登录已过期，请重新登录。')
    const target = redirect ? { name: 'login', query: { redirect } } : { name: 'login' }
    router.replace(target).finally(() => {
      expiring = false
    })
  }

  /**
   * 跨页面复用的动作统一用事件委托处理：
   *   data-item / data-modal / data-modal-close / data-route / data-page-item / data-create
   * 带本地状态的交互（筛选、加入、收藏、审核、Agent 开关等）留在各组件内部。
   */
  function onDocumentClick(event) {
    const detail = event.target.closest?.('[data-item]')
    if (detail) {
      event.preventDefault()
      openDetail(detail.dataset.item, event, detailContent)
      return
    }

    const modalBtn = event.target.closest?.('[data-modal]')
    if (modalBtn) {
      event.preventDefault()
      const kind = modalBtn.dataset.modal
      if (kind === 'bug' || kind === 'suggestion') openFeedbackForm(kind, event, feedbackSchemas)
      else if (kind === 'rules' || kind === 'privacy') openPolicy(kind, event, policyContent)
      else if (kind === 'notifications') openDetail('notifications', event, detailContent)
      return
    }

    if (event.target.closest?.('[data-modal-close]')) {
      closeModal()
      return
    }

    const routeBtn = event.target.closest?.('[data-route]')
    if (routeBtn) {
      event.preventDefault()
      router.push({ name: routeBtn.dataset.route })
      return
    }

    const pageItem = event.target.closest?.('[data-page-item]')
    if (pageItem) {
      event.preventDefault()
      openPageItem(pageItem.dataset.pageItem)
      return
    }

    const createBtn = event.target.closest?.('[data-create]')
    if (createBtn) {
      event.preventDefault()
      /*
       * 论坛帖子的表单要动态的「所属小组」选项（真实的小组列表）。
       *
       * 页面把它挂在 `createBus.schemas[kind]` 上 —— 因为这个全局委托
       * 拿不到页面的局部状态，只能用全局静态的 `createSchemas`。
       * 不取动态 schema 的话，新建的小组在表单里根本选不到。
       */
      const kind = createBtn.dataset.create
      const dynamic = createBus.schemas[kind]
      const schemaMap = dynamic ? { ...createSchemas, [kind]: dynamic } : createSchemas
      openCreateForm(kind, schemaMap, event)
    }
  }

  onMounted(() => {
    loadFeatures()
    offSessionExpired = setSessionExpiredHandler(handleSessionExpired)
    document.addEventListener('click', onDocumentClick)
  })
  onBeforeUnmount(() => {
    offSessionExpired?.()
    document.removeEventListener('click', onDocumentClick)
  })

  return {}
}
