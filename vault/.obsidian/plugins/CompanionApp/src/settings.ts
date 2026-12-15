import { App, PluginSettingTab, Setting } from 'obsidian';
import AIChatPlugin from './main.js';

export interface CompanionSettings {
  backendUrl: string;
  activeSessionId: string | null;
}

export const DEFAULT_SETTINGS: CompanionSettings = {
  backendUrl: 'http://127.0.0.1:8000',
  activeSessionId: null,
};

export class CompanionSettingTab extends PluginSettingTab {
  plugin: AIChatPlugin;

  constructor(app: App, plugin: AIChatPlugin) {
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