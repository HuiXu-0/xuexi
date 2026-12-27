/**
 * AdminModels 的 ViewModel —— View: src/views/admin/AdminModelsView.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed, onMounted, reactive, ref } from "vue"
import { apiFetch, pingBackend } from '../../../models/services/api.js'
import { showToast } from '../../../composables/useToast.js'

export function useAdminModelsViewModel() {
  /**
   * 模型服务管理（管理端第 10 个模块）。
   *
   * 界面上是四张卡片：内置 / DeepSeek / MiniMax / 自定义。
   * 管理员可以切换平台当前生效的模型服务、填写密钥、测试连通性。
   *
   * ## 三条硬约束
   *
   * 1. **密钥只写不读**：后端加密存库，接口只回掩码（`sk-cz…xsm0`）。
   *    编辑时留空表示「不修改现有密钥」，不会把明文带回来。
   * 2. **切换是高影响操作**：会立刻改变审核/搜索/规划三个 Agent 的行为，
   *    所以必须填理由，并写入审计日志。
   * 3. **协议是一等属性**：DeepSeek/MiniMax 是 OpenAI 兼容（/v1/chat/completions），
   *    内置服务是 Anthropic 兼容（/v1/messages）。同一地址协议不同则请求体完全不同，
   *    所以卡片上要能选协议，不能只有「地址 + 密钥」。
   */

  /** 四张卡片的固定结构（自定义卡片的地址与密钥由管理员填） */
  const CARD_DEFS = [
    {
      code: 'builtin',
      name: '内置服务',
      icon: 'i-spark',
      desc: '平台自带的模型服务，由平台方承担调用成本。切换到它不需要自备密钥。',
      protocol: 'anthropic',
      editable: true,
    },
    {
      code: 'deepseek',
      name: 'DeepSeek',
      icon: 'i-search',
      desc: 'DeepSeek 官方服务，OpenAI 兼容协议。使用需自行填写 API Key。',
      protocol: 'openai',
      editable: true,
    },
    {
      code: 'minimax',
      name: 'MiniMax',
      icon: 'i-file',
      desc: 'MiniMax 官方服务，OpenAI 兼容协议。使用需自行填写 API Key。',
      protocol: 'openai',
      editable: true,
    },
    {
      code: 'custom',
      name: '自定义服务',
      icon: 'i-grid',
      desc: '自建服务或第三方代理。需填写 API 地址、API Key、模型名与协议类型。',
      protocol: 'openai',
      editable: true,
    },
  ]

  const providers = ref([])
  const activeId = ref('')
  const loading = ref(false)
  const loadError = ref('')
  const backend = reactive({ ok: false, message: '未检测' })

  /** 自定义表单 */
  const form = reactive({
    open: false,
    code: 'custom',
    name: '自定义服务',
    protocol: 'openai',
    base_url: '',
    api_key: '',
    default_model: '',
    reason: '',
  })

  /** 正在填写理由的动作：{ type, code } */
  const pending = ref({ type: '', code: '' })

  const PROVIDER_PROTOCOL_LABEL = {
    anthropic: 'Anthropic 兼容（/v1/messages）',
    openai: 'OpenAI 兼容（/v1/chat/completions）',
  }

  /** 把后端返回的 provider 列表拼上卡片定义 */
  const cards = computed(() =>
    CARD_DEFS.map((def) => {
      const p = providers.value.find((x) => x.code === def.code)
      return {
        ...def,
        provider: p || null,
        id: p?.id || '',
        protocol: p?.protocol || def.protocol,
        baseUrl: p?.base_url || '',
        model: p?.default_model || '',
        masked: p?.api_key_masked || '',
        hasKey: !!p?.has_api_key,
        enabled: p?.enabled ?? true,
        isActive: p?.id ? p.id === activeId.value : false,
        exists: !!p,
      }
    })
  )

  async function load() {
    loading.value = true
    loadError.value = ''
    const ping = await pingBackend()
    backend.ok = ping.ok
    backend.message = ping.ok
      ? `后端已连接${ping.llm_enabled ? '' : '（未启用模型服务）'}`
      : ping.message
    if (!ping.ok) {
      loadError.value = ping.message
      loading.value = false
      return
    }
    try {
      const data = await apiFetch('/api/admin/llm-providers')
      providers.value = data.items || []
      activeId.value = data.active_id || ''
    } catch (err) {
      loadError.value = err?.message || '加载失败'
    } finally {
      loading.value = false
    }
  }

  onMounted(load)

  /** 打开配置表单（自定义卡片首次是「新建」，其余是「修改」） */
  function openForm(card) {
    form.open = true
    form.code = card.code
    form.name = card.provider?.name || card.name
    form.protocol = card.protocol || 'openai'
    form.base_url = card.baseUrl || (card.code === 'custom' ? '' : card.baseUrl)
    form.api_key = ''
    form.default_model = card.model || ''
    form.reason = ''
  }

  function closeForm() {
    form.open = false
  }

  async function saveForm() {
    if (!form.reason.trim()) {
      showToast('请填写变更理由（会写入审计记录）。')
      return
    }
    if (!form.base_url.trim()) {
      showToast('请填写 API 地址。')
      return
    }
    try {
      await apiFetch('/api/admin/llm-providers', {
        method: 'POST',
        body: {
          code: form.code,
          name: form.name || form.code,
          protocol: form.protocol,
          base_url: form.base_url.trim(),
          api_key: form.api_key.trim(),
          default_model: form.default_model.trim(),
          enabled: true,
          sort_order: 40,
          reason: form.reason.trim(),
        },
      })
      showToast('已保存模型服务配置。')
      form.open = false
      form.api_key = ''
      await load()
    } catch (err) {
      showToast(err?.message || '保存失败。')
    }
  }

  /** 设为当前生效（高影响，走理由表单） */
  function askActivate(card) {
    pending.value = { type: 'activate', code: card.code }
  }

  function cancel() {
    pending.value = { type: '', code: '' }
  }

  async function confirm({ reason }) {
    const card = cards.value.find((c) => c.code === pending.value.code)
    if (!card) return
    if (!reason?.trim()) {
      showToast('请填写切换理由。')
      return
    }
    try {
      const data = await apiFetch(`/api/admin/llm-providers/${card.id}/activate`, {
        method: 'POST',
        body: { reason: reason.trim() },
      })
      showToast(data.message || '已切换。')
      await load()
    } catch (err) {
      showToast(err?.message || '切换失败。')
    } finally {
      cancel()
    }
  }

  /** 连通性测试 */
  async function test(card) {
    if (!card.id) {
      showToast('该卡片还没有保存过配置。')
      return
    }
    showToast('正在测试连接…')
    try {
      const data = await apiFetch(`/api/admin/llm-providers/${card.id}/test`, { method: 'POST' })
      showToast(data.ok ? data.message : data.message || '连接失败。')
    } catch (err) {
      showToast(err?.message || '测试失败。')
    }
  }

  return {
    loading,
    loadError,
    backend,
    form,
    pending,
    PROVIDER_PROTOCOL_LABEL,
    cards,
    load,
    openForm,
    closeForm,
    saveForm,
    askActivate,
    cancel,
    confirm,
    test,
  }
}
