import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { JarvisCockpitView } from "../components/jarvis/JarvisCockpitView";
import { useDeskStore } from "../stores/useDeskStore";
import { useSocmintStore } from "../stores/useSocmintStore";

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SAMPLE_OVERVIEW = {
  generated_at: "2026-12-29T08:00:00Z",
  window_hours: 24,
  zones: [
    {
      zone_id: "corridor_ethiopie",
      zone_label: "Corridor Éthiopie (Addis–Djibouti, Galafi, Guelileh, Afar, Amhara)",
      concordances_count: 1,
      critical_count: 1,
      high_count: 0,
      max_score: 84,
      active_fluxes: ["article", "socmint_fb", "page_diff"],
      latest_seen_at: "2026-12-29T07:50:00Z",
    },
    {
      zone_id: "cyber_surface_dj",
      zone_label: "Cybermenaces Surface .dj, Infrastructures Critiques & IOCs",
      concordances_count: 1,
      critical_count: 0,
      high_count: 1,
      max_score: 68,
      active_fluxes: ["cyber"],
      latest_seen_at: "2026-12-29T07:30:00Z",
    },
  ],
  concordances: [
    {
      concordance_key: "jrv_galafi001",
      zone_id: "corridor_ethiopie",
      zone_label: "Corridor Éthiopie (Addis–Djibouti, Galafi, Guelileh, Afar, Amhara)",
      threat_type: "frontalier",
      severity: "critical",
      threat_score: 84,
      title: "Tension armée au poste frontière de Galafi (corridor Addis-Djibouti)",
      summary_deterministic: "Recoupement Presse + SOCMINT FB + Diff Douanes sur Galafi.",
      ai_analysis: null,
      source_refs: ["article:42", "fb_post:9", "diff:7"],
      verified_sources: [
        {
          ref_id: "article:42",
          source_type: "article",
          source_id: 42,
          title: "Incident convoi Galafi",
          source_name: "La Nation (Djibouti)",
          published_at: "2026-12-29T07:40:00Z",
          url: "https://www.lanation.dj/galafi-42",
        },
        {
          ref_id: "fb_post:9",
          source_type: "fb_post",
          source_id: 9,
          title: "Alerte routière Galafi",
          source_name: "Facebook • Alerte Afar",
          published_at: "2026-12-29T07:45:00Z",
          url: "https://www.facebook.com/alerteafar/posts/9",
        },
        {
          ref_id: "diff:7",
          source_type: "diff",
          source_id: 7,
          title: "Avis Douanes Djibouti",
          source_name: "Douanes Djibouti",
          published_at: "2026-12-29T07:50:00Z",
          url: "https://douanes.gouv.dj/avis",
        },
      ],
      flux_types: ["article", "socmint_fb", "page_diff"],
      entities: ["Galafi", "Guelileh"],
      geo_points: [],
      state_hash: "state_galafi_1",
      llm_analyzed: false,
      llm_state_hash: "",
      status: "active",
      first_seen_at: "2026-12-29T07:30:00Z",
      last_seen_at: "2026-12-29T07:50:00Z",
    },
  ],
  latest_briefings: {
    midday: null,
    evening: null,
    manual: null,
  },
  budget: {
    monthly_budget_usd: 3.0,
    monthly_spent_usd: 0.08,
    monthly_remaining_usd: 2.92,
    monthly_pct: 2.67,
    daily_soft_cap_usd: 0.12,
    daily_spent_usd: 0.01,
    daily_calls: 2,
    daily_max_calls: 20,
    total_input_tokens: 18000,
    total_output_tokens: 4500,
    auto_calls_today: 1,
    circuit_breaker_open: false,
    circuit_reason: null,
    provider: "openai_compat",
    model: "deepseek-v4.1-flash-1214",
    sovereign_strict_mode: false,
    last_auto_trigger_at: "2026-12-29T07:51:00Z",
  },
  settings: {
    monthly_budget_usd: 3.0,
    daily_soft_cap_usd: 0.12,
    daily_max_calls: 20,
    min_auto_cooldown_minutes: 30,
    auto_analyze_critical: true,
    auto_trigger_threshold: 75,
    proactive_briefings_enabled: true,
    midday_hour_eat: 11,
    evening_hour_eat: 18,
    price_per_1m_input_usd: 0.3,
    price_per_1m_output_usd: 0.9,
    max_prompt_chars: 9500,
  },
};

