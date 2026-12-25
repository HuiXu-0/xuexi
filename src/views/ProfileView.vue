<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import { profileContentLinks } from '../data/pages.js'
import { feedbackLabel, roleMeta } from '../data/dict.js'
import { createSchemas } from '../data/createSchemas.js'
import { openCreateForm } from '../composables/useModal.js'
import { authStore, signOut, syncProfileName } from '../stores/auth.js'
import { showToast } from '../composables/useToast.js'
import { useApiList } from '../composables/useApiList.js'
import { feedbackBus } from '../stores/feedbackBus.js'
import { apiFetch } from '../services/api.js'

const route = useRoute()
const router = useRouter()

/**
 * 显示名称跟随登录态。
 * 此前这里是写死的「学生演示账号」，教师登录后个人中心仍显示学生名，
 * 与右上角的当前身份矛盾（设计书 §3.1 身份要前后一致）。
 * 未登录时回落到当前角色的默认演示名。
 */
const displayName = ref(authStore.displayName || `${roleMeta(authStore.role).label}账号`)
const direction = ref('')
const bio = ref('')
const profileVersion = ref(null)
const profileLoading = ref(false)
const profileSaving = ref(false)
const profileError = ref('')

/**
 * 我提交过的反馈与处理进度。
 *
 * 早前这个区块只有两个演示按钮 —— 点了什么都不会发生，
 * `agent_feedback` 表建了、管理端也在读它，却没有创建路径。
 */
const {
  items: myFeedbacks,
  error: feedbackError,
  load: loadFeedbacks,
} = useApiList('/api/feedback/mine', { fallback: [] })

const {
  items: myReports,
  error: reportError,
  load: loadReports,
} = useApiList('/api/reports/mine', { fallback: [] })

const {
  items: myAppeals,
  error: appealError,
  load: loadAppeals,
} = useApiList('/api/moderation/appeals/mine', { fallback: [] })

const {
  items: myModerationCases,
  error: moderationCaseError,
  load: loadModerationCases,
} = useApiList('/api/moderation/cases/mine', { fallback: [] })

function refreshProgress() {
  loadFeedbacks()
  loadReports()
  loadAppeals()
  loadModerationCases()
}

async function loadProfile() {
  if (!authStore.loggedIn) return
  profileLoading.value = true
  profileVersion.value = null
  profileError.value = ''
  try {
    const profile = await apiFetch('/api/learning/profile')
    displayName.value = profile.display_name || authStore.displayName
    direction.value = profile.basics?.direction || ''
    bio.value = profile.basics?.bio || ''
    profileVersion.value = profile.profile_version
    syncProfileName(profile)
  } catch (error) {
    profileError.value = error.message || '个人资料读取失败'
  } finally {
    profileLoading.value = false
  }
}

/* ── 隐私设置（V1.0 M16）────────────────────────────────────
 * 三个开关都有真实生效点：教师提醒 / 成员列表显示 / 案例推荐邀请。
 */
const privacy = ref({
  allow_teacher_remind: true,
  show_in_member_list: true,
  allow_case_recommend: true,
})
const privacySaving = ref(false)
const privacyError = ref('')

async function loadPrivacy() {
  if (!authStore.loggedIn) return
  privacyError.value = ''
  try {
    const data = await apiFetch('/api/account/privacy')
    privacy.value = {
      allow_teacher_remind: !!data?.allow_teacher_remind,
      show_in_member_list: !!data?.show_in_member_list,
      allow_case_recommend: !!data?.allow_case_recommend,
    }
  } catch (err) {
    privacyError.value = err?.message || '隐私设置读取失败'
  }
}

async function savePrivacy() {
  if (privacySaving.value) return
  privacySaving.value = true
  privacyError.value = ''
  try {
    const data = await apiFetch('/api/account/privacy', {
      method: 'PUT',
      body: { ...privacy.value },
    })
    privacy.value = {
      allow_teacher_remind: !!data?.allow_teacher_remind,
      show_in_member_list: !!data?.show_in_member_list,
      allow_case_recommend: !!data?.allow_case_recommend,
    }
    showToast('隐私设置已保存。')
  } catch (err) {
    privacyError.value = err?.message || '隐私设置保存失败'
    showToast(privacyError.value)
  } finally {
    privacySaving.value = false
  }
}

