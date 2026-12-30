/**
 * Notes 的 ViewModel —— View: src/views/NotesView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { nextTick, onMounted, ref, computed, watch } from "vue"
import { useRoute, useRouter } from "vue-router"
import { useSavedResources } from '../../composables/useSavedResources.js'
import { noteFilters } from '../../models/data/pages.js'
import { showToast } from '../../composables/useToast.js'
import { openCreateForm } from '../../composables/useModal.js'
import { createSchemas } from '../../models/data/createSchemas.js'
import { useApiList } from '../../composables/useApiList.js'
import { mapResourceCard } from '../../models/services/resourceCard.js'
import { apiFetch } from '../../models/services/api.js'
import { authStore } from '../../models/stores/auth.js'
import { readResource } from '../shared/resourceActions.js'
import { resourceRevision, submitRevision } from '../../models/services/resourceActions.js'
import { clearNoteDraft, readNoteDraft, writeNoteDraft } from '../../models/services/formDrafts.js'
import { featureStore } from '../../models/stores/features.js'

export function useNotesViewModel() {
  const route = useRoute()
  const router = useRouter()
  const initialCategory =
    typeof route.query.category === 'string' && noteFilters.some((f) => f.value === route.query.category)
      ? route.query.category
      : 'all'
  const category = ref(initialCategory)
  const query = ref(typeof route.query.q === 'string' ? route.query.q : '')
  const { saved: savedNotes, ids: savedResourceIds, busy: savedBusy, ready: savedReady,
    error: savedError, refresh: loadSaved, toggle } = useSavedResources()
  const { items: myNotes, error: myNotesError, loading: mineLoading, total: mineTotal,
    load: loadMine, loadMore: moreMine, hasMore: hasMoreMine } = useApiList(
    '/api/resources?resource_type=platform_note&scope=mine', { limit: 10 }
  )
  const editError = ref('')
  let editOrigin
  const editingNote = ref(null)
  const savingNote = ref(false)
  const noteStatuses = {
    draft: '草稿', returned: '退回修改', hidden: '已下架', published: '已发布',
    pending: '审核中', review: '审核中', removed: '已拒绝', archived: '已归档',
  }

  /*
   * 公开笔记列表：服务端筛选（q / category / sort / limit / offset），
   * 不再只取前 24 条在浏览器里过滤 —— 目标排在第 25 条或独有词只在正文后半段也能找到。
   * 查询条件同步到路由（?q=&category=），刷新/后退/分享都能恢复。
   */
  const listLimit = 24
  const listItems = ref([])
  const listTotal = ref(0)
  const listOffset = ref(0)
  const listLoading = ref(false)
  const listError = ref('')
  let listRevision = 0
  const hasMore = computed(() => listOffset.value < listTotal.value)

  function listParams(append) {
    const params = new URLSearchParams()
    params.set('resource_type', 'platform_note')
    params.set('scope', 'published')
    const term = query.value.trim()
    if (term) params.set('q', term)
    if (category.value !== 'all') params.set('category', category.value)
    params.set('sort', term ? 'relevance' : 'updated')
    params.set('limit', String(listLimit))
    if (append) params.set('offset', String(listOffset.value))
    return params
  }

  async function fetchList(append = false) {
    const request = ++listRevision
    listLoading.value = true
    listError.value = ''
    try {
      const data = await apiFetch('/api/resources?' + listParams(append).toString())
      if (request !== listRevision) return
      const items = Array.isArray(data?.items) ? data.items : []
      if (append) {
        const seen = new Set(listItems.value.map((i) => i.resource_id))
        listItems.value = [...listItems.value, ...items.filter((i) => !seen.has(i.resource_id))]
      } else {
        listItems.value = items
      }
      listOffset.value = (append ? listOffset.value : 0) + items.length
      listTotal.value = Number.isFinite(data?.total) ? data.total : listOffset.value
    } catch (err) {
      if (request !== listRevision) return
      listError.value = err?.message || '笔记加载失败'
      if (!append) {
        listItems.value = []
        listOffset.value = 0
        listTotal.value = 0
      }
    } finally {
      if (request === listRevision) listLoading.value = false
    }
  }
  const loadList = () => fetchList(false)
  const loadMore = () => (listLoading.value || !hasMore.value ? Promise.resolve() : fetchList(true))

  function syncListQuery() {
    const next = { ...route.query }
    const term = query.value.trim()
    if (category.value !== 'all') next.category = category.value
    else delete next.category
    if (term) next.q = term
    else delete next.q
    if ((route.query.q || '') === (next.q || '') && (route.query.category || '') === (next.category || '')) return
    router.replace({ path: route.path, query: next, hash: route.hash })
  }

  let searchTimer = null
  watch([category, query], ([c, q], old) => {
    syncListQuery()
    const queryChanged = old && old[1] !== q
    if (searchTimer) clearTimeout(searchTimer)
    if (queryChanged) {
      searchTimer = setTimeout(() => { loadList() }, 250)
    } else {
      loadList()
    }
  })
  // 浏览器后退/前进或从别处带参进入：把路由查询还原成当前筛选
  watch(
    () => [route.query.q, route.query.category],
    ([rq, rc]) => {
      const nq = typeof rq === 'string' ? rq : ''
      const nc = typeof rc === 'string' && noteFilters.some((f) => f.value === rc) ? rc : 'all'
      if (nq === query.value.trim() && nc === category.value) return
      query.value = nq
      category.value = nc
    },
  )

  function refreshNotes() {
    return Promise.all([authStore.loggedIn && loadMine(), loadList(), loadSaved()])
  }
  function jumpToSection() {
    if (!route.hash || route.query.read) return
    // 旧锚点迁移（计划 §3.1）：#saved → 我的收藏，#mine → 我的作品（个人中心对应分区）；
    // #library 留在笔记库，迁移后不再由笔记页维护两套收藏/作品列表。
    if (route.hash === '#saved' || route.hash === '#mine') {
      router.replace({ path: '/profile', query: { tab: route.hash === '#saved' ? 'saved' : 'works' } })
      return
    }
    if (route.hash !== '#library') return
    const section = document.getElementById('library')
    section?.focus({ preventScroll: true })
    section?.scrollIntoView({ block: 'start' })
  }
  onMounted(async () => {
    await refreshNotes()
    await nextTick()
    jumpToSection()
  })
  watch(() => route.hash, jumpToSection, { flush: 'post' })
  watch(resourceRevision, refreshNotes)
  const allNotes = computed(() => listItems.value.map((card) => mapResourceCard(card, 'note')))
  // 服务端已完成可见范围、关键词与分类过滤；这里只做展示映射
  const visible = computed(() => allNotes.value)

  function editNote(note, event) {
    editOrigin = event.currentTarget
    editError.value = ''
    nextTick(() => document.getElementById('editNoteTitle')?.focus())
    const base = {
      resourceId: note.resource_id,
      title: note.title || '',
      summary: note.summary || '',
      body: note.body || '',
      visibility: note.visibility || 'campus',
      license_code: note.license_code || 'all_rights_reserved',
      source_note: note.source_note || '',
      category: note.category || '',
      cover_title: note.cover_title || '',
      cover_template: note.cover_template || '',
      cover_url: note.cover_url || '',
      version: note.version,
    }
    // 仅恢复当前账号对同一资源的未保存修改（会话过期/意外离开后仍可取回）
    const draft = readNoteDraft(authStore.userId, note.resource_id)
    if (draft) {
      const changed = ['title', 'summary', 'body', 'visibility', 'license_code', 'source_note', 'category', 'cover_title', 'cover_template', 'cover_url']
        .some((k) => typeof draft[k] === 'string' && draft[k] !== (base[k] || ''))
      if (changed) {
        for (const k of ['title', 'summary', 'body', 'visibility', 'license_code', 'source_note', 'category', 'cover_title', 'cover_template', 'cover_url']) {
          if (typeof draft[k] === 'string') base[k] = draft[k]
        }
        showToast('已恢复上次未保存的笔记草稿。')
      }
    }
    editingNote.value = base
  }
  watch(
    editingNote,
    (value) => {
      if (value && authStore.userId) writeNoteDraft(authStore.userId, value)
    },
    { deep: true },
  )

  function cancelEdit(keepDraft = false) {
    if (!keepDraft && editingNote.value && authStore.userId) {
      clearNoteDraft(authStore.userId, editingNote.value.resourceId)
    }
    editingNote.value = null
    editOrigin?.focus()
  }
  async function saveNote(draftOnly = false) {
    if (!editingNote.value || savingNote.value) return
    savingNote.value = true
    try {
      editError.value = ''
      const note = editingNote.value
      const updated = await apiFetch(`/api/resources/${encodeURIComponent(note.resourceId)}/note`, {
        method: 'PATCH',
        body: {
          title: note.title.trim(),
          summary: note.summary.trim(),
          body: note.body.trim(),
          visibility: note.visibility,
          license_code: note.license_code,
          source_note: note.source_note.trim() || null,
          cover_title: (note.cover_title || '').trim() || '',
          cover_template: note.cover_template || '',
          cover_url: note.cover_url || '',
          base_version: note.version,
        },
      })
      // 双版本：已发布过的笔记保存只写修订稿，读者仍看到已发布版本
      const message = draftOnly
        ? (updated?.has_unpublished_changes && updated?.published_version
            ? `已发布第 ${updated.published_version} 版，修订稿已保存，尚未送审。`
            : '草稿已保存，尚未送审。')
        : await submitRevision(updated)
      if (authStore.userId) clearNoteDraft(authStore.userId, note.resourceId)
      cancelEdit(true)
      await refreshNotes()
      showToast(message)
    } catch (error) {
      editError.value = `保存失败：${error.message}。输入已保留。`
      showToast(editError.value)
    } finally {
      savingNote.value = false
    }
  }

  async function retrySubmit(note) {
    if (savingNote.value) return
    savingNote.value = true
    try {
      const message = await submitRevision(note)
      await refreshNotes()
      showToast(message)
    } finally {
      savingNote.value = false
    }
  }

  async function withdrawNote(note) {
    try {
      await apiFetch(`/api/resources/${encodeURIComponent(note.resource_id)}/withdraw`, { method: 'POST' })
      await refreshNotes()
      showToast('笔记已下架。')
    } catch (error) {
      showToast(`笔记下架失败：${error.message || '请稍后重试'}`)
    }
  }

  /** 空状态操作：清掉筛选与关键词 */
  function resetFilter() {
    category.value = 'all'
    query.value = ''
    showToast('已清除筛选条件，显示全部学习笔记。')
  }

  /** 空状态操作：直接打开发布笔记表单 */
  function openCreateNote(event) {
    openCreateForm('note', createSchemas, event)
  }

  /** 长文编辑器（独立页面 /notes/new） */
  function openNewEditor() {
    router.push({ name: 'noteCreate' })
  }

  return {
    category,
    query,
    savedNotes,
    savedResourceIds,
    savedBusy,
    savedReady,
    savedError,
    loadSaved,
    toggle,
    myNotes,
    myNotesError,
    mineLoading,
    mineTotal,
    loadMine,
    moreMine,
    hasMoreMine,
    editError,
    editingNote,
    savingNote,
    noteStatuses,
    listError,
    listLoading,
    loadList,
    hasMore,
    loadMore,
    visible,
    editNote,
    cancelEdit,
    saveNote,
    retrySubmit,
    withdrawNote,
    resetFilter,
    openCreateNote,
    openNewEditor,
    featureStore,
    noteFilters,
    authStore,
    readResource,
  }
}
