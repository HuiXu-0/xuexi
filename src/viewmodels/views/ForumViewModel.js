/**
 * Forum 的 ViewModel —— View: src/views/ForumView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { onMounted, ref, computed, watch, watchEffect } from "vue"
import { forumGroupFilters, forumRules } from '../../models/data/pages.js'
import { showToast } from '../../composables/useToast.js'
import { openCustomDetail, openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { useApiList } from '../../composables/useApiList.js'
import { apiFetch } from '../../models/services/api.js'
import { forumBus } from '../../models/stores/forumBus.js'
import { registerCreateSchema } from '../../models/stores/createBus.js'
import { mapForumGroup, mapForumPost } from '../../models/services/resourceCard.js'

export function useForumViewModel() {

  const localMode = import.meta.env.DEV

  const groupFilter = ref('all')
  const groupQuery = ref('')
  const postQuery = ref('')

  /** 小组与帖子都从后端读 —— 论坛表早前有数据、种子也导入了，却没有任何读接口。 */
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

  onMounted(() => {
    loadGroups()
    loadPosts()
  })

  /**
   * 别的组件（创建小组、发帖、加入小组）改了数据 → 重新拉列表。
   *
   * 提交入口在全局的 `viewmodels/shared/createActions.js`，列表在这里 ——
   * 两边互相拿不到引用，所以用 `forumBus` 的版本号做信号。
   */
  watch(
    () => forumBus.dataVersion,
    () => {
      loadGroups()
      loadPosts()
    }
  )

  const allGroups = computed(() => backendGroups.value.map(mapForumGroup))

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

  const changing = ref(false)
  function showGroup(group, event) {
    openCustomDetail({
      title: group.title, subtitle: `${group.originLabel} · ${group.visibility}`,
      body: group.desc,
      fields: group.rules.map((rule, i) => [`组规 ${i + 1}`, rule]),
      note: group.notices.map(n => `${n.title}：${n.body}`).join('\n'),
    }, event)
  }
  async function changeMembership(group, leave = false) {
    if (changing.value || (leave && !window.confirm(`确定退出「${group.title}」吗？`))) return
    changing.value = true
    try {
      const path = `/api/forum/groups/${encodeURIComponent(group.groupId)}/members`
      const res = await apiFetch(leave ? `${path}/me` : path,
        leave ? { method: 'DELETE' } : { method: 'POST', body: { reason: '' } })
      showToast(res.message || (leave ? '已退出小组' : '已提交'))
    } catch (err) {
      showToast(err?.message || '操作未确认，请刷新后查看')
    } finally {
      await Promise.all([loadGroups(), loadPosts()])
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
   *
   * 早前这里写死了三个（嵌入式 / 编程基础 / 项目实践），于是新建的小组
   * 在表单里根本选不到。
   *
   * 注意：论坛页工具栏上的「发布讨论」按钮走的是 App.vue 的**全局委托**，
   * 不经过这里 —— 所以动态 schema 同时挂到 `forumBus.postSchema`，
   * 由全局委托取用（否则那条主路径还用着写死的选项）。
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

  /* 小组列表变化 → 更新动态 schema */
  watchEffect(() => {
    registerCreateSchema('post', buildPostSchema())
  })

  function openCreatePost(event) {
    openCreateForm('post', { post: buildPostSchema() }, event)
  }

  return {
    localMode,
    groupFilter,
    groupQuery,
    postQuery,
    groupListError,
    groupsLoading,
    loadGroups,
    postListError,
    postsLoading,
    loadPosts,
    visibleGroups,
    visiblePosts,
    changing,
    showGroup,
    changeMembership,
    resetGroupFilter,
    openCreatePost,
    forumGroupFilters,
    forumRules,
  }
}
