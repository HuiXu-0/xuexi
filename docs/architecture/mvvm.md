# 前端 MVVM 分层架构（View / ViewModel / Model）

> 2026-12-27 引入。目的：把「界面展示」「状态与交互」「数据与规则」分开，
> 用固定的目录归属、依赖方向与接口契约，让后续迭代**只改对应的一层**，
> 避免改一处牵动全链、防止依赖纠缠与越改越臃肿。
>
> 规则有两份：本文件（为什么、怎么用）与 `src/contracts/layers.js`（机器可读的允许依赖），
> 由 `npm run check:layers`（已并入 `npm run check:all` / `npm run build`）强制执行。

## 1. 三层与目录归属

| 层 | 目录 | 职责 | 允许依赖 |
|---|---|---|---|
| **View**（界面展示） | `src/views/**`、`src/components/**`、`src/layouts/**`、`src/App.vue` | 路由页面、可复用组件、布局；**只做渲染与绑定**：导组件、调 ViewModel、绑模板 | View 自身、ViewModel、contracts |
| **ViewModel**（状态与交互） | `src/viewmodels/**`（每个 View 一个 VM）+ `src/composables/**`（VM 共享能力：`useApiList` / `useModal` / `useToast` / `useSearch` / `useDevice` / `useTheme` …） | 页面/组件的响应式状态、派生值、动作（提交、校验、提示、导航调用）；**不 import 任何 `.vue`** | ViewModel、Model、contracts、`router/index.js`（仅导航） |
| **Model**（数据与规则） | `src/models/**`<br>· `data/` 受控词表、静态内容、表单 schema<br>· `services/` API 客户端、领域服务、DTO 映射<br>· `stores/` 全局状态仓库、事件总线 | 与后端接口、词表/规则、数据形状映射、全局状态；**不感知谁在用它** | Model 自身、contracts（响应式用 `vue`） |
| 契约 | `src/contracts/**` | 层规则（`layers.js`）、跨层 DTO 形状（`dto.js`，纯 JSDoc 类型） | 无 |
| 装配（非三层业务代码） | `src/router/index.js`、`src/main.js` | URL ↔ View 映射、应用启动 | 任意 |

**原目录迁移对照**（M21）：

```
src/data     → src/models/data        （词表/静态数据/表单 schema）
src/services → src/models/services    （api.js、resourceCard.js、resourceActions.js、agentRuntime.js …）
src/stores   → src/models/stores      （auth、demo、admin、caseAuth、teacher、各类 bus …）
新：src/viewmodels/views/**            每个页面一个 XxxViewModel.js（镜像 src/views 路径）
新：src/viewmodels/components/**       有逻辑的组件
新：src/viewmodels/layouts/**、src/viewmodels/AppViewModel.js
新：src/viewmodels/shared/**           共享交互（resourceActions 的阅读器导航、createActions 的提交动作）
新：src/contracts/**                   层规则 + DTO 类型
```

不变量（`check:layers` 强制）：

- **View 不直接依赖 Model**（不许 import `models/**`、`composables/**`、`router**`、`vue`、`vue-router`）。
- **Model 不依赖 ViewModel / View / Router**（模型不知道谁在用它；之前 `stores/createActions.js`、`services/resourceActions.js` 里混着 `router.push` 与 toast，已分别拆到 `viewmodels/shared/`）。
- 每个 View 必须走自己的 ViewModel（`src/views/XxxView.vue` ↔ `src/viewmodels/views/XxxViewModel.js`，映射规则在 `layers.js` 的 `expectedViewModelFor`）。
- 纯展示组件白名单（`PURE_VIEW_FILES`）：`AppIcon.vue`、`EmptyState.vue`（只有 props/emit，无逻辑）。

## 2. 三层固定输入输出契约

### 2.1 View 契约

一个 `.vue` 文件的 `<script setup>` 只允许出现三样东西：

```vue
<script setup>
import 子组件 from './Child.vue'                      // 1) 组件导入（.vue）
import { useXxxViewModel } from '../viewmodels/...'   // 2) 接自己的 ViewModel
const { stateA, actionB } = useXxxViewModel()          // 3) 解构出模板用到的键
</script>
<template>…只绑定这些键 + 自己的 props…</template>
```

- 不写 `fetch`/`apiFetch`、不写业务规则、不写 `computed`/`watch`/`onMounted`、不 import `vue` 的 API。
- 带 props/emit 的组件：`const props = defineProps({...})`、`const emit = defineEmits([...])` 留在 View，作为参数传给 VM：`useXxxViewModel(props, emit)`。
- 模板里用到的每个标识符必须能解析到：**VM 返回的键** / 组件导入 / 本组件 props（`check:layers` 用模板编译结果逐个核对，漏了解构直接报错）。

### 2.2 ViewModel 契约（固定的输出接口）

- 文件与命名：`src/viewmodels/**/XxxViewModel.js`，导出 `export function useXxxViewModel([props][, emit])`。
- **返回一个扁平对象**：键 = 模板可绑定的状态/派生/动作（`ref`/`computed`/函数/常量）。**返回对象的键就是契约**。
  内部辅助函数、常量、临时变量不要放进返回对象（`check:layers` 校验 View 解构的名字必须都出现在 `return {…}` 里）。