/* ── 教师资格确认（V1.0 M16）────────────────────────────────
 * 注册一律 student；教师身份由管理员核验后授予。
 */
const teacherConfirm = ref(null)
const isTeacherRole = ref(false)
const tcTeacherNo = ref('')
const tcDepartment = ref('')
const tcNote = ref('')
const tcBusy = ref(false)
const tcError = ref('')

async function loadTeacherConfirmation() {
  if (!authStore.loggedIn) return
  try {
    const data = await apiFetch('/api/account/teacher-confirmation/mine')
    teacherConfirm.value = data?.item || null
    isTeacherRole.value = !!data?.is_teacher
  } catch (_) {
    /* 读不到就不展示表单状态，不影响其他区块 */
  }
}

async function submitTeacherConfirmation() {
  tcError.value = ''
  if (!tcTeacherNo.value.trim()) {
    tcError.value = '请填写工号 / 教工编号。'
    return
  }
  tcBusy.value = true
  try {
    const data = await apiFetch('/api/account/teacher-confirmation', {
      method: 'POST',
      body: {
        teacher_no: tcTeacherNo.value.trim(),
        department: tcDepartment.value.trim(),
        note: tcNote.value.trim(),
      },
    })
    showToast(data?.message || '教师资格确认申请已提交。')
    tcTeacherNo.value = ''
    tcDepartment.value = ''
    tcNote.value = ''
    await loadTeacherConfirmation()
  } catch (err) {
    tcError.value = err?.message || '提交失败'
  } finally {
    tcBusy.value = false
  }
}

onMounted(() => {
  refreshProgress()
  loadProfile()
  loadPrivacy()
  loadTeacherConfirmation()
})
watch(() => feedbackBus.dataVersion, refreshProgress)

function appealCase(id, event) {
  const schema = createSchemas.moderationAppeal
  const fields = schema.fields.map((field) =>
    field.name === 'caseId' ? { ...field, value: id, readonly: true } : field
  )
  openCreateForm('moderationAppeal', { moderationAppeal: { ...schema, fields } }, event)
}

/** 反馈状态的中文标签 */
const feedbackStatusLabels = {
  new: '待分诊',
  triaged: '处理中',
  resolved: '已处理',
  rejected: '不采纳',
}

const caseStatusLabels = {
  created: '待审核', analyzing: '审核中', approved: '已通过', rejected: '未通过',
  pending_human_review: '待人工复核', returned_to_author: '退回修改',
  appealed: '申诉待复核', appeal_rejected: '申诉已驳回', closed: '已结案',
  transferred: '已转交', failed_safe: '暂缓发布',
}

const reportStatusLabels = {
  submitted: '待核实',
  reviewing: '核实中',
  resolved: '已处理',
  dismissed: '不成立',
  closed: '已结案',
}

const appealStatusLabels = {
  submitted: '待复核',
  appeal_accepted: '支持申诉',
  appeal_rejected: '驳回申诉',
}

const currentRole = computed(() => roleMeta(authStore.role))
const currentRoute = computed(() => route.name)

/** 标题用当前身份的显示名 */
const profileTitle = computed(() => authStore.displayName || `${currentRole.value.label}账号`)

/**
 * 当前身份可用的工作台。
 * 设计书 §4：教师端与管理员端不应出现在学生端的入口列表里。
 */
const availableRoles = computed(() => {
  if (authStore.role === 'admin') {
    return [
      { route: 'admin', icon: 'i-shield', title: '平台管理端', desc: '举报、反馈、规则与账号权限管理。' },
      { route: 'notes', icon: 'i-file', title: '内容浏览', desc: '查看与处理站内学习内容。' },
    ]
  }
  if (authStore.role === 'teacher') {
    return [
      { route: 'teacher', icon: 'i-book', title: '教师工作台', desc: '学习小组、案例推荐、被分配审核任务。' },
      { route: 'notes', icon: 'i-file', title: '我的笔记', desc: '发布与维护自己的学习内容。' },
      { route: 'planner', icon: 'i-target', title: '学习规划', desc: '按目标生成可修改的阶段计划。' },
    ]
  }
  return [
    { route: 'planner', icon: 'i-target', title: '学习规划', desc: '按目标生成可修改的阶段计划。' },
    { route: 'forum', icon: 'i-users', title: '我的小组', desc: '创建或加入的学习小组与讨论。' },
  ]
})

