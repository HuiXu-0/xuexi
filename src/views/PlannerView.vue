<script setup>
import { ref, computed, onMounted } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import AgentSlot from '../components/AgentSlot.vue'
import { plannerLevels, plannerHours, plannerDurations, plannerPrinciples } from '../data/pages.js'
import { demoStore } from '../stores/demo.js'
import { apiFetch } from '../services/api.js'
import { AGENT_KEYS, AGENT_STATUS, runAgent } from '../services/agentRuntime.js'
import { openCustomDetail } from '../composables/useModal.js'
import { showToast } from '../composables/useToast.js'

const goal = ref('')
const level = ref(plannerLevels[0])
const hours = ref(5)
const duration = ref(8)
const difficulty = ref('')

const skills = ref([])
const selectedSkillIds = ref([])
const savedPlans = ref([])
const activePlan = ref(null)
const skillNames = computed(() => new Map(skills.value.map((s) => [s.skill_id, s.name])))

const loading = ref(false)
const confirming = ref(false)
const updatingTaskId = ref('')
const output = ref(null)

const taskStatusMeta = {
  pending: { label: '未开始', tone: 'gray' },
  in_progress: { label: '进行中', tone: 'blue' },
  completed: { label: '已完成', tone: 'green' },
  blocked: { label: '受阻', tone: 'red' },
  skipped: { label: '已跳过', tone: 'gray' },
}

const stepCount = computed(() => Math.min(4, Math.max(2, Math.ceil(duration.value / 3))))

function toggleSkill(skillId) {
  const idx = selectedSkillIds.value.indexOf(skillId)
  if (idx >= 0) selectedSkillIds.value.splice(idx, 1)
  else selectedSkillIds.value.push(skillId)
}

async function loadPlannerData() {
  try {
    const [skillList, planRes] = await Promise.all([
      apiFetch('/api/learning/skills', { auth: false, timeout: 4000 }).catch(() => []),
      apiFetch('/api/learning/plans', { timeout: 4000 }).catch(() => ({ items: [] })),
    ])
    skills.value = Array.isArray(skillList) ? skillList : []
    savedPlans.value = planRes?.items || []
    activePlan.value =
      savedPlans.value.find((p) => p.status === 'active') || savedPlans.value[0] || null
  } catch (_) {}
}

onMounted(loadPlannerData)

function buildLocalFallbackDraft(g) {
  const phases = [
    {
      title: '目标拆解与基础盘点',
      objective: `确认“${g}”需要的基础知识和最终产出。当前基础：${level.value}。先列出已有能力与缺口。`,
    },
    {
      title: '学习核心知识',
      objective: `每周约 ${hours.value} 小时，按主题分段学习并整理笔记；每一阶段都记录来源与尚未解决的问题。`,
    },
    {
      title: '完成一个小型实践',
      objective: '选择规模可控的练习或原型，记录环境、实现步骤、结果和失败尝试，避免只看教程不动手。',
    },
    {
      title: '复盘并调整计划',
      objective: difficulty.value.trim()
        ? `用可观察的产出检查进度，优先针对困难（${difficulty.value.trim()}）调整后续任务。`
        : '用可观察的产出检查进度，再调整后续任务。若发现计划过重，可减少任务或延长周期。',
    },
  ]

  return {
    source: 'local',
    generatedBy: 'local_fallback',
    goal: g,
    goalId: '',
    hours: hours.value,
    duration: duration.value,
    warnings: ['后端服务当前不可用，已按本地规则生成示意草案（未保存）。'],
    validationErrors: [],
    draft: {
      assumptions: [
        {
          id: 'a_local',
          text: `后端未连接，暂按每周 ${hours.value} 小时、共 ${duration.value} 周做结构示意。`,
          editable: true,
        },
      ],
      stages: phases.slice(0, stepCount.value).map((p, i) => ({
        stage_id: `local_${i + 1}`,
        sequence: i + 1,
        title: p.title,
        objective: p.objective,
        tasks: [],
      })),
      coverage: { missing_resources: [] },
    },
  }
}

