import router from '../../router/index.js'
import { apiFetch } from '../../models/services/api.js'
import { resourceRevision, submitRevision } from '../../models/services/resourceActions.js'
import { showToast } from '../../composables/useToast.js'
import { bumpForumData } from '../../models/stores/forumBus.js'
import { bumpFeedbackData } from '../../models/stores/feedbackBus.js'

function normalizeVisibility(raw) {
  if (raw === 'personal' || raw === 'private') return 'private'
  if (raw === 'public' || raw === 'members' || raw === 'campus') return raw
  return 'campus'
}

/** 创建表单里的封面设置 → 后端字段（未填 / 未选时传 null，走默认封面） */
function coverPayload(values) {
  const title = (values.coverTitle || '').trim()
  return {
    cover_title: title || null,
    cover_template: values.coverTemplate || null,
    cover_url: values.coverUrl || null,
  }
}

const CATEGORY_LABELS = {
  programming: '编程基础',
  hardware: '硬件与嵌入式',
  practice: '项目复盘',
  ai: '人工智能',
  math: '数学基础',
  competition: '竞赛资源',
  software: '软件项目',
  other: '其他',
}

async function submitResourceAndModerate({ resourceType, routeName, apiPayload, draftOnly }) {
  const created = await apiFetch('/api/resources', {
    method: 'POST',
    body: { resource_type: resourceType, ...apiPayload },
  })
  const message = draftOnly ? '草稿已保存，可在我的笔记中继续编辑。' : await submitRevision(created)
  resourceRevision.value++
  await router.push({ name: routeName })
  showToast(message)
}

export async function addDemoGroup(values, origin = 'student') {
  const created = await apiFetch('/api/forum/groups', {
    method: 'POST',
    body: {
      title: values.title, description: values.description || '', goal: values.goal || '',
      tags: values.category ? [values.category] : [], join_policy: values.joinMode || 'approve',
      visibility: normalizeVisibility(values.visibility),
    },
  })
  bumpForumData()
  await router.push({ name: origin === 'teacher' ? 'teacherGroups' : 'forum' })
  showToast(created.message)
}

export async function addDemoPost(values) {
  const created = await apiFetch('/api/forum/posts', {
    method: 'POST',
    body: { title: values.title, body: values.content, group_id: values.group || null, kind: values.kind },
  })
  bumpForumData()
  await router.push({ name: 'forum' })
  showToast(created.message)
}

export function addDemoNote(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'platform_note',
    routeName: 'notes',
    draftOnly: values.draftOnly,
    apiPayload: {
      title: values.title,
      category_id: values.category,
      summary: (values.content || '').slice(0, 140),
      body: values.content || '',
      visibility: normalizeVisibility(values.visibility),
      license_code: values.license || 'all_rights_reserved',
      tags: tag ? [tag] : [],
      source_note: values.source || null,
      ...coverPayload(values),
    },
  })
}

export function addDemoResource(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'external_resource',
    routeName: 'resources',
    apiPayload: {
      title: values.title,
      category_id: values.category,
      summary: values.description || values.url || '',
      url: values.url || null,
      source_platform: values.source || null,
      source_note: values.source || values.url || null,
      visibility: 'campus',
      tags: tag ? [tag] : [],
      ...coverPayload(values),
    },
  })
}

export function addDemoCompetition(values) {
  return submitResourceAndModerate({
    resourceType: 'competition',
    routeName: 'competitions',
    apiPayload: {
      title: values.title,
      summary: values.description || `主办方：${values.host || '待核实'}`,
      url: values.url || null,
      source_note: values.host || values.url || null,
      visibility: 'campus',
      tags: ['竞赛资源'],
    },
  })
}

export function addDemoCase(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'project_case',
    routeName: 'cases',
    apiPayload: {
      title: values.title,
      summary: values.summary || '',
      body: values.details || values.summary || '',
      visibility: normalizeVisibility(values.visibility),
      tags: tag ? [tag] : [],
      source_note: values.contributors === 'confirmed' ? '已确认贡献者授权' : '共同作者待确认',
      ...coverPayload(values),
    },
  })
}

/**
 * 发起案例推荐申请。
 *
 * 早前这里只往 demoStore 里塞一条 —— 浏览器内存里改一改就没了，
 * 服务器上没有任何推荐记录，学生那边也收不到待确认的提示。
 * 现在真的调后端：
 *
 *     POST /api/case-authorizations
 *
 * **发起推荐不等于内容已获授权**（§5.6.6）——
 * 之后必须由案例作者逐项确认，才谈得上按范围展示。
 */

