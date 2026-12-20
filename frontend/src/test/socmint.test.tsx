import { act } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SocmintAvatarPanel } from "../components/cyber/SocmintAvatarPanel";
import { useSocmintStore } from "../stores/useSocmintStore";

describe("SocmintAvatarPanel V9.3 — persistance Zustand, preuves complètes & confirmation suppression", () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    useSocmintStore.setState({
      subTab: "username",
      handleInput: "",
      huntRes: null,
      avatarRes: null,
      tgResult: null,
      styloUnknownText: "",
      styloCandidates: [
        { name: "Suspect #1", text: "Texte témoin conservé lors du pivot vers un autre onglet." },
      ],
      styloResult: null,
      chronoResult: null,
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/socmint/history")) {
          return new Response(
            JSON.stringify([
              {
                id: 77,
                case_code: "SOC-20261220-ABC123",
                target_handle: "@suspect_djib",
                target_kind: "stylometry",
                risk_score: 82,
                risk_level: "critical",
                summary: "Correspondance stylométrique élevée",
                avatar_asset: "",
                case_id: 1,
                linked_case_code: "SDAT-DOSS-2026-001",
                bundle_sha256: "a".repeat(64),
                captured_by: "Analyste SDAT",
                created_at: "2026-12-20T06:00:00+00:00",
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/77")) {
          return new Response(
            JSON.stringify({
              id: 77,
              case_code: "SOC-20261220-ABC123",
              target_handle: "@suspect_djib",
              target_kind: "stylometry",
              risk_score: 82,
              risk_level: "critical",
              summary: "Correspondance stylométrique élevée",
              avatar_asset: "",
              captured_by: "Analyste SDAT",
              created_at: "2026-12-20T06:00:00+00:00",
              data: {
                unknown_label: "@suspect_djib",
                detected_language: "fr",
                unknown_stats: {
                  word_count: 140,
                  sentence_count: 8,
                  avg_word_len: 4.9,
                  avg_sent_words: 17.5,
                  lexical_richness: 0.65,
                  guiraud_index: 7.4,
                  top_emojis: ["🔥"],
                  tics: ["Points d'exclamation multiples (!!)"],
                },
                rankings: [
                  {
                    candidate_name: "Compte Principal A",
                    word_count: 150,
                    avg_word_len: 4.8,
                    avg_sent_words: 18,
                    top_emojis: ["🔥"],
                    tics: ["Points d'exclamation multiples (!!)"],
                    score_pct: 84,
                    char_ngram_pct: 82,
                    burrows_delta_pct: 88,
                    structure_pct: 80,
                    emoji_overlap_pct: 100,
                    ci_95_low: 76,
                    ci_95_high: 91,
                    impostor_win_rate_pct: 90,
                    shared_emojis: ["🔥"],
                    shared_tics: ["Points d'exclamation multiples (!!)"],
                    shared_distinctive_words: ["doraleh"],
                    verdict: "Forte correspondance stylométrique",
                  },
                ],
                top_match: { candidate_name: "Compte Principal A", score_pct: 84 },
                pairwise_matrix: [{ account_a: "@suspect_djib", account_b: "Compte Principal A", score_pct: 84 }],
                confidence_note: "Indice exploratoire calibré FR",
                analyzed_at: "2026-12-20T06:00:00+00:00",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.includes("/api/socmint/cib-campaigns")) {
          return new Response(
            JSON.stringify({
              hours_analyzed: 72,
              window_minutes: 35,
              campaigns_detected: 1,
              press_syndications_filtered: 2,
              campaigns: [
                {
                  campaign_key: "cluster:99",
                  headline: "Campagne coordonnée test",
                  patient_zero_source: "Canal_Zero",
                  patient_zero_at: "2026-12-20T05:00:00Z",
                  patient_zero_article_id: 1,
                  distinct_sources_count: 3,
                  burst_span_minutes: 8,
                  coordination_score: 85,
                  disarm_tags: ["T0049 — Flood Information Space"],
                  amplifiers: [
                    { article_id: 1, source: "Canal_Zero", engine: "telegram", published_at: "2026-12-20T05:00:00Z", delay_min: 0 },
                    { article_id: 2, source: "Canal_Relais_2", engine: "telegram", published_at: "2026-12-20T05:04:00Z", delay_min: 4 },
                  ],
                },
              ],
              analyzed_at: "2026-12-20T06:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.includes("/api/cases")) {
          return new Response(JSON.stringify([]), { status: 200, headers: { "Content-Type": "application/json" } });
        }
        return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
      })
    );
  });

  afterEach(() => {
    container.remove();
    vi.unstubAllGlobals();
  });

  it("préserve les candidats stylométriques lors d'un prefill et recharge une enquête depuis l'historique avec sa matrice croisée", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <SocmintAvatarPanel />
        </QueryClientProvider>
      );
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });

    // 1. L'historique affiche le code dossier lié et le bouton confirmation avant suppression
    expect(container.textContent).toContain("SOC-20261220-ABC123");
    expect(container.textContent).toContain("SDAT-DOSS-2026-001");

    const delBtn = container.querySelector('button[aria-label="Supprimer SOC-20261220-ABC123"]') as HTMLButtonElement;
    expect(delBtn).toBeTruthy();
    await act(async () => {
      delBtn.click();
    });
    expect(container.textContent).toContain("Oui");
    expect(container.textContent).toContain("Non");

    // 2. applyStyloPrefill met à jour le texte inconnu SANS effacer les candidats existants
    await act(async () => {
      useSocmintStore.getState().applyStyloPrefill("Nouveau texte extrait depuis Telegram pour comparaison stylométrique.");
    });
    expect(useSocmintStore.getState().styloCandidates[0].text).toContain("Texte témoin conservé");
    expect(useSocmintStore.getState().subTab).toBe("stylometry");

    // 3. Cliquer « Ouvrir » dans l'historique appelle getSocmintDetail et affiche pairwise_matrix + IC95 + Impostors
    const openBtn = Array.from(container.querySelectorAll("button")).find((b) => b.textContent?.includes("Ouvrir")) as HTMLButtonElement;
    expect(openBtn).toBeTruthy();
    await act(async () => {
      openBtn.click();
      await new Promise((r) => setTimeout(r, 40));
    });

    expect(container.textContent).toContain("Matrice Croisée Paire-à-Paire");
    expect(container.textContent).toContain("IC95 [76–91%]");
    expect(container.textContent).toContain("Impostors 90%");

    // 4. Onglet Réseaux & CIB affiche amplifiers + compteur presse filtrée
    await act(async () => {
      useSocmintStore.getState().setSubTab("socmint_net");
      await new Promise((r) => setTimeout(r, 40));
    });
    expect(container.textContent).toContain("Canal_Relais_2");
    expect(container.textContent).toContain("+4m");
    expect(container.textContent).toContain("2 reprise(s) médiatique(s)");

    await act(async () => {
      root.unmount();
    });
  });
});
