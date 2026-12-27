<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AgentSlot from '../../components/AgentSlot.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminAgentsViewModel } from '../../viewmodels/views/admin/AdminAgentsViewModel.js'

const { localMode, configError, loadConfigs, recentRuns, runsError, runStats, agentNameLabels, formatRunTime, configs, pending, newThreshold, newScope, actionDef, ask, cancel, confirm } = useAdminAgentsViewModel()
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
