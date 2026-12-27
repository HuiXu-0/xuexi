import { reactive } from 'vue'

/**
 * 创建表单的动态 schema 注册表。
 *
 * ## 为什么需要它
 *
 * 表单提交的入口是**全局**的（`App.vue` 的事件委托 → `ModalHost`），
 * 而有些表单的选项要来自页面自己的数据：
 *
 * - 发帖的「所属小组」—— 要列出后端真实的小组
 * - 推荐的「项目名称」—— 要列出已发布的案例
 *
 * 全局委托拿不到页面的局部状态，只能用静态的 `createSchemas`。
 * 于是这些选项被写死了 —— 用户新建的小组在发帖表单里根本选不到。
 *
 * ## 用法
 *
 * 页面侧注册：
 *
 * ```js
 * watchEffect(() => {
 *   registerCreateSchema('post', buildPostSchema())
 * })
 * ```
 *
 * 全局侧取用（`App.vue`）：
 *
 * ```js
 * const dynamic = createBus.schemas[kind]
 * const schemaMap = dynamic ? { ...createSchemas, [kind]: dynamic } : createSchemas
 * ```
 */
export const createBus = reactive({
  /** kind → 动态 schema */
  schemas: {},
})

/** 注册（或更新）某个 kind 的动态 schema */
export function registerCreateSchema(kind, schema) {
  createBus.schemas[kind] = schema
}
