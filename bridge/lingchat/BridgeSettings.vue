<template>
  <div class="flex h-screen flex-col bg-slate-900 text-white">
    <nav class="flex gap-3 border-b border-white/15 p-4">
      <button class="rounded px-3 py-2" :class="{ 'bg-white/15': model }"
        :aria-pressed="model" @click="model = true">大模型管理</button>
      <button class="rounded px-3 py-2" :class="{ 'bg-white/15': !model }"
        :aria-pressed="!model" @click="model = false">语音设置</button>
      <button class="ml-auto rounded px-3 py-2" @click="closeBridge">退出桥接版</button>
    </nav>
    <main class="min-h-0 flex-1 overflow-auto">
      <SettingsLlmProviders v-if="model" />
      <SettingsTts v-else />
    </main>
  </div>
</template>

<script setup lang="ts">
  import { ref } from "vue";
  import { invoke } from "@tauri-apps/api/core";
  import SettingsLlmProviders from "@/components/settings/pages/SettingsLlmProviders.vue";
  import SettingsTts from "@/components/settings/pages/SettingsTts.vue";

  const model = ref(true);
  const closeBridge = () => invoke("bridge_close").catch(console.error);
</script>
