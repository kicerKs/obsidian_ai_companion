import { Keymap, Notice, type App } from "obsidian";
import type { ApiService } from "../services/ApiService.js";
import type { EditProposal, ProposalStatus } from "../types.js";

const OPERATION_LABEL: Record<EditProposal["operation"], string> = {
  create: "Nowa notatka",
  append: "Dopisanie do notatki",
  replace: "Zmiana w notatce",
};

const STATUS_LABEL: Record<ProposalStatus, string> = {
  pending: "Czeka na Twoją decyzję",
  applied: "Zastosowano",
  rejected: "Odrzucono",
  failed: "Nie udało się zastosować",
};

export interface ProposalCardDeps {
  app: App;
  api: ApiService;
}

/**
 * Cards for the changes the assistant proposed. Nothing is written to the vault
 * until the user presses "Zastosuj"; the card shows exactly what would change.
 * `proposals` is updated in place, so the state survives re-rendering the chat.
 */
export function renderProposals(container: HTMLElement, proposals: EditProposal[], deps: ProposalCardDeps): void {
  const list = container.createDiv("ai-chat-proposals");
  proposals.forEach((_, index) => renderCard(list, proposals, index, deps));
}

function renderCard(parent: HTMLElement, proposals: EditProposal[], index: number, deps: ProposalCardDeps): void {
  const card = parent.createDiv("ai-chat-proposal");

  const draw = (): void => {
    const proposal = proposals[index];
    if (!proposal) return;
    card.empty();
    card.className = `ai-chat-proposal is-${proposal.status}`;

    const header = card.createDiv("ai-chat-proposal-header");
    header.createSpan({ cls: "ai-chat-proposal-kind", text: OPERATION_LABEL[proposal.operation] });
    header.createSpan({ cls: `ai-chat-proposal-status is-${proposal.status}`, text: STATUS_LABEL[proposal.status] });

    // a note that does not exist yet must not be "opened" (Obsidian would create it empty)
    if (proposal.operation === "create" && proposal.status !== "applied") {
      card.createDiv({ cls: "ai-chat-proposal-path", text: proposal.path });
    } else {
      const link = card.createEl("a", { cls: "ai-chat-proposal-path", text: proposal.path, href: "#" });
      link.addEventListener("click", (event) => {
        event.preventDefault();
        void deps.app.workspace.openLinkText(proposal.path, "", Keymap.isModEvent(event));
      });
    }

    if (proposal.error) {
      card.createDiv({ cls: "ai-chat-proposal-error", text: proposal.error });
    }

    const details = card.createEl("details", { cls: "ai-chat-proposal-details" });
    if (proposal.status === "pending") details.setAttribute("open", "");
    details.createEl("summary", { text: "Podgląd zmian" });
    renderDiff(details, proposal.diff);

    if (proposal.status !== "pending") return;

    const actions = card.createDiv("ai-chat-proposal-actions");
    const applyButton = actions.createEl("button", { cls: "mod-cta", text: "Zastosuj" });
    const rejectButton = actions.createEl("button", { text: "Odrzuć" });

    const decide = async (kind: "apply" | "reject"): Promise<void> => {
      applyButton.disabled = true;
      rejectButton.disabled = true;
      try {
        const updated = kind === "apply"
          ? await deps.api.applyProposal(proposal.id)
          : await deps.api.rejectProposal(proposal.id);
        proposals[index] = updated;
        if (updated.status === "applied") new Notice(`Zapisano zmiany: ${updated.path}`);
        else if (updated.status === "failed") new Notice(updated.error ?? "Nie udało się zastosować zmian.");
      } catch (error) {
        new Notice(error instanceof Error ? error.message : String(error));
        applyButton.disabled = false;
        rejectButton.disabled = false;
        return;
      }
      draw();
    };

    applyButton.addEventListener("click", () => void decide("apply"));
    rejectButton.addEventListener("click", () => void decide("reject"));
  };

  draw();
}

function renderDiff(parent: HTMLElement, diff: string): void {
  const pre = parent.createEl("pre", { cls: "ai-chat-diff" });
  // the first two lines are the "---"/"+++" file headers; the path is already in the card header
  const lines = diff.split("\n").slice(2);
  if (lines.length === 0 || (lines.length === 1 && lines[0] === "")) {
    pre.createSpan({ cls: "ai-chat-diff-line is-context", text: "(brak zmian)" });
    return;
  }
  for (const line of lines) {
    let kind = "is-context";
    if (line.startsWith("@@")) kind = "is-hunk";
    else if (line.startsWith("+")) kind = "is-add";
    else if (line.startsWith("-")) kind = "is-del";
    pre.createSpan({ cls: `ai-chat-diff-line ${kind}`, text: line === "" ? " " : line });
  }
}
