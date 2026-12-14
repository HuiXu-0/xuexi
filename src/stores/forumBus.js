import { reactive } from 'vue'

/**
 * 论坛数据刷新信号。
 *
 * ## 为什么需要它
 *
 * 创建小组、发帖、加入小组的**提交入口在全局**（`stores/createActions.js`，
 * 由 `ModalHost` 统一处理表单），而**列表在 `ForumView.vue`** 里。
 * 提交方拿不到列表的引用，列表也没法直接调用提交方。
 *
 * 早前的做法是提交后 `router.push({name:'forum'})` —— 但已经在论坛页时
 * 同路由跳转不会重新拉数据，于是「新建了但列表没变」。
 *
 * 这里用一个版本号做信号：提交方 `bumpForumData()`，
 * 论坛页 watch 它并重新拉取 —— 跨组件、跨路由都不用互相引用。
 */
export const forumBus = reactive({
  /** 数据版本号。任何写入成功后 +1 */
  dataVersion: 0,
  /**
   * 帖子表单的动态 schema（所属小组的选项来自后端的真实小组）。
   *
   * 论坛页的工具栏按钮是 `data-create="post"`，走的是 **App.vue 的全局委托** ——
   * 那条路拿不到论坛页的局部状态，只能用全局静态的 `createSchemas`。
   * 于是「所属小组」的选项是写死的三个，新建的小组根本选不到。
   *
   * 论坛页把动态 schema 挂到这里，全局委托优先取它。
   */
  postSchema: null,
})

/** 通知论坛页重新拉数据 */
export function bumpForumData() {
  forumBus.dataVersion += 1
}
