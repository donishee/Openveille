import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StatusFooter } from "../components/layout/StatusFooter";
import { TopHeader } from "../components/layout/TopHeader";
import { CommandPalette } from "../components/ui/CommandPalette";
import { useDeskStore } from "../stores/useDeskStore";
import { useSocmintStore } from "../stores/useSocmintStore";

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Refonte UX/UI Gouvernementale SDAT (V9.5)", () => {
  beforeEach(() => {
    useDeskStore.setState({
      activeSection: "desk",
      activeCyberTab: "verify",
      density: "comfortable",
      showCommandPalette: false,
      analystName: "Analyste SDAT",
      analystRole: "analyst",
      sovereignStrictMode: false,
      mediaProxyEnabled: true,
    });
    useSocmintStore.setState({ subTab: "username" });

    // Mock HTMLDialogElement.prototype.showModal/close pour jsdom
    if (!HTMLDialogElement.prototype.showModal) {
      HTMLDialogElement.prototype.showModal = function () {
        this.setAttribute("open", "");
      };
    }
    if (!HTMLDialogElement.prototype.close) {
      HTMLDialogElement.prototype.close = function () {
        this.removeAttribute("open");
      };
    }

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        const body = url.includes("/api/folders")
          ? [{ id: 1, name: "Djibouti", icon: "flag", position: 1, count_24h: 12, count_48h: 24, articles_count: 24, sources: [] }]
          : url.includes("/api/cyber/summary")
            ? {
                audit_chain_valid: true,
                advisories_matched: 2,
                surface_alerts_open: 1,
                sovereign_strict_mode: false,
              }
            : url.includes("/api/ai/status")
              ? { available: false, provider: "disabled" }
              : {
                  articles_total: 100,
                  articles_24h: 42,
                  unread_count: 15,
                  bookmarked_count: 3,
                  sources_active: 37,
                  sources_failing_count: 0,
                  by_engine: {},
                };
        return new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );
  });

  it("affiche le bandeau institutionnel SDAT V9.5, l'horloge EAT/UTC, la densité et la barre de statut", async () => {
    const searchRef = { current: null };
    render(
      wrap(
        <>
          <TopHeader searchInputRef={searchRef} />
          <StatusFooter />
        </>
      )
    );

    expect(screen.getByText(/République de Djibouti/i)).toBeTruthy();
    expect(screen.getByText(/Diffusion Restreinte/i)).toBeTruthy();
    expect(screen.getAllByText(/V9\.5/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("EAT")).toBeTruthy();
    expect(screen.getByText(/Audit SHA-256 : Intègre/i)).toBeTruthy();

    // Bascule Confort -> Compact Ops
    const densityBtn = screen.getByRole("button", { name: /Confort/i });
    fireEvent.click(densityBtn);
    expect(useDeskStore.getState().density).toBe("compact");
    expect(screen.getByRole("button", { name: /Compact Ops/i })).toBeTruthy();
  });

  it("permet via la Palette de Commandes (Ctrl+K) de sauter directement vers Pages Facebook Publiques", async () => {
    useDeskStore.setState({ showCommandPalette: true });
    render(wrap(<CommandPalette />));

    const input = screen.getByPlaceholderText(/Aller à un module/i);
    fireEvent.change(input, { target: { value: "facebook" } });

    const fbOption = await screen.findByRole("option", { name: /Pages Facebook Publiques/i });
    fireEvent.click(fbOption);

    expect(useDeskStore.getState().activeSection).toBe("cyber");
    expect(useDeskStore.getState().activeCyberTab).toBe("socmint");
    expect(useSocmintStore.getState().subTab).toBe("facebook");
    expect(useDeskStore.getState().showCommandPalette).toBe(false);
  });
});