describe("JarvisCockpitView V9.5 — Copilote Proactif & Concordance Djibouti", () => {
  beforeEach(() => {
    useDeskStore.setState({
      activeSection: "jarvis",
      activeCyberTab: "verify",
      activeSourcesTab: "health",
      selectedArticleId: null,
      analystName: "Admin SDAT",
      analystRole: "chief",
      chiefPinRequired: false,
      toasts: [],
    });
    useSocmintStore.setState({ subTab: "username" });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("affiche les 7 zones frontalières Djibouti, le budget $3.00, interroge Jarvis et navigue par citation profonde", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/jarvis/overview")) {
        return jsonResponse(SAMPLE_OVERVIEW);
      }
      if (url.includes("/api/jarvis/query")) {
        return jsonResponse({
          query_hash: "qh_1",
          question: "Situation Galafi ?",
          zone_filter: "all",
          window_hours: 24,
          llm_used: true,
          cached: false,
          fallback_reason: null,
          provider: "openai_compat",
          model: "deepseek-v4.1-flash-1214",
          stripped_citations_count: 0,
          answer: "Recoupement confirmé sur Galafi [article:42], relais [fb_post:9] et avis [diff:7].",
          key_findings: ["Convoi bloqué sur l'axe Galafi [article:42]"],
          confidence_note: "3 flux convergents.",
          cited_refs: ["article:42", "fb_post:9", "diff:7"],
          verified_sources: SAMPLE_OVERVIEW.concordances[0].verified_sources,
          created_at: "2026-12-29T08:01:00Z",
          expires_at: "2026-12-30T08:01:00Z",
        });
      }
      if (url.includes("/api/jarvis/correlate")) {
        return jsonResponse({
          status: "ok",
          window_hours: 24,
          concordances_count: 1,
          critical_count: 1,
          auto_llm_triggered: false,
          llm_analyzed_key: null,
          fallback_reason: null,
          concordances: SAMPLE_OVERVIEW.concordances,
          budget: SAMPLE_OVERVIEW.budget,
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<JarvisCockpitView />));

    // Zones frontalières et télémétrie budget
    expect(await screen.findByText(/Tension armée au poste frontière de Galafi/i)).toBeTruthy();
    expect(screen.getByText(/Frontière Érythrée/i)).toBeTruthy();
    expect(screen.getByText(/Mer Rouge & Bab el-Mandeb/i)).toBeTruthy();
    expect(screen.getByText(/\$3\.00/)).toBeTruthy();

    // Requête Copilote Jarvis
    const input = screen.getByPlaceholderText(/Interroger Jarvis/i);
    fireEvent.change(input, { target: { value: "Situation Galafi ?" } });
    fireEvent.submit(input.closest("form")!);

    expect(await screen.findByText(/Recoupement confirmé sur Galafi/i)).toBeTruthy();

    // Liens profonds par type de référence vérifiée
    fireEvent.click(screen.getAllByRole("button", { name: /Ouvrir la source article:42/i })[0]);
    expect(useDeskStore.getState().activeSection).toBe("desk");
    expect(useDeskStore.getState().selectedArticleId).toBe(42);

    fireEvent.click(screen.getAllByRole("button", { name: /Ouvrir la source fb_post:9/i })[0]);
    expect(useDeskStore.getState().activeSection).toBe("cyber");
    expect(useDeskStore.getState().activeCyberTab).toBe("socmint");
    expect(useSocmintStore.getState().subTab).toBe("facebook");

    fireEvent.click(screen.getAllByRole("button", { name: /Ouvrir la source diff:7/i })[0]);
    expect(useDeskStore.getState().activeSection).toBe("sources");
    expect(useDeskStore.getState().activeSourcesTab).toBe("monitors");

    // Bouton Corrélation 0-token
    fireEvent.click(screen.getByRole("button", { name: /Corréler maintenant/i }));
    await waitFor(() => {
      expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/jarvis/correlate"))).toBe(true);
    });
  });
});
