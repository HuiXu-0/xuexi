<script setup>
const localMode = import.meta.env.DEV
import { computed, ref, onMounted } from 'vue'
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { configMeta } from '../../data/admin.js'
import { showToast } from '../../composables/useToast.js'
import { apiFetch } from '../../services/api.js'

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
</script>

<template>
  <AdminShell module="config" title="平台基础配置" desc="维护资源类别、技术方向标签、竞赛类型、问题状态与用户可见的社区规则说明。">
    <div class="page-callout">
      <AppIcon name="i-grid" />
      <div>
        停用分类时应规定既有内容如何处理（迁移到替代分类、归入「其他」或保留历史分类），
        不应导致内容无故丢失。合并同义标签前必须先确认关联内容数量。
      </div>
    </div>
    <div v-if="loadError" class="page-callout">
      <AppIcon name="i-info" />
      <div>平台配置读取失败：{{ loadError }}。<button class="mini-btn" @click="loadConfig">重试</button></div>
    </div>

    <p v-if="!localMode">试点期间仅供查阅，批量迁移暂未开放。</p>
    <div v-if="remoteConfig && !loadError" class="page-stats">
      <div v-for="s in stats" :key="s.label" class="page-stat">
        <span>{{ s.label }}</span>
        <strong>{{ s.value }}</strong>
        <small>{{ s.note }}</small>
      </div>
    </div>

    <div v-for="c in configs" :key="c.id" class="page-list-row">
      <span class="page-list-icon"><AppIcon name="i-grid" /></span>
      <div class="page-list-content">
        <strong>{{ c.name }}</strong>
        <p>{{ c.kind }} · {{ c.note }}</p>
        <div class="admin-item-meta">
          <span class="admin-item-chip">编号：{{ c.id }}</span>
          <span class="admin-item-chip" :class="c.meta.tone">{{ c.meta.label }}</span>
          <span v-if="c.migration" class="admin-item-chip amber">迁移：{{ c.migration }}</span>
        </div>

        <div v-if="localMode" class="page-actions mt-12">
          <button
            v-if="c.state !== 'disabled'"
            class="mini-btn"
            @click="ask(c, 'disable')"
          >
            {{ c.entityKind === 'tag' ? '停用并合并' : '停用并迁移' }}
          </button>
          <button v-else class="mini-btn" @click="ask(c, 'enable')">重新启用</button>
        </div>

        <!-- 停用必须先选迁移方式 -->
        <div v-if="pending.id === c.id && pending.action === 'disable'" class="migration-picker">
          <strong class="auth-picker-label">既有内容的处理方式（必选）</strong>
          <div v-if="c.entityKind === 'category'" class="punish-grid">
            <button
              v-for="m in migrationOptions"
              :key="m.key"
              class="punish-item punish-pick"
              :class="{ active: migrationChoice === m.key }"
              @click="migrationChoice = m.key"
            >
              <strong>{{ m.label }}</strong>
              <small>{{ m.desc }}</small>
            </button>
          </div>
          <label v-if="c.entityKind === 'category' && migrationChoice === 'merge'" class="form-row mt-12">
            <span>目标分类</span>
            <select v-model="migrationTarget">
              <option value="">选择启用中的分类</option>
              <option
                v-for="target in configs.filter((x) => x.entityKind === 'category' && x.id !== c.id && x.state === 'active')"
                :key="target.id"
                :value="target.id"
              >{{ target.name }}</option>
            </select>
          </label>
          <label v-if="c.entityKind === 'tag'" class="form-row mt-12">
            <span>合并到</span>
            <select v-model="migrationTarget">
              <option value="">选择启用中的同类标签</option>
              <option
                v-for="target in configs.filter((x) => x.entityKind === 'tag' && x.kind === c.kind && x.id !== c.id && x.state === 'active')"
                :key="target.id"
                :value="target.id"
              >{{ target.name }}</option>
            </select>
          </label>
        </div>

        <AdminReasonForm
          :open="pending.id === c.id"
          :action="actionDef[pending.action]?.label || ''"
          :hint="actionDef[pending.action]?.hint || ''"
          :case-no="c.id"
          :danger="actionDef[pending.action]?.danger"
          :confirm-text="actionDef[pending.action]?.confirm || '确认'"
          @cancel="cancel"
          @confirm="confirm"
        />
      </div>
    </div>
  </AdminShell>
</template>
