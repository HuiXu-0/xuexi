<script setup>
const localMode = import.meta.env.DEV
import { readResource, resourceRevision } from '../services/resourceActions.js'
import { onMounted, ref, computed, watch, watchEffect } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import { caseFilters } from '../data/pages.js'
import { openCreateForm } from '../composables/useModal.js'
import { createSchemas } from '../data/createSchemas.js'
import { showToast } from '../composables/useToast.js'
import {
  caseSections,
  sectionStates,
  recommendStates,
} from '../stores/caseAuth.js'
import { useApiList } from '../composables/useApiList.js'
import { apiFetch } from '../services/api.js'
import { registerCreateSchema } from '../stores/createBus.js'
import { authStore } from '../stores/auth.js'
import { mapResourceCard } from '../services/resourceCard.js'

/** 分项公开状态的可选项 */
const sectionOptions = [
  { value: 'show', label: '公开' },
  { value: 'hidden', label: '不公开' },
  { value: 'ask', label: '待确认' },
]

const category = ref('all')
const query = ref('')

const {
  items: backendItems,
  error: listError,
  loading: listLoading,
  load: loadList,
} = useApiList('/api/resources?resource_type=project_case&scope=published')

/**
 * 我收到的推荐申请（案例作者视角）。
 *
 * §6.3.3：「平台应保存学生对具体展示范围的确认记录。」——
 * 这些记录必须来自服务器，不能只活在某个人的浏览器内存里。
 */
const {
  items: authItems,
  error: authListError,
  load: loadAuths,
} = useApiList('/api/case-authorizations/mine', { fallback: [] })

onMounted(() => {
  loadList()
  loadAuths()
})

watch(resourceRevision, loadList)
const allCases = computed(() => backendItems.value.map(card => mapResourceCard(card, 'case')))

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return allCases.value.filter((c) => {
    const matchCat = category.value === 'all' || c.category === category.value
    const matchQuery = !q || `${c.title} ${c.desc} ${c.keywords}`.toLowerCase().includes(q)
    return matchCat && matchQuery
  })
})

/** 空状态操作：清掉筛选与关键词 */
function resetFilter() {
  category.value = 'all'
  query.value = ''
  showToast('已清除筛选条件，显示全部实践案例。')
}

/** 空状态操作：直接打开发布案例表单 */
function openCreateCase(event) {
  openCreateForm('case', createSchemas, event)
}

/**
 * 推荐表单的动态 schema ——「项目名称」改成**从已发布案例里选**。
 *
 * 早前是让用户手填项目名称和作者，于是：
 *   - 名字填错就找不到对应的案例
 *   - 作者名只是个文本，没有 student_id，授权记录挂不到人身上
 * 改成下拉选择后，提交的是真实的 case_id，
 * 授权记录能准确地落到案例作者名下。
 */
function buildRecommendSchema() {
  const base = createSchemas.recommendation
  const options = (allCases.value || [])
    .filter((c) => c.id)
    .map((c) => [c.id, c.title || c.name || c.id])
  return {
    ...base,
    fields: base.fields.map((f) => {
      if (f.name === 'title') {
        return { ...f, type: 'select', label: '选择项目案例', options, required: true }
      }
      if (f.name === 'author') {
        /* 作者由案例决定，不再手填 */
        return { ...f, type: 'hidden', required: false, default: '' }
      }
      return f
    }),
  }
}

watchEffect(() => {
  registerCreateSchema('recommendation', buildRecommendSchema())
})

/** 能不能发起推荐（教师 / 管理员） */
const canRecommend = computed(() => authStore.role === 'teacher' || authStore.role === 'admin')

/* ---------- 分项公开与推荐授权（设计书 §5.6.5 / §5.6.6） ---------- */

const selectedCaseId = ref('')

/** 后端授权记录：case_id → 记录 */
const authMap = computed(() => {
  const map = {}
  for (const a of authItems.value || []) {
    /*
     * 列表按 `updated_at desc` 排（最新的在前），所以**只填第一次遇到的**。
     *
     * 早前是无条件 `map[a.case_id] = a` —— 那会把 map 里留成**最旧**的那条：
     * 一个案例可能有多条记录（推荐过两次、被确认过），
     * 页面显示的状态于是比实际旧，点「接受」会拿到已处理的记录 → 409。
     */
    if (!map[a.case_id]) map[a.case_id] = a
  }
  return map
})

function authOf(caseId) {
  return authMap.value[caseId] || { state: 'none' }
}

const pendingCase = computed(() => authMap.value[selectedCaseId.value] || authItems.value[0] || null)
const pendingAuth = pendingCase
watch(authItems, () => {
  if (!authMap.value[selectedCaseId.value]) selectedCaseId.value = authItems.value[0]?.case_id || ''
})

/** 草稿：逐项公开状态 */
const draftSections = ref({})

