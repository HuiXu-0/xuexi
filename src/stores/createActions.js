import router from '../router/index.js'
import { demoStore } from './demo.js'
import { authStore } from './auth.js'
import { apiFetch } from '../services/api.js'
import { AGENT_KEYS, AGENT_STATUS, runAgent } from '../services/agentRuntime.js'
import { showToast } from '../composables/useToast.js'
import { bumpForumData } from './forumBus.js'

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

/**
 * 创建学习小组。
 *
 * 早前这里只往 demoStore 里塞一条 —— 浏览器内存里改一改就没了，
 * 服务器上根本没有这个小组，别的用户也看不到。现在真的调后端：
 *
 *     POST /api/forum/groups
 *
 * 后端不可达时退回本地演示，并**明确说明没有保存到服务器** ——
 * 演示体验不中断，但不能让人以为已经建好了。
 */
export async function addDemoGroup(values, origin) {
  try {
    const created = await apiFetch('/api/forum/groups', {
      method: 'POST',
      body: {
        title: values.title,
        description: values.description || values.goal || '',
        goal: values.goal || '',
        category: values.category || '',
        tags: values.category ? [values.category] : [],
        join_policy: values.joinMode || 'approve',
        visibility: normalizeVisibility(values.visibility),
      },
    })
    demoStore.groups.unshift({ ...values, origin, id: created.group_id })
    bumpForumData()
    router.push({ name: 'forum' })
    showToast(created.message || '小组已创建，你是该小组的管理者。')
  } catch (err) {
    demoStore.groups.unshift({ ...values, origin })
    router.push({ name: 'forum' })
    showToast(
      `小组未保存到服务器（${err?.message || '后端不可达'}），当前仅是本地演示，刷新即失效。`
    )
  }
}

/**
 * 发布论坛讨论。
 *
 * 早前是「先塞本地、再送审核」—— 送审用的 content_id 是本地编的
 * `local_post_xxx`，服务器上并没有对应的帖子。现在先落库拿到真的
 * post_id，再用它送审。
 */
export async function addDemoPost(values) {
  try {
    const created = await apiFetch('/api/forum/posts', {
      method: 'POST',
      body: {
        title: values.title,
        body: values.content || '',
        group_id: values.group || null,
        kind: values.kind || 'discussion',
      },
    })
    demoStore.posts.unshift(values)
    bumpForumData()
    router.push({ name: 'forum' })

    /* 送入审核初筛（审核 Agent 不可用不影响发布本身） */
    try {
      const modEnv = await runAgent(AGENT_KEYS.moderation, {
        content_type: 'forum_post',
        content_id: created.post_id,
        content_version: 1,
        snapshot: { title: values.title, body: values.content || '' },
      })
      const caseId = modEnv?.data?.case_id || ''
      if (caseId) {
        showToast(
          `讨论已发布并送入审核初筛（案件 ${caseId}，建议：${modEnv?.data?.decision || 'REVIEW'}）。`
        )
        return
      }
    } catch (_) {}
    showToast('讨论已发布。')
  } catch (err) {
    demoStore.posts.unshift(values)
    router.push({ name: 'forum' })
    showToast(
      `讨论未保存到服务器（${err?.message || '后端不可达'}），当前仅是本地演示，刷新即失效。`
    )
  }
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
