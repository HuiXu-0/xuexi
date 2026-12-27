/**
 * AdminRules 的 ViewModel —— View: src/views/admin/AdminRulesView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, computed, ref, reactive } from "vue"
import { useApiList } from '../../../composables/useApiList.js'
import { ruleMeta } from '../../../models/data/admin.js'
import { showToast } from '../../../composables/useToast.js'
import { apiFetch } from '../../../models/services/api.js'

export function useAdminRulesViewModel() {
  /**
   * ⑥ 审核规则管理（设计书 §7.6）。
   *
   * §7.6 原文要点：
   *   - 规则应区分确定性与需上下文判断两类；
   *   - 敏感词不能只依赖庞大词库，需考虑引用、技术讨论与教学用途，
   *     避免把所有包含某个词的文本都认定为违规；
   *   - 规则变更后可回滚不合理版本；
   *   - 需要查看命中与误判情况。
   */

  function mapRemoteRule(r) {
    return {
      id: r.rule_id,
      name: r.name,
      type: r.rule_type === 'deterministic' ? '确定性规则' : '语义规则',
      scope: r.scope || '全部提交字段',
      state: r.enabled ? 'active' : 'disabled',
      version: 'v' + (r.version || 1),
      body: r.body || '',
      versions: r.versions || [],
      history: (r.versions || []).map((version) => ({
        time: version.created_at || '',
        version: `v${version.version}`,
        action: '版本',
        reason: version.change_reason || '',
      })),
    }
  }

  const {
    items: remoteItems,
    error: listError,
    load: loadList,
  } = useApiList('/api/admin/rules')

  onMounted(loadList)

  const rules = computed(() => remoteItems.value.map(mapRemoteRule))

  const stats = computed(() => [
    { label: '规则总数', value: rules.value.length, note: '含草稿与已停用' },
    { label: '启用中', value: rules.value.filter((r) => r.state === 'active').length, note: '参与自动审核' },
    { label: '命中与误判', value: '暂无统计', note: '尚未接入样本统计' },
  ])

  /* ---------- 操作 ---------- */
  const pending = ref({ id: '', action: '' })
  const ruleDrafts = reactive({})

  const actionDef = {
    update: {
      type: 'ruleUpdate',
      label: '修改规则',
      hint: '请说明规则调整内容，以及如何避免误判增加。',
      danger: true,
      confirm: '确认修改（高影响）',
    },
    disable: {
      type: 'ruleDisable',
      label: '停用规则',
      hint: '请说明停用原因与停用后的替代处置方式。',
      danger: true,
      confirm: '确认停用（高影响）',
    },
    rollback: {
      type: 'ruleRollback',
      label: '回滚规则',
      hint: '请说明回滚原因与目标版本。',
      danger: true,
      confirm: '确认回滚（高影响）',
    },
    enable: {
      type: 'ruleUpdate',
      label: '启用规则',
      hint: '可说明启用依据。',
      danger: false,
      confirm: '确认启用',
    },
  }

  function ask(rule, action) {
    pending.value = { id: rule.id, action }
    ruleDrafts[rule.id] = rule.body || ''
  }

  function cancel() {
    pending.value = { id: '', action: '' }
  }

  async function confirm({ reason, caseNo }) {
    const rule = rules.value.find((r) => r.id === pending.value.id)
    if (!rule) return
    const action = pending.value.action
    const def = actionDef[action]
    if (!def) return

    try {
      const body = {
        reason,
        ...(action === 'update' ? { body: (ruleDrafts[rule.id] || '').trim() } : {}),
        ...(action === 'disable' ? { enabled: false } : {}),
        ...(action === 'enable' ? { enabled: true } : {}),
        ...(action === 'rollback'
          ? { rollback_version: Math.max(1, Number(String(rule.version).replace(/^v/, '')) - 1) }
          : {}),
      }
      if (action === 'update' && !body.body) {
        showToast('规则内容不能为空。')
        return
      }
      await apiFetch(`/api/admin/rules/${encodeURIComponent(rule.id)}`, { method: 'PATCH', body })
      await loadList()
      cancel()
      showToast('规则已保存到服务器。')
    } catch (error) {
      showToast(`规则操作失败：${error.message || '请稍后重试'}`)
    }
  }

  return {
    listError,
    loadList,
    rules,
    stats,
    pending,
    ruleDrafts,
    actionDef,
    ask,
    cancel,
    confirm,
    ruleMeta,
  }
}