/* 切换案例时载入该案例的当前授权状态作为草稿 */
watch(
  pendingCase,
  () => {
    if (pendingAuth.value) {
      draftSections.value = { ...pendingAuth.value.sections }
    }
  },
  { immediate: true }
)

/**
 * 接受推荐。
 *
 * **决定权在案例作者手里**（§6.3.3）—— 后端会校验调用者是不是作者本人，
 * 教师也代确认不了。
 */
async function onAcceptAuth() {
  if (!pendingCase.value) return
  const auth = pendingAuth.value
  if (!auth.id) {
    showToast('该案例没有待确认的推荐申请。')
    return
  }
  try {
    const res = await apiFetch(`/api/case-authorizations/${auth.id}/decide`, {
      method: 'POST',
      body: { decision: 'accepted', sections: draftSections.value },
    })
    loadAuths()
    showToast(res.message || '已接受推荐。')
  } catch (err) {
    showToast(`确认失败：${err?.message || '后端不可达'}`)
  }
}

/** 拒绝推荐申请 */
async function onRejectAuth() {
  if (!pendingCase.value) return
  const auth = pendingAuth.value
  if (!auth.id) {
    showToast('该案例没有待确认的推荐申请。')
    return
  }
  try {
    const res = await apiFetch(`/api/case-authorizations/${auth.id}/decide`, {
      method: 'POST',
      body: { decision: 'rejected', sections: draftSections.value },
    })
    loadAuths()
    showToast(res.message || '已拒绝本次推荐申请。')
  } catch (err) {
    showToast(`操作失败：${err?.message || '后端不可达'}`)
  }
}

