/**
 * AgentSlot 的 ViewModel —— View: src/components/AgentSlot.vue
 *
 * 契约（固定输出接口）：返回对象的键 = 模板可绑定的状态/动作。
 * View 只允许解构返回对象的键；内部实现可改，键名不随便动。
 * 依赖方向：View → ViewModel → Model（Model 不感知 ViewModel / View）。
 */
import { computed } from "vue"
import { agentMeta, agentSlotDescription, statusText as statusTextMap } from '../../models/services/agentContract.js'
import { agentRuntime } from '../../models/services/agentRuntime.js'

export function useAgentSlotViewModel(props) {
  /**
   * Agent 承载区。
   *
   * 界面上预留的「将来放 Agent 的那块地方」——
   * 标明这块区域由哪个 Agent 负责、它的职责与边界。
   *
   * 后续接入真实 Agent 时，把 <slot> 里的占位内容换成实际组件即可，
   * 外框、说明与状态展示都可以沿用。
   */

  const meta = computed(() => agentMeta[props.agentKey] || null)
  const slotDesc = computed(() => agentSlotDescription[props.agentKey] || '')
  const state = computed(() => agentRuntime[props.agentKey] || { status: 'idle' })

  /** 状态文案：明确区分"未接入"和"已接入"，不夸大能力 */
  const statusText = computed(() => {
    switch (state.value.status) {
      case 'loading':
        return '处理中…'
      case 'ready':
        return '已接入'
      case 'error':
        return '调用异常'
      default:
        return '未调用'
    }
  })

  /**
   * envelope 的 status → 中文说明（设计书 §8.2.1）。
   *
   * **failed 与 safe_fallback 必须分开**：
   * 前者是「内容有问题」，后者是「服务挂了」。混成一句话就是在跟用户说错话。
   */
  const envelopeStatus = computed(() => {
    const s = state.value.lastResponse?.status
    if (!s) return ''
    return statusTextMap[s] || s
  })

  return {
    meta,
    slotDesc,
    state,
    statusText,
    envelopeStatus,
  }
}
