<script setup>
import AppIcon from './AppIcon.vue'
import { useSiteHeaderViewModel } from '../viewmodels/components/SiteHeaderViewModel.js'

const { route, router, theme, navOpen, navButton, navPanel, toggleNav, notifOpen, menuOpen, notifRef, notifBtnRef, menuRef, notifications, notifUnread, notifError, notifLoading, toggleNotifications, openNotification, markAllNotificationsRead, fmtNotifTime, navItems, currentRole, roleInitial, themeLabel, isChildActive, goHome, headerSearch, onThemeToggle, openGroup, closeGroup, toggleGroup, onGroupEnter, onGroupLeave, onPickChild, onLogout, authStore } = useSiteHeaderViewModel()
</script>

<template>
  <!--
    二级下拉展开时的半透明遮罩。
    用 Teleport 挂到 body，才能脱离 header 的堆叠上下文，
    从而「压暗页面内容、但顶栏与菜单保持清晰」。
  -->
  <Teleport to="body">
    <div v-if="openGroup" class="nav-scrim" @click="closeGroup"></div>
  </Teleport>

  <div class="topline">
    <div class="container topline-inner">
      <div class="topline-left">
        <span class="demo-dot"></span>
        <span>校园学习平台 · 学习资源 / 实践成果 / 知识协作</span>
      </div>
      <div class="topline-right">校园试点 · 请遵守资料使用许可</div>
    </div>
  </div>

  <header class="header">
    <div class="container header-inner">
      <a class="brand" href="/" aria-label="陕西科技大学镐京学院学习平台首页" @click.prevent="goHome">
        <div class="brand-stack">
          <img class="brand-logo" src="/assets/haojing-logo.png" alt="陕西科技大学镐京学院" width="300" height="42" />
          <div class="brand-row">
            <img class="brand-logo-sub" src="/assets/iflytek-logo.png" alt="科大讯飞 iFLYTEK" width="90" height="30" />
            <span class="brand-title">校园学习平台</span>
          </div>
        </div>
      </a>

      <nav ref="navPanel" id="mainNav" class="nav" :class="{ open: navOpen }" aria-label="主导航">
        <template v-for="item in navItems" :key="item.key">
          <!-- 带二级项的一级入口 -->
          <div
            v-if="item.children"
            class="nav-group"
            @mouseenter="onGroupEnter(item.key)"
            @mouseleave="onGroupLeave"
          >
            <button
              class="nav-group-trigger"
              :class="{ active: isChildActive(item) }"
              :aria-expanded="String(openGroup === item.key)"
              @click="toggleGroup(item.key)"
            >
              {{ item.label }}
              <AppIcon name="i-arrow" class="nav-caret" />
            </button>
            <div v-show="openGroup === item.key" class="nav-dropdown">
              <button
                v-for="c in item.children"
                :key="c.label"
                :class="{ active: route.name === c.route }"
                @click="onPickChild(c.route)"
              >
                {{ c.label }}
              </button>
            </div>
          </div>

          <!-- 普通一级入口 -->
          <button
            v-else
            :class="{ active: route.name === item.route }"
            @click="router.push({ name: item.route })"
          >
            {{ item.label }}
          </button>
        </template>
      </nav>

      <div class="header-actions">
        <button class="icon-btn" aria-label="全局搜索" title="全局搜索" @click="headerSearch">
          <AppIcon name="i-search" />
        </button>

        <div class="action-wrap" ref="notifRef">
          <button
            ref="notifBtnRef"
            class="icon-btn"
            :aria-expanded="notifOpen"
            :aria-label="notifUnread > 0 ? `通知与消息（${notifUnread} 条未读）` : '通知与消息'"
            :title="notifUnread > 0 ? `通知与消息（${notifUnread} 条未读）` : '通知与消息'"
            @click.stop="toggleNotifications"
          >
            <AppIcon name="i-bell" />
            <span v-if="notifUnread > 0" class="notif-dot" aria-hidden="true"></span>
          </button>
          <div class="notification-pop" :class="{ open: notifOpen }">
            <div class="notif-head">
              <h3>通知与消息</h3>
              <button
                v-if="notifUnread > 0"
                type="button"
                class="text-link"
                @click="markAllNotificationsRead"
              >全部已读</button>
            </div>

            <p v-if="notifError" class="notification-row">{{ notifError }}</p>
            <p v-else-if="notifLoading && !notifications.length" class="notification-row">加载中…</p>
            <p v-else-if="!notifications.length" class="notification-row">
              暂无通知。入组审批、小组公告、审核和申诉结果会出现在这里。
            </p>
            <div v-else class="notif-list">
              <button
                v-for="n in notifications"
                :key="n.id"
                type="button"
                class="notification-row notif-item"
                :class="{ unread: !n.read }"
                @click="openNotification(n)"
              >
                <strong>{{ n.title }}</strong>
                <span v-if="n.body" class="notif-body">{{ n.body }}</span>
                <span class="notif-meta">{{ n.kind_label }} · {{ fmtNotifTime(n.created_at) }}</span>
              </button>
            </div>

            <button class="text-link" data-route="profile" @click="notifOpen = false">查看个人进度</button>
          </div>
        </div>

        <!-- 深色模式切换 -->
        <button
          class="icon-btn"
          :aria-label="themeLabel"
          :title="themeLabel"
          @click="onThemeToggle"
        >
          <AppIcon :name="theme === 'dark' ? 'i-sun' : 'i-moon'" />
        </button>

        <!-- 当前身份：角色在登录界面选定，此处只显示，不提供跨角色切换 -->
        <div class="action-wrap" ref="menuRef">
          <button
            class="profile-btn"
            :aria-expanded="menuOpen"
            :aria-label="`当前身份：${currentRole.label}`"
            @click.stop="menuOpen = !menuOpen"
          >
            <span class="avatar">{{ roleInitial }}</span>
            <span>{{ currentRole.label }}</span>
          </button>
          <div class="notification-pop identity-pop" :class="{ open: menuOpen }">
            <h3>当前身份</h3>
            <div class="identity-card">
              <span class="identity-icon"><AppIcon :name="currentRole.icon" /></span>
              <div>
                <strong>{{ currentRole.label }}</strong>
                <small>{{ authStore.displayName }}</small>
                <span class="identity-badge">{{ currentRole.badge }}</span>
              </div>
            </div>
            <p class="identity-note">
              操作权限由当前账号决定。更换账号请先退出登录。
            </p>
            <button class="text-link" @click="onLogout">
              退出登录 <AppIcon name="i-arrow" />
            </button>
          </div>
        </div>

        <button ref="navButton" class="icon-btn mobile-menu" :aria-label="navOpen ? '关闭导航' : '打开导航'" aria-controls="mainNav" :aria-expanded="navOpen" @click="toggleNav">
          <AppIcon :name="navOpen ? 'i-x' : 'i-menu'" />
        </button>
      </div>
    </div>
  </header>
</template>
