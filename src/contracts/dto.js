/**
 * 跨层数据契约（DTO 形状，JSDoc 类型说明；无运行时代码）。
 *
 * 约定：Model 产出 / 消费这些形状，ViewModel 只是把它们放进取值/方法里交给 View。
 * **改字段名 = 改契约**：要么在 Model 里同时做映射（对外仍保持旧字段），
 * 要么同步改所有消费方 —— 不能悄悄改名。
 *
 * @typedef {Object} ResourceCard
 * @property {string} id           资源 id
 * @property {string} resourceId   后端资源 ID（打开详情用）
 * @property {string} title
 * @property {string} desc          摘要
 * @property {string} category      分类 key
 * @property {string} status        展示状态（如 published/verify/official…）
 * @property {string} statusLabel
 * @property {string} statusClass
 * @property {string} icon
 * @property {string} [meta]        兼容字段（竞赛等旧形状）
 * @property {Array<[string|null,string]>} badges
 * @property {string} [demoLabel]
 * @property {string[]} metas
 * @property {Array} [footBadge]
 * @property {Object} [detailItem]  详情弹层 / 阅读器可用的原始条目
 * @property {string} [keywords]
 *
 * @typedef {Object} UserContext
 * @property {boolean} loggedIn
 * @property {string} token         JWT（仅存储与请求头用；不得渲染到页面）
 * @property {string} userId
 * @property {'student'|'teacher'|'admin'} role  由 roleCodes 推导，不是前端选的
 * @property {string[]} roleCodes
 * @property {string[]} capabilities
 * @property {string} displayName
 *
 * @typedef {Object} AgentEnvelope
 * @property {string} request_id
 * @property {string} agent
 * @property {'success'|'partial'|'safe_fallback'|'failed'|'disabled'|'blocked'} status
 * @property {*} data
 * @property {string[]} warnings
 * @property {string} trace_id
 *
 * @typedef {Object} NotificationItem
 * @property {string} id
 * @property {string} kind          join_request_result | group_notice | moderation_result …
 * @property {string} title
 * @property {string} body
 * @property {string} link          前端路由（不是权限后门）
 * @property {boolean} [read]
 * @property {string} created_at
 *
 * @typedef {Object} ApiErrorShape
 * @property {string} code
 * @property {string} message
 * @property {boolean} retryable
 * @property {string} [trace_id]
 *
 * @typedef {Object} PageState
 * @property {boolean} loading
 * @property {string} error
 *
 * @typedef {Object} ListApiResult
 * @property {Ref<Array>} items
 * @property {Ref<number>} total
 * @property {Ref<boolean>} loading
 * @property {Ref<string>} error
 * @property {Ref<boolean>} empty
 * @property {() => Promise<void>} load
 */

export {}
