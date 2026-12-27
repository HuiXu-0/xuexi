<script setup>
import { useHeroCanvasViewModel } from '../viewmodels/components/HeroCanvasViewModel.js'

const { canvasRef } = useHeroCanvasViewModel()
</script>

<template>
  <canvas ref="canvasRef" class="hero-canvas" aria-hidden="true"></canvas>
</template>