async function saveProfile() {
  if (profileSaving.value || !authStore.loggedIn || profileVersion.value === null) return
  profileSaving.value = true
  profileError.value = ''
  try {
    const profile = await apiFetch('/api/learning/profile', {
      method: 'PUT',
      body: {
        display_name: displayName.value.trim(),
        basics: { direction: direction.value.trim(), bio: bio.value.trim() },
        base_version: profileVersion.value,
      },
    })
    displayName.value = profile.display_name
    profileVersion.value = profile.profile_version
    syncProfileName(profile)
    profileError.value = ''
    showToast('个人资料已保存。')
  } catch (error) {
    if (error.status === 409) profileVersion.value = null
    profileError.value = error.message || '个人资料保存失败'
    showToast(profileError.value)
  } finally {
    profileSaving.value = false
  }
}

function onLogout() {
  signOut()
  showToast('已退出当前账号，回到登录界面。')
  router.push({ name: 'login' })
}
</script>

<template>
  <section class="subpage">
    <div class="page-heading">
      <div>
        <div class="page-kicker">YOUR LEARNING SPACE</div>
        <h1>个人中心</h1>
        <p>管理个人资料、内容、收藏、反馈和隐私设置。真实身份信息与公开展示资料应分开管理。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" data-modal="privacy">隐私说明</button>
        <button class="solid-btn" data-create="note">发布笔记</button>
      </div>
    </div>

    <div class="page-layout-two">
      <div>
        <div class="page-panel">
          <div class="stack-row">
            <div class="avatar avatar-lg">{{ currentRole.initial }}</div>
            <div>
              <h2 class="title-md">{{ profileTitle }}</h2>
              <div class="page-card-meta">
                <span class="page-badge" :class="authStore.loggedIn ? 'green' : 'amber'">
                  {{ authStore.loggedIn ? '已登录' : '未登录' }}
                </span>
                <span>专业与年级待完善</span>
              </div>
            </div>
          </div>

          <div class="form-grid-two mt-18">
            <div class="form-row">
              <label for="profileDisplayName">显示名称</label>
              <input id="profileDisplayName" v-model="displayName" />
            </div>
            <div class="form-row">
              <label for="profileDirection">学习方向</label>
              <input id="profileDirection" v-model="direction" placeholder="例如：人工智能 / 嵌入式" />
            </div>
          </div>
          <div class="form-row">
            <label for="profileBio">个人简介</label>
            <textarea
              id="profileBio"
              v-model="bio"
              placeholder="介绍你的学习兴趣（可选）"
              class="textarea-md"
            ></textarea>
          </div>
          <div class="page-actions">
            <button class="solid-btn" :disabled="!authStore.loggedIn || profileVersion === null || profileLoading || profileSaving" @click="saveProfile">
              {{ profileSaving ? '正在保存…' : '保存资料' }}
            </button>
            <button v-if="profileError" class="mini-btn" @click="loadProfile">重新读取服务器资料</button>
            <button class="outline-btn" data-modal="privacy">隐私与公开设置说明</button>
          </div>
          <p v-if="profileError" class="auth-case-note mt-12">{{ profileError }}</p>
          <p v-else-if="!authStore.loggedIn" class="auth-case-note mt-12">登录后可保存个人资料。</p>
        </div>

        <!-- 隐私设置（V1.0 M16）：每个开关都有真实生效点 -->
        <div class="page-section">
          <div class="page-section-head">
            <div>
              <h2>隐私设置</h2>
              <p>关掉后对应操作会被服务端拒绝或隐藏，不只是界面上不显示。</p>
            </div>
          </div>
          <div class="page-actions">
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.allow_teacher_remind" /> 允许教师提醒我确认展示范围
            </label>
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.show_in_member_list" /> 在小组「成员列表」显示我的名称
            </label>
            <label class="auth-check">
              <input type="checkbox" v-model="privacy.allow_case_recommend" /> 接受教师推荐我的案例
            </label>
          </div>
          <div class="page-actions mt-12">
            <button
              class="solid-btn"
              :disabled="!authStore.loggedIn || privacySaving"
              @click="savePrivacy"
            >
              {{ privacySaving ? '正在保存…' : '保存隐私设置' }}
            </button>
          </div>
          <p v-if="privacyError" class="auth-case-note mt-12">{{ privacyError }}</p>
        </div>

        <!-- 教师资格确认（V1.0 M16）：注册一律学生，教师由管理员核验授予 -->
        <div class="page-section">
          <div class="page-section-head">
            <div>
              <h2>教师资格确认</h2>
              <p>教师身份由管理员核验后授予；通过后重新登录即可使用教师端。</p>
            </div>
          </div>

          <p v-if="isTeacherRole" class="auth-case-note">当前账号已是教师身份。</p>
          <p v-else-if="teacherConfirm && teacherConfirm.status === 'pending'" class="auth-case-note">
            已提交教师资格确认申请（工号 {{ teacherConfirm.teacher_no }}），等待管理员核验。
          </p>
          <template v-else>
            <p v-if="teacherConfirm && teacherConfirm.status === 'rejected'" class="auth-case-note">
              上次申请未通过：{{ teacherConfirm.review_note || '未说明原因' }}。可修改后重新提交。
            </p>
            <div class="form-grid-two">
              <div class="form-row">
                <label for="tcTeacherNo">工号 / 教工编号</label>
                <input id="tcTeacherNo" v-model="tcTeacherNo" />
              </div>
              <div class="form-row">
                <label for="tcDepartment">院系 / 部门</label>
                <input id="tcDepartment" v-model="tcDepartment" />
              </div>
            </div>
            <div class="form-row">
              <label for="tcNote">补充说明（可选）</label>
              <textarea id="tcNote" v-model="tcNote" class="textarea-md"></textarea>
            </div>
            <div class="page-actions">
              <button
                class="solid-btn"
                :disabled="!authStore.loggedIn || tcBusy"
                @click="submitTeacherConfirmation"
              >
                {{ tcBusy ? '提交中…' : '提交教师资格确认申请' }}
              </button>
            </div>
            <p v-if="tcError" class="auth-case-note mt-12">{{ tcError }}</p>
          </template>
        </div>

        <div class="page-section">
          <div class="page-section-head">
            <div>
              <h2>我的内容与活动</h2>
              <p>当前为原型状态，真实账号内容需要后端数据接入。</p>
            </div>
          </div>
          <div class="page-card-grid">
            <button v-for="item in profileContentLinks" :key="item.route" class="role-card" :data-route="item.route">
              <AppIcon :name="item.icon" />
              <strong>{{ item.title }}</strong>
              <span>{{ item.desc }}</span>
            </button>
          </div>
        </div>

        <div class="page-section">
          <div class="page-section-head">
            <div>
              <h2>我的反馈与申诉</h2>
              <p>查看反馈、举报和审核记录。处理说明仅向相关用户展示。</p>
            </div>
            <button class="mini-btn" @click="refreshProgress">刷新进度</button>
          </div>
          <div class="page-actions">
            <button class="outline-btn" data-create="feedbackBug">提交 Bug 反馈</button>
            <button class="outline-btn" data-create="feedbackContent">反馈平台内容</button>
            <button class="outline-btn" data-create="feedbackSuggest">提出功能建议</button>
            <button class="outline-btn" data-create="reportContent">举报平台内容</button>
            <button class="outline-btn" data-create="moderationAppeal">提交审核申诉</button>
          </div>

          <p v-if="feedbackError" class="auth-case-note mt-12">
            反馈读取失败：{{ feedbackError }}
          </p>
          <p v-else-if="!myFeedbacks.length" class="auth-case-note mt-12">
            还没有提交过反馈。反馈会进入管理员的分诊队列，处理结论会回到这里。
          </p>
          <div v-else class="page-list mt-12">
            <div v-for="f in myFeedbacks" :key="f.feedback_id" class="page-list-row">
              <div class="page-list-content">
                <strong>{{ feedbackLabel(f) }}</strong>
                <p>{{ f.reason_text }}</p>
                <div class="admin-item-meta">
                  <span class="admin-item-chip">编号：{{ f.feedback_id }}</span>
                  <span v-if="f.target_id && f.target_id !== '-'" class="admin-item-chip">
                    目标 {{ f.target_id }}
                  </span>
                </div>
                <p v-if="f.resolution_note" class="auth-case-note">
                  {{ f.status === 'triaged' ? '处理进展' : '处理结论' }}：{{ f.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="f.status === 'resolved' ? 'green' : 'amber'">
                {{ feedbackStatusLabels[f.status] || f.status }}
              </span>
            </div>
          </div>
          <p v-if="reportError" class="auth-case-note mt-12">
            举报进度读取失败：{{ reportError }}
          </p>
          <div v-else-if="myReports.length" class="page-list mt-12">
            <div v-for="r in myReports" :key="r.report_id" class="page-list-row">
              <div class="page-list-content">
                <strong>举报{{ r.target_type === 'forum_post' ? '论坛帖子' : '学习资源' }} · {{ r.target_id }}</strong>
                <small>编号：{{ r.report_id }}</small>
                <p>{{ r.reason }}</p>
                <p v-if="r.resolution_note" class="auth-case-note">
                  处理结论：{{ r.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="['resolved', 'closed'].includes(r.status) ? 'green' : 'amber'">
                {{ reportStatusLabels[r.status] || r.status }}
              </span>
            </div>
          </div>
          <p v-if="appealError" class="auth-case-note mt-12">
            申诉进度读取失败：{{ appealError }}
          </p>
          <p v-if="moderationCaseError" class="auth-case-note mt-12">
            审核案件读取失败：{{ moderationCaseError }}
          </p>
          <div v-if="!moderationCaseError && myModerationCases.length" class="page-list mt-12">
            <div v-for="c in myModerationCases" :key="c.case_id" class="page-list-row">
              <div class="page-list-content">
                <strong>审核案件 {{ c.case_id }}</strong>
                <p>内容 {{ c.content_id }} · {{ caseStatusLabels[c.status] || c.status }}</p>
                <p v-if="c.reason">审核说明：{{ c.reason }}</p>
              </div>
              <button v-if="['rejected', 'returned_to_author'].includes(c.status)"
                      class="mini-btn" @click="appealCase(c.case_id, $event)">对此申诉</button>
            </div>
          </div>
          <div v-if="!appealError && myAppeals.length" class="page-list mt-12">
            <div v-for="a in myAppeals" :key="a.appeal_id" class="page-list-row">
              <div class="page-list-content">
                <strong>审核申诉 · 案件 {{ a.case_id }}</strong>
                <small>编号：{{ a.appeal_id }}</small>
                <p>{{ a.reason }}</p>
                <p v-if="a.resolution_note" class="auth-case-note">
                  复核结论：{{ a.resolution_note }}
                </p>
              </div>
              <span class="page-badge" :class="a.status === 'appeal_accepted' ? 'green' : 'amber'">
                {{ appealStatusLabels[a.status] || a.status }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <aside class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>当前身份与权限</h2>
            <p>身份在登录界面选定，此处显示当前身份可用的工作台。</p>
          </div>
        </div>
        <div class="identity-card">
          <span class="identity-icon"><AppIcon :name="currentRole.icon" /></span>
          <div>
            <strong>{{ currentRole.label }}</strong>
            <small>{{ authStore.displayName }}</small>
            <span class="identity-badge">{{ currentRole.badge }}</span>
          </div>
        </div>
        <p class="text-soft-12 mt-12">{{ currentRole.desc }}</p>

        <div class="page-section-head mt-15">
          <div>
            <h2>可用工作台</h2>
            <p>不同身份可见的工作台不同。</p>
          </div>
        </div>
        <div class="role-switch-grid">
          <button
            v-for="role in availableRoles"
            :key="role.route"
            class="role-card"
            :class="{ 'is-current': role.route === currentRoute }"
            :data-route="role.route"
          >
            <AppIcon :name="role.icon" />
            <strong>{{ role.title }}</strong>
            <span>{{ role.desc }}</span>
          </button>
        </div>

        <div class="page-callout mt-12">
          <AppIcon name="i-info" />
          <div>操作权限由平台根据当前账号和授权范围确定。更换账号请先退出登录。</div>
        </div>

        <button class="outline-btn w-full justify-center mt-12" @click="onLogout">
          退出登录 <AppIcon name="i-arrow" />
        </button>
      </aside>
    </div>
  </section>
</template>
