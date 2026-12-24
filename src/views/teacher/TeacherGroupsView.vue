<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import AppIcon from '../../components/AppIcon.vue'
import { useRouter } from 'vue-router'
import { groupChannelTypes } from '../../data/teacher.js'
import { forumBus } from '../../stores/forumBus.js'
import { channelTypes, joinModes } from '../../data/dict.js'
import { showToast } from '../../composables/useToast.js'
import { useApiList } from '../../composables/useApiList.js'
import { apiFetch } from '../../services/api.js'

const router = useRouter()
const groupsApi = useApiList('/api/teacher/groups')
const groups = groupsApi.items
const activeId = ref('')
const active = computed(
  () =>
    groups.value.find((g) => g.id === activeId.value) ||
    groups.value[0] || {
      id: '',
      title: '',
      desc: '',
      goal: '',
      icon: '',
      scope: '',
      joinMode: 'approve',
      tags: [],
      members: 0,
      pending: 0,
      channels: [],
      rules: [],
      status: 'active',
      updatedAt: '',
    }
)

/** 是否只看进行中的 */
const onlyActive = ref(false)
const visibleGroups = computed(() =>
  onlyActive.value ? groups.value.filter((g) => g.status === 'active') : groups.value
)

/* ---------- 加入申请（§6.2「管理成员加入申请」） ---------- */
const requests = ref([])
const requestsError = ref('')
const noticesError = ref('')
const ruleError = ref('')
const publishing = ref(false)
const savingRules = ref(false)
const publishError = ref('')

/** 加入申请：按当前选中的小组取（路径依赖 activeId，所以不用 useApiList） */
const pinnedList = ref([])
const groupsError = groupsApi.error
const editing = ref(null)
const savingInfo = ref(false)
const infoError = ref('')
let selection = 0
async function loadRequests() {
  const gid = active.value.id
  const revision = selection
  if (!gid || groupsError.value) { requests.value = []; return }
  try {
    const data = await apiFetch(`/api/teacher/groups/${encodeURIComponent(gid)}/requests`)
    if (revision !== selection) return
    requests.value = data.items || []
    requestsError.value = ''
  } catch (err) {
    if (revision !== selection) return
    requests.value = []
    requestsError.value = err?.message || '加入申请加载失败'
  }
}
async function loadPinnedNotices() {
  const gid = active.value.id
  const revision = selection
  if (!gid || groupsError.value) { pinnedList.value = []; return }
  try {
    const data = await apiFetch(`/api/forum/groups/${encodeURIComponent(gid)}/notices`)
    if (revision !== selection) return
    noticesError.value = ''
    pinnedList.value = data.items || []
  } catch (error) {
    if (revision !== selection) return
    pinnedList.value = []
    noticesError.value = error.message || '读取失败'
  }
}

onMounted(groupsApi.load)
watch(() => forumBus.dataVersion, groupsApi.load)

/* ---------- 频道结构（§5.2.3） ---------- */
const channels = computed(() =>
  groupChannelTypes.map((key) => {
    const def = channelTypes[key]
    const cur = active.value?.channels.find((c) => c.key === key)
    return {
      key,
      ...def,
      enabled: cur?.enabled ?? false,
      count: cur?.count ?? 0,
    }
  })
)

/* ---------- 小组规则维护（B 档） ---------- */
const ruleDraft = ref('')
watch(() => active.value.id, id => {
  selection++
  infoError.value = ruleError.value = publishError.value = noticesError.value = ''
  activeId.value = id
  if (editing.value?.id !== id) editing.value = null
  requests.value = []
  requestsError.value = ''
  pinnedList.value = []
  noticeTitle.value = ''
  noticeBody.value = ''
  ruleDraft.value = active.value.rules.join('\n')
  loadRequests()
  loadPinnedNotices()
})
async function saveRules() {
  if (savingRules.value) return
  const revision = selection
  ruleError.value = ''
  const text = ruleDraft.value.trim()
  if (!text) {
    ruleError.value = '规则内容不能为空。'
    document.getElementById('ruleInput')?.focus()
    return
  }
  savingRules.value = true
  const rules = text.split('\n').map((s) => s.trim()).filter(Boolean)
  try {
    await apiFetch(`/api/forum/groups/${encodeURIComponent(active.value.id)}`, {
      method: 'PATCH',
      body: { rules },
    })
    if (revision !== selection) return
    active.value.rules = rules
    showToast(`已保存 ${rules.length} 条小组规则。`)
  } catch (error) {
    if (revision !== selection) return
    ruleError.value = `规则保存失败：${error.message || '请稍后重试'}`
    showToast(ruleError.value)
  } finally {
    savingRules.value = false
  }
}