async function generate() {
  if (!demoStore.agentState.planner) {
    showToast('学习规划 Agent 当前在设置中处于停用状态。')
    return
  }
  const g = goal.value.trim()
  if (!g) {
    showToast('先填写学习目标。')
    return
  }

  loading.value = true
  try {
    const createdGoal = await apiFetch('/api/learning/goals', {
      method: 'POST',
      body: {
        title: g,
        goal_type: 'skill_learning',
        weekly_available_minutes: hours.value * 60,
        current_level: level.value,
        constraints: difficulty.value.trim() ? [difficulty.value.trim()] : [],
      },
    })

    const envelope = await runAgent(AGENT_KEYS.planner, {
      goal_id: createdGoal.id,
      required_skill_ids: [...selectedSkillIds.value],
      weekly_available_minutes: hours.value * 60,
    })

    if (envelope.status === AGENT_STATUS.SAFE_FALLBACK || envelope.data?.fallback) {
      output.value = buildLocalFallbackDraft(g)
      showToast('规划服务暂不可用，已切到本地示例草案。')
    } else {
      output.value = {
        source: 'remote',
        generatedBy: envelope.data?.generated_by || 'rules',
        goal: g,
        goalId: createdGoal.id,
        hours: hours.value,
        duration: duration.value,
        warnings: envelope.warnings || [],
        validationErrors: envelope.data?.validation_errors || [],
        draft: envelope.data?.draft || { stages: [], assumptions: [], coverage: {} },
      }
      showToast(
        output.value.generatedBy === 'llm'
          ? '已通过规划 Agent 生成草案，请确认后保存。'
          : '已按知识本体规则生成草案，请确认后保存。'
      )
    }
  } catch (err) {
    output.value = buildLocalFallbackDraft(g)
    showToast(err?.message || '后端不可达，已按本地示例生成草案。')
  } finally {
    loading.value = false
    requestAnimationFrame(() => {
      document.getElementById('planOutput')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }
}

async function confirmDraft() {
  if (!output.value || output.value.source !== 'remote' || !output.value.goalId) {
    showToast('本地示例草案不能保存到后端数据库。')
    return
  }
  confirming.value = true
  try {
    const res = await apiFetch('/api/learning/plans/confirm', {
      method: 'POST',
      body: {
        goal_id: output.value.goalId,
        draft: output.value.draft,
      },
    })
    showToast(`学习计划已确认保存（版本 v${res.version}）。`)
    output.value = null
    await loadPlannerData()
  } catch (err) {
    showToast(err?.message || '计划确认失败，请检查校验提示。')
  } finally {
    confirming.value = false
  }
}

async function changeTaskStatus(task, nextStatus) {
  if (!task?.task_id || updatingTaskId.value) return
  updatingTaskId.value = task.task_id
  try {
    const res = await apiFetch(`/api/learning/tasks/${encodeURIComponent(task.task_id)}/status`, {
      method: 'POST',
      body: { status: nextStatus },
    })
    task.status = res.status
    showToast(`任务状态已更新为「${taskStatusMeta[res.status]?.label || res.status}」。`)
  } catch (err) {
    showToast(err?.message || '状态更新失败（需按阶段顺序推进）。')
  } finally {
    updatingTaskId.value = ''
  }
}

async function openResourceRef(resourceId, ev) {
  try {
    const card = await apiFetch(`/api/resources/${encodeURIComponent(resourceId)}`)
    openCustomDetail(
      {
        title: card.title,
        subtitle: `关联站内资源 · ${card.resource_type}`,
        body: card.body || card.summary || '暂无正文摘要。',
        fields: [
          ['资源编号', card.resource_id],
          ['可见范围', card.visibility],
          ['使用许可', card.license_code || '未标注'],
          ['标签', (card.tags || []).join('、') || '无'],
        ],
        note: '该资源来自平台数据库真实条目，经权限校验后推荐给学习计划。',
      },
      ev
    )
  } catch (err) {
    showToast(err?.message || '无法加载该资源详情。')
  }
}

function reset() {
  output.value = null
  requestAnimationFrame(() => {
    document.getElementById('plannerForm')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  })
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">PERSONAL LEARNING PLANNER</div>
        <h1>个人学习规划</h1>
        <p>根据学习目标、当前基础、可投入时间和期望周期组织阶段计划，并关联平台中已有的真实资源。</p>
      </div>
      <div class="page-heading-actions">
        <span class="page-badge" :class="savedPlans.length || skills.length ? 'green' : 'amber'">
          {{ savedPlans.length || skills.length ? '已连接后端规划服务' : '后端未连接时自动切到本地示例' }}
        </span>
      </div>
    </div>

    <div class="page-layout-two">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>告诉我们你想达成什么</h2>
            <p>非必填信息可以跳过；信息不足时，规划会明确展示假设并等待你确认保存。</p>
          </div>
        </div>

        <form id="plannerForm" @submit.prevent="generate">
          <div class="form-row">
            <label for="planGoal">学习目标</label>
            <input
              id="planGoal"
              v-model="goal"
              placeholder="例如：从零开始掌握嵌入式开发"
              required
            />
          </div>

          <div v-if="skills.length" class="form-row">
            <label>目标能力项（可多选，留空则按目标自动匹配）</label>
            <div class="page-actions">
              <button
                v-for="sk in skills"
                :key="sk.skill_id"
                type="button"
                class="page-filter-btn"
                :class="{ active: selectedSkillIds.includes(sk.skill_id) }"
                @click="toggleSkill(sk.skill_id)"
              >
                {{ sk.name }}
              </button>
            </div>
          </div>

          <div class="form-grid-two">
            <div class="form-row">
              <label for="planLevel">当前基础</label>
              <select id="planLevel" v-model="level" class="page-select select-full">
                <option v-for="l in plannerLevels" :key="l">{{ l }}</option>
              </select>
            </div>
            <div class="form-row">
              <label for="planHours">每周可投入时间</label>
              <select id="planHours" v-model.number="hours" class="page-select select-full">
                <option v-for="h in plannerHours" :key="h.value" :value="h.value">{{ h.label }}</option>
              </select>
            </div>
          </div>
          <div class="form-row">
            <label for="planDuration">期望周期</label>
            <select id="planDuration" v-model.number="duration" class="page-select select-full">
              <option v-for="d in plannerDurations" :key="d.value" :value="d.value">{{ d.label }}</option>
            </select>
          </div>
          <div class="form-row">
            <label for="planDifficulty">当前困难（可选）</label>
            <textarea
              id="planDifficulty"
              v-model="difficulty"
              placeholder="例如：不知道先学什么、看完教程但不会动手…"
              class="textarea-lg"
            ></textarea>
          </div>
          <button class="solid-btn" type="submit" :disabled="loading">
            {{ loading ? '正在生成规划草案…' : '生成学习计划草案' }} <AppIcon name="i-arrow" />
          </button>
        </form>
      </div>

      <aside class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>规划原则</h2>
            <p>建议应当可执行，也应由你确认后才落库生效。</p>
          </div>
        </div>
        <div v-for="p in plannerPrinciples" :key="p.title" class="page-list-row">
          <span class="page-list-icon"><AppIcon :name="p.icon" /></span>
          <div class="page-list-content">
            <strong>{{ p.title }}</strong>
            <p>{{ p.desc }}</p>
          </div>
        </div>
        <div class="page-callout">
          <AppIcon name="i-info" />
          <div>草案经服务端 10 项确定性规则校验后展示，只关联真实可见站内资源；确认保存前不会写入你的正式计划。</div>
        </div>

        <AgentSlot agent-key="planner" class="mt-15" />
      </aside>
    </div>

    <!-- 待确认草案 -->
    <div v-if="output" id="planOutput" class="plan-output" aria-live="polite">
      <div class="page-section-head">
        <div>
          <h2>待确认的学习计划草案</h2>
          <p>目标：{{ output.goal }} · 周期：{{ output.duration }} 周 · 每周约 {{ output.hours }} 小时</p>
        </div>
        <span class="page-badge" :class="output.source === 'remote' ? 'green' : 'amber'">
          {{
            output.source === 'remote'
              ? output.generatedBy === 'llm'
                ? '模型规划 + 服务端校验'
                : '知识本体规则规划'
              : '本地示例草案'
          }}
        </span>
      </div>

      <div v-if="output.warnings?.length" class="page-callout">
        <AppIcon name="i-info" />
        <div>
          <div v-for="(w, i) in output.warnings" :key="i">{{ w }}</div>
        </div>
      </div>

      <div v-if="output.draft?.assumptions?.length" class="admin-item-meta mt-10">
        <span v-for="a in output.draft.assumptions" :key="a.id || a.text" class="admin-item-chip amber">
          假设：{{ a.text }}
        </span>
      </div>

      <div v-for="s in output.draft?.stages || []" :key="s.stage_id || s.sequence" class="plan-step">
        <span class="plan-step-no">{{ s.sequence }}</span>
        <div>
          <strong>阶段 {{ s.sequence }}：{{ s.title }}</strong>
          <p v-if="s.objective">{{ s.objective }}</p>
          <div v-for="t in s.tasks || []" :key="t.task_id" class="mt-10">
            <strong>{{ t.title }}</strong>
            <span class="admin-item-chip ml-8" v-if="t.estimated_minutes">约 {{ t.estimated_minutes }} 分钟</span>
            <p v-if="t.completion_criteria?.length" class="text-soft-12">
              完成标准：{{ t.completion_criteria.join('；') }}
            </p>
            <div v-if="t.resource_ids?.length" class="page-actions mt-6">
              <button
                v-for="rid in t.resource_ids"
                :key="rid"
                type="button"
                class="mini-btn"
                @click="openResourceRef(rid, $event)"
              >
                查看关联资源 ({{ rid }})
              </button>
            </div>
          </div>
        </div>
      </div>

      <div v-if="output.draft?.coverage?.missing_resources?.length" class="page-callout mt-12">
        <AppIcon name="i-info" />
        <div>
          <strong>平台资源缺口说明：</strong>
          {{ output.draft.coverage.missing_resources.map((m) => m.reason).join('；') }}
        </div>
      </div>

      <div class="page-actions mt-14">
        <button
          v-if="output.source === 'remote' && !output.validationErrors?.length"
          class="solid-btn"
          type="button"
          :disabled="confirming"
          @click="confirmDraft"
        >
          {{ confirming ? '正在保存…' : '确认并保存该计划' }} <AppIcon name="i-check" />
        </button>
        <button class="mini-btn" data-route="notes">浏览学习笔记</button>
        <button class="mini-btn" data-route="resources">浏览资源导航</button>
        <button class="mini-btn" @click="reset">重新规划</button>
      </div>
    </div>

    <!-- 已保存的学习计划（真实任务进度追踪） -->
    <div v-if="activePlan" class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>当前生效的学习计划（v{{ activePlan.version }}）</h2>
            <p>{{ activePlan.goal_title || '学习计划' }} · 状态：{{ activePlan.status }}</p>
          </div>
          <div v-if="savedPlans.length > 1" class="page-actions">
            <select
              class="page-select"
              :value="activePlan.plan_id"
              aria-label="切换已保存计划"
              @change="activePlan = savedPlans.find((p) => p.plan_id === $event.target.value) || activePlan"
            >
              <option v-for="p in savedPlans" :key="p.plan_id" :value="p.plan_id">
                {{ p.goal_title || p.plan_id }} (v{{ p.version }} · {{ p.status }})
              </option>
            </select>
          </div>
        </div>

        <div v-for="s in activePlan.stages || []" :key="s.stage_id" class="plan-step">
          <span class="plan-step-no">{{ s.sequence }}</span>
          <div style="flex: 1">
            <strong>阶段 {{ s.sequence }}：{{ s.title }}</strong>
            <p v-if="s.objective">{{ s.objective }}</p>

            <div v-for="t in s.tasks || []" :key="t.task_id" class="page-list-row mt-10">
              <div class="page-list-content">
                <strong>{{ t.title }}</strong>
                <div class="admin-item-meta">
                  <span class="admin-item-chip" :class="taskStatusMeta[t.status]?.tone">
                    {{ taskStatusMeta[t.status]?.label || t.status }}
                  </span>
                  <span v-if="t.estimated_minutes" class="admin-item-chip">
                    预计 {{ t.estimated_minutes }} 分钟
                  </span>
                  <span v-for="sid in t.skill_ids" :key="sid" class="admin-item-chip">
                    {{ skillNames.get(sid) || sid }}
                  </span>
                </div>
                <p v-if="t.completion_criteria?.length">
                  完成标准：{{ t.completion_criteria.join('；') }}
                </p>
                <div class="page-actions mt-9">
                  <button
                    v-if="t.status === 'pending' || t.status === 'blocked'"
                    class="mini-btn"
                    type="button"
                    :disabled="!!updatingTaskId"
                    @click="changeTaskStatus(t, 'in_progress')"
                  >
                    开始任务
                  </button>
                  <button
                    v-if="t.status === 'in_progress'"
                    class="mini-btn"
                    type="button"
                    :disabled="!!updatingTaskId"
                    @click="changeTaskStatus(t, 'completed')"
                  >
                    标记已完成
                  </button>
                  <button
                    v-if="t.status === 'pending'"
                    class="mini-btn"
                    type="button"
                    :disabled="!!updatingTaskId"
                    @click="changeTaskStatus(t, 'skipped')"
                  >
                    暂跳过
                  </button>
                  <button
                    v-for="rid in t.resource_ids || []"
                    :key="rid"
                    type="button"
                    class="mini-btn"
                    @click="openResourceRef(rid, $event)"
                  >
                    关联资源 ({{ rid }})
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
