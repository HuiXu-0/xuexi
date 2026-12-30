/**
 * SiteHeader 的 ViewModel —— View: src/components/SiteHeader.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, nextTick, watch, onMounted, onBeforeUnmount } from "vue"
import { useRoute, useRouter } from "vue-router"
import { roleMeta } from '../../models/data/dict.js'
import { authStore, currentNav, signOut } from '../../models/stores/auth.js'
import { featureStore } from '../../models/stores/features.js'
import { showToast } from '../../composables/useToast.js'
import { useTheme, toggleTheme } from '../../composables/useTheme.js'
import { apiFetch } from '../../models/services/api.js'
import { resolveNotificationTarget } from '../../models/services/navigationTargets.js'
import { openGlobalSearch } from '../../composables/useGlobalSearch.js'

export function useSiteHeaderViewModel() {
  const route = useRoute()
  const router = useRouter()
  const theme = useTheme()

  const navOpen = ref(false)
  const navButton = ref(null)
  const navPanel = ref(null)
  function toggleNav() {
    navOpen.value = !navOpen.value
    if (navOpen.value) nextTick(() => navPanel.value?.querySelector('button')?.focus())
    else closeGroup()
  }
  const notifOpen = ref(false)
  const menuOpen = ref(false)
  const notifRef = ref(null)
  const notifBtnRef = ref(null)
  const menuRef = ref(null)

  /* ── 站内通知（V1.0 M16）────────────────────────────────────
   *
   * 早前这个弹层只有一句静态提示 —— 用户提交后不知道结果。
   * 现在读 `/api/notifications`：未读红点、列表、点击已读并跳转。
   *
   * 通知只是提示，不是权限后门：点进去的页面照样走接口的权限校验。
   */
  const notifications = ref([])
  const notifUnread = ref(0)
  const notifError = ref('')
  const notifLoading = ref(false)

  async function loadNotifications() {
    if (!authStore.token) return
    notifLoading.value = true
    notifError.value = ''
    try {
      const data = await apiFetch('/api/notifications?limit=30')
      notifications.value = Array.isArray(data?.items) ? data.items : []
      notifUnread.value = Number(data?.unread) || 0
    } catch (err) {
      notifError.value = err?.message || '通知加载失败'
    } finally {
      notifLoading.value = false
    }
  }

  function toggleNotifications() {
    notifOpen.value = !notifOpen.value
    if (notifOpen.value) loadNotifications()
  }

  async function openNotification(n) {
    notifOpen.value = false
    if (!n.read) {
      try {
        await apiFetch(`/api/notifications/${n.id}/read`, { method: 'POST' })
        n.read = true
        notifUnread.value = Math.max(0, notifUnread.value - 1)
      } catch (_) {
        /* 已读失败不拦跳转 —— 用户点了就是要看 */
      }
    }
    const target = resolveNotificationTarget(n)
    if (target.message) showToast(target.message)
    router.push(target.path)
  }

  async function markAllNotificationsRead() {
    try {
      await apiFetch('/api/notifications/read-all', { method: 'POST' })
      notifications.value.forEach((n) => { n.read = true })
      notifUnread.value = 0
    } catch (err) {
      notifError.value = err?.message || '操作失败'
    }
  }

  function fmtNotifTime(iso) {
    if (!iso) return ''
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return ''
    const pad = (x) => String(x).padStart(2, '0')
    const sameDay = d.toDateString() === new Date().toDateString()
    if (sameDay) return `${pad(d.getHours())}:${pad(d.getMinutes())}`
    return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`
  }

  /**
   * 导航按当前角色渲染。
   * 设计书 §4.1–4.3 定义了学生端 / 教师端 / 管理员端三套主导航；
   * 角色在登录界面选定，这里只负责呈现，不再提供跨角色跳转入口。
   */
  /**
   * 导航项按当前授权过滤。
   *
   * `requires` 声明该入口需要哪项授权：
   *   contentAdmin —— 校级内容管理（§4.2 仅授权角色可见）
   *   canReview    —— 内容审核职责（§6.4 审核队列只在授权范围内出现）
   *
   * 不满足条件时**整个入口不渲染**，而不是渲染成灰的再报错。
   */
  function allowed(item) {
    if (item.requires === 'contentAdmin') {
      return authStore.role === 'admin' || authStore.contentAdmin
    }
    if (item.requires === 'canReview') {
      return authStore.role === 'admin' || authStore.canReview
    }
    if (item.requires === 'planner_generation') {
      return featureStore.planner_generation !== false
    }
    return true
  }

  const navItems = computed(() =>
    currentNav.value
      .filter((item) => allowed(item))
      .map((item) =>
        item.children
          ? { ...item, children: item.children.filter((c) => allowed(c)) }
          : item
      )
      .filter((item) => !item.children || item.children.length > 0)
  )
  const currentRole = computed(() => roleMeta(authStore.role))
  /** 头像文字：用角色自带的单字缩写，避免与文字标签连读成「学生学生」 */
  const roleInitial = computed(() => currentRole.value.initial || currentRole.value.label.charAt(0))
  const themeLabel = computed(() =>
    theme.value === 'dark' ? '切换到浅色模式' : '切换到深色模式'
  )

  /** 某个一级入口下的子项里，当前路由是否命中 */
  function isChildActive(item) {
    return item.children?.some((c) => c.route === route.name)
  }

  watch(
    () => route.path,
    () => {
      navOpen.value = false
      notifOpen.value = false
      menuOpen.value = false
    }
  )

  function onOutsideClick(e) {
    if (notifOpen.value && notifRef.value && !notifRef.value.contains(e.target) && e.target !== notifBtnRef.value) {
      notifOpen.value = false
    }
    if (menuOpen.value && menuRef.value && !menuRef.value.contains(e.target)) {
      menuOpen.value = false
    }
  }

  function onKeydown(e) {
    if (e.key === 'Escape' && !document.body.classList.contains('modal-open')) {
      if (openGroup.value) {
        navPanel.value?.querySelector('[aria-expanded="true"]')?.focus()
        closeGroup()
        return
      }
      if (navOpen.value) navButton.value?.focus()
      if (notifOpen.value) notifBtnRef.value?.focus()
      if (menuOpen.value) menuRef.value?.querySelector('button')?.focus()
      navOpen.value = false
      notifOpen.value = false
      menuOpen.value = false
    }
  }

  onMounted(() => {
    document.addEventListener('click', onOutsideClick)
    document.addEventListener('keydown', onKeydown)
    loadNotifications()
  })

  onBeforeUnmount(() => {
    clearGroupCloseTimer()
    document.documentElement.classList.remove('nav-dropdown-open')
    document.removeEventListener('click', onOutsideClick)
    document.removeEventListener('keydown', onKeydown)
  })

  function goHome() {
    // 工作区回对应工作台，社区（及学生端）回首页（计划 §3.1）
    if (authStore.role === 'admin' && String(route.name || '').startsWith('admin')) {
      router.push({ name: 'admin' })
      return
    }
    if (authStore.role === 'teacher' && String(route.name || '').startsWith('teacher')) {
      router.push({ name: 'teacher' })
      return
    }
    router.push({ name: 'home' })
  }

  function headerSearch() {
    navOpen.value = false
    // 统一搜索面板：复用当前路由，不把用户从所在栏目带走
    openGlobalSearch()
  }

  function onThemeToggle() {
    const next = toggleTheme()
    showToast(next === 'dark' ? '已切换到深色模式。' : '已切换到浅色模式。')
  }

  /* 二级下拉：桌面端 hover / 点击展开，移动端在汉堡菜单里平铺 */
  const openGroup = ref('')

  /*
   * 下拉展开时给 html 加一个标记类。
   *
   * 浮层菜单盖住下方内容时，视觉上容易被误看成「页面排版错乱」。
   * 现在用一层半透明遮罩覆盖整个页面内容，菜单浮在遮罩之上：
   * 内容变暗但位置不动，既没有错位感，也不会因为下沉/上浮而跳动。
   * 遮罩本身由 .nav-scrim 负责，这里只负责加标记类与收起逻辑。
   */
  watch(
    () => openGroup.value,
    (v) => {
      if (import.meta.env.SSR) return
      document.documentElement.classList.toggle('nav-dropdown-open', !!v)
    }
  )

  /** 点遮罩收起菜单 */
  function closeGroup() {
    clearGroupCloseTimer()
    openGroup.value = ''
  }

  /*
   * 关闭延时。
   * 即使 DOM 上已经无缝，鼠标从触发器斜向快速移向菜单时，
   * 中途仍可能短暂离开 .nav-group 触发 mouseleave。
   * 延迟一小段时间再关，给用户足够时间把指针移到目标项上。
   */
  let groupCloseTimer = 0

  function clearGroupCloseTimer() {
    if (groupCloseTimer) {
      clearTimeout(groupCloseTimer)
      groupCloseTimer = 0
    }
  }

  function toggleGroup(key) {
    clearGroupCloseTimer()
    openGroup.value = openGroup.value === key ? '' : key
  }

  function onGroupEnter(key) {
    /* 桌面端 hover 展开；触屏设备靠点击 */
    if (!window.matchMedia('(hover: hover)').matches) return
    clearGroupCloseTimer()
    openGroup.value = key
  }

  function onGroupLeave() {
    if (!window.matchMedia('(hover: hover)').matches) return
    clearGroupCloseTimer()
    groupCloseTimer = setTimeout(() => {
      openGroup.value = ''
      groupCloseTimer = 0
    }, 220)
  }

  /** 选中下拉项后立刻收起菜单并跳转 */
  function onPickChild(routeName) {
    clearGroupCloseTimer()
    openGroup.value = ''
    router.push({ name: routeName })
  }

  function onLogout() {
    signOut()
    showToast('已退出当前账号，回到登录界面。')
    router.push({ name: 'login' })
  }

  return {
    route,
    router,
    theme,
    navOpen,
    navButton,
    navPanel,
    toggleNav,
    notifOpen,
    menuOpen,
    notifRef,
    notifBtnRef,
    menuRef,
    notifications,
    notifUnread,
    notifError,
    notifLoading,
    toggleNotifications,
    openNotification,
    markAllNotificationsRead,
    fmtNotifTime,
    navItems,
    currentRole,
    roleInitial,
    themeLabel,
    isChildActive,
    goHome,
    headerSearch,
    onThemeToggle,
    openGroup,
    closeGroup,
    toggleGroup,
    onGroupEnter,
    onGroupLeave,
    onPickChild,
    onLogout,
    authStore,
  }
}
