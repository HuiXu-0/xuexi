/**
 * 后端环境能力开关（GET /api/config/features）。
 *
 * 前端不再在各页面用 import.meta.env.DEV 猜功能是否开放；
 * 启动后从后端读取当前环境允许的功能，再叠加本人角色/能力与对象状态。
 * 读取失败：关闭可选写入，保留基础阅读；本地开发（无后端）保留 DEV 默认。
 */
import { reactive } from 'vue'
import { API_BASE, apiFetch } from '../services/api.js'

const DEV_DEFAULT = !!import.meta.env.DEV
const DEMO_BUILD = import.meta.env.VITE_SHOW_DEMO_ACCOUNTS === 'true'

export const featureStore = reactive({
  loaded: false,
  self_registration: DEV_DEFAULT,
  show_demo_accounts: DEV_DEFAULT || DEMO_BUILD,
  forum_posting: DEV_DEFAULT,
  case_submission: DEV_DEFAULT,
  competition_submission: DEV_DEFAULT,
  case_recommendation: DEV_DEFAULT,
  join_policy_invite: DEV_DEFAULT,
  join_policy_course: DEV_DEFAULT,
  admin_ops: DEV_DEFAULT,
  long_form_editor: DEV_DEFAULT,
  reading_history: DEV_DEFAULT,
  planner_generation: DEV_DEFAULT,
  forum_discussion: DEV_DEFAULT,
  related_recommendations: DEV_DEFAULT,
  agreement_version: '',
})

const BOOLEAN_KEYS = [
  'self_registration',
  'show_demo_accounts',
  'forum_posting',
  'case_submission',
  'competition_submission',
  'case_recommendation',
  'join_policy_invite',
  'join_policy_course',
  'admin_ops',
  'long_form_editor',
  'reading_history',
  'planner_generation',
  'forum_discussion',
  'related_recommendations',
]

let pending = null

export function loadFeatures({ force = false } = {}) {
  if (!API_BASE) {
    featureStore.loaded = true
    return Promise.resolve(featureStore)
  }
  if (featureStore.loaded && !force) return Promise.resolve(featureStore)
  if (pending && !force) return pending
  pending = apiFetch('/api/config/features', { auth: false, timeout: 5000 })
    .then((data) => {
      for (const key of BOOLEAN_KEYS) {
        if (typeof data?.[key] === 'boolean') featureStore[key] = data[key]
      }
      if (typeof data?.agreement_version === 'string') featureStore.agreement_version = data.agreement_version
      featureStore.loaded = true
      return featureStore
    })
    .catch(() => {
      // 读取失败：保持保守默认（可选写入关闭），但不阻塞页面
      featureStore.loaded = true
      return featureStore
    })
    .finally(() => {
      pending = null
    })
  return pending
}
