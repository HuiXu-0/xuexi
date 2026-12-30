/**
 * Profile 的 ViewModel —— View: src/views/ProfileView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, watch, onMounted } from "vue"
import { useRoute, useRouter } from "vue-router"
import { profileContentLinks } from '../../models/data/pages.js'
import { feedbackLabel, roleMeta } from '../../models/data/dict.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { openCreateForm } from '../../composables/useModal.js'
import { authStore, signOut, syncProfileName } from '../../models/stores/auth.js'
import { showToast } from '../../composables/useToast.js'
import { useApiList } from '../../composables/useApiList.js'
import { feedbackBus } from '../../models/stores/feedbackBus.js'
import { featureStore } from '../../models/stores/features.js'
import { apiFetch } from '../../models/services/api.js'
import { useSavedResources } from '../../composables/useSavedResources.js'
import { readResource } from '../shared/resourceActions.js'

export function useProfileViewModel() {
  const route = useRoute()
  const router = useRouter()

  /**
   * 显示名称跟随登录态。
   * 此前这里是写死的「学生演示账号」，教师登录后个人中心仍显示学生名，
   * 与右上角的当前身份矛盾（设计书 §3.1 身份要前后一致）。
   * 未登录时回落到当前角色的默认演示名。
   */
  const displayName = ref(authStore.displayName || `${roleMeta(authStore.role).label}账号`)
  const direction = ref('')
  const bio = ref('')
  const profileVersion = ref(null)
  const profileLoading = ref(false)
  const profileSaving = ref(false)
  const profileError = ref('')

  /**
   * 我提交过的反馈与处理进度。
   *
   * 早前这个区块只有两个演示按钮 —— 点了什么都不会发生，
   * `agent_feedback` 表建了、管理端也在读它，却没有创建路径。
   */
  const {
    items: myFeedbacks,
    error: feedbackError,
    load: loadFeedbacks,
  } = useApiList('/api/feedback/mine', { fallback: [] })

  const {
    items: myReports,
    error: reportError,
    load: loadReports,
  } = useApiList('/api/reports/mine', { fallback: [] })

  const {
    items: myAppeals,
    error: appealError,
    load: loadAppeals,
  } = useApiList('/api/moderation/appeals/mine', { fallback: [] })

  const {
    items: myModerationCases,
    error: moderationCaseError,
    load: loadModerationCases,
  } = useApiList('/api/moderation/cases/mine', { fallback: [] })

  function refreshProgress() {
    loadFeedbacks()
    loadReports()
    loadAppeals()
    loadModerationCases()
  }

  async function loadProfile() {
    if (!authStore.loggedIn) return
    profileLoading.value = true
    profileVersion.value = null
    profileError.value = ''
    try {
      const profile = await apiFetch('/api/learning/profile')
      displayName.value = profile.display_name || authStore.displayName
      direction.value = profile.basics?.direction || ''
      bio.value = profile.basics?.bio || ''
      profileVersion.value = profile.profile_version
      syncProfileName(profile)
    } catch (error) {
      profileError.value = error.message || '个人资料读取失败'
    } finally {
      profileLoading.value = false
    }
  }

  /* ── 隐私设置（V1.0 M16）────────────────────────────────────
   * 三个开关都有真实生效点：教师提醒 / 成员列表显示 / 案例推荐邀请。
   */
  const privacy = ref({
    allow_teacher_remind: true,
    show_in_member_list: true,
    allow_case_recommend: true,
  })
  const privacySaving = ref(false)
  const privacyError = ref('')

  async function loadPrivacy() {
    if (!authStore.loggedIn) return
    privacyError.value = ''
    try {
      const data = await apiFetch('/api/account/privacy')
      privacy.value = {
        allow_teacher_remind: !!data?.allow_teacher_remind,
        show_in_member_list: !!data?.show_in_member_list,
        allow_case_recommend: !!data?.allow_case_recommend,
      }
    } catch (err) {
      privacyError.value = err?.message || '隐私设置读取失败'
    }
  }

  async function savePrivacy() {
    if (privacySaving.value) return
    privacySaving.value = true
    privacyError.value = ''
    try {
      const data = await apiFetch('/api/account/privacy', {
        method: 'PUT',
        body: { ...privacy.value },
      })
      privacy.value = {
        allow_teacher_remind: !!data?.allow_teacher_remind,
        show_in_member_list: !!data?.show_in_member_list,
        allow_case_recommend: !!data?.allow_case_recommend,
      }
      showToast('隐私设置已保存。')
    } catch (err) {
      privacyError.value = err?.message || '隐私设置保存失败'
      showToast(privacyError.value)
    } finally {
      privacySaving.value = false
    }
  }

  /* ── 教师资格确认（V1.0 M16）────────────────────────────────
   * 注册一律 student；教师身份由管理员核验后授予。
   */
  const teacherConfirm = ref(null)
  const isTeacherRole = ref(false)
  const tcTeacherNo = ref('')
  const tcDepartment = ref('')
  const tcNote = ref('')
  const tcBusy = ref(false)
  const tcError = ref('')

  async function loadTeacherConfirmation() {
    if (!authStore.loggedIn) return
    try {
      const data = await apiFetch('/api/account/teacher-confirmation/mine')
      teacherConfirm.value = data?.item || null
      isTeacherRole.value = !!data?.is_teacher
    } catch (_) {
      /* 读不到就不展示表单状态，不影响其他区块 */
    }
  }

  async function submitTeacherConfirmation() {
    tcError.value = ''
    if (!tcTeacherNo.value.trim()) {
      tcError.value = '请填写工号 / 教工编号。'
      return
    }
    tcBusy.value = true
    try {
      const data = await apiFetch('/api/account/teacher-confirmation', {
        method: 'POST',
        body: {
          teacher_no: tcTeacherNo.value.trim(),
          department: tcDepartment.value.trim(),
          note: tcNote.value.trim(),
        },
      })
      showToast(data?.message || '教师资格确认申请已提交。')
      tcTeacherNo.value = ''
      tcDepartment.value = ''
      tcNote.value = ''
      await loadTeacherConfirmation()
    } catch (err) {
      tcError.value = err?.message || '提交失败'
    } finally {
      tcBusy.value = false
    }
  }

  /* ── 个人中心分区（计划 §3.1）：我的学习 / 我的收藏 / 我的作品 / 消息与进度 / 账号与隐私 ── */
  const profileTabs = [
    { value: 'learning', label: '我的学习' },
    { value: 'saved', label: '我的收藏' },
    { value: 'works', label: '我的作品' },
    { value: 'progress', label: '消息与进度' },
    { value: 'account', label: '账号与隐私' },
  ]
  const validTab = (value) => profileTabs.some((t) => t.value === value)
  const activeTab = ref(validTab(route.query.tab) ? route.query.tab : 'learning')

  function setTab(tab) {
    if (!validTab(tab) || tab === activeTab.value) return
    activeTab.value = tab
    const query = { ...route.query }
    if (tab === 'learning') delete query.tab
    else query.tab = tab
    router.replace({ path: '/profile', query })
  }
  watch(
    () => route.query.tab,
    (value) => { activeTab.value = validTab(value) ? value : 'learning' },
  )

  /** 我的收藏：跨类型收藏列表，取消收藏只移除书签 */
  const {
    saved: savedItems,
    busy: savedBusy,
    error: savedError,
    refresh: loadSaved,
    toggle: toggleSaved,
  } = useSavedResources()

  /** 我的作品：本人提交的内容与当前状态 */
  const works = ref([])
  const worksLoading = ref(false)
  const worksError = ref('')
  const workTypeLabels = {
    platform_note: '学习笔记',
    external_resource: '资源导航',
    project_case: '优秀案例',
    competition: '竞赛',
    official_notice: '官方通知',
  }
  const workStatusLabels = {
    draft: '草稿', returned: '退回修改', hidden: '已下架', published: '已发布',
    pending: '审核中', review: '审核中', removed: '已拒绝', archived: '已归档',
  }

  async function loadWorks() {
    if (!authStore.loggedIn) {
      works.value = []
      return
    }
    worksLoading.value = true
    worksError.value = ''
    try {
      const data = await apiFetch('/api/resources?scope=mine&limit=30')
      works.value = Array.isArray(data?.items) ? data.items : []
    } catch (err) {
      worksError.value = err?.message || '作品读取失败'
    } finally {
      worksLoading.value = false
    }
  }

  /* ── 最近阅读（批次 5）：仅本人可见，可逐条移除或清空；不影响收藏与任务 ── */
  const readingItems = ref([])
  const readingBusy = ref(false)
  const readingError = ref('')

  async function loadReading() {
    if (!authStore.loggedIn || featureStore.reading_history === false) {
      readingItems.value = []
      return
    }
    readingBusy.value = true
    readingError.value = ''
    try {
      const data = await apiFetch('/api/reading-history?limit=12', { timeout: 4000 })
      readingItems.value = Array.isArray(data?.items) ? data.items : []
    } catch (err) {
      readingError.value = ''
      readingItems.value = []
      if (err?.status !== 403) readingError.value = err?.message || '最近阅读读取失败'
    } finally {
      readingBusy.value = false
    }
  }

  async function removeReading(resourceId) {
    try {
      await apiFetch(`/api/reading-history/${encodeURIComponent(resourceId)}`, { method: 'DELETE' })
      readingItems.value = readingItems.value.filter((i) => i.resource_id !== resourceId)
    } catch (err) {
      showToast(err?.message || '移除失败')
    }
  }

  async function clearReading() {
    if (typeof window !== 'undefined' && !window.confirm('清空最近阅读记录？收藏和学习任务不受影响。')) return
    try {
      await apiFetch('/api/reading-history', { method: 'DELETE' })
      readingItems.value = []
      showToast('已清空最近阅读记录。')
    } catch (err) {
      showToast(err?.message || '清空失败')
    }
  }

  function goNotesMine() {
    router.push({ path: '/notes', hash: '#library' })
  }

  onMounted(() => {
    refreshProgress()
    loadProfile()
    loadPrivacy()
    loadTeacherConfirmation()
    loadSaved()
    loadWorks()
    loadReading()
  })
  watch(() => feedbackBus.dataVersion, refreshProgress)

  function appealCase(id, event) {
    const schema = createSchemas.moderationAppeal
    const fields = schema.fields.map((field) =>
      field.name === 'caseId' ? { ...field, value: id, readonly: true } : field
    )
    openCreateForm('moderationAppeal', { moderationAppeal: { ...schema, fields } }, event)
  }

  /** 反馈状态的中文标签 */
  const feedbackStatusLabels = {
    new: '待分诊',
    triaged: '处理中',
    resolved: '已处理',
    rejected: '不采纳',
  }

  const caseStatusLabels = {
    created: '待审核', analyzing: '审核中', approved: '已通过', rejected: '未通过',
    pending_human_review: '待人工复核', returned_to_author: '退回修改',
    appealed: '申诉待复核', appeal_rejected: '申诉已驳回', closed: '已结案',
    transferred: '已转交', failed_safe: '暂缓发布',
  }

  const reportStatusLabels = {
    submitted: '待核实',
    reviewing: '核实中',
    resolved: '已处理',
    dismissed: '不成立',
    closed: '已结案',
  }

  const appealStatusLabels = {
    submitted: '待复核',
    appeal_accepted: '支持申诉',
    appeal_rejected: '驳回申诉',
  }

  const currentRole = computed(() => roleMeta(authStore.role))
  const currentRoute = computed(() => route.name)

  /** 标题用当前身份的显示名 */
  const profileTitle = computed(() => authStore.displayName || `${currentRole.value.label}账号`)

  /**
   * 当前身份可用的工作台。
   * 设计书 §4：教师端与管理员端不应出现在学生端的入口列表里。
   */
  const availableRoles = computed(() => {
    if (authStore.role === 'admin') {
      return [
        { route: 'admin', icon: 'i-shield', title: '平台管理端', desc: '举报、反馈、规则与账号权限管理。' },
        { route: 'notes', icon: 'i-file', title: '内容浏览', desc: '查看与处理站内学习内容。' },
      ]
    }
    if (authStore.role === 'teacher') {
      return [
        { route: 'teacher', icon: 'i-book', title: '教师工作台', desc: '学习小组、案例推荐、被分配审核任务。' },
        { route: 'notes', icon: 'i-file', title: '我的笔记', desc: '发布与维护自己的学习内容。' },
        { route: 'planner', icon: 'i-target', title: '学习规划', desc: '按目标生成可修改的阶段计划。' },
      ]
    }
    return [
      { route: 'planner', icon: 'i-target', title: '学习规划', desc: '按目标生成可修改的阶段计划。' },
      { route: 'forum', icon: 'i-users', title: '我的小组', desc: '创建或加入的学习小组与讨论。' },
    ]
  })

  async function saveProfile() {
    if (profileSaving.value || !authStore.loggedIn || profileVersion.value === null) return
    profileSaving.value = true
    profileError.value = ''
    try {
      const profile = await apiFetch('/api/learning/profile', {
        method: 'PUT',
        body: {
          display_name: displayName.value.trim(),
          basics: { direction: direction.value.trim(), bio: bio.value.trim() },
          base_version: profileVersion.value,
        },
      })
      displayName.value = profile.display_name
      profileVersion.value = profile.profile_version
      syncProfileName(profile)
      profileError.value = ''
      showToast('个人资料已保存。')
    } catch (error) {
      if (error.status === 409) profileVersion.value = null
      profileError.value = error.message || '个人资料保存失败'
      showToast(profileError.value)
    } finally {
      profileSaving.value = false
    }
  }

  function onLogout() {
    signOut()
    showToast('已退出当前账号，回到登录界面。')
    router.push({ name: 'login' })
  }

  return {
    profileTabs,
    activeTab,
    setTab,
    savedItems,
    savedBusy,
    savedError,
    loadSaved,
    toggleSaved,
    readResource,
    works,
    worksLoading,
    worksError,
    workTypeLabels,
    workStatusLabels,
    loadWorks,
    goNotesMine,
    displayName,
    direction,
    bio,
    profileVersion,
    profileLoading,
    profileSaving,
    profileError,
    myFeedbacks,
    feedbackError,
    myReports,
    reportError,
    myAppeals,
    appealError,
    myModerationCases,
    moderationCaseError,
    refreshProgress,
    loadProfile,
    privacy,
    privacySaving,
    privacyError,
    savePrivacy,
    teacherConfirm,
    isTeacherRole,
    tcTeacherNo,
    tcDepartment,
    tcNote,
    tcBusy,
    tcError,
    submitTeacherConfirmation,
    appealCase,
    feedbackStatusLabels,
    caseStatusLabels,
    reportStatusLabels,
    appealStatusLabels,
    currentRole,
    currentRoute,
    profileTitle,
    availableRoles,
    saveProfile,
    onLogout,
    readingItems,
    readingBusy,
    readingError,
    loadReading,
    removeReading,
    clearReading,
    profileContentLinks,
    feedbackLabel,
    authStore,
  }
}
