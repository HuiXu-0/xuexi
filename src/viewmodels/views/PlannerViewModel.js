/**
 * Planner 的 ViewModel —— View: src/views/PlannerView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { ref, computed, onMounted } from "vue"
import { useRoute } from "vue-router"
import { plannerLevels, plannerHours, plannerDurations, plannerPrinciples } from '../../models/data/pages.js'
import { apiFetch } from '../../models/services/api.js'
import { featureStore } from '../../models/stores/features.js'
import { openCustomDetail } from '../../composables/useModal.js'
import { showToast } from '../../composables/useToast.js'

export function usePlannerViewModel() {
  const route = useRoute()
  // 从已有资料带入目标：/planner?goal=…&material=res_xxx（空白表单仍可用）
  const goal = ref(typeof route.query.goal === 'string' ? route.query.goal : '')
  const level = ref(plannerLevels[0])
  const hours = ref(5)
  const duration = ref(8)
  const difficulty = ref('')
  const materialRefs = ref(
    typeof route.query.material === 'string'
      ? route.query.material.split(',').map((s) => s.trim()).filter(Boolean)
      : []
  )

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

  function goalPayload() {
    return {
      title: goal.value.trim(),
      goal_type: 'skill_learning',
      duration_weeks: Number(duration.value) || 8,
      weekly_available_minutes: Math.round(Number(hours.value) * 60),
      required_skill_ids: [...selectedSkillIds.value],
      material_refs: [...materialRefs.value],
      current_level: level.value,
      constraints: difficulty.value.trim() ? [difficulty.value.trim()] : [],
    }
  }

  async function generate() {
    const g = goal.value.trim()
    if (!g) {
      showToast('先填写学习目标。')
      return
    }
    if (!featureStore.planner_generation) {
      showToast('学习规划生成功能当前未开启，已有计划仍可查看。')
      return
    }
    if (![4, 8, 12].includes(Number(duration.value))) {
      showToast('周数只能选择 4、8 或 12 周。')
      return
    }
    if (!(Number(hours.value) * 60 >= 30)) {
      showToast('每周可投入时间至少 30 分钟。')
      return
    }

    loading.value = true
    try {
      // 试算：只返回草案与预算校验，不提前创建正式目标
      const trial = await apiFetch('/api/learning/plans/trial', {
        method: 'POST',
        body: goalPayload(),
      })
      output.value = {
        source: 'remote',
        generatedBy: trial.generated_by || 'rules',
        goal: g,
        goalId: null,
        hours: Number(hours.value),
        duration: Number(duration.value),
        warnings: trial.warnings || [],
        validationErrors: trial.validation_errors || [],
        needsSkillSelection: !!trial.needs_skill_selection,
        budget: trial.budget || null,
        draft: trial.draft || { stages: [], assumptions: [], coverage: {} },
        // 本次确认的请求标识：重试沿用同一个，服务端按它去重只落一份计划
        requestId: (globalThis.crypto?.randomUUID?.() || `req_${Date.now()}_${Math.random().toString(16).slice(2)}`),
      }
      if (trial.needs_skill_selection) {
        showToast('未匹配到明确方向，请先在上方选择要学习的能力项，再重新生成。')
      } else if (trial.validation_errors?.length) {
        showToast('草案未通过校验，请根据提示调整周数或时间后重试。')
      } else {
        showToast('已生成试算草案，确认保存前不会创建正式计划。')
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
    if (!output.value || output.value.source !== 'remote') {
      showToast('请先生成有效草案。')
      return
    }
    if (output.value.needsSkillSelection) {
      showToast('请先选择要学习的能力项并重新生成草案。')
      return
    }
    if (output.value.validationErrors?.length) {
      showToast('草案还有校验问题，请先调整再确认。')
      return
    }
    confirming.value = true
    try {
      // 确认：目标 + 计划 + 阶段 + 任务同一事务创建；同一 requestId 重试只落一份
      const res = await apiFetch('/api/learning/plans/confirm', {
        method: 'POST',
        body: {
          goal: goalPayload(),
          draft: output.value.draft,
          request_id: output.value.requestId,
        },
      })
      showToast(`学习计划已确认保存（版本 v${res.version}）。`)
      output.value = null
      await loadPlannerData()
    } catch (err) {
      const detail = err?.detail?.validation_errors || err?.validation_errors
      if (Array.isArray(detail) && detail.length) {
        output.value.validationErrors = detail
        showToast(`确认未通过校验：${detail[0]}`)
      } else {
        showToast(err?.message || '计划确认失败，请稍后重试（重试不会重复创建）。')
      }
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
            ['作者', card.author_name || '作者未公开'],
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

  function removeMaterialRef(id) {
    materialRefs.value = materialRefs.value.filter((r) => r !== id)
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
    materialRefs,
    removeMaterialRef,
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
