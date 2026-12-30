/**
 * Forum 的 ViewModel —— View: src/views/ForumView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 *
 * 批次 2（同学协作）：
 *   - 默认「我的小组」，按 已加入 / 申请中 / 我管理 独立查询（/api/forum/groups/mine），
 *     不受发现列表人数排名影响；
 *   - 另有「发现小组」保留原筛选与搜索；
 *   - 点小组进入站内小组空间（?group=，公告加 &notice=）：公告、组规、本人关系与操作；
 *   - 本组负责人（含学生组长）可在组内查看并处理加入申请、暂停接收申请、移交负责人；
 *     普通成员看不到审批操作。教师端工作台与这里共用同一审批规则。
 */
import { computed, nextTick, onMounted, ref, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { featureStore } from '../../models/stores/features.js'
import { forumGroupFilters, forumRules } from '../../models/data/pages.js'
import { showToast } from '../../composables/useToast.js'
import { openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { useApiList } from '../../composables/useApiList.js'
import { apiFetch } from '../../models/services/api.js'
import { forumBus } from '../../models/stores/forumBus.js'
import { registerCreateSchema } from '../../models/stores/createBus.js'
import { mapForumGroup, mapForumPost } from '../../models/services/resourceCard.js'

export function useForumViewModel() {
  const route = useRoute()
  const router = useRouter()

  const localMode = computed(() => featureStore.forum_posting)
  // 讨论写入（发帖/回复/解决标记）需环境开放 + 分项开关同时打开
  const discussionEnabled = computed(() => featureStore.forum_posting && featureStore.forum_discussion)

  /** 我的小组 / 发现小组 两个视图 */
  const viewMode = ref('mine')
  const mineRelation = ref('joined')
  const mineRelations = [
    { value: 'joined', label: '已加入' },
    { value: 'pending', label: '申请中' },
    { value: 'managing', label: '我管理' },
  ]

  const groupFilter = ref('all')
  const groupQuery = ref('')
  const postQuery = ref('')

  /** 发现列表（按可见范围过滤，按人数排序，最多 100 条） */
  const {
    items: backendGroups,
    error: groupListError, loading: groupsLoading,
    load: loadGroups,
  } = useApiList('/api/forum/groups')

  const {
    items: backendPosts,
    error: postListError, loading: postsLoading,
    load: loadPosts,
  } = useApiList('/api/forum/posts')

  /** 我的小组：三种关系分别查询，互不依赖发现列表 */
  const myGroupSets = ref({ joined: [], pending: [], managing: [] })
  const myGroupsLoading = ref(false)
  const myGroupsError = ref('')

  async function loadMine() {
    myGroupsLoading.value = true
    myGroupsError.value = ''
    try {
      const relations = ['joined', 'pending', 'managing']
      const results = await Promise.all(
        relations.map((rel) =>
          apiFetch(`/api/forum/groups/mine?relation=${rel}&limit=50`)
        )
      )
      const next = { joined: [], pending: [], managing: [] }
      relations.forEach((rel, index) => {
        const items = Array.isArray(results[index]?.items) ? results[index].items : []
        next[rel] = items.map(mapForumGroup)
      })
      myGroupSets.value = next
    } catch (err) {
      myGroupsError.value = err?.message || '我的小组加载失败'
    } finally {
      myGroupsLoading.value = false
    }
  }

  const myGroups = computed(() => myGroupSets.value[mineRelation.value] || [])
  const myGroupCounts = computed(() => ({
    joined: myGroupSets.value.joined.length,
    pending: myGroupSets.value.pending.length,
    managing: myGroupSets.value.managing.length,
  }))

  const allGroups = computed(() => backendGroups.value.map(mapForumGroup))

  /** 组号 → 小组（优先用「我的小组」里的版本，带本人关系与管理信息） */
  const groupById = computed(() => {
    const map = new Map()
    const lists = [
      myGroupSets.value.managing,
      myGroupSets.value.joined,
      myGroupSets.value.pending,
      allGroups.value,
    ]
    for (const list of lists) {
      for (const g of list) {
        if (g.groupId && !map.has(g.groupId)) map.set(g.groupId, g)
      }
    }
    return map
  })

  const visibleGroups = computed(() => {
    const q = groupQuery.value.trim().toLowerCase()
    return allGroups.value.filter((g) => {
      const matchFilter = groupFilter.value === 'all' || g.origin === groupFilter.value
      const matchQuery = !q || `${g.title} ${g.desc} ${g.keywords}`.toLowerCase().includes(q)
      return matchFilter && matchQuery
    })
  })

  const allPosts = computed(() => backendPosts.value.map(mapForumPost))

  const visiblePosts = computed(() => {
    const q = postQuery.value.trim().toLowerCase()
    return allPosts.value.filter(
      (p) => !q || `${p.title} ${p.desc} ${p.group} ${p.kind} ${p.keywords}`.toLowerCase().includes(q)
    )
  })

  /* ---------- 小组空间（站内，不再只用弹窗） ---------- */
  const activeGroupId = ref('')
  const activeNoticeId = ref('')
  const activeNotices = ref([])
  const noticesLoading = ref(false)
  const noticesError = ref('')
  const activeRequests = ref([])
  const requestsError = ref('')
  const members = ref([])
  const transferTarget = ref('')
  const handlingId = ref('')
  const changing = ref(false)
  let openedQueryKey = ''

  const activeGroup = computed(() =>
    activeGroupId.value ? groupById.value.get(activeGroupId.value) || null : null
  )
  const isActiveOwner = computed(() => activeGroup.value?.myRole === 'owner')
  const transferCandidates = computed(() => {
    const g = activeGroup.value
    if (!g) return []
    return members.value.filter(
      (m) => m.user_id && m.user_id !== g.creatorId && m.role !== 'owner'
    )
  })

  /** 申请进度文案：不展示内部编号，只说明在等谁处理 */
  function pendingStatusLabel(group) {
    return group?.teacherCreated ? '等待负责教师处理' : '等待本组组长处理'
  }

  async function loadGroupSpace(group) {
    const gid = group.groupId
    noticesError.value = ''
    requestsError.value = ''
    activeNotices.value = []
    activeRequests.value = []
    members.value = []

    const canReadNotices = group.membership === 'joined' || group.canManage
    if (canReadNotices) {
      noticesLoading.value = true
      try {
        const data = await apiFetch(`/api/forum/groups/${encodeURIComponent(gid)}/notices`)
        if (activeGroupId.value === gid) {
          activeNotices.value = Array.isArray(data?.items) ? data.items : []
        }
      } catch (err) {
        if (activeGroupId.value === gid) {
          noticesError.value = err?.message || '公告读取失败'
        }
      } finally {
        if (activeGroupId.value === gid) noticesLoading.value = false
      }
    }

    if (group.canManage) {
      try {
        const [reqData, memData] = await Promise.all([
          apiFetch(`/api/forum/groups/${encodeURIComponent(gid)}/requests`),
          apiFetch(`/api/forum/groups/${encodeURIComponent(gid)}/members`),
        ])
        if (activeGroupId.value === gid) {
          activeRequests.value = Array.isArray(reqData?.items) ? reqData.items : []
          members.value = Array.isArray(memData?.items) ? memData.items : []
        }
      } catch (err) {
        if (activeGroupId.value === gid) {
          requestsError.value = err?.message || '申请列表读取失败'
        }
      }
    }
  }

  function scrollToSpace() {
    nextTick(() => {
      const el = typeof document !== 'undefined' ? document.getElementById('groupSpace') : null
      el?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
    })
  }

  /**
   * 进入某个小组：写入 ?group= 由路由查询统一驱动状态；
   * 这样通知里的 /forum?group=组号&notice=公告号 与点击进入走同一条路径。
   */
  function selectGroup(group) {
    if (!group?.groupId) return
    if (route.query.group === group.groupId) return
    const query = { ...route.query, group: group.groupId }
    delete query.notice
    router.replace({ name: 'forum', query })
  }

  function closeGroupSpace() {
    const query = { ...route.query }
    delete query.group
    delete query.notice
    router.replace({ name: 'forum', query })
  }

  /** 按 ?group= / ?notice= 打开小组空间（含通知直达公告） */
  async function openFromQuery() {
    const groupId = typeof route.query.group === 'string' ? route.query.group.trim() : ''
    const noticeId = typeof route.query.notice === 'string' ? route.query.notice.trim() : ''
    if (!groupId) {
      openedQueryKey = ''
      activeGroupId.value = ''
      activeNoticeId.value = ''
      activeNotices.value = []
      activeRequests.value = []
      members.value = []
      noticesError.value = ''
      requestsError.value = ''
      return
    }
    const key = `${groupId}:${noticeId}`
    if (openedQueryKey === key) return
    const group = groupById.value.get(groupId)
    if (!group) {
      showToast('该小组暂不可查看')
      return
    }
    openedQueryKey = key
    activeGroupId.value = groupId
    activeNoticeId.value = noticeId
    await loadGroupSpace(group)
    if (noticeId) {
      const readable = group.membership === 'joined' || group.canManage
      if (!readable || !activeNotices.value.some((n) => n.id === noticeId)) {
        showToast('这条公告现已不可查看')
        activeNoticeId.value = ''
      }
    }
    scrollToSpace()
  }

  onMounted(async () => {
    await Promise.all([loadGroups(), loadPosts(), loadMine()])
    openFromQuery()
  })
  watch(
    () => [route.query.group, route.query.notice],
    () => { openFromQuery() },
  )

  /**
   * 别的组件（创建小组、发帖）改了数据 → 重新拉列表。
   * 提交入口在全局的 `viewmodels/shared/createActions.js`，两边用 forumBus 版本号做信号。
   */
  watch(
    () => forumBus.dataVersion,
    () => { refreshAll() }
  )

  async function refreshAll() {
    await Promise.all([loadGroups(), loadMine(), loadPosts()])
    const g = activeGroup.value
    if (g) await loadGroupSpace(g)
  }

  async function changeMembership(group, leave = false) {
    if (changing.value || (leave && !window.confirm(`确定退出「${group.title}」吗？`))) return
    changing.value = true
    try {
      const path = `/api/forum/groups/${encodeURIComponent(group.groupId)}/members`
      const res = await apiFetch(
        leave ? `${path}/me` : path,
        leave ? { method: 'DELETE' } : { method: 'POST', body: { reason: '' } }
      )
      showToast(res.message || (leave ? '已退出小组' : '已提交'))
      await refreshAll()
    } catch (err) {
      showToast(err?.message || '操作未确认，请刷新后查看')
      await refreshAll()
    } finally {
      changing.value = false
    }
  }

  /** 本组负责人处理加入申请（学生组长与教师工作台同一规则） */
  async function handleRequest(req, approved) {
    const group = activeGroup.value
    if (!group || handlingId.value) return
    handlingId.value = req.id
    try {
      const data = await apiFetch(
        `/api/forum/groups/${encodeURIComponent(group.groupId)}/requests/${encodeURIComponent(req.id)}/handle`,
        { method: 'POST', body: { approved, reason: '' } }
      )
      showToast(data.message || (approved ? '已批准加入申请。' : '已拒绝该申请。'))
    } catch (err) {
      showToast(err?.message || '处理失败，申请未被修改')
    } finally {
      handlingId.value = ''
      await refreshAll()
    }
  }

  async function togglePause(group) {
    if (!group || changing.value) return
    changing.value = true
    try {
      const data = await apiFetch(
        `/api/forum/groups/${encodeURIComponent(group.groupId)}/applications-pause`,
        { method: 'POST', body: { paused: !group.applicationsPaused } }
      )
      showToast(data.message || '已更新申请设置。')
      await refreshAll()
    } catch (err) {
      showToast(err?.message || '操作失败，请稍后重试')
    } finally {
      changing.value = false
    }
  }

  async function transferOwner(group) {
    if (!group || !transferTarget.value || changing.value) return
    changing.value = true
    try {
      const data = await apiFetch(
        `/api/forum/groups/${encodeURIComponent(group.groupId)}/transfer`,
        { method: 'POST', body: { user_id: transferTarget.value } }
      )
      transferTarget.value = ''
      showToast(data.message || '已移交负责人。')
      await refreshAll()
    } catch (err) {
      showToast(err?.message || '移交失败，请稍后重试')
    } finally {
      changing.value = false
    }
  }

  /** 空状态的操作：清掉筛选与关键词，回到完整列表 */
  function resetGroupFilter() {
    groupFilter.value = 'all'
    groupQuery.value = ''
    showToast('已清除筛选条件，显示全部学习小组。')
  }

  /**
   * 发帖表单的动态 schema ——「所属小组」的选项来自后端的真实小组列表。
   * 论坛页工具栏上的「发布讨论」走 App.vue 的全局委托，所以 schema 挂到 createBus。
   */
  function buildPostSchema() {
    const base = createSchemas.post
    const options = [
      ['', '不指定小组（站内讨论）'],
      ...allGroups.value.filter((g) => g.groupId).map((g) => [g.groupId, g.title]),
    ]
    return {
      ...base,
      fields: base.fields.map((f) => (f.name === 'group' ? { ...f, options } : f)),
    }
  }

  watchEffect(() => {
    registerCreateSchema('post', buildPostSchema())
  })

  function openCreatePost(event) {
    openCreateForm('post', { post: buildPostSchema() }, event)
  }

  /* ── 帖子详情 / 回复 / 解决标记（批次 5） ── */
  const activePost = ref(null)
  const postDetailLoading = ref(false)
  const postDetailError = ref('')
  const replyBody = ref('')
  const replying = ref(false)
  const resolving = ref(false)

  async function loadPostDetail(postId, { silent = false } = {}) {
    if (!postId) return
    if (!silent) postDetailError.value = ''
    postDetailLoading.value = true
    try {
      activePost.value = await apiFetch(`/api/forum/posts/${encodeURIComponent(postId)}`)
    } catch (err) {
      activePost.value = null
      postDetailError.value = [403, 404].includes(err?.status)
        ? '这条讨论当前不可查看（可能已撤回或你已不在该小组）。'
        : err?.message || '讨论读取失败'
    } finally {
      postDetailLoading.value = false
    }
  }

  function openPost(post) {
    const id = post?.postId || post?.post_id || post
    if (!id) return
    const query = { ...route.query, post: id }
    router.replace({ path: route.path, query })
    loadPostDetail(id)
  }

  function closePost() {
    activePost.value = null
    replyBody.value = ''
    postDetailError.value = ''
    const query = { ...route.query }
    delete query.post
    router.replace({ path: route.path, query })
  }

  async function submitReply() {
    if (!activePost.value?.post_id || replying.value) return
    const body = replyBody.value.trim()
    if (!body) {
      showToast('先写下回复内容。')
      return
    }
    replying.value = true
    try {
      await apiFetch(`/api/forum/posts/${encodeURIComponent(activePost.value.post_id)}/replies`, {
        method: 'POST',
        body: { body },
      })
      replyBody.value = ''
      await loadPostDetail(activePost.value.post_id, { silent: true })
      await loadPosts()
      showToast('回复已发布。')
    } catch (err) {
      showToast(err?.message || '回复失败（试点期间可能暂未开放写入）。')
    } finally {
      replying.value = false
    }
  }

  async function toggleResolved() {
    if (!activePost.value?.post_id || resolving.value) return
    resolving.value = true
    try {
      const next = !activePost.value.resolved
      await apiFetch(`/api/forum/posts/${encodeURIComponent(activePost.value.post_id)}/resolve`, {
        method: 'POST',
        body: { resolved: next },
      })
      await loadPostDetail(activePost.value.post_id, { silent: true })
      showToast(next ? '已标记为已解决。' : '已还原为未解决。')
    } catch (err) {
      showToast(err?.message || '操作失败')
    } finally {
      resolving.value = false
    }
  }

  watch(
    () => route.query.post,
    (postId) => {
      if (typeof postId === 'string' && postId) {
        if (activePost.value?.post_id !== postId) loadPostDetail(postId)
      } else if (activePost.value) {
        activePost.value = null
      }
    },
    { immediate: true },
  )

  return {
    localMode,
    discussionEnabled,
    activePost,
    postDetailLoading,
    postDetailError,
    replyBody,
    replying,
    resolving,
    openPost,
    closePost,
    submitReply,
    toggleResolved,
    viewMode,
    mineRelation,
    mineRelations,
    groupFilter,
    groupQuery,
    postQuery,
    myGroups,
    myGroupCounts,
    myGroupsLoading,
    myGroupsError,
    loadMine,
    groupListError,
    groupsLoading,
    loadGroups,
    postListError,
    postsLoading,
    loadPosts,
    visibleGroups,
    visiblePosts,
    activeGroup,
    activeNoticeId,
    activeNotices,
    noticesLoading,
    noticesError,
    activeRequests,
    requestsError,
    transferTarget,
    handlingId,
    isActiveOwner,
    transferCandidates,
    changing,
    pendingStatusLabel,
    selectGroup,
    closeGroupSpace,
    changeMembership,
    handleRequest,
    togglePause,
    transferOwner,
    resetGroupFilter,
    openCreatePost,
    forumGroupFilters,
    forumRules,
  }
}
