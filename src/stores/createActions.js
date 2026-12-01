import router from '../router/index.js'
import { demoStore } from './demo.js'
import { authStore } from './auth.js'
import { apiFetch } from '../services/api.js'
import { AGENT_KEYS, AGENT_STATUS, runAgent } from '../services/agentRuntime.js'
import { showToast } from '../composables/useToast.js'

function normalizeVisibility(raw) {
  if (raw === 'personal' || raw === 'private') return 'private'
  if (raw === 'public' || raw === 'members' || raw === 'campus') return raw
  return 'campus'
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

/**
 * 统一走后端 `POST /api/resources` 创建资源（draft 状态），
 * 再触发 `POST /api/moderation/check` 进入审核流水线；
 * 若后端不可达，则回退到本地 demoStore 并明确提示。
 */
async function submitResourceAndModerate({
  resourceType,
  routeName,
  storeList,
  localEntry,
  apiPayload,
  offlineMessage,
}) {
  try {
    const created = await apiFetch('/api/resources', {
      method: 'POST',
      body: {
        resource_type: resourceType,
        source_type: authStore.role === 'teacher' ? 'teacher' : 'student',
        ...apiPayload,
      },
    })

    const modEnv = await runAgent(AGENT_KEYS.moderation, {
      content_type: resourceType,
      content_id: created.resource_id,
      content_version: 1,
      snapshot: {
        title: apiPayload.title,
        summary: apiPayload.summary || '',
        body: apiPayload.body || '',
        url: apiPayload.url || '',
        source_note: apiPayload.source_note || '',
      },
    })

    const decision = modEnv?.data?.decision || 'REVIEW'
    const caseId = modEnv?.data?.case_id || ''
    storeList.unshift({
      ...localEntry,
      resourceId: created.resource_id,
      status: created.status,
      caseId,
      agentDecision: decision,
    })

    router.push({ name: routeName })
    if (modEnv?.status === AGENT_STATUS.SAFE_FALLBACK) {
      showToast(`已提交草稿（${created.resource_id}）；审核模型暂不可用，已转人工复核（案件 ${caseId}）。`)
    } else {
      showToast(`已提交至后端（${created.resource_id}），当前为草稿态，审核建议：${decision}（案件 ${caseId}）。`)
    }
  } catch (err) {
    storeList.unshift(localEntry)
    router.push({ name: routeName })
    showToast(`${offlineMessage}（${err?.message || '后端不可达，已暂存本地演示'}）`)
  }
}

export function addDemoGroup(values, origin) {
  demoStore.groups.unshift({ ...values, origin })
  router.push({ name: 'forum' })
  showToast('已创建本地演示小组；真实平台还需校验创建权限与可见范围。')
}

export async function addDemoPost(values) {
  demoStore.posts.unshift(values)
  router.push({ name: 'forum' })
  try {
    const modEnv = await runAgent(AGENT_KEYS.moderation, {
      content_type: 'forum_post',
      content_id: `local_post_${Date.now()}`,
      content_version: 1,
      snapshot: { title: values.title, body: values.content || '' },
    })
    const caseId = modEnv?.data?.case_id || ''
    if (caseId) {
      showToast(`讨论已送入审核初筛（案件 ${caseId}，建议：${modEnv?.data?.decision || 'REVIEW'}）。`)
      return
    }
  } catch (_) {}
  showToast('已添加本地演示讨论；后端审核未连接。')
}

export function addDemoNote(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'platform_note',
    routeName: 'notes',
    storeList: demoStore.notes,
    localEntry: values,
    apiPayload: {
      title: values.title,
      summary: (values.content || '').slice(0, 140),
      body: values.content || '',
      visibility: normalizeVisibility(values.visibility),
      license_code: values.license || 'all_rights_reserved',
      tags: tag ? [tag] : [],
      source_note: values.source || null,
    },
    offlineMessage: '已创建本地演示笔记',
  })
}

export function addDemoResource(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'external_resource',
    routeName: 'resources',
    storeList: demoStore.resources,
    localEntry: values,
    apiPayload: {
      title: values.title,
      summary: values.description || values.url || '',
      url: values.url || null,
      source_platform: values.source || null,
      source_note: values.source || values.url || null,
      visibility: 'campus',
      tags: tag ? [tag] : [],
    },
    offlineMessage: '已添加本地资源条目',
  })
}

export function addDemoCompetition(values) {
  return submitResourceAndModerate({
    resourceType: 'competition',
    routeName: 'competitions',
    storeList: demoStore.competitions,
    localEntry: values,
    apiPayload: {
      title: values.title,
      summary: values.description || `主办方：${values.host || '待核实'}`,
      url: values.url || null,
      source_note: values.host || values.url || null,
      visibility: 'campus',
      tags: ['竞赛资源'],
    },
    offlineMessage: '已提交本地竞赛线索',
  })
}

export function addDemoCase(values) {
  const tag = CATEGORY_LABELS[values.category] || values.category
  return submitResourceAndModerate({
    resourceType: 'project_case',
    routeName: 'cases',
    storeList: demoStore.cases,
    localEntry: values,
    apiPayload: {
      title: values.title,
      summary: values.summary || '',
      body: values.details || values.summary || '',
      visibility: normalizeVisibility(values.visibility),
      tags: tag ? [tag] : [],
      source_note: values.contributors === 'confirmed' ? '已确认贡献者授权' : '共同作者待确认',
    },
    offlineMessage: '已创建本地演示案例',
  })
}

export function addDemoRecommendation(values) {
  demoStore.recommendations.unshift(values)
  demoStore.teacherPendingCount += 1
  router.push({ name: 'teacher' })
  showToast('已建立本地推荐邀请；不会自动公开案例，仍需作者确认。')
}

/** ModalHost 表单提交时按 kind 分派 */
export function handleCreateSubmit(kind, values) {
  if (kind === 'group') addDemoGroup(values, 'student')
  else if (kind === 'teacherGroup') addDemoGroup(values, 'teacher')
  else if (kind === 'post') addDemoPost(values)
  else if (kind === 'note') addDemoNote(values)
  else if (kind === 'resource') addDemoResource(values)
  else if (kind === 'competition') addDemoCompetition(values)
  else if (kind === 'case') addDemoCase(values)
  else if (kind === 'recommendation') addDemoRecommendation(values)
}
