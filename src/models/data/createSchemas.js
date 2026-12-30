import { usageLicenses } from './dict.js'
import { categoryOptions } from './categories.js'

/**
 * 各类「创建 / 提交」表单的字段定义，由 ModalHost 动态渲染。
 * type: input | textarea | select；options 为 [value, label] 数组。
 *
 * 使用许可用**受控下拉**而不是自由文本 —— 后端只认设计书 §2.5 的 5 个值，
 * 而数据库列是 varchar(32) + 严格模式：填自由文本会让整条创建失败，
 * 而前端会回退到本地演示数据，用户以为提交成功了、其实库里什么都没有。
 */
export const createSchemas = {
  group: {
    title: '创建学习小组',
    subtitle: '设置目标、标签、加入规则和内容范围',
    submit: '创建小组',
    fields: [
      { name: 'title', label: '小组名称', placeholder: '例如：算法与编程共学小组', required: true },
      { name: 'description', label: '小组目标与简介', type: 'textarea', placeholder: '说明学习目标、活动形式或适合人群', required: true },
      { name: 'category', label: '技术方向', placeholder: '例如：算法 / Python / 嵌入式' },
      { name: 'joinMode', label: '加入方式', type: 'select', options: [['open', '开放加入'], ['approve', '申请加入']] },
      { name: 'visibility', label: '内容可见范围', type: 'select', options: [['campus', '校内可见'], ['public', '公开']] },
    ],
  },
  teacherGroup: {
    title: '创建教师学习小组',
    subtitle: '设置学习目标与加入方式',
    submit: '创建小组',
    fields: [
      { name: 'title', label: '小组名称', placeholder: '例如：课程项目实践小组', required: true },
      { name: 'description', label: '学习目标与简介', type: 'textarea', placeholder: '填写课程主题、学习目标和活动安排', required: true },
      { name: 'category', label: '课程或技术方向', placeholder: '例如：课程项目 / 人工智能' },
      { name: 'joinMode', label: '加入方式', type: 'select', options: [['open', '开放加入'], ['approve', '申请加入']] },
      { name: 'visibility', label: '内容可见范围', type: 'select', options: [['campus', '校内可见'], ['public', '公开']] },
    ],
  },
  post: {
    title: '发布学习讨论',
    subtitle: '描述问题、背景和已有尝试，帮助讨论沉淀为可复用知识',
    submit: '发布讨论',
    fields: [
      { name: 'title', label: '讨论标题', placeholder: '用一句话说明问题或主题', required: true },
      { name: 'content', label: '讨论内容', type: 'textarea', placeholder: '说明背景、环境、目标和已经尝试的方法…', required: true },
      { name: 'group', label: '所属小组', type: 'select', options: [['embedded', '嵌入式实践学习小组'], ['programming', '编程基础共学小组'], ['project', '项目实践交流']] },
      { name: 'kind', label: '内容类型', type: 'select', options: [['question', '问题求助'], ['discussion', '普通讨论'], ['resource', '资源推荐'], ['activity', '活动信息']] },
    ],
  },
  note: {
    title: '发布学习笔记',
    subtitle: '保留作者归属、引用来源和明确的可见范围',
    submit: '保存并提交审核',
    fields: [
      { name: 'title', label: '笔记标题', placeholder: '例如：数据结构复习总结', required: true },
      { name: 'content', label: '笔记正文/简介', type: 'textarea', placeholder: '整理关键知识、实验记录、实践步骤或复盘经验…', required: true },
      { name: 'category', label: '主要分类', type: 'select', options: categoryOptions('note') },
      { name: 'visibility', label: '可见范围', type: 'select', options: [['personal', '仅自己可见'], ['campus', '校内可见'], ['public', '公开可见']] },
      { name: 'source', label: '引用来源（如有）', placeholder: '填写原始链接、作者或来源说明' },
      { name: 'license', label: '使用许可', type: 'select', options: usageLicenses.map((l) => [l.code, l.label]) },
    ],
  },
  resource: {
    title: '提交学习资源',
    subtitle: '平台保存资源元信息与原始链接，不默认复制第三方完整内容',
    submit: '提交资源',
    fields: [
      { name: 'title', label: '资源标题', placeholder: '例如：嵌入式开发入门指南', required: true },
      { name: 'url', label: '原始链接', type: 'url', placeholder: 'https://…', required: true },
      { name: 'category', label: '资源类别', type: 'select', options: categoryOptions('resource') },
      { name: 'source', label: '来源平台/作者（已知时）', placeholder: '填写来源平台、作者或机构' },
      { name: 'description', label: '资源简介与适合基础', type: 'textarea', placeholder: '说明资源内容、适合阶段和推荐理由' },
    ],
  },
  competition: {
    title: '提交竞赛线索',
    subtitle: '未核实的日期应标记为预计或往届参考，不得写成已确认安排',
    submit: '提交线索',
    fields: [
      { name: 'title', label: '竞赛名称或方向', placeholder: '填写官方赛事名称；不确定时注明方向', required: true },
      { name: 'host', label: '主办方', placeholder: '主办单位（待核实也可说明）' },
      { name: 'url', label: '官方来源链接', type: 'url', placeholder: 'https://…' },
      { name: 'category', label: '竞赛方向', type: 'select', options: categoryOptions('competition') },
      { name: 'editionStatus', label: '往届属性', type: 'select', options: [['current', '当届'], ['past', '往届参考'], ['unknown', '待确认']] },
      { name: 'registrationStage', label: '报名阶段', type: 'select', options: [['not_started', '未开始'], ['open', '报名中'], ['closed', '已截止'], ['ended', '已结束'], ['unknown', '待核实']] },
      { name: 'dateCertainty', label: '日期可信度', type: 'select', options: [['official_confirmed', '官方已确认'], ['estimated_from_previous_year', '按往届估计'], ['user_submitted_unverified', '用户提交 · 待核实'], ['unknown', '待核实']] },
      { name: 'description', label: '补充说明', type: 'textarea', placeholder: '说明适用方向、日期来源或需要核实的内容' },
    ],
  },
  case: {
    title: '发布优秀案例',
    subtitle: '分清作者、贡献者、可见范围和使用许可；附件不默认公开',
    submit: '创建案例',
    fields: [
      { name: 'title', label: '项目/案例标题', placeholder: '例如：从需求到原型的项目复盘', required: true },
      { name: 'summary', label: '项目简介', type: 'textarea', placeholder: '说明背景、目标、实现思路和实践结果', required: true },
      { name: 'category', label: '项目方向', type: 'select', options: categoryOptions('case') },
      { name: 'visibility', label: '基础展示范围', type: 'select', options: [['personal', '仅自己可见'], ['campus', '校内展示'], ['public', '公开展示']] },
      { name: 'details', label: '内容公开说明（可选）', type: 'textarea', placeholder: '哪些内容可展示？源代码、设计文件和完整文档默认不自动公开。' },
      { name: 'contributors', label: '共同作者确认情况', type: 'select', options: [['pending', '尚待确认'], ['confirmed', '已确认相关贡献者授权']] },
    ],
  },
  recommendation: {
    title: '发起优秀案例推荐邀请',
    subtitle: '教师推荐不等于作者授权；具体展示范围需由作者确认',
    submit: '创建推荐申请',
    fields: [
      { name: 'title', label: '项目名称', placeholder: '填写项目或案例名称', required: true },
      { name: 'author', label: '作者/主要联系人', placeholder: '填写作者显示名称', required: true },
      { name: 'reason', label: '推荐理由', type: 'textarea', placeholder: '说明项目的学习价值或实践经验', required: true },
      { name: 'scope', label: '拟展示范围', type: 'select', options: [['campus', '校内展示'], ['public', '公开展示']] },
      { name: 'fields', label: '拟展示内容', type: 'textarea', placeholder: '明确是否展示摘要、图片、视频、原理文档、附件或代码链接', required: true },
    ],
  },
  /*
   * 反馈表单（设计书 §10.3 的三类归口）。
   *
   * 早前个人中心的「提交 Bug 反馈 / 提出功能建议」走的是**演示弹窗**
   * （data/details.js 的 feedbackSchemas），点完什么都不会发生 ——
   * `agent_feedback` 表建了、管理端也在读它，就是没有创建路径。
   *
   * 两类归口：
   *   feedbackContent  → platform_content（平台内容有问题）
   *   feedbackSuggest  → feature_suggestion（功能建议）
   * 第三类「对 Agent 判定的反馈」（agent_result）在内容被拒时给出入口。
   */
  feedbackBug: {
    title: '提交 Bug 反馈',
    subtitle: '请勿填写密码、个人联系方式等敏感信息',
    submit: '提交反馈',
    fields: [
      { name: 'page', label: '发生页面', placeholder: '例如：学习笔记' },
      { name: 'reasonText', label: '问题描述', type: 'textarea', placeholder: '描述实际表现和预期结果', required: true },
      { name: 'steps', label: '复现步骤', type: 'textarea', placeholder: '如何重现问题（选填）' },
    ],
  },
  feedbackContent: {
    title: '反馈平台内容',
    subtitle: '内容有问题时提交，管理员会分诊处理',
    submit: '提交反馈',
    fields: [
      { name: 'reasonCode', label: '问题类型', type: 'select', options: [
        ['content_inaccurate', '内容有误'],
        ['content_outdated', '内容过时'],
        ['content_violates_rules', '疑似违规'],
        ['other', '其他问题'],
      ] },
      { name: 'targetId', label: '相关条目 ID', placeholder: '可选：出问题的资源 / 帖子 ID' },
      { name: 'reasonText', label: '详细描述', type: 'textarea', placeholder: '说明问题出在哪里、实际应该是什么样', required: true },
      { name: 'severity', label: '严重程度', type: 'select', options: [
        ['low', '轻微'],
        ['medium', '一般'],
        ['high', '严重'],
      ] },
    ],
  },
  feedbackSuggest: {
    title: '提出功能建议',
    subtitle: '描述实际问题，而不只是想增加的按钮',
    submit: '提交建议',
    fields: [
      { name: 'reasonCode', label: '建议类型', type: 'select', options: [
        ['feature_missing', '功能缺失'],
        ['experience_issue', '使用体验'],
        ['other', '其他建议'],
      ] },
      { name: 'reasonText', label: '建议内容', type: 'textarea', placeholder: '目标用户是谁、要解决什么问题、预期收益是什么', required: true },
      { name: 'severity', label: '期望的紧迫程度', type: 'select', options: [
        ['low', '不着急'],
        ['medium', '一般'],
        ['high', '很需要'],
      ] },
    ],
  },
  reportContent: {
    title: '举报平台内容',
    subtitle: '只提交可核实的内容问题，管理员会按平台规则处理',
    submit: '提交举报',
    fields: [
      { name: 'targetType', label: '内容类型', type: 'select', options: [
        ['resource', '学习资源 / 笔记 / 案例'],
        ['forum_post', '论坛帖子或回复'],
      ] },
      { name: 'targetId', label: '内容 ID 或完整标题', placeholder: '填写内容 ID，或输入完整标题', required: true },
      { name: 'reasonText', label: '举报理由', type: 'textarea', placeholder: '说明具体问题和可核实依据', required: true },
    ],
  },
  moderationAppeal: {
    title: '提交审核申诉',
    subtitle: '仅内容提交者可对拒绝或退回决定提出申诉',
    submit: '提交申诉',
    fields: [
      { name: 'caseId', label: '审核案件 ID', placeholder: '填写审核案件编号', required: true },
      { name: 'reasonText', label: '申诉理由', type: 'textarea', placeholder: '说明你认为原决定需要复核的事实与依据', required: true },
    ],
  },
}
