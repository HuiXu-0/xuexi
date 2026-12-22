<script setup>
const localMode = import.meta.env.DEV
import { onMounted, computed, ref } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import { useApiList } from '../../composables/useApiList.js'
import { apiFetch } from '../../services/api.js'
import AppIcon from '../../components/AppIcon.vue'
import AgentSlot from '../../components/AgentSlot.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { adminStore, applyAdminAction } from '../../stores/admin.js'
import { agentConfigSeeds } from '../../data/admin.js'
import { agentDefinitions } from '../../data/pages.js'
import { showToast } from '../../composables/useToast.js'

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

onMounted(() => {
  loadConfigs()
  loadRuns()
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
</script>

<template>
  <AdminShell module="agents" title="Agent 管理" desc="仅涉及产品层面的开关与治理：启用状态、适用范围、阈值配置、运行状态与结果抽查。">
    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>
        不允许 Agent 自行修改权限、绕过审核规则或取得管理员角色。
        此处仅显示保存的配置，不代表实际调用效果。试点暂不开放配置调整。
      </div>
    </div>
    <p v-if="configError" role="alert">配置读取失败：{{ configError }} <button class="mini-btn" @click="loadConfigs">重试</button></p>

    <div v-for="cfg in configs" :key="cfg.key" class="agent-card">
      <div class="agent-icon"><AppIcon :name="cfg.icon" /></div>
      <div>
        <h3>{{ cfg.title }}</h3>
        <p>{{ cfg.desc }}</p>
        <div class="admin-item-meta">
          <span class="admin-item-chip">适用范围：{{ cfg.scope }}</span>
          <span class="admin-item-chip">置信度阈值：{{ cfg.threshold }}</span>
          <span class="admin-item-chip" :class="cfg.enabled ? 'green' : 'amber'">
            {{ cfg.enabled ? '已启用' : '已停用' }}
          </span>
        </div>
        <p class="auth-case-note">{{ cfg.note }}</p>
        <div v-if="localMode" class="page-actions mt-12">
          <button class="mini-btn" @click="ask(cfg, 'toggle')">
            {{ cfg.enabled ? '停用' : '启用' }}
          </button>
          <button class="mini-btn" @click="ask(cfg, 'threshold')">调整阈值</button>
          <button class="mini-btn" @click="ask(cfg, 'scope')">调整适用范围</button>
        </div>
      </div>
      <span class="page-badge" :class="cfg.enabled ? 'green' : 'gray'">
        {{ cfg.enabled ? '运行中' : '已暂停' }}
      </span>

      <!--
        阈值 / 范围的新值输入。
        早前这两个动作没有输入框 —— 点了等于没调。
      -->
      <div
        v-if="pending.key === cfg.key && pending.action === 'threshold'"
        class="form-row mt-10"
      >
        <label :for="`thr-${cfg.key}`">新的置信度阈值（0 ~ 1）</label>
        <input
          :id="`thr-${cfg.key}`"
          v-model.number="newThreshold"
          type="number"
          min="0"
          max="1"
          step="0.01"
          class="page-select select-full"
        />
      </div>
      <div
        v-if="pending.key === cfg.key && pending.action === 'scope'"
        class="form-row mt-10"
      >
        <label :for="`scope-${cfg.key}`">新的适用范围</label>
        <input
          :id="`scope-${cfg.key}`"
          v-model="newScope"
          type="text"
          placeholder="例如：笔记 / 帖子 / 外部资源"
          class="page-select select-full"
        />
      </div>

      <AdminReasonForm
        :open="pending.key === cfg.key"
        :action="actionDef[pending.action]?.label || ''"
        :hint="actionDef[pending.action]?.hint || ''"
        :case-no="cfg.key"
        :danger="actionDef[pending.action]?.danger"
        :confirm-text="actionDef[pending.action]?.confirm || '确认'"
        @cancel="cancel"
        @confirm="confirm"
      />    </div>

    <!-- 审核 Agent 承载区：设计书 §8.3，构建方式确定后在此接入实际功能 -->
    <AgentSlot agent-key="moderation" class="mt-18" />

    <!--
      运行记录（设计书 §10.3）。
      后端接口早就有，但表里一直没数据 —— 现在记录开始落库，这里才真正有东西可看。
    -->
    <section class="page-section mt-18">
      <div class="page-section-head">
        <div>
          <h2>最近运行</h2>
          <p>每次 Agent 调用都留下一条记录（耗时、token、状态、错误码）。</p>
        </div>
      </div>

      <div v-if="runStats.length" class="admin-item-meta mb-10">
        <span v-for="s in runStats" :key="s.agent" class="admin-item-chip">
          {{ agentNameLabels[s.agent] || s.agent }} ·
          {{ s.total }} 次 ·
          失败 {{ s.failed }}（{{ s.failRate }}%）·
          平均 {{ s.avgMs ?? '—' }} ms ·
          {{ s.tokens }} tokens
        </span>
      </div>

      <p v-if="runsError" class="auth-case-note">
        运行记录读取失败（后端不可达）。后端恢复后这里会显示真实的运行情况。
      </p>

      <p v-else-if="!recentRuns.length" class="auth-case-note">
        还没有运行记录。每次 Agent 调用都会留下一条（耗时、token、状态、错误码），
        用它来判断「这次失败是模型的问题还是业务的问题」。
      </p>

      <div v-else class="page-list">
        <div v-for="r in recentRuns" :key="r.run_id" class="page-list-row">
          <div class="page-list-content">
            <strong>
              {{ agentNameLabels[r.agent_name] || r.agent_name }}
              <span class="admin-item-chip">{{ r.model_name || '—' }}</span>
            </strong>
            <div class="admin-item-meta">
              <span class="admin-item-chip">{{ formatRunTime(r.created_at) }}</span>
              <span class="admin-item-chip">{{ r.duration_ms ?? '—' }} ms</span>
              <span class="admin-item-chip">{{ r.token_usage ?? '—' }} tokens</span>
              <span v-if="r.user_id" class="admin-item-chip">用户 {{ r.user_id }}</span>
              <span v-if="r.error_code" class="admin-item-chip amber">
                {{ r.error_code }}
              </span>
            </div>
          </div>
          <span class="page-badge" :class="r.final_status === 'success' ? 'green' : 'red'">
            {{ r.final_status === 'success' ? '成功' : '失败' }}
          </span>
        </div>
      </div>
    </section>
  </AdminShell>
</template>
