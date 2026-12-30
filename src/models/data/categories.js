/**
 * 分类受控来源（批次 4 · 计划 §4.4「修正分类」）。
 *
 * 发布表单、栏目筛选、检索与卡片标签统一从这里取 ——
 * 早前表单有「人工智能 / 其他」而筛选没有、卡片标签另写一份，
 * 导致能投稿却筛不出来。这里同时与后端 `DEFAULT_CATEGORY_CODES` 对齐。
 */

export const categoriesByKind = {
  note: [
    { code: 'programming', label: '编程基础' },
    { code: 'hardware', label: '硬件与嵌入式' },
    { code: 'practice', label: '项目复盘' },
    { code: 'ai', label: '人工智能' },
    { code: 'other', label: '其他' },
  ],
  resource: [
    { code: 'programming', label: '编程基础' },
    { code: 'ai', label: '人工智能' },
    { code: 'hardware', label: '嵌入式与硬件' },
    { code: 'math', label: '数学基础' },
    { code: 'competition', label: '竞赛资源' },
    { code: 'other', label: '其他' },
  ],
  case: [
    { code: 'hardware', label: '智能硬件' },
    { code: 'ai', label: '人工智能' },
    { code: 'software', label: '软件项目' },
    { code: 'other', label: '其他' },
  ],
  competition: [
    { code: 'ai', label: '人工智能' },
    { code: 'hardware', label: '智能硬件' },
    { code: 'programming', label: '程序设计' },
    { code: 'other', label: '其他' },
  ],
}

export const categoryLabels = {
  programming: '编程基础',
  ai: '人工智能',
  hardware: '嵌入式与硬件',
  practice: '项目复盘',
  math: '数学基础',
  software: '软件项目',
  competition: '竞赛资源',
  other: '其他',
}

export function categoryLabel(code) {
  return categoryLabels[code] || '其他'
}

/** 栏目筛选项：[{ value:'all', label:'全部…' }, ...分类项] */
export function categoryFilters(kind, allLabel = '全部方向') {
  return [
    { value: 'all', label: allLabel },
    ...(categoriesByKind[kind] || []).map((c) => ({ value: c.code, label: c.label })),
  ]
}

/** 创建表单的下拉选项：[[value, label], ...] */
export function categoryOptions(kind) {
  return (categoriesByKind[kind] || []).map((c) => [c.code, c.label])
}
