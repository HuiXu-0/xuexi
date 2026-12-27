<script setup>
import AppIcon from './AppIcon.vue'
import { useAgentSlotViewModel } from '../viewmodels/components/AgentSlotViewModel.js'

const props = defineProps({
  /** 对应 agentContract.AGENT_KEYS 的键 */
  agentKey: { type: String, required: true },
  /** 标题覆盖 */
  title: { type: String, default: '' },
  /** 紧凑模式：只显示一行说明 */
  compact: { type: Boolean, default: false },
})

const { meta, slotDesc, state, statusText, envelopeStatus } = useAgentSlotViewModel(props)
</script>

<template>
  <section v-if="meta" class="agent-slot" :class="{ compact }">
    <div class="agent-slot-head">
      <span class="agent-slot-icon"><AppIcon :name="meta.icon" /></span>
      <div class="agent-slot-title">
        <strong>{{ title || meta.title }}</strong>
        <span class="agent-slot-status" :class="state.status">
          {{ statusText }}<template v-if="envelopeStatus"> · {{ envelopeStatus }}</template>
        </span>
      </div>
    </div>

    <p class="agent-slot-purpose">{{ meta.purpose }}</p>

    <!-- 预留插槽：将来在这里挂载真实 Agent 的界面 -->
    <slot>
      <div v-if="!compact" class="agent-slot-placeholder">
        <AppIcon name="i-info" />
        <span>此处预留 {{ meta.short }} 的接入位置。构建方式确定后在此挂载实际功能，当前仅展示职责与边界说明。</span>
      </div>
    </slot>

    <div class="agent-slot-boundary">
      <span class="agent-slot-boundary-label">职责边界</span>
      <p>{{ meta.boundary }}</p>
      <p v-if="slotDesc" class="agent-slot-desc">{{ slotDesc }}</p>
    </div>
  </section>
</template>
