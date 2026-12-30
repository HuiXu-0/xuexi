/**
 * GlobalSearchPanel 的 ViewModel —— View: src/components/GlobalSearchPanel.vue
 *
 * 统一搜索面板：顶部搜索按钮或 Ctrl/Cmd+K 打开；输入中只预览，
 * 提交后才把 `search=1&q=&type=&page=1` 写进当前路由。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSearch, runSearch, clearSearch } from '../../composables/useSearch.js'
import {
  globalSearchPanel as panel,
  openGlobalSearch,
  closeGlobalSearch,
  submitGlobalSearch,
  SEARCH_TYPES,
  isModalOpen,
} from '../../composables/useGlobalSearch.js'
import { readResource } from '../shared/resourceActions.js'
import { showToast } from '../../composables/useToast.js'

export function useGlobalSearchPanelViewModel() {
  const route = useRoute()
  const router = useRouter()
  const search = useSearch()
  const inputRef = ref(null)
  let previousFocus = null
  let timer = null

  const types = SEARCH_TYPES
  const emptySuggestions = computed(() => search.suggestions || [])

  watch(
    () => panel.open,
    (open) => {
      if (open) {
        previousFocus = typeof document !== 'undefined' ? document.activeElement : null
        nextTick(() => inputRef.value?.focus())
      } else {
        if (timer) {
          clearTimeout(timer)
          timer = null
        }
        if (previousFocus && typeof previousFocus.focus === 'function') {
          try { previousFocus.focus() } catch (_) {}
        }
        previousFocus = null
        clearSearch()
      }
    },
  )

  function typePayload() {
    return panel.type && panel.type !== 'all' ? [panel.type] : []
  }

  // 输入中即时预览（不写路由）；组字期间不触发检索
  watch(
    () => [panel.q, panel.type],
    () => {
      if (!panel.open) return
      if (timer) clearTimeout(timer)
      const q = String(panel.q || '').trim()
      if (!q) {
        clearSearch()
        return
      }
      timer = setTimeout(() => {
        timer = null
        if (panel.composing) return
        runSearch(q, { types: typePayload() })
      }, 350)
    },
  )

  function open() {
    if (isModalOpen()) return
    openGlobalSearch()
  }

  function closePanel() {
    closeGlobalSearch()
  }

  function onCompositionStart() {
    panel.composing = true
  }

  function onCompositionEnd(event) {
    panel.composing = false
    if (event?.target) panel.q = event.target.value
  }

  function submit() {
    if (panel.composing) return
    const q = String(panel.q || '').trim()
    if (!q) {
      showToast('先输入关键词或描述你的学习目标。')
      nextTick(() => inputRef.value?.focus())
      return
    }
    submitGlobalSearch(router, route, { q, type: panel.type })
  }

  function chooseType(value) {
    panel.type = value
  }

  function deepSearch() {
    const q = String(panel.q || '').trim()
    if (!q || search.loading) return
    runSearch(q, { deep: true, types: typePayload() })
  }

  function applySuggestion(suggestionQuery) {
    const text = typeof suggestionQuery === 'string' ? suggestionQuery : suggestionQuery?.query || ''
    if (!text) return
    panel.q = text
    submit()
  }

  function openResult(result, event) {
    closePanel()
    if (!result?.resourceId) {
      router.push({ name: result.route })
      return
    }
    readResource(result.resourceId, event)
  }

  function onGlobalKeydown(event) {
    const key = String(event.key || '').toLowerCase()
    if ((event.ctrlKey || event.metaKey) && key === 'k') {
      if (event.isComposing || panel.composing) return
      event.preventDefault()
      if (panel.open) closePanel()
      else open()
      return
    }
    if (panel.open && key === 'escape' && !event.isComposing) {
      event.stopPropagation()
      closePanel()
    }
  }

  onMounted(() => document.addEventListener('keydown', onGlobalKeydown))
  onBeforeUnmount(() => {
    document.removeEventListener('keydown', onGlobalKeydown)
    if (timer) clearTimeout(timer)
  })

  return {
    panel,
    search,
    inputRef,
    types,
    emptySuggestions,
    open,
    closePanel,
    submit,
    chooseType,
    deepSearch,
    applySuggestion,
    openResult,
    onCompositionStart,
    onCompositionEnd,
  }
}