/* ---------- 置顶通知（A 档） ---------- */
const noticeTitle = ref('')
const noticeBody = ref('')
async function publishPinned() {
  if (publishing.value) return
  publishError.value = ''
  const revision = selection
  const t = noticeTitle.value.trim()
  if (!t) {
    publishError.value = '请先填写通知标题。'
    document.getElementById('pinnedTitle')?.focus()
    return
  }
  publishing.value = true
  try {
    await apiFetch(`/api/forum/groups/${encodeURIComponent(active.value.id)}/notices`, {
      method: 'POST',
      body: { title: t, body: noticeBody.value.trim() },
    })
    if (revision !== selection) return
    noticeTitle.value = ''
    noticeBody.value = ''
    await loadPinnedNotices()
    showToast('小组置顶通知已发布。')
  } catch (error) {
    if (revision !== selection) return
    publishError.value = `发布未确认：${error.message}。请先核对公告列表。`
  } finally {
    publishing.value = false
  }
}

async function onToggleChannel(key) {
  const next = active.value.channels.map((channel) =>
    channel.key === key ? { ...channel, enabled: !channel.enabled } : channel
  )
  if (!next.some(c => c.key === key)) next.push({ key, enabled: true })
  try {
    await apiFetch(`/api/forum/groups/${encodeURIComponent(active.value.id)}`, {
      method: 'PATCH',
      body: { channels: next },
    })
    await groupsApi.load()
    const cur = next.find((channel) => channel.key === key)
    showToast(`频道「${channelTypes[key].label}」已${cur?.enabled ? '启用' : '停用'}。`)
  } catch (error) {
    showToast(`频道设置失败：${error.message || '请稍后重试'}`)
  }
}

async function onArchive(group) {
  const next = group.status === 'active' ? 'archived' : 'active'
  try {
    await apiFetch(`/api/forum/groups/${encodeURIComponent(group.id)}`, {
      method: 'PATCH', body: { status: next },
    })
    await groupsApi.load()
    showToast(next === 'archived' ? '小组已归档，不再接受加入申请。' : '小组已恢复为进行中。')
  } catch (error) {
    showToast(`小组状态更新失败：${error.message || '请稍后重试'}`)
  }
}

function enterGroup(id) {
  activeId.value = id
  nextTick(() => document.getElementById('managedGroup')?.focus())
}
function onEditGroup(group) {
  infoError.value = ''
  activeId.value = group.id
  editing.value = { id: group.id, title: group.title, description: group.desc }
  nextTick(() => document.getElementById('groupName')?.focus())
}
async function saveInfo() {
  infoError.value = ''
  const draft = editing.value
  if (!draft?.title.trim()) return
  if (savingInfo.value) return
  savingInfo.value = true
  try {
    await apiFetch(`/api/forum/groups/${encodeURIComponent(draft.id)}`, {
      method: 'PATCH', body: { title: draft.title.trim(), description: draft.description.trim() },
    })
    if (editing.value === draft) editing.value = null
    await groupsApi.load()
    showToast('小组信息已保存。')
  } catch (err) {
    if (editing.value === draft) infoError.value = `保存失败：${err.message}`
  } finally {
    savingInfo.value = false
  }
}

async function onHandleRequest(req, approved) {
  try {
    const data = await apiFetch(`/api/teacher/groups/${req.groupId}/requests/${req.id}/handle`, {
      method: 'POST',
      body: { approved },
    })
    await Promise.all([groupsApi.load(), loadRequests()])
    showToast(data.message || (approved ? `已通过 ${req.applicant} 的加入申请。` : `已拒绝 ${req.applicant} 的加入申请。`))
  } catch (err) {
    showToast(`处理失败：${err?.message || '后端不可达，申请未被处理'}`)
  }
}

</script>