/** 撤回尚未授权继续展示的内容（§5.6.6 第 7 步） */
async function onRevokeAuth() {
  if (!pendingCase.value) return
  const auth = pendingAuth.value
  if (!auth.id) {
    showToast('该案例没有可撤回的授权记录。')
    return
  }
  try {
    const res = await apiFetch(`/api/case-authorizations/${auth.id}/revoke`, {
      method: 'POST',
      body: { sections: ['detail', 'doc', 'code'] },
    })
    loadAuths()
    showToast(res.message || '已撤回未授权继续展示的内容。')
  } catch (err) {
    showToast(`撤回失败：${err?.message || '后端不可达'}`)
  }
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">PROJECTS &amp; PRACTICE</div>
        <h1>优秀案例</h1>
        <p>
          展示真实项目、竞赛成果和实践复盘，帮助其他学生理解从想法到实现的过程。教师推荐不自动等同于学生授权。
        </p>
      </div>
      <div v-if="localMode" class="page-heading-actions">
        <!--
          发起推荐（设计书 §6.3.1）。
          只有教师/管理员能发起 —— 后端也会再挡一次，
          但界面先挡，用户就不用白填一遍表单。
        -->
        <button v-if="canRecommend" class="outline-btn" data-create="recommendation">
          发起案例推荐
        </button>
        <button class="solid-btn" data-create="case">发布项目案例</button>
      </div>
    </div>

    <div class="page-callout">
      <AppIcon name="i-shield" />
      <div>作者可分别控制封面、演示视频、原理说明、附件、源码链接和成员信息的展示范围。</div>
    </div>

    <p v-if="listLoading" role="status">正在读取内容…</p>
    <div v-else-if="listError" class="page-callout" role="alert">
      读取失败：{{ listError }} <button class="mini-btn" @click="loadList">重试</button>
    </div>

    <div class="page-toolbar">
      <div class="page-toolbar-left">
        <button
          v-for="f in caseFilters"
          :key="f.value"
          class="page-filter-btn"
          :class="{ active: category === f.value }"
          @click="category = f.value"
        >
          {{ f.label }}
        </button>
      </div>
      <div class="page-toolbar-right">
        <input
          v-model="query"
          class="page-input"
          placeholder="搜索项目方向或实践经验…"
          aria-label="搜索优秀案例"
        />
      </div>
    </div>

    <div class="page-card-grid">
      <article v-for="c in visible" :key="c.id" class="page-content-card">
        <div class="page-card-meta">
          <span
            v-for="(b, i) in c.badges"
            :key="i"
            class="page-badge"
            :class="b[0] || ''"
          >{{ b[1] }}</span>
          <span class="demo-label">{{ c.demoLabel }}</span>
          <!-- 推荐授权状态（设计书 §5.6.6） -->
          <span
            v-if="authOf(c.id).state !== 'none'"
            class="page-badge"
            :class="recommendStates[authOf(c.id).state]?.tone"
          >
            {{ recommendStates[authOf(c.id).state]?.label }}
          </span>
        </div>
        <h3>{{ c.title }}</h3>
        <p>{{ c.desc }}</p>
        <div class="tag-row">
          <span v-for="t in c.tags" :key="t" class="tag">{{ t }}</span>
        </div>
        <div class="page-card-meta">
          <span v-for="m in c.metas" :key="m">{{ m }}</span>
        </div>
        <div class="page-card-footer">
          <button v-if="c.resourceId" class="open-card" @click="readResource(c.resourceId, $event)">查看案例</button>
          <button v-else class="mini-btn" :data-page-item="c.title">查看案例</button>
          <span class="page-badge" :class="c.footBadge[0]">{{ c.footBadge[1] }}</span>
        </div>

      </article>

      <EmptyState
        v-if="!listError && !listLoading && !visible.length"
        icon="i-spark"
        message="没有找到匹配的实践案例"
        hint="可尝试更短的关键词、切换到「全部」分类。"
        action-text="清除筛选条件"
        @action="resetFilter"
      >
        <button v-if="localMode" class="mini-btn" @click="openCreateCase">发布项目案例</button>
      </EmptyState>
    </div>

    <!-- 分项公开与授权确认（设计书 §5.6.5 / §5.6.6） -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>内容分项公开与推荐授权</h2>
            <p>
              作者可分别设置每类内容是否公开。教师推荐不等于自动授权 ——
              未获得完整展示许可时，文档、源码与联系方式不会默认公开。
            </p>
          </div>
          <span class="page-badge amber">演示流程</span>
        </div>

        <div class="auth-flow">
          <div class="auth-flow-step">
            <span class="auth-flow-no">1</span>
            <div>
              <strong>教师发起推荐</strong>
              <small>在教师工作台发起推荐申请</small>
            </div>
          </div>
          <div class="auth-flow-step">
            <span class="auth-flow-no">2</span>
            <div>
              <strong>作者逐项确认</strong>
              <small>查看拟展示内容并选择接受、拒绝或调整范围</small>
            </div>
          </div>
          <div class="auth-flow-step">
            <span class="auth-flow-no">3</span>
            <div>
              <strong>按批准范围发布</strong>
              <small>仅获授权的内容按范围展示，可随时撤回</small>
            </div>
          </div>
        </div>

        <p v-if="authListError" role="alert">授权读取失败：{{ authListError }} <button class="mini-btn" @click="loadAuths">重试</button></p>
        <p v-else-if="!authItems.length">暂无需要你确认的推荐。</p>
        <div v-else class="auth-picker">
          <label class="auth-picker-label" for="authCaseSelect">选择收到推荐的案例</label>
          <select id="authCaseSelect" v-model="selectedCaseId" class="page-select select-full">
            <option v-for="c in authMap" :key="c.id" :value="c.case_id">{{ c.case_title }}</option>
          </select>
        </div>
        <div v-if="pendingCase" class="auth-case">
          <div class="auth-case-head">
            <div>
              <strong>{{ pendingCase?.case_title }}</strong>
              <small>
                当前状态：{{ recommendStates[pendingAuth.state]?.label }} ·
                {{ recommendStates[pendingAuth.state]?.desc }}
              </small>
            </div>
            <span class="page-badge" :class="recommendStates[pendingAuth.state]?.tone">
              {{ recommendStates[pendingAuth.state]?.label }}
            </span>
          </div>

          <div class="auth-section-list">
            <div v-for="s in caseSections" :key="s.key" class="auth-section">
              <div class="auth-section-text">
                <strong>{{ s.label }}</strong>
                <small>{{ s.hint }}</small>
              </div>
              <div class="auth-section-opts" role="radiogroup" :aria-label="`${s.label}公开状态`">
                <button
                  v-for="opt in sectionOptions"
                  :key="opt.value"
                  class="auth-section-btn"
                  :class="{ active: draftSections[s.key] === opt.value }"
                  type="button"
                  role="radio"
                  :aria-checked="String(draftSections[s.key] === opt.value)"
                  @click="draftSections[s.key] = opt.value"
                >
                  {{ opt.label }}
                </button>
              </div>
            </div>
          </div>

          <div class="auth-case-actions">
            <button v-if="pendingAuth.state === 'pending'" class="solid-btn" @click="onAcceptAuth">确认推荐范围</button>
            <button v-if="pendingAuth.state === 'pending'" class="outline-btn" @click="onRejectAuth">拒绝本次推荐</button>
            <button v-if="['accepted', 'modified'].includes(pendingAuth.state)" class="outline-btn" @click="onRevokeAuth">撤回未授权内容</button>
          </div>
          <p class="auth-case-note">
            授权决定由平台记录，不会自动发布案例。
          </p>
        </div>
      </div>
    </div>

    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>教师推荐与作品授权</h2>
            <p>教师可发起推荐邀请，作者确认具体展示字段和可见范围后再发布。</p>
          </div>
          <span class="page-badge blue">授权优先</span>
        </div>
        <p class="text-soft-12">
          涉及共同作品时，应按平台规则确认相关贡献者的授权要求。作者可以选择只公开摘要和演示，不公开完整文档、源代码或尚未发表的细节。
        </p>
      </div>
    </div>
  </section>
</template>

