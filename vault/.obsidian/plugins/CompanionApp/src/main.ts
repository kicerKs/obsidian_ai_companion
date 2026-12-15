import { Notice, Plugin, WorkspaceLeaf } from 'obsidian';
import { DEFAULT_SETTINGS, CompanionSettings, CompanionSettingTab } from './settings.js';
import { ChatView, VIEW_TYPE_CHAT } from './views/ChatView.js';
import { ChatStorage } from './services/ChatStorage.js';
import { ApiService } from './services/ApiService.js';

export default class AIChatPlugin extends Plugin {
  settings!: CompanionSettings;
  storage!: ChatStorage;
  api!: ApiService;

  async onload(): Promise<void> {
    this.settings = Object.assign({}, DEFAULT_SETTINGS, await this.loadData() as Partial<CompanionSettings>);
    this.api = new ApiService(this.settings.backendUrl);
    this.storage = new ChatStorage(this);

    this.registerView(VIEW_TYPE_CHAT, (leaf: WorkspaceLeaf) => new ChatView(leaf, this));
    this.addRibbonIcon('message-circle', 'Open AI chat', () => void this.activateView());
    this.addCommand({ id: 'open-ai-chat', name: 'Open AI chat', callback: () => void this.activateView() });
    this.addSettingTab(new CompanionSettingTab(this.app, this));

    try {
      await this.api.health();
      await this.storage.load();
    } catch (error) {
      new Notice(`CompanionApp: ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  async saveSettings(): Promise<void> {
    await this.saveData(this.settings);
  }

  async activateView(): Promise<void> {
    const { workspace } = this.app;
    let leaf = workspace.getLeavesOfType(VIEW_TYPE_CHAT)[0];
    if (!leaf) {
      leaf = workspace.getRightLeaf(false)!;
      await leaf.setViewState({ type: VIEW_TYPE_CHAT, active: true });
    }
    workspace.revealLeaf(leaf);
  }

  onunload(): void {
    this.app.workspace.detachLeavesOfType(VIEW_TYPE_CHAT);
  }
}