- 入参：无依赖（或组件 VM 的 `props`/`emit`）。**不接收 View DOM 节点**。
- 允许：`vue`、`vue-router`（`useRoute/useRouter`）、`models/**`、`composables/**`、`router/index.js`（仅导航跳转）。
- 禁止：`import` 任何 `.vue`；直接操作 DOM 结构。
  - **已记录的例外**：轻量 UI 副作用（`focus()` / `scrollIntoView` / `document.addEventListener` 全局委托）仍写在 VM 中 —— 它们只做焦点/滚动/全局点击分发，不读写业务数据；后续可再细化为 View 侧行为。
- 改键名 = **破坏性契约变更**：必须同步改该 View 的模板与解构（漏改会被 `check:layers` 拦下）。

### 2.3 Model 契约

- 导出函数式 API（或响应式 store）：`apiFetch(path, options)`、`useApiList(path, opts)`、`mapResourceCard(card, kind)`、`authStore` 等。
- 不接收/不使用 Vue 组件上下文；不 import `viewmodels/**`、`composables/**`、`router/**`、任何 `.vue`。
- 对外错误信封统一由 `models/services/api.js` 解析（`data.error` / `data.detail`）。
- 形状翻译集中在 `models/services/resourceCard.js` 等映射层：**后端字段改名只改映射层**，VM/View 不变。
- 跨层数据形状见 `src/contracts/dto.js`（`ResourceCard`、`UserContext`、`AgentEnvelope`、`NotificationItem` …）。
- 词表只认 `models/data/dict.js`（`npm run check:vocab` 对照设计书）。

## 3. 后续迭代怎么改（只动一层）

| 需求 | 只改哪层 | 约束 |
|---|---|---|
| 改文案/布局/样式/无障碍 | **View**（模板 + `styles/`） | 不动 VM 键名 |
| 改交互流程、校验提示、加载/错误态、新增动作 | **ViewModel** | 保持返回键的既有语义；新增键不影响旧键 |
| 改接口路径/字段/受控词表/全局状态 | **Model**（+ `contracts/dto.js` 注释） | 保持 VM 调用的函数签名与 DTO 形状（改后端字段在映射层吸收）；同步 `check:frontend-contract` 的路径常量 |
| 新页面 | View + VM + router（+ 必要时 Model） | 建 `XxxView.vue` 与 `XxxViewModel.js`；把路由加进 `router/index.js`、`models/stores/auth.js` 的 `canAccess`、`models/data/dict.js` 导航（既有三处约定） |

工作流：改完跑 `npm run check:layers`（或直接 `npm run build` —— 它已包含在 `check:all` 里）。
报错会直接指出：哪个文件跨层引用、哪个模板标识解析不到、哪个解构键不在 VM 返回里。

## 4. `npm run check:layers` 检查什么

1. **依赖方向**：按 `layers.js` 的 `ALLOWED_LAYER_IMPORTS` / `ALLOWED_EXTERNAL_IMPORTS` 扫描全部 `src/**` 的 import（含相对路径与外部包）。
2. **VM 接入**：每个 `src/views/**` 必须有对应 VM 文件并被 import；有逻辑的组件同理。
3. **模板绑定**：编译模板取 `_ctx.xxx` + 字符串 `ref="xxx"`，逐个在 View 脚本（组件导入 + 解构名 + 本地声明 + props 键）中找得到。
4. **VM 契约**：View 的解构名 ⊆ VM `return {…}` 的键；调用的函数名必须由 VM export。
5. 输出依赖矩阵（跨层引用计数），便于 review 变化。

当前基线（120 个源文件）：`view → viewmodel 41`、`view → view 66`、`viewmodel → model 106`、`viewmodel → viewmodel 70`、`viewmodel → router 2`、`router → …`、`entry → …`，无违规。

## 5. 已知例外（有理由，记录在案）

- **ViewModel → router**：`viewmodels/shared/resourceActions.js`（打开阅读器写 URL 查询）与 `viewmodels/shared/createActions.js`（提交后跳转）直接 import `router/index.js`。router 又 import Views → 存在模块级循环；约定 **VM 只在动作函数里调用 router，不在模块初始化时使用**。
- **ViewModel 内轻量 DOM 副作用**：`document.getElementById(...).focus()` / `scrollIntoView` / 全局点击委托（`AppViewModel`）—— 同 §2.2。
- **`AppViewModel`**：全局 `data-*` 事件委托（`data-item` / `data-modal` / `data-create` …）—— 跨页面复用的动作分发，属交互层；它调用的 `openDetail/openCreateForm` 等在 `composables/useModal.js`。

## 6. 本次迁移的做法与注意点（给后人）

- 迁移是脚本化的：把 `<script setup>` 里的非 `.vue` 导入与逻辑整段搬到 `viewmodels/**/XxxViewModel.js`，View 只保留组件导入 + `defineProps/defineEmits` + 解构调用；模板一行未改（通过解构保持绑定）。
- VM 返回对象**收紧为 View 实际用到的键**（不把内部函数暴露成"接口"）。
- 模板里的 `_ctx` 标识来自 `@vue/compiler-sfc` 的 `compileTemplate`（无 bindingMetadata 时统一走 `_ctx.`）—— 这是静态校验模板绑定的基础；不要用正则硬扫模板。
- 迁移后跑全量 `npm run build` + 三端浏览器路由冒烟（全部 26 个命名路由，登录态、页面渲染、无 `pageerror`/控制台错误/4xx）。
