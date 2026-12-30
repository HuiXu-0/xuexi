/**
 * 后端资源卡片 → 前端展示形状。
 *
 * ## 为什么要有这一层
 *
 * 后端返回的是「一张卡片该有的全部字段」（设计书 §4.3），前端每个列表页
 * 又有自己的展示形状（分类徽标、metas 行、角标……）。
 * 这个模块是两者之间唯一的翻译层 —— 页面只管把自己的形状交进来。
 *
 * ## 兜底原则
 *
 * 后端字段缺失时**不能显示空白**，要显示「待核实 / 待补充」——
 * 设计书 §4.3 的要求是「尽可能展示……以及可访问的详情入口」，
 * 而不是展示一个空格子。
 */

import { categoryLabel, categoryLabels } from '../data/categories.js'

const VISIBILITY_LABELS = {
  private: '仅自己可见',
  campus: '校内可见',
  members: '成员可见',
  public: '公开',
}

const LICENSE_LABELS = {
  all_rights_reserved: '保留所有权利',
  view_only: '仅供查看',
  allow_share_with_attribution: '可署名分享',
  allow_derivatives: '允许改编',
  custom: '自定义',
}

export const DATE_CERTAINTY_LABELS = {
  official_confirmed: '官方已确认',
  estimated_from_previous_year: '按往届估计',
  user_submitted_unverified: '用户提交 · 待核实',
  unknown: '待核实',
}

export const EDITION_LABELS = {
  current: '当届',
  past: '往届参考',
  unknown: '待确认',
}

export const REGISTRATION_STAGE_LABELS = {
  not_started: '未开始',
  open: '报名中',
  closed: '已截止',
  ended: '已结束',
  unknown: '待核实',
}

const EDITION_CLASS = { current: 'green', past: 'blue', unknown: 'amber' }

const AUTHORIZATION_LABELS = {
  pending: '待作者确认',
  confirmed: '已确认授权',
  partial: '部分授权',
  rejected: '未获授权',
}

const CATEGORY_LABELS = categoryLabels

const STATUS_CLASS = {
  official_confirmed: 'green',
  estimated_from_previous_year: 'amber',
  user_submitted_unverified: 'amber',
  unknown: 'amber',
}

function visibilityLabel(code) {
  return VISIBILITY_LABELS[code] || '范围待设置'
}

function licenseLabel(code) {
  return LICENSE_LABELS[code] || '使用许可待确认'
}

/** 把后端卡片翻成通用形状，页面再按自己的 kind 取用 */
export function mapResourceCard(card, kind = 'resource') {
  const title = card?.title || '未命名条目'
  const desc = card?.summary || '尚未填写简介。'
  const tags = Array.isArray(card?.tags) ? card.tags : []
  const author = card?.author_name || card?.author_id || '作者未公开'
  const source = card?.source_note || '待补充'
  const category = card?.category_id || 'other'
  const updated = (card?.updated_at || '').slice(0, 10) || '待核实'

  const base = {
    id: card?.resource_id || `unknown-${title}`,
    resourceId: card?.resource_id || '',
    title,
    desc,
    tags,
    keywords: `${title} ${desc} ${tags.join(' ')} ${source}`.trim(),
    detailItem: card?.access_url ? { label: '查看详情', to: card.access_url } : null,
    cover_title: card?.cover_title || '',
    cover_template: card?.cover_template || '',
    cover_url: card?.cover_url || '',
  }

  if (kind === 'note') {
    return {
      ...base,
      category,
      badges: [['blue', '学习笔记'], [null, visibilityLabel(card?.visibility)]],
      demoLabel: null,
      metas: [`作者：${author}`, `来源：${source}`, `许可：${licenseLabel(card?.license_code)}`, `最近更新：${updated}`],
    }
  }

  if (kind === 'case') {
    return {
      ...base,
      category,
      badges: [
        ['green', CATEGORY_LABELS[category] || '其他'],
        [null, visibilityLabel(card?.visibility)],
      ],
      demoLabel: null,
      metas: [
        `贡献者：${author}`,
        `授权状态：${AUTHORIZATION_LABELS[card?.authorization_state] || '待确认'}`,
        '附件默认不公开',
      ],
      footBadge: ['amber', AUTHORIZATION_LABELS[card?.authorization_state] || '待确认'],
    }
  }

  if (kind === 'competition') {
    const certainty = card?.date_certainty || 'unknown'
    const edition = card?.edition_status || 'unknown'
    const stage = card?.registration_stage || 'unknown'
    return {
      ...base,
      icon: 'i-calendar',
      category: category === 'other' ? 'all' : category,
      // 往届属性、报名阶段、日期可信度三者分开（允许「往届参考 + 官方已确认」并存）
      edition,
      editionLabel: EDITION_LABELS[edition] || '待确认',
      registrationStage: stage,
      registrationStageLabel: REGISTRATION_STAGE_LABELS[stage] || '待核实',
      certainty,
      certaintyLabel: DATE_CERTAINTY_LABELS[certainty] || '待核实',
      status: edition,
      statusLabel: EDITION_LABELS[edition] || '待确认',
      statusClass: EDITION_CLASS[edition] || 'amber',
      meta: [
        `主办方：${card?.organizer || '待录入'}`,
        `报名阶段：${REGISTRATION_STAGE_LABELS[stage] || '待核实'}`,
        `日期可信度：${DATE_CERTAINTY_LABELS[certainty] || '待核实'}`,
        `报名：${(card?.registration_start || '待核实')} — ${card?.registration_end || '待核实'}`,
        `最近更新：${updated}`,
      ].join(' · '),
      source: card?.organizer || '主办方官网（待录入）',
    }
  }

  // 默认：外部资源
  return {
    ...base,
    category,
    badges: [
      [null, CATEGORY_LABELS[category] || '其他'],
      ['green', '外部资源入口'],
    ],
    demoLabel: null,
    metas: [
      `来源：${source}`,
      card?.url ? `链接：${card.url}` : '来源链接：待录入',
      `使用许可：${licenseLabel(card?.license_code)}`,
    ],
    footBadge: ['amber', `用户提交 · ${card?.last_verified_at ? '已核实' : '待核实'}`],
  }
}

