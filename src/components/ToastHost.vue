<script setup>
import { useToastHostViewModel } from '../viewmodels/components/ToastHostViewModel.js'

const { toast } = useToastHostViewModel()
</script>

<template>
  <div class="toast" :class="{ show: toast.visible }" role="status">{{ toast.message }}</div>
</template>
