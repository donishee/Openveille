import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppRail } from "../components/layout/AppRail";
import { StatusFooter } from "../components/layout/StatusFooter";
import { TopHeader } from "../components/layout/TopHeader";
import { CommandPalette } from "../components/ui/CommandPalette";
import { ProfileModal } from "../components/ui/ProfileModal";
import { useDeskStore } from "../stores/useDeskStore";
import { useSocmintStore } from "../stores/useSocmintStore";

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Architecture Design System Blueprint × OpenCTI (V9.5)", () => {
  beforeEach(() => {
    useDeskStore.setState({
      activeSection: "desk",
      activeCyberTab: "verify",
      density: "comfortable",
      railCollapsed: false,
      showCommandPalette: false,
      analystName: "Admin SDAT",
      analystRole: "chief",
      chiefPinRequired: false,
      sovereignStrictMode: false,
      mediaProxyEnabled: true,
    });
    useSocmintStore.setState({ subTab: "username" });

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
        const body = url.includes("/api/actor/whoami")
      ? {
          actor: "Admin SDAT",
          role: "chief",
          is_chief: true,
          chief_pin_required: false,
          via_tailscale: false,
        }
      : url.includes("/api/folders")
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

  it("affiche le rail OpenCTI, la topbar unique 46px, la densité et le pied de page sobre", async () => {
    const searchRef = { current: null };
    render(
      wrap(
        <>
          <AppRail />
          <TopHeader searchInputRef={searchRef} />
          <StatusFooter />
        </>
      )
    );

    expect(screen.getByText("OpenVeille")).toBeTruthy();
    expect(screen.getByText(/SDAT · v9\.5/i)).toBeTruthy();
    expect(screen.getByText(/République de Djibouti/i)).toBeTruthy();
    expect(screen.getByText(/Diffusion restreinte/i)).toBeTruthy();
    expect(screen.getByText("EAT")).toBeTruthy();
    expect(screen.getByText(/Audit SHA-256 intègre/i)).toBeTruthy();

    // Bascule densité Confort -> Compact
    fireEvent.click(screen.getByRole("button", { name: /Confort/i }));
    expect(useDeskStore.getState().density).toBe("compact");
    expect(screen.getByRole("button", { name: /Compact/i })).toBeTruthy();

    // Réduction du rail vertical
    fireEvent.click(screen.getByRole("button", { name: /Réduire le menu latéral/i }));
    expect(useDeskStore.getState().railCollapsed).toBe(true);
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

  it("affiche uniquement le mode Administrateur complet sans sélecteur Analyste limité", () => {
    render(wrap(<ProfileModal open={true} onClose={() => {}} />));
    expect(screen.getByText(/Mode Administrateur · Accès complet/i)).toBeTruthy();
    expect(screen.queryByText(/Cote OTAN & propose à la Revue/i)).toBeNull();
  });
});
