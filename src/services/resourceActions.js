import { ref } from 'vue'
import { apiFetch } from './api.js'
import { openCustomDetail } from '../composables/useModal.js'
import { showToast } from '../composables/useToast.js'
import { visibilityMeta, stateMeta } from '../data/dict.js'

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

export async function readResource(id, event) {
  try {
    const card = await apiFetch(`/api/resources/${encodeURIComponent(id)}`)
    const fields = [
      ['作者 / 来源', card.source_note || card.author_id || '未提供'],
      ['可见范围', visibilityMeta(card.visibility).label],
      ['使用许可', card.license_code],
      ['状态', stateMeta(card.status).label],
      ['更新时间', card.updated_at?.slice(0, 10) || '未提供'],
    ]
    if (card.organizer) fields.push(['主办方', card.organizer])
    if (card.date_certainty) fields.push(['日期状态', card.date_certainty])
    if (card.tags?.length) fields.push(['标签', card.tags.join('、')])
    openCustomDetail({
      title: card.title, body: card.body || card.summary || '暂无正文',
      fields, url: card.url, note: '阅读范围与转载、改编许可相互独立。',
    }, event)
  } catch (err) {
    showToast(`无法读取详情：${err.message}`)
  }
}
