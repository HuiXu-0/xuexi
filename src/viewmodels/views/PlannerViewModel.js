/**
 * Planner 的 ViewModel —— View: src/views/PlannerView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, onMounted } from "vue"
import { plannerLevels, plannerHours, plannerDurations, plannerPrinciples } from '../../models/data/pages.js'
import { apiFetch } from '../../models/services/api.js'
import { AGENT_KEYS, AGENT_STATUS, runAgent } from '../../models/services/agentRuntime.js'
import { openCustomDetail } from '../../composables/useModal.js'
import { showToast } from '../../composables/useToast.js'

export function usePlannerViewModel() {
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

  const loadError = ref('')
  const readingPlans = ref(true)
  async function loadPlannerData() {
    readingPlans.value = true
    loadError.value = ''
    try {
      const [skillList, planRes] = await Promise.all([
        apiFetch('/api/learning/skills', { auth: false, timeout: 4000 }),
        apiFetch('/api/learning/plans', { timeout: 4000 }),
      ])
      skills.value = Array.isArray(skillList) ? skillList : []
      savedPlans.value = planRes?.items || []
      activePlan.value =
        savedPlans.value.find((p) => p.status === 'active') || savedPlans.value[0] || null
    } catch (error) {
      loadError.value = error?.message || '规划数据读取失败'
    } finally {
      readingPlans.value = false
    }
  }

  onMounted(loadPlannerData)

  async function generate() {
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
        output.value = null
        showToast('规划服务暂不可用，未生成草案。已有计划不受影响。')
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
      output.value = null
      showToast(err?.message || '未能生成草案，请稍后重试。')
    } finally {
      loading.value = false
      requestAnimationFrame(() => {
        document.getElementById('planOutput')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      })
    }
  }

  async function confirmDraft() {
    if (!output.value || output.value.source !== 'remote' || !output.value.goalId) {
      showToast('请先生成有效草案。')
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

  return {
    goal,
    level,
    hours,
    duration,
    difficulty,
    skills,
    selectedSkillIds,
    savedPlans,
    activePlan,
    skillNames,
    loading,
    confirming,
    updatingTaskId,
    output,
    taskStatusMeta,
    toggleSkill,
    loadError,
    readingPlans,
    loadPlannerData,
    generate,
    confirmDraft,
    changeTaskStatus,
    openResourceRef,
    reset,
    plannerLevels,
    plannerHours,
    plannerDurations,
    plannerPrinciples,
  }
}
