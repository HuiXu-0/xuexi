/**
 * MVVM 分层与依赖方向的**唯一规则源**（机器可读）。
 *
 * `scripts/check-layers.mjs` 读取本文件来检查「哪一层可以依赖哪一层」——
 * 改分层规则只改这里与 docs/architecture/mvvm.md，不要把规则散进别的脚本。
 *
 * 三层：
 *   View（界面展示）      src/views/**、src/components/**、src/layouts/**、src/App.vue
 *   ViewModel（状态与交互） src/viewmodels/**、src/composables/**
 *   Model（数据与规则）    src/models/**（data 词表/静态数据、services API 与领域服务、stores 全局状态）
 * 另有两处"装配层"不属于三层业务代码：
 *   router  src/router/index.js（URL ↔ View，可读 Model/ViewModel）
 *   entry   src/main.js（启动装配）
 * 契约：
 *   contracts src/contracts/**（只有类型/规则说明，不依赖任何业务代码）
 */

export const LAYER = {
  VIEW: 'view',
  VIEWMODEL: 'viewmodel',
  MODEL: 'model',
  CONTRACTS: 'contracts',
  ROUTER: 'router',
  ENTRY: 'entry',
  OTHER: 'other',
}

/**
 * 每层**可以依赖哪些层**（import 方向的唯一口径）。
 *
 * 说明：
 * - viewmodel → router：仅限 shared 里的导航动作（router.push）使用 `router/index.js`；
 *   View 不得自己碰路由对象。
 * - model 不允许依赖 viewmodel / view / router（模型不知道谁在用它）。
 */
export const ALLOWED_LAYER_IMPORTS = {
  [LAYER.VIEW]: [LAYER.VIEW, LAYER.VIEWMODEL, LAYER.CONTRACTS],
  [LAYER.VIEWMODEL]: [LAYER.VIEWMODEL, LAYER.MODEL, LAYER.CONTRACTS, LAYER.ROUTER],
  [LAYER.MODEL]: [LAYER.MODEL, LAYER.CONTRACTS],
  [LAYER.CONTRACTS]: [],
  [LAYER.ROUTER]: [LAYER.VIEW, LAYER.VIEWMODEL, LAYER.MODEL, LAYER.CONTRACTS],
  [LAYER.ENTRY]: [LAYER.VIEW, LAYER.VIEWMODEL, LAYER.MODEL, LAYER.CONTRACTS, LAYER.ROUTER, LAYER.OTHER],
}

/**
 * 每层允许引用的**外部包**（裸模块名）。
 * View 不允许直接 import vue / vue-router：生命周期、响应式、路由都属于 ViewModel。
 */
export const ALLOWED_EXTERNAL_IMPORTS = {
  [LAYER.VIEW]: [],
  [LAYER.VIEWMODEL]: ['vue', 'vue-router'],
  [LAYER.MODEL]: ['vue'],
  [LAYER.CONTRACTS]: [],
  [LAYER.ROUTER]: ['vue-router'],
  [LAYER.ENTRY]: ['vue'],
}

/**
 * 路径 → 层归属。入参是相对仓库根目录的 posix 路径（如 `src/views/HomeView.vue`）。
 */
export function layerOf(relPath) {
  if (relPath === 'src/App.vue') return LAYER.VIEW
  if (
    relPath.startsWith('src/views/') ||
    relPath.startsWith('src/components/') ||
    relPath.startsWith('src/layouts/')
  ) {
    return LAYER.VIEW
  }
  if (relPath.startsWith('src/viewmodels/') || relPath.startsWith('src/composables/')) {
    return LAYER.VIEWMODEL
  }
  if (relPath.startsWith('src/models/')) return LAYER.MODEL
  if (relPath.startsWith('src/contracts/')) return LAYER.CONTRACTS
  if (relPath === 'src/router/index.js' || relPath.startsWith('src/router/')) return LAYER.ROUTER
  if (relPath === 'src/main.js') return LAYER.ENTRY
  return LAYER.OTHER
}

/**
 * 某个 View 文件**约定的 ViewModel 路径**（固定映射，契约的一部分）。
 *
 *   src/views/ForumView.vue        → src/viewmodels/views/ForumViewModel.js
 *   src/views/admin/AdminAuditView.vue → src/viewmodels/views/admin/AdminAuditViewModel.js
 *   src/components/SiteHeader.vue  → src/viewmodels/components/SiteHeaderViewModel.js
 *   src/layouts/PlatformLayout.vue → src/viewmodels/layouts/PlatformLayoutViewModel.js
 *   src/App.vue                    → src/viewmodels/AppViewModel.js
 *
 * 纯展示组件（无逻辑，不需要 VM）见 PURE_VIEW_FILES。
 */
export function expectedViewModelFor(viewRel) {
  if (viewRel === 'src/App.vue') return 'src/viewmodels/AppViewModel.js'
  const map = [
    ['src/views/', 'src/viewmodels/views/'],
    ['src/components/', 'src/viewmodels/components/'],
    ['src/layouts/', 'src/viewmodels/layouts/'],
  ]
  for (const [from, to] of map) {
    if (viewRel.startsWith(from) && viewRel.endsWith('.vue')) {
      // ForumView.vue → ForumViewModel.js；SiteHeader.vue → SiteHeaderViewModel.js
      const target = viewRel.replace(from, to)
      return target.replace(/View\.vue$/, 'ViewModel.js').replace(/(?<!View)\.vue$/, 'ViewModel.js')
    }
  }
  return null
}

/** 无逻辑、不需要 ViewModel 的纯展示组件（白名单要有理由） */
export const PURE_VIEW_FILES = [
  'src/components/AppIcon.vue', // 只有一个 defineProps + 图标
  'src/components/EmptyState.vue', // 纯 props/emit 的空态展示
]
