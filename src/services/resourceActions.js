import { ref } from 'vue'
import { apiFetch } from './api.js'
import router from '../router/index.js'

export const resourceRevision = ref(0)

export async function submitRevision(card) {
  try {
    const response = await apiFetch('/api/moderation/check', {
      method: 'POST',
      body: {
        content_type: card.resource_type,
        content_id: card.resource_id,
        content_version: card.version,
      },
    })
    const data = response?.data
    if (!data?.case_id) throw new Error('未收到审核案件编号')
    const status = {
      approved: '审核通过，已发布',
      rejected: '审核未通过，请查看审核说明',
      returned_to_author: '已退回修改',
      pending_human_review: '已进入人工复核',
      analyzing: '审核中',
    }[data.case_status] || '已收到送审请求'
    return `${status}（案件 ${data.case_id}）。`
  } catch (err) {
    // 网络中断也可能是响应丢失；重试沿用已保存的版本号。
    return `草稿已保存，送审未能确认：${err.message}。请刷新查看状态或重试送审。`
  }
}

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
