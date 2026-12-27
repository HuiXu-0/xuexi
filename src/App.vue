<script setup>
import IconSprite from './components/IconSprite.vue'
import ModalHost from './components/ModalHost.vue'
import ToastHost from './components/ToastHost.vue'
import { useAppViewModel } from './viewmodels/AppViewModel.js'

useAppViewModel()
</script>

<template>
  <IconSprite />

  <!-- 页面与布局由路由决定：平台页套 PlatformLayout，宣传/登录页套 WelcomeLayout -->
  <router-view />

  <!-- 弹窗与 Toast 挂到 body，与原页面结构一致（都在 #app 之外） -->
  <Teleport to="body">
    <ModalHost />
    <ToastHost />
  </Teleport>
</template>
