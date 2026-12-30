/**
 * PlatformLayout 的 ViewModel —— View: src/layouts/PlatformLayout.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted } from "vue"
import { useRoute } from "vue-router"
import { authStore } from '../../models/stores/auth.js'
import { syncAuthMe } from '../../models/services/api.js'

export function usePlatformLayoutViewModel() {
  const route = useRoute()
  // 完整搜索结果复用当前路由：带上 search=1 时用结果视图替换栏目内容，不新增 /search
  const showSearchResults = computed(() => route.query.search === '1')

  onMounted(() => {
    if (authStore.loggedIn) {
      syncAuthMe({ timeout: 3000 }).catch(() => null)
    }
  })

  return { showSearchResults }
}
