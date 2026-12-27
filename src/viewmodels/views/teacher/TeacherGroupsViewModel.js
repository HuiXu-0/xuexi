/**
 * TeacherGroups 的 ViewModel —— View: src/views/teacher/TeacherGroupsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, nextTick, onMounted, ref, watch } from "vue"
import { useRouter } from "vue-router"
import { groupChannelTypes } from '../../../models/data/teacher.js'
import { forumBus } from '../../../models/stores/forumBus.js'
import { channelTypes, joinModes } from '../../../models/data/dict.js'
import { showToast } from '../../../composables/useToast.js'
import { useApiList } from '../../../composables/useApiList.js'
import { apiFetch } from '../../../models/services/api.js'

export function useTeacherGroupsViewModel() {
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

  return {
    router,
    groupsApi,
    groups,
    activeId,
    active,
    onlyActive,
    visibleGroups,
    requests,
    requestsError,
    noticesError,
    ruleError,
    publishing,
    savingRules,
    publishError,
    pinnedList,
    groupsError,
    editing,
    savingInfo,
    infoError,
    loadRequests,
    loadPinnedNotices,
    channels,
    ruleDraft,
    saveRules,
    noticeTitle,
    noticeBody,
    publishPinned,
    onToggleChannel,
    onArchive,
    enterGroup,
    onEditGroup,
    saveInfo,
    onHandleRequest,
    joinModes,
  }
}
