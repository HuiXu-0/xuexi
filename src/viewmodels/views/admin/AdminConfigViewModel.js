/**
 * AdminConfig 的 ViewModel —— View: src/views/admin/AdminConfigView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, ref, onMounted } from "vue"
import { featureStore } from '../../../models/stores/features.js'
import { configMeta } from '../../../models/data/admin.js'
import { showToast } from '../../../composables/useToast.js'
import { apiFetch } from '../../../models/services/api.js'

export function useAdminConfigViewModel() {

  const localMode = computed(() => featureStore.admin_ops)

  /**
   * ⑨ 平台基础配置（设计书 §7.9）。
   *
   * §7.9 原文：维护资源类别、技术方向标签、竞赛类型、问题状态与
   *   用户可见的社区规则说明。
   *   停用分类时应规定既有内容如何处理（迁移到替代分类、归入「其他」
   *   或保留历史分类），不应导致内容无故丢失。
   *
   * 所以「停用并迁移」必须先选迁移方式，才能提交。
   */

  const remoteConfig = ref(null)
  const loadError = ref('')
  async function loadConfig() {
    try {
      remoteConfig.value = await apiFetch('/api/admin/config')
      loadError.value = ''
    } catch (error) {
      remoteConfig.value = null
      loadError.value = error.message || '平台配置读取失败'
    }
  }
  onMounted(loadConfig)

  const configs = computed(() => {
    const taxonomy = remoteConfig.value?.taxonomy
    if (!taxonomy) {
      return []
    }
    return [
      ...(taxonomy.categories || []).map((c) => ({
        id: c.id, name: c.name, kind: '资源分类', entityKind: 'category',
        state: c.status, note: `${c.note || '资源分类'} · 已关联 ${c.usage_count} 条内容`,
        usageCount: c.usage_count, migration: '', meta: configMeta(c.status),
      })),
      ...(taxonomy.tags || []).map((t) => ({
        id: t.id, name: t.name, kind: `技术标签 · ${t.kind}`, entityKind: 'tag',
        state: t.state, note: `已关联 ${t.usage_count} 条内容`,
        usageCount: t.usage_count, migration: t.canonical_tag_id ? `已合并至 ${t.canonical_tag_id}` : '',
        meta: configMeta(t.state),
      })),
    ]
  })

  /** 可选的迁移方式 */
  const migrationOptions = [
    { key: 'merge', label: '迁移到替代分类', desc: '既有内容转入指定分类，保留可检索性。' },
    { key: 'other', label: '归入「其他」', desc: '内容统一收进兜底分类，由用户重新整理。' },
    { key: 'keep', label: '保留历史分类', desc: '内容留在原分类但不再对外展示，仅历史可查。' },
  ]

  const stats = computed(() => [
    { label: '配置项总数', value: configs.value.length, note: '数据库中的资源分类与技术标签' },
    { label: '启用中', value: configs.value.filter((c) => c.state === 'active').length, note: '对外可见' },
    {
      label: '待合并',
      value: configs.value.filter((c) => c.state === 'pendingMerge').length,
      note: '需确认迁移方式',
    },
  ])

  /* ---------- 操作 ---------- */
  const pending = ref({ id: '', action: '' })
  const migrationTarget = ref('')

  const actionDef = {
    disable: {
      type: 'configChange',
      label: '停用并迁移',
      hint: '请选择迁移方式，并说明调整原因。既有内容不应无故丢失。',
      danger: true,
      confirm: '确认停用并迁移（高影响）',
    },
    merge: {
      type: 'configChange',
      label: '合并同义标签',
      hint: '合并前需检查关联内容数量，并说明合并依据。',
      danger: true,
      confirm: '确认合并（高影响）',
    },
    enable: {
      type: 'configChange',
      label: '启用配置项',
      hint: '可说明启用依据。',
      danger: false,
      confirm: '确认启用',
    },
  }

  function ask(cfg, action) {
    pending.value = { id: cfg.id, action }
    migrationChoice.value = ''
    migrationTarget.value = ''
  }

  function cancel() {
    pending.value = { id: '', action: '' }
    migrationChoice.value = ''
    migrationTarget.value = ''
  }

  /** 停用时先选迁移方式 */
  const migrationChoice = ref('')

  async function confirm({ reason }) {
    const cfg = configs.value.find((c) => c.id === pending.value.id)
    if (!cfg) return
    const action = pending.value.action
    const def = actionDef[action]
    if (!def) return

    if (cfg.demo) {
      showToast('当前为离线示例配置；连接后端后才能修改真实平台配置。')
      return
    }
    if (action === 'disable' && cfg.entityKind === 'category' && !migrationChoice.value) {
      showToast('停用分类必须先选择既有内容的迁移方式。')
      return
    }
    if (action === 'disable' && cfg.entityKind === 'tag' && !migrationTarget.value) {
      showToast('请选择合并后的目标标签。')
      return
    }
    if (
      action === 'disable' && cfg.entityKind === 'category' &&
      migrationChoice.value === 'merge' && !migrationTarget.value
    ) {
      showToast('请选择目标分类。')
      return
    }
    const body = {
      status: action === 'disable' ? 'disabled' : 'active',
      reason,
      ...(cfg.entityKind === 'category' && action === 'disable'
        ? { migration: migrationChoice.value, target_id: migrationTarget.value || null }
        : {}),
      ...(cfg.entityKind === 'tag' && action === 'disable' ? { target_id: migrationTarget.value } : {}),
    }
    try {
      await apiFetch(`/api/admin/taxonomy/${cfg.entityKind}/${encodeURIComponent(cfg.id)}`, {
        method: 'PATCH', body,
      })
      await loadConfig()
      cancel()
      migrationChoice.value = ''
      migrationTarget.value = ''
      showToast('平台配置已更新，既有内容引用已按所选方式处理。')
    } catch (error) {
      showToast(`配置更新失败：${error.message || '请稍后重试'}`)
    }
  }

  return {
    localMode,
    remoteConfig,
    loadError,
    loadConfig,
    configs,
    migrationOptions,
    stats,
    pending,
    migrationTarget,
    actionDef,
    ask,
    cancel,
    migrationChoice,
    confirm,
  }
}