<template>
  <section class="subpage">

    <p v-if="groupsApi.loading.value" role="status">正在加载小组…</p>
    <div v-if="groupsError" class="page-callout" role="alert">
      读取失败：{{ groupsError }} <button class="mini-btn" @click="groupsApi.load">重试</button>
    </div>
    <div class="page-heading">
      <div>
        <div class="page-kicker">GROUP MANAGEMENT</div>
        <h1>学习小组管理</h1>
        <p>创建、修改和归档自己创建的学习小组，维护频道结构、规则与成员申请。</p>
      </div>
      <div class="page-heading-actions">
        <button class="outline-btn" @click="router.push({ name: 'teacher' })">返回工作台</button>
        <button class="solid-btn" data-create="teacherGroup">创建教师学习小组</button>
      </div>
    </div>

    <div class="page-section">
      <div class="page-section-head">
        <div>
          <h2>我创建的小组</h2>
          <p>共 {{ groups.length }} 个，含已归档。点击卡片切换下方管理对象。</p>
        </div>
        <label class="mini-check">
          <input v-model="onlyActive" type="checkbox" /> 只看进行中
        </label>
      </div>

      <p v-if="!groupsError && !groupsApi.loading.value && !visibleGroups.length" class="page-empty">{{ onlyActive ? '暂无进行中的小组。' : '还没有管理的小组，可创建一个学习小组。' }}</p>
      <div class="group-stack">
        <div
          v-for="g in visibleGroups"
          :key="g.id"
          class="group-card"
          :class="{ 'is-active': g.id === activeId }"
        >
          <button class="group-card-head" @click="activeId = g.id">
            <span class="page-list-icon"><AppIcon :name="g.icon" /></span>
            <span class="page-list-content">
              <strong>{{ g.title }}</strong>
              <p>{{ g.desc }}</p>
            </span>
            <span class="page-badge" :class="g.status === 'active' ? 'green' : 'gray'">
              {{ g.status === 'active' ? '进行中' : '已归档' }}
            </span>
          </button>

          <div class="admin-item-meta">
            <span class="admin-item-chip">成员 {{ g.members }} 人</span>
            <span class="admin-item-chip">{{ joinModes[g.joinMode]?.label }}</span>
            <span class="admin-item-chip">更新于 {{ g.updatedAt }}</span>
          </div>

          <div class="page-actions mt-12">
            <button class="mini-btn" @click="enterGroup(g.id)">进入管理</button>
            <button class="mini-btn" @click="onEditGroup(g)">编辑信息</button>
            <button class="mini-btn" @click="onArchive(g)">
              {{ g.status === 'active' ? '归档小组' : '恢复小组' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- 小组详情 -->
    <template v-if="active.id">
      <form v-if="editing && editing.id === active.id" class="page-panel stacked-editor" @submit.prevent="saveInfo">
        <label>名称<input id="groupName" :disabled="savingInfo" v-model="editing.title" class="page-input" required maxlength="255" /></label>
        <label>简介<textarea v-model="editing.description" :disabled="savingInfo" class="textarea-md" maxlength="4000" /></label>
        <p v-if="infoError" role="alert">{{ infoError }}</p>
        <button class="solid-btn" :disabled="savingInfo || !editing.title.trim()">{{ savingInfo ? '保存中…' : '保存信息' }}</button>
        <button class="mini-btn" type="button" @click="editing = null">取消</button>
      </form>
      <div class="page-section">
        <div class="page-panel">
          <div class="page-section-head">
            <div>
              <h2 id="managedGroup" tabindex="-1">{{ active.title }}</h2>
              <p>{{ active.scope }}</p>
            </div>
            <span class="page-badge" :class="active.status === 'active' ? 'green' : 'gray'">
              {{ active.status === 'active' ? '进行中' : '已归档' }}
            </span>
          </div>

          <div class="group-goal">
            <strong>学习目标</strong>
            {{ active.goal }}
          </div>

          <div class="tag-row mt-12">
            <span v-for="t in active.tags" :key="t" class="tag">{{ t }}</span>
          </div>

          <div class="admin-item-meta">
            <span class="admin-item-chip">{{ joinModes[active.joinMode]?.label }}</span>
            <span class="admin-item-chip">成员 {{ active.members }} 人</span>
            <span class="admin-item-chip">{{ active.channels.filter((c) => c.enabled).length }} 个频道</span>
          </div>
        </div>
      </div>

      <!-- 成员加入申请 -->
      <div class="page-section">
        <div class="page-panel">
          <div class="page-section-head">
            <div>
              <h2>成员加入申请</h2>
              <p>{{ joinModes[active.joinMode]?.desc }}</p>
            </div>
          </div>
          <div v-for="r in requests" :key="r.id" class="page-list-row">
            <span class="page-list-icon"><AppIcon name="i-users" /></span>
            <div class="page-list-content">
              <strong>{{ r.applicant }}</strong>
              <p>{{ r.reason }}</p>
              <small>申请于 {{ r.appliedAt }}</small>
            </div>
            <div v-if="r.status === 'pending'" class="page-actions">
              <button class="mini-btn" @click="onHandleRequest(r, true)">通过</button>
              <button class="mini-btn" @click="onHandleRequest(r, false)">拒绝</button>
            </div>
            <span v-else class="page-badge" :class="r.status === 'approved' ? 'green' : 'gray'">
              {{ r.status === 'approved' ? '已通过' : '已拒绝' }}
            </span>
          </div>
          <p v-if="requestsError" role="alert">{{ requestsError }} <button class="mini-btn" @click="loadRequests">重试</button></p>
          <div v-else-if="!requests.length" class="page-empty">该小组当前没有待处理的加入申请。</div>
        </div>
      </div>

    <!-- 频道结构（§5.2.3）：6 类频道在窄栏里 2 列排会挤成一团，单独占一整行放 3 列 -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>频道结构</h2>
            <p>
              按小组需要选择，不要求全部设置。当前小组：{{ active?.title || '未选择' }}
            </p>
          </div>
          <span class="page-badge green">
            已启用 {{ channels.filter((c) => c.enabled).length }} / {{ channels.length }}
          </span>
        </div>
        <div class="channel-grid">
          <button
            v-for="c in channels"
            :key="c.key"
            class="channel-toggle"
            :class="{ on: c.enabled }"
            @click="onToggleChannel(c.key)"
          >
            <span class="icon-wrap"><AppIcon :name="c.icon" /></span>
            <span>
              <strong>{{ c.label }}</strong>
              <small>{{ c.desc }}</small>
            </span>
            <span class="channel-flag">
              <span class="page-badge" :class="c.enabled ? 'green' : 'gray'">
                {{ c.enabled ? '已启用' : '未启用' }}
              </span>
            </span>
          </button>
        </div>
      </div>
    </div>

    <!--
      置顶通知与小组规则各占一整行。
      之前两者并排，每块只有容器宽度的一半 —— 同一页里
      「频道结构」是通栏、下面两个是半栏，看着就是「宽的宽窄的窄」。
      通栏后所有区块宽度一致，左���右边缘对齐到同一条基准线。
    -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>置顶通知</h2>
            <p>发布小组规则、活动安排与重要通知。</p>
          </div>
        </div>

        <div class="auth-field field-narrow">
          <label for="pinnedTitle">通知标题</label>
          <div class="auth-input-wrap">
            <AppIcon name="i-bellring" />
            <input id="pinnedTitle" :disabled="publishing" maxlength="255" v-model="noticeTitle" type="text" placeholder="例：本周五提交阶段报告" />
          </div>
        </div>
        <div class="form-row">
          <label for="pinnedBody">通知内容</label>
          <textarea id="pinnedBody" :disabled="publishing" maxlength="10000" v-model="noticeBody" class="textarea-md" placeholder="补充活动安排或说明（可选）" />
        </div>
        <p v-if="publishError" role="alert">{{ publishError }}</p>
        <button class="solid-btn" :disabled="publishing" @click="publishPinned">{{ publishing ? '发布中…' : '发布置顶通知' }}</button>
        <button v-if="publishError || noticesError" class="mini-btn" @click="loadPinnedNotices">刷新公告</button>
        <p v-if="noticesError" role="alert">公告读取失败：{{ noticesError }}</p>

        <div v-if="pinnedList.length" class="mt-12">
          <div v-for="n in pinnedList" :key="n.id" class="page-list-row">
            <span class="page-list-icon"><AppIcon name="i-bellring" /></span>
            <div class="page-list-content">
              <strong>{{ n.title }}</strong><p>{{ n.body }}</p>
              <small>置顶于 {{ (n.published_at || '').slice(0, 10) || '刚刚' }}</small>
            </div>
            <span class="page-badge amber">置顶</span>
          </div>
        </div>
      </div>
    </div>

    <!-- 小组规则维护（B 档） -->
    <div class="page-section">
      <div class="page-panel">
        <div class="page-section-head">
          <div>
            <h2>小组规则</h2>
    <p>每行一条，保存后即时生效。</p>
          </div>
        </div>
        <ul class="rule-list">
          <li v-for="(r, i) in active.rules" :key="i">{{ r }}</li>
        </ul>
        <div class="form-row mt-12">
          <label for="ruleInput">规则列表（每行一条）</label>
          <textarea id="ruleInput" :disabled="savingRules" v-model="ruleDraft" class="textarea-md" placeholder="例：提问时贴出复现步骤" />
        </div>
        <p v-if="ruleError" role="alert">{{ ruleError }}</p>
        <button class="outline-btn" :disabled="savingRules" @click="saveRules">{{ savingRules ? '保存中…' : '保存规则' }}</button>
      </div>
    </div>

    </template>
  </section>
</template>
