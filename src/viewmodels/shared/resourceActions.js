/**
 * 阅读器打开动作（ViewModel 层 · 共享）。
 *
 * 早前 `readResource` 和 `takeReaderOpener` 放在模型层的
 * `models/services/resourceActions.js` 里，而它们用到 `router` 与 DOM
 * 焦点 —— 属于「状态与交互」而不是「数据与规则」。拆到这里：
 *   - Model（models/services/resourceActions.js）：revision 计数、送审请求
 *   - ViewModel（本文件）：打开阅读器（写 URL 查询 + 记录返回焦点）
 */
import router from '../../router/index.js'

// 详情是当前列表的一个历史记录。后退只关闭阅读器，不销毁筛选、搜索和滚动位置。
let opener = null

export function readResource(id, event) {
  if (!id) return
  opener = event?.currentTarget || document.activeElement
  const { path, query, hash } = router.currentRoute.value
  return router.push({ path, query: { ...query, read: id }, hash, state: { fromList: true } })
}

export function takeReaderOpener() {
  const el = opener
  opener = null
  return el
}
