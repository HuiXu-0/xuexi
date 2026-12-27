import { reactive } from 'vue'

/**
 * 论坛数据刷新信号。
 *
 * ## 为什么需要它
 *
 * 创建小组、发帖、加入小组的**提交入口在全局**（`viewmodels/shared/createActions.js`，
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
  /*
   * 动态表单 schema 已移到 stores/createBus.js ——
   * 不止论坛的「所属小组」，推荐的「项目名称」也要动态，
   * 放在通用的地方更合适。
   */
})

/** 通知论坛页重新拉数据 */
export function bumpForumData() {
  forumBus.dataVersion += 1
}