/**
 * 拟展示内容（自由文本）→ 分项 key。
 *
 * 表单里「拟展示内容」是作者用中文写的（「项目简介、成果截图、技术路线」），
 * 后端要的是受控的 8 类 key。认不出来的词直接忽略 ——
 * 不认识的词不该让整个推荐申请失败。
 */
const SECTION_KEYWORDS = [
  ['标题', 'summary'],
  ['摘要', 'summary'],
  ['简介', 'summary'],
  ['封面', 'cover'],
  ['图片', 'cover'],
  ['截图', 'cover'],
  ['视频', 'video'],
  ['原理', 'detail'],
  ['详解', 'detail'],
  ['文档', 'doc'],
  ['附件', 'doc'],
  ['代码', 'code'],
  ['源码', 'code'],
  ['链接', 'code'],
  ['联系方式', 'contact'],
  ['成员', 'members'],
  ['分工', 'members'],
]

function parseRequestedSections(text) {
  const parts = String(text || '')
    .split(/[,，、;；\n]/)
    .map((s) => s.trim())
    .filter(Boolean)
  const sections = {}
  for (const part of parts) {
    for (const [word, key] of SECTION_KEYWORDS) {
      if (part.includes(word)) {
        /* 教师提的是「希望展示」，最终由作者逐项确认 → 一律 ask */
        sections[key] = 'ask'
        break
      }
    }
  }
  return sections
}

export async function addDemoRecommendation(values) {
  const payload = {
    case_id: values.title || values.caseId || '',
    reason: values.reason || '',
    scope: values.scope || 'campus',
    sections: parseRequestedSections(values.fields),
  }
  const created = await apiFetch('/api/case-authorizations', { method: 'POST', body: payload })
  await router.push({ name: 'teacher' })
  showToast(created.message)
}

/**
 * 提交反馈（设计书 §10.3）。
 *
 * 早前个人中心的「提交 Bug 反馈 / 提出功能建议」只弹一个演示窗，
 * 什么都不发生 —— `agent_feedback` 表建了、管理端也在读它，
 * 就是没有创建路径，反馈闭环从入口就断了。
 *
 * 落库后状态是 `new`（待分诊）——
 * 提交者无权自己标记「已处理」，那会绕过分诊流程。
 */
export async function addFeedback(values, kind = 'platform_content') {
  const payload = {
    kind,
    target_id: values.targetId || '',
    feedback_type: 'other',
    reason_code: values.reasonCode || 'other',
    reason_text: values.reasonText || '',
    severity: values.severity || 'low',
  }
  const created = await apiFetch('/api/feedback', { method: 'POST', body: payload })
  showToast(`反馈已提交（${created.feedback_id}），可在个人中心查看进度。`)
  bumpFeedbackData()
}

export async function addReport(values) {
  const created = await apiFetch('/api/reports', {
    method: 'POST',
    body: {
      target_type: values.targetType,
      target_reference: values.targetId.trim(),
      reason: values.reasonText,
    },
  })
  showToast(`举报已提交（${created.report_id}），可在个人中心查看进度。`)
  bumpFeedbackData()
}

export async function addModerationAppeal(values) {
  const caseId = values.caseId.trim()
  const created = await apiFetch(`/api/moderation/cases/${encodeURIComponent(caseId)}/appeal`, {
    method: 'POST',
    body: { reason: values.reasonText },
  })
  showToast(`申诉已提交（${created.appeal_id}），管理员会复核处理。`)
  bumpFeedbackData()
}

function submitBug(values) {
  const reasonText = [
    values.reasonText,
    values.page.trim() && `发生页面：${values.page.trim()}`,
    values.steps.trim() && `复现步骤：${values.steps.trim()}`,
  ].filter(Boolean).join('\n')
  return addFeedback({ reasonCode: 'bug_report', reasonText }, 'feature_suggestion')
}

/** ModalHost 表单提交时按 kind 分派 */
export function handleCreateSubmit(kind, values) {
  if (kind === 'group') return addDemoGroup(values, 'student')
  else if (kind === 'teacherGroup') return addDemoGroup(values, 'teacher')
  else if (kind === 'post') return addDemoPost(values)
  else if (kind === 'note') return addDemoNote(values)
  else if (kind === 'resource') return addDemoResource(values)
  else if (kind === 'competition') return addDemoCompetition(values)
  else if (kind === 'case') return addDemoCase(values)
  else if (kind === 'recommendation') return addDemoRecommendation(values)
  else if (kind === 'feedbackContent') return addFeedback(values, 'platform_content')
  else if (kind === 'feedbackSuggest') return addFeedback(values, 'feature_suggestion')
  else if (kind === 'feedbackBug') return submitBug(values)
  else if (kind === 'reportContent') return addReport(values)
  else if (kind === 'moderationAppeal') return addModerationAppeal(values)
}
