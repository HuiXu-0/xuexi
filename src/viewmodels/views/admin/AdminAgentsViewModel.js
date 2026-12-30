/**
 * AdminAgents 的 ViewModel —— View: src/views/admin/AdminAgentsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, computed, ref } from "vue"
import { featureStore } from '../../../models/stores/features.js'
import { useApiList } from '../../../composables/useApiList.js'
import { apiFetch } from '../../../models/services/api.js'
import { adminStore, applyAdminAction } from '../../../models/stores/admin.js'
import { agentConfigSeeds } from '../../../models/data/admin.js'
import { agentDefinitions } from '../../../models/data/pages.js'
import { showToast } from '../../../composables/useToast.js'

export function useAdminAgentsViewModel() {

  const localMode = computed(() => featureStore.admin_ops)

  /**
   * ⑦ Agent 管理（设计书 §7.7、§8）。
   *
   * §7.7 原文：Agent 管理仅涉及产品层面的开关与治理 ——
   *   启用状态、适用范围、阈值配置、运行状态与结果抽查。
   * §8 的硬约束：不允许 Agent 自行修改权限、绕过审核规则或取得管理员角色。
   *
   * 所以这里**没有**「给 Agent 授权」的入口，只有开关、适用范围和阈值。
   * 阈值下调意味着更多内容转人工复核，上调意味着更多内容由 Agent 直接放行 ——
   * 所以阈值调整属于高影响操作，必须填理由。
   */

  /**
   * 从后端读 Agent 的平台配置。
   *
   * 早前这些值写在前端的 `agentConfigSeeds` 里 —— 管理员在管理端调了阈值，
   * 刷新一下就回到默认值，而且服务器上根本没有这份配置。
   */
  const {
    items: remoteConfigs,
    error: configError,
    load: loadConfigs,
  } = useApiList('/api/admin/agents/config')

  /**
   * 最近的 Agent 运行记录（设计书 §10.3）。
   *
   * 后端这个接口早就有了（`GET /api/admin/agents/runs`），
   * 但 `agent_runs` 表**一行没写** —— 页面永远空着，
   * 于是「Agent 跑了多久」「失败率多少」「每次多少 token」全都无从判断。
   *
   * 现在记录开始落库，这里就能看到实时的运行情况。
   */
  const {
    items: recentRuns,
    error: runsError,
    load: loadRuns,
  } = useApiList('/api/admin/agents/runs?limit=20')

  /** 运行记录按 Agent 聚合的统计（成功数 / 失败数 / 平均耗时 / token） */
  const runStats = computed(() => {
    const map = {}
    for (const r of recentRuns.value || []) {
      const key = r.agent_name || 'unknown'
      if (!map[key]) {
        map[key] = { agent: key, total: 0, failed: 0, durationSum: 0, durationCount: 0, tokens: 0 }
      }
      const s = map[key]
      s.total += 1
      if (r.final_status !== 'success') s.failed += 1
      if (typeof r.duration_ms === 'number') {
        s.durationSum += r.duration_ms
        s.durationCount += 1
      }
      s.tokens += r.token_usage || 0
    }
    return Object.values(map).map((s) => ({
      ...s,
      avgMs: s.durationCount ? Math.round(s.durationSum / s.durationCount) : null,
      failRate: s.total ? Math.round((s.failed / s.total) * 100) : 0,
    }))
  })

  /** Agent 名的中文标签 */
  const agentNameLabels = {
    search: '搜索 A',
    moderation: '审核 B',
    planner: '规划 C',
  }

  /** 运行时间格式化 */
  function formatRunTime(iso) {
    if (!iso) return '—'
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return '—'
    const pad = (n) => String(n).padStart(2, '0')
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  }

  /* ── 提示词管理（三个 Agent 的系统提示词，版本化）──────────────── */
  const prompts = ref([])
  const promptsLoading = ref(false)
  const promptsError = ref('')
  const activePromptKey = ref('search')
  const draftPrompt = ref('')
  const promptReason = ref('')
  const promptSaving = ref(false)
  const promptVersions = ref([])
  const versionsLoading = ref(false)
  const versionsError = ref('')
  const expandedVersion = ref(0)

  const currentPrompt = computed(
    () => prompts.value.find((p) => p.agent_key === activePromptKey.value) || null,
  )
  const promptDirty = computed(
    () => !!currentPrompt.value && draftPrompt.value.trim() !== (currentPrompt.value.system_prompt || '').trim(),
  )

  async function loadVersions(key) {
    versionsLoading.value = true
    versionsError.value = ''
    try {
      const data = await apiFetch(`/api/admin/agent-prompts/${encodeURIComponent(key)}/versions`)
      promptVersions.value = data.items || []
    } catch (err) {
      versionsError.value = err?.message || '版本历史加载失败'
      promptVersions.value = []
    } finally {
      versionsLoading.value = false
    }
  }

  async function loadPrompts() {
    promptsLoading.value = true
    promptsError.value = ''
    try {
      const data = await apiFetch('/api/admin/agent-prompts')
      prompts.value = data.items || []
      if (!prompts.value.some((p) => p.agent_key === activePromptKey.value)) {
        activePromptKey.value = prompts.value[0]?.agent_key || 'search'
      }
      const cur = prompts.value.find((p) => p.agent_key === activePromptKey.value)
      draftPrompt.value = cur?.system_prompt || ''
      if (cur) await loadVersions(cur.agent_key)
    } catch (err) {
      promptsError.value = err?.message || '提示词读取失败'
      prompts.value = []
    } finally {
      promptsLoading.value = false
    }
  }

  async function selectPrompt(key) {
    activePromptKey.value = key
    promptReason.value = ''
    expandedVersion.value = 0
    const cur = prompts.value.find((p) => p.agent_key === key)
    draftPrompt.value = cur?.system_prompt || ''
    await loadVersions(key)
  }

  function applyPromptResult(res) {
    const idx = prompts.value.findIndex((p) => p.agent_key === res.agent_key)
    if (idx >= 0) {
      prompts.value = prompts.value.map((p, i) => (i === idx ? { ...p, ...res } : p))
    }
    draftPrompt.value = res.system_prompt || ''
    promptReason.value = ''
    expandedVersion.value = 0
    loadVersions(res.agent_key)
  }

  async function savePrompt() {
    const cur = currentPrompt.value
    if (!cur || promptSaving.value) return
    if (!promptReason.value.trim()) {
      showToast('请填写修改理由（会写入审计记录）。')
      return
    }
    if (!draftPrompt.value.trim()) {
      showToast('系统提示词不能为空。')
      return
    }
    promptSaving.value = true
    try {
      const res = await apiFetch(`/api/admin/agent-prompts/${encodeURIComponent(cur.agent_key)}`, {
        method: 'POST',
        body: { content: draftPrompt.value, reason: promptReason.value.trim() },
      })
      applyPromptResult(res)
      showToast(`已保存并启用 v${res.version}，下一次 Agent 调用立即生效。`)
    } catch (err) {
      showToast(err?.message || '保存提示词失败。')
    } finally {
      promptSaving.value = false
    }
  }

  async function rollbackPrompt(version) {
    const cur = currentPrompt.value
    if (!cur || promptSaving.value) return
    if (!promptReason.value.trim()) {
      showToast('回滚前请先在上方填写修改理由。')
      return
    }
    promptSaving.value = true
    try {
      const res = await apiFetch(
        `/api/admin/agent-prompts/${encodeURIComponent(cur.agent_key)}/rollback`,
        { method: 'POST', body: { version, reason: promptReason.value.trim() } },
      )
      applyPromptResult(res)
      showToast(`已回滚到 v${version} 的内容并生成 v${res.version}（历史保留）。`)
    } catch (err) {
      showToast(err?.message || '回滚失败。')
    } finally {
      promptSaving.value = false
    }
  }

  async function resetPrompt() {
    const cur = currentPrompt.value
    if (!cur || promptSaving.value) return
    if (!promptReason.value.trim()) {
      showToast('恢复默认前请先在上方填写修改理由。')
      return
    }
    promptSaving.value = true
    try {
      const res = await apiFetch(
        `/api/admin/agent-prompts/${encodeURIComponent(cur.agent_key)}/reset-default`,
        { method: 'POST', body: { reason: promptReason.value.trim() } },
      )
      applyPromptResult(res)
      showToast(`已恢复内置默认提示词并生成 v${res.version}。`)
    } catch (err) {
      showToast(err?.message || '恢复默认失败。')
    } finally {
      promptSaving.value = false
    }
  }

  function toggleVersion(version) {
    expandedVersion.value = expandedVersion.value === version ? 0 : version
  }

  onMounted(() => {
    loadConfigs()
    loadRuns()
    loadPrompts()
  })

  const configs = computed(() => {
    const local = agentConfigSeeds.map((a) => { 
      const rt = adminStore.agentConfigs[a.key] || {}
      /* 职责与边界文案取自设计书 §8 原文（data/pages.js 的 agentDefinitions） */
      const def = agentDefinitions.find((d) => d.key === a.key)
      return {
        ...a,
        icon: def?.icon || 'i-spark',
        desc: def?.desc || a.desc,
        title: def?.title || a.title,
        enabled: rt.enabled ?? a.enabled,
        scope: rt.scope || a.scope,
        threshold: rt.threshold ?? a.threshold,
        note: rt.note || a.note,
      }
    })
    if (configError.value) return []
    const remote = remoteConfigs.value.map((c) => {
      const base = local.find((x) => x.key === c.agent_key)
      return {
        ...(base || {}),
        key: c.agent_key,
        enabled: !!c.enabled,
        threshold: c.threshold,
        scope: c.scope,
        note: c.note || base?.note || '',
      }
    })
    return remote
  })

  const pending = ref({ key: '', action: '' })

  /**
   * 阈值与范围的新值。
   *
   * 早前这两个动作**没有任何输入框** —— `mutate` 里阈值原样不动，
   * 所以「调整置信度阈值」点了等于没调。
   */
  const newThreshold = ref(0.6)
  const newScope = ref('')

  const actionDef = {
    toggle: {
      type: 'agentToggle',
      label: '切换 Agent 启用状态',
      hint: '请说明调整原因与影响范围。停用自动拦截时需说明误判情况。',
      danger: true,
      confirm: '确认调整（高影响）',
    },
    threshold: {
      type: 'agentToggle',
      label: '调整置信度阈值',
      hint: '请说明调整依据。阈值下调会增加人工复核量，上调会增加自动放行量。',
      danger: true,
      confirm: '确认调整（高影响）',
    },
    scope: {
      type: 'agentToggle',
      label: '调整适用范围',
      hint: '请说明调整原因与受影响的范围。',
      danger: true,
      confirm: '确认调整（高影响）',
    },
  }

  function ask(cfg, action) {
    pending.value = { key: cfg.key, action }
    /* 打开面板时把当前值带进输入框 */
    newThreshold.value = cfg.threshold
    newScope.value = cfg.scope
  }

  function cancel() {
    pending.value = { key: '', action: '' }
  }

  async function confirm({ reason, caseNo }) {
    const cfg = configs.value.find((c) => c.key === pending.value.key)
    if (!cfg) return
    const action = pending.value.action
    const def = actionDef[action]
    if (!def) return

    /* 改成调后端 —— 平台配置必须真的生效，不能刷新一下就回到默认值 */
    const patch = { reason }
    if (action === 'toggle') patch.enabled = !cfg.enabled
    if (action === 'threshold') patch.threshold = Number(newThreshold.value)
    if (action === 'scope') patch.scope = newScope.value

    try {
      const res = await apiFetch(`/api/admin/agents/config/${encodeURIComponent(cfg.key)}`, {
        method: 'PUT',
        body: patch,
      })
      const cur = adminStore.agentConfigs[cfg.key] || {}
      adminStore.agentConfigs[cfg.key] = {
        ...cur,
        enabled: res.enabled,
        threshold: res.threshold,
        scope: res.scope,
        note: res.note,
      }
      cancel()
      showToast(`${def.label}已完成，已写入服务器配置与审计日志。`)
    } catch (err) {
      showToast(err?.message || '配置更新失败，后端未连接或拒绝了本次修改。')
    }
  }

  return {
    localMode,
    configError,
    loadConfigs,
    recentRuns,
    runsError,
    runStats,
    agentNameLabels,
    formatRunTime,
    configs,
    pending,
    newThreshold,
    newScope,
    actionDef,
    ask,
    cancel,
    confirm,
    prompts,
    promptsLoading,
    promptsError,
    activePromptKey,
    draftPrompt,
    promptReason,
    promptSaving,
    promptVersions,
    versionsLoading,
    versionsError,
    expandedVersion,
    currentPrompt,
    promptDirty,
    loadPrompts,
    loadVersions,
    selectPrompt,
    savePrompt,
    rollbackPrompt,
    resetPrompt,
    toggleVersion,
  }
}
