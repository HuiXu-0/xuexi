<script setup>
import AdminShell from '../../components/AdminShell.vue'
import AppIcon from '../../components/AppIcon.vue'
import AgentSlot from '../../components/AgentSlot.vue'
import AdminReasonForm from '../../components/AdminReasonForm.vue'
import { useAdminAgentsViewModel } from '../../viewmodels/views/admin/AdminAgentsViewModel.js'

const { localMode, configError, loadConfigs, recentRuns, runsError, runStats, agentNameLabels, formatRunTime, configs, pending, newThreshold, newScope, actionDef, ask, cancel, confirm, prompts, promptsLoading, promptsError, activePromptKey, draftPrompt, promptReason, promptSaving, promptVersions, versionsLoading, versionsError, expandedVersion, currentPrompt, promptDirty, loadPrompts, loadVersions, selectPrompt, savePrompt, rollbackPrompt, resetPrompt, toggleVersion } = useAdminAgentsViewModel()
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

    <!-- 提示词管理：三个 Agent 的系统提示词（版本化，保存/回滚/恢复默认） -->
    <section class="page-section mt-18" id="agentPrompts">
      <div class="page-section-head">
        <div>
          <h2>提示词管理</h2>
          <p>编辑三个 Agent 的系统提示词。每次保存都会生成新版本并立即生效，旧版本永久保留，可查看或回滚。</p>
        </div>
        <button class="mini-btn" :disabled="promptsLoading" @click="loadPrompts">刷新</button>
      </div>

      <p v-if="promptsError" role="alert">提示词读取失败：{{ promptsError }} <button class="mini-btn" @click="loadPrompts">重试</button></p>

      <template v-else>
        <div class="prompt-tabs" role="tablist" aria-label="选择要编辑的 Agent 提示词">
          <button
            v-for="p in prompts"
            :key="p.agent_key"
            type="button"
            role="tab"
            class="prompt-tab"
            :class="{ active: activePromptKey === p.agent_key }"
            :aria-selected="String(activePromptKey === p.agent_key)"
            @click="selectPrompt(p.agent_key)"
          >
            <strong>{{ p.short_name }}</strong>
            <span>{{ p.version_label }}</span>
          </button>
        </div>

        <div v-if="promptsLoading && !currentPrompt" class="page-callout">正在读取提示词…</div>

        <div v-if="currentPrompt" class="page-panel prompt-panel">
          <div class="prompt-head">
            <div>
              <h3>{{ currentPrompt.name }}</h3>
              <p>{{ currentPrompt.description }}</p>
            </div>
            <div class="admin-item-meta">
              <span class="admin-item-chip">当前版本 {{ currentPrompt.version_label }}</span>
              <span class="admin-item-chip">{{ draftPrompt.length }} / {{ currentPrompt.max_chars }} 字</span>
              <span class="admin-item-chip">{{ formatRunTime(currentPrompt.created_at) }}</span>
              <span class="admin-item-chip" :class="currentPrompt.is_default ? 'green' : 'amber'">
                {{ currentPrompt.is_default ? '内置默认' : '已自定义' }}
              </span>
            </div>
          </div>

          <p class="prompt-note">{{ currentPrompt.note }}</p>

          <label class="prompt-field-label" :for="'promptEditor-' + activePromptKey">系统提示词</label>
          <textarea
            :id="'promptEditor-' + activePromptKey"
            v-model="draftPrompt"
            class="prompt-editor"
            :maxlength="currentPrompt.max_chars"
            spellcheck="false"
          ></textarea>

          <div class="form-row mt-10">
            <label for="promptReason">修改理由（保存、回滚、恢复默认都必须填写，会写入审计记录）</label>
            <input
              id="promptReason"
              v-model="promptReason"
              maxlength="480"
              placeholder="例如：补充竞赛类查询的意图识别规则"
              class="page-select select-full"
            />
          </div>
          <div class="page-actions mt-10">
            <button
              class="solid-btn"
              type="button"
              :disabled="promptSaving || !promptDirty || !promptReason.trim()"
              @click="savePrompt"
            >
              {{ promptSaving ? '保存中…' : '保存并启用新版本' }}
            </button>
            <button
              class="outline-btn"
              type="button"
              :disabled="promptSaving || !promptReason.trim() || currentPrompt.is_default"
              @click="resetPrompt"
            >
              恢复内置默认
            </button>
          </div>
          <p class="auth-case-note">
            提示：只能修改系统提示词；用户消息拼接、JSON 输出结构与服务端校验不会随提示词改变，模型不能借此绕过权限或人工复核。
          </p>

          <div class="prompt-history">
            <h4>历史版本</h4>
            <p v-if="versionsLoading">正在加载版本历史…</p>
            <p v-else-if="versionsError" role="alert">
              {{ versionsError }}
              <button class="mini-btn" @click="loadVersions(activePromptKey)">重试</button>
            </p>
            <p v-else-if="!promptVersions.length" class="auth-case-note">还没有版本记录。</p>
            <div v-else class="prompt-version-list">
              <div v-for="v in promptVersions" :key="v.version" class="prompt-version">
                <div class="prompt-version-head">
                  <div class="prompt-version-title">
                    <strong>{{ v.version_label }}</strong>
                    <span v-if="v.is_active" class="page-badge green">当前启用</span>
                    <span v-if="v.is_default" class="page-badge gray">内置默认</span>
                  </div>
                  <div class="admin-item-meta">
                    <span class="admin-item-chip">{{ formatRunTime(v.created_at) }}</span>
                    <span class="admin-item-chip">{{ v.char_count }} 字</span>
                    <span v-if="v.created_by" class="admin-item-chip">{{ v.created_by }}</span>
                  </div>
                </div>
                <p class="prompt-version-reason">{{ v.change_reason || '—' }}</p>
                <div class="page-actions">
                  <button class="mini-btn" type="button" @click="toggleVersion(v.version)">
                    {{ expandedVersion === v.version ? '收起全文' : '查看全文' }}
                  </button>
                  <button
                    v-if="!v.is_active"
                    class="mini-btn"
                    type="button"
                    :disabled="promptSaving || !promptReason.trim()"
                    @click="rollbackPrompt(v.version)"
                  >
                    回滚到此版本
                  </button>
                </div>
                <pre v-if="expandedVersion === v.version" class="prompt-version-content">{{ v.system_prompt }}</pre>
              </div>
            </div>
          </div>
        </div>
      </template>
    </section>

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