/** 帖子 → 论坛列表的展示形状 */
const POST_KIND_LABELS = {
  question: '问题求助',
  discussion: '普通讨论',
  resource: '资源推荐',
  activity: '活动信息',
}

export function mapForumPost(post) {
  const kind = post?.kind || 'discussion'
  const resolved = !!post?.resolved
  return {
    id: post?.post_id || `unknown-${post?.title || ''}`,
    postId: post?.post_id || '',
    parentPostId: post?.parent_post_id || '',
    icon: 'i-message',
    title: post?.title || '未命名帖子',
    desc: post?.body || '（无正文）',
    group: post?.group_name || post?.group_id || '站内讨论',
    kind: POST_KIND_LABELS[kind] || '普通讨论',
    resolved,
    status: resolved ? '已解决' : '已发布',
    statusClass: resolved ? 'green' : 'blue',
    author: post?.author_name || post?.author_id || '作者未公开',
    created: (post?.created_at || '').slice(0, 10) || '待核实',
    version: post?.version || 1,
    keywords: `${post?.title || ''} ${post?.body || ''} ${post?.group_name || ''}`,
  }
}

/**
 * 合并后端内容与本地新建内容，按标题去重。
 *
 * 后端条目在前 —— 它们是「已落库的真实内容」，本地新建的在后。
 * 早前列表页是把静态数组和本地新建直接拼在一起，结果同一条内容
 * 出现两次（静态一份 + 后端一份）。
 */
export function mergeByTitle(backendItems = [], localItems = []) {
  const titles = new Set(backendItems.map((b) => b.title))
  return [...backendItems, ...localItems.filter((l) => !titles.has(l.title))]
}

/** 学习小组 → 论坛列表的展示形状 */
const JOIN_LABELS = {
  open: '加入小组',
  approve: '申请加入',
  course: '课程加入',
  invite: '邀请加入',
}

export function mapForumGroup(group) {
  const channels = Array.isArray(group?.channels) ? group.channels : []
  const rules = Array.isArray(group?.rules) ? group.rules : []
  const joinLabel = JOIN_LABELS[group?.join_policy] || '查看小组'
  return {
    id: group?.group_id || `unknown-${group?.name || ''}`,
    groupId: group?.group_id || '',
    origin: group.teacher_created ? 'teacher' : 'student',
    originLabel: group.teacher_created ? '教师创建' : '学生创建',
    originClass: group.teacher_created ? 'blue' : 'green',
    membership: group.membership,
    creatorId: group.creator_id || '',
    canLeave: group.can_leave,
    canManage: !!group.can_manage,
    myRole: group.my_role || '',
    pendingCount: group.pending_count ?? 0,
    applicationsPaused: !!group.applications_paused,
    status: group.status || 'active',
    goal: group.goal || '',
    teacherCreated: !!group.teacher_created,
    memberCount: group.member_count ?? 0,
    canJoin: ['open', 'approve'].includes(group.join_policy) && group.status !== 'archived',
    notices: group.notices || [],
    rules,
    visibility: VISIBILITY_LABELS[group?.visibility] || '范围待设置',
    demoLabel: null,
    title: group?.name || '未命名小组',
    desc: group?.description || '尚未填写简介。',
    tags: channels.map((c) => c.label || c.key).filter(Boolean).slice(0, 3),
    metas: [
      `成员 ${group?.member_count ?? 0} 人`,
      rules.length ? `组规 ${rules.length} 条` : '组规待补充',
    ],
    detailItem: group?.group_id || null,
    detailLabel: '查看详情',
    joinLabel,
    joinMode: group?.join_policy === 'approve' ? '申请' : '',
    keywords: `${group?.name || ''} ${group?.description || ''}`,
  }
}
