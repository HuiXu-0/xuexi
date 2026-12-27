/**
 * WelcomeLayout 的 ViewModel —— View: src/layouts/WelcomeLayout.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { useRoute, useRouter } from "vue-router"
import { useTheme, toggleTheme } from '../../composables/useTheme.js'

export function useWelcomeLayoutViewModel() {
  /**
   * 宣传页 / 登录页共用的外壳：背景光晕 + welcome-header。
   * 对应参考文件的 .welcome-gate（原为 fixed 遮罩，这里作为路由布局）。
   */
  const route = useRoute()
  const router = useRouter()
  const theme = useTheme()

  function goHome() {
    router.push({ name: 'home' })
  }

  function goLogin() {
    router.push({ name: 'login' })
  }

  function goWelcome() {
    router.push({ name: 'welcome' })
  }

  function onThemeToggle() {
    toggleTheme()
  }

  /** 「平台特色」：不在宣传页时先跳过去，再滚动到特色区 */
  async function scrollToFeatures() {
    if (route.name !== 'welcome') {
      await router.push({ name: 'welcome' })
      /* 路由的 scrollBehavior 会先平滑滚回顶部，等它结束再滚到特色区，
         否则两个滚动会互相覆盖。已在宣传页时无需等待。 */
      await new Promise((r) => setTimeout(r, 320))
    }
    document.getElementById('welcomeFeatures')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return {
    theme,
    goHome,
    goLogin,
    goWelcome,
    onThemeToggle,
    scrollToFeatures,
  }
}
