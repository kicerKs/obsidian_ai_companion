import { App, PluginSettingTab, Setting } from 'obsidian';
import MyPlugin from './main.js';

export interface MyPluginSettings {
  backendUrl: string;
  activeSessionId: string | null;
}

export const DEFAULT_SETTINGS: MyPluginSettings = {
  backendUrl: 'http://127.0.0.1:8000',
  activeSessionId: null,
};

export class SampleSettingTab extends PluginSettingTab {
  plugin: MyPlugin;

  constructor(app: App, plugin: MyPlugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display(): void {
    const { containerEl } = this;
    containerEl.empty();

    new Setting(containerEl)
      .setName('Backend URL')
      .setDesc('Adres lokalnego backendu CompanionApp.')
      .addText((text) => text
        .setPlaceholder('http://127.0.0.1:8000')
        .setValue(this.plugin.settings.backendUrl)
        .onChange(async (value) => {
          this.plugin.settings.backendUrl = value.trim() || DEFAULT_SETTINGS.backendUrl;
          this.plugin.api.setBaseUrl(this.plugin.settings.backendUrl);
          await this.plugin.saveSettings();
        }));
  }
}