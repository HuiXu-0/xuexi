import { reactive } from 'vue'

/**
 * 反馈数据的刷新信号。
 *
 * 与 `stores/forumBus.js` 同构：提交入口在全局
 * （`viewmodels/shared/createActions.js`，由 `ModalHost` 统一处理表单），
 * 列表在 `ProfileView.vue` 里 —— 两边互相拿不到引用，
 * 用一个版本号做信号，提交方 `bumpFeedbackData()`，页面 watch 后重新拉取。
 */
export const feedbackBus = reactive({
  /** 数据版本号。任何反馈写入成功后 +1 */
  dataVersion: 0,
})

/** 通知个人中心重新拉反馈列表 */
export function bumpFeedbackData() {
  feedbackBus.dataVersion += 1
}
