<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminConfigViewModel } from '../../viewmodels/views/admin/AdminConfigViewModel.js'

const { localMode, remoteConfig, loadError, loadConfig, configs, migrationOptions, stats, pending, migrationTarget, actionDef, ask, cancel, migrationChoice, confirm } = useAdminConfigViewModel()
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
