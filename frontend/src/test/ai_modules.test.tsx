import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BulletinAtelierView } from "../components/bulletin/BulletinAtelierView";
import { FeedStream } from "../components/desk/FeedStream";
import { ReaderPane } from "../components/desk/ReaderPane";
import { EntityGraphPanel } from "../components/entities/EntityGraphPanel";
import { SitrepView } from "../components/sitrep/SitrepView";
import { useDeskStore } from "../stores/useDeskStore";
import { SDAT_RUBRIQUES } from "../utils/safe";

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

describe("Modules IA à la demande V9.5 (R1–R5 & erreur 503)", () => {
  beforeEach(() => {
    useDeskStore.setState({
      activeSection: "desk",
      selectedArticleId: null,
      readerFullscreen: false,
      autoTranslateEnabled: false,
      layout: "cards",
      density: "comfortable",
      analystRole: "chief",
      chiefPinRequired: false,
      mediaProxyEnabled: false,
      toasts: [],
    });

    if (!HTMLDialogElement.prototype.showModal) {
      HTMLDialogElement.prototype.showModal = function () {
        this.setAttribute("open", "");
      };
    }
    if (!HTMLDialogElement.prototype.close) {
      HTMLDialogElement.prototype.close = function () {
        this.removeAttribute("open");
        this.dispatchEvent(new Event("close"));
      };
    }

    if (typeof globalThis.ResizeObserver === "undefined") {
      globalThis.ResizeObserver = class ResizeObserver {
        observe() {}
        unobserve() {}
        disconnect() {}
      };
    }
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("R1 & R3 dans SitrepView : onglet Narratifs (6h/12h/24h, citations [#ID]) et Comparer les sources sur cluster", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/sitrep?")) {
        return jsonResponse({
          period_hours: 24,
          kpis: {
            total_period: 12,
            priority_alerts_count: 2,
            clusters_count: 1,
            weak_signals_count: 0,
            telegram_period: 4,
            web_feed_period: 2,
          },
          trends: { series: [], top_theaters: [], weak_signals: [] },
          theaters_pressure: [],
          top_entities: [],
          clusters: [
            {
              cluster_key: "cl_doraleh_01",
              title: "Sécurité portuaire à Doraleh",
              sources_count: 5,
              article_count: 6,
              is_weak_signal: 0,
              theater: "Djibouti",
              articles: [{ id: 101, source_name: "La Nation", title: "Accord portuaire Doraleh" }],
            },
          ],
          priority_alerts: [],
        });
      }
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({
          cached: false,
          cache_key: "r1_narratives:24h",
          cached_at: null,
          data: null,
        });
      }
      if (url.includes("/api/ai/sitrep-narratives")) {
        const body = JSON.parse(String(init?.body || "{}"));
        return jsonResponse({
          window_summary: "Paysage informationnel centré sur Doraleh [#101].",
          narratives: [
            {
              narrative_title: "Controverse logistique Doraleh",
              these_poussee: "Amplification d'un ralentissement portuaire [#101].",
              elements_de_langage: ["blocage corridor"],
              acteurs_amplificateurs: ["Canal Telegram Mer Rouge"],
              chronologie_reprise: [
                {
                  horodatage: "2026-12-23T08:00:00Z",
                  source: "ADI Officiel",
                  canal_type: "officiel",
                  etape: "source_initiale",
                  angle_observe: "Annonce technique [#101]",
                  article_id: 101,
                },
              ],
              contradictions_factuelles: [
                {
                  sujet: "Trafic portuaire",
                  version_medias_officiels: "Trafic nominal [#101]",
                  version_canaux_militants: "Trafic ralenti",
                  article_ids: [101],
                },
              ],
              article_ids: [101],
            },
          ],
          cache_key: `r1_narratives:${body.hours}h`,
          hours: body.hours,
          sources_breakdown: { press_official: 4, telegram: 3, facebook: 2, total_analyzed: 9 },
          facebook_post_ids: [55],
          cached: false,
          cached_at: "2026-12-23T10:00:00Z",
        });
      }
      if (url.includes("/api/ai/clusters/compare")) {
        return jsonResponse({
          evenement_resume: "Recoupement sur l'accord portuaire de Doraleh [#101].",
          faits_confirmes_par_tous: [
            { fait: "Signature confirmée [#101]", sources: ["La Nation", "ADI"], article_ids: [101] },
          ],
          points_divergents_ou_non_confirmes: [
            {
              point: "Montant engagé",
              versions_en_presence: "Chiffres divergents entre presse locale et dépêches régionales",
              statut: "divergent",
              article_ids: [101],
            },
          ],
          angles_biais_par_source: [
            {
              source_name: "La Nation",
              article_id: 101,
              angle_editorial: "Institutionnel",
              biais_detecte: "Neutre / factuel",
              tons_ou_cadre: "Officiel",
            },
          ],
          cache_key: "r3_compare:cl_doraleh_01",
          cluster_key: "cl_doraleh_01",
          sources_count: 5,
          coverage_status: "nominal",
          coverage_note: "Couverture nominale : 5 sources distinctes comparées.",
          sources_meta: [],
          cached: false,
          cached_at: "2026-12-23T10:05:00Z",
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<SitrepView />));

    // R3 depuis Vue d'ensemble SITREP
    const compareBtn = await screen.findByRole("button", { name: /Comparer les sources/i });
    fireEvent.click(compareBtn);
    expect(await screen.findByText(/Synthèse Comparée Multi-Sources/i)).toBeTruthy();
    expect(await screen.findByText(/Signature confirmée/i)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));

    // Basculer vers l'onglet Narratifs (R1)
    fireEvent.click(screen.getByRole("tab", { name: "Narratifs" }));
    expect(await screen.findByText(/Détecteur de Narratifs/i)).toBeTruthy();

    // Aucun POST automatique au montage (lecture cache passive uniquement)
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/ai/sitrep-narratives"))).toBe(false);

    // Sélectionner 12h dans le groupe R1 et lancer l'analyse
    const r1WinGroup = screen.getByRole("group", { name: /Fenêtre d'analyse des narratifs/i });
    fireEvent.click(within(r1WinGroup).getByRole("button", { name: "12h" }));
    fireEvent.click(screen.getByRole("button", { name: /Analyser les narratifs \(12h\)|Analyser les narratifs$/i }));

    expect(await screen.findByText("Controverse logistique Doraleh")).toBeTruthy();
    expect(screen.getByText(/blocage corridor/i)).toBeTruthy();
    expect(screen.getByText("Canal Telegram Mer Rouge")).toBeTruthy();
    expect(screen.getByText("Trafic portuaire")).toBeTruthy();

    // Cliquer sur la pilule [#101] (CitedText) ouvre la dépêche dans le Desk
    const citedBtn = screen.getAllByRole("button", { name: "Ouvrir la dépêche #101" })[0];
    fireEvent.click(citedBtn);
    expect(useDeskStore.getState().activeSection).toBe("desk");
    expect(useDeskStore.getState().selectedArticleId).toBe(101);
  });

  it("R2 & R3 dans ReaderPane : Liens & Contexte IA, CitedText cliquable, rattachement 1-clic Dossier et Comparer les sources", async () => {
    useDeskStore.setState({ selectedArticleId: 42 });

    const attachCalls: Array<{ url: string; body: string }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/tags")) return jsonResponse([]);
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({ cached: false, cache_key: "r2_context:42", cached_at: null, data: null });
      }
      if (/\/api\/ai\/articles\/42\/context-links/.test(url)) {
        return jsonResponse({
          article_id: 42,
          synthese_filiation: "Suite directe de l'incident signalé dans [#102].",
          liens_causaux: [
            { titre: "Escalade maritime", detail: "Conséquence de [#102].", article_ids: [102] },
          ],
          contradictions_sources: [
            { titre: "Bilan matériel", detail: "Version divergente sur [#42] vs [#102].", article_ids: [42, 102] },
          ],
          evolution_precedents_jours: [
            { titre: "Progression 48h", detail: "Hausse des incidents depuis [#102].", article_ids: [102] },
          ],
          dossier_suggere: {
            case_id: 7,
            code_ref: "DOS-2026-011",
            title: "Sécurité Corridor Bab-el-Mandeb",
            raison: "Correspondance directe avec l'enquête en cours.",
          },
          candidates_articles: [],
          cache_key: "r2_context:42",
          cached: false,
          cached_at: "2026-12-23T11:00:00Z",
        });
      }
      if (/\/api\/cases\/7\/articles/.test(url)) {
        attachCalls.push({ url, body: String(init?.body || "") });
        return jsonResponse({ attached: true });
      }
      if (url.includes("/api/ai/clusters/compare")) {
        return jsonResponse({
          evenement_resume: "Comparaison R3 depuis ReaderPane [#42].",
          faits_confirmes_par_tous: [],
          points_divergents_ou_non_confirmes: [],
          angles_biais_par_source: [],
          cache_key: "r3_compare:cl_42",
          cluster_key: "cl_42",
          sources_count: 3,
          coverage_status: "partial",
          coverage_note: "Couverture partielle (< 5 sources) : 3 sources distinctes disponibles.",
          sources_meta: [],
          cached: false,
          cached_at: "2026-12-23T11:05:00Z",
        });
      }
      if (/\/api\/articles\/42(?:\?|$)/.test(url)) {
        return jsonResponse({
          id: 42,
          title: "Incident maritime en Mer Rouge",
          title_fr: "Incident maritime en Mer Rouge",
          summary: "Résumé",
          content_clean: "Contenu",
          content_fr: "Contenu traduit",
          url: "https://www.lanation.dj/42",
          source_name: "La Nation",
          published_at: "2026-12-23T09:00:00Z",
          engine: "direct",
          is_read: true,
          is_bookmarked: false,
          is_sanctuarized: false,
          translation_status: "completed",
          reading_time_min: 2,
          reliability_score: "B2",
          analyst_note: "",
          ai_cluster_id: "cl_42",
          corroboration_count: 2,
          tags: [],
          entities: [],
          cases: [],
          corroborated_articles: [
            { id: 102, source_name: "RFI", title: "Dépêche corroborante", published_at: "2026-12-23T08:00:00Z" },
          ],
        });
      }
      if (/\/api\/articles\/102(?:\?|$)/.test(url)) {
        return jsonResponse({
          id: 102,
          title: "Dépêche corroborante 102",
          title_fr: "Dépêche corroborante 102",
          summary: "Résumé 102",
          content_clean: "Contenu 102",
          content_fr: "Contenu 102",
          url: "https://www.rfi.fr/102",
          source_name: "RFI",
          published_at: "2026-12-23T08:00:00Z",
          engine: "direct",
          is_read: true,
          is_bookmarked: false,
          is_sanctuarized: false,
          translation_status: "completed",
          reading_time_min: 1,
          reliability_score: "A1",
          analyst_note: "",
          corroboration_count: 0,
          tags: [],
          entities: [],
          corroborated_articles: [],
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<ReaderPane />));

    // Attendre que la dépêche soit chargée (bouton activé une fois article != undefined)
    const r2Btn = screen.getByRole("button", { name: /Liens & Contexte IA/i });
    await waitFor(() => {
      expect(r2Btn).not.toBeDisabled();
    });
    fireEvent.click(r2Btn);

    expect(await screen.findByText(/Escalade maritime/i)).toBeTruthy();
    expect(screen.getByText(/Bilan matériel/i)).toBeTruthy();
    expect(screen.getByText(/Progression 48h/i)).toBeTruthy();

    // Rattachement 1-clic au Dossier suggéré
    const attachBtn = screen.getByRole("button", { name: /Rattacher à DOS-2026-011/i });
    fireEvent.click(attachBtn);
    await waitFor(() => {
      expect(attachCalls.length).toBe(1);
    });
    expect(attachCalls[0].body).toContain("42");

    // R3 depuis l'encart corroboration de ReaderPane
    fireEvent.click(screen.getByRole("button", { name: /Comparer les sources/i }));
    expect(await screen.findByText(/Couverture partielle \(< 5 sources\)/i)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));

    // Cliquer sur [#102] via CitedText bascule le lecteur sur 102
    const cited102 = screen.getAllByRole("button", { name: "Ouvrir la dépêche #102" })[0];
    fireEvent.click(cited102);
    expect(useDeskStore.getState().selectedArticleId).toBe(102);
  });

  it("R3 dans FeedStream : bouton Comparer les sources non imbriqué et ouverture modale en vue cartes et liste", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/stats")) return jsonResponse({ by_engine: {} });
      if (url.includes("/api/folders")) return jsonResponse([]);
      if (url.includes("/api/tags")) return jsonResponse([]);
      if (url.includes("/api/articles?")) {
        return jsonResponse({
          page: 1,
          pages_count: 1,
          total: 1,
          items: [
            {
              id: 301,
              title: "Incident portuaire multi-sources",
              title_fr: "Incident portuaire multi-sources",
              summary: "Résumé multi-sources",
              source_name: "La Nation",
              published_at: "2026-12-23T09:00:00Z",
              engine: "direct",
              is_read: false,
              is_bookmarked: false,
              corroboration_count: 3,
              ai_cluster_id: "cl_feed_301",
              reading_time_min: 2,
              tags: [],
              entities: [],
              translation_status: "french_native",
            },
          ],
        });
      }
      if (url.includes("/api/ai/clusters/compare")) {
        return jsonResponse({
          evenement_resume: "Comparaison depuis FeedStream [#301].",
          faits_confirmes_par_tous: [],
          points_divergents_ou_non_confirmes: [],
          angles_biais_par_source: [],
          cache_key: "r3_compare:cl_feed_301",
          cluster_key: "cl_feed_301",
          sources_count: 4,
          coverage_status: "partial",
          coverage_note: "Couverture partielle (< 5 sources)",
          sources_meta: [],
          cached: false,
          cached_at: "2026-12-23T11:10:00Z",
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<FeedStream />));

    const compareCardBtn = await screen.findByRole("button", { name: /Comparer les sources/i });
    // Strictement aucun bouton parent (aucun bouton imbriqué)
    expect(compareCardBtn.parentElement?.closest("button")).toBeNull();

    // Basculer en vue liste et vérifier également l'absence d'imbrication
    fireEvent.click(screen.getByRole("button", { name: "Vue Liste compacte" }));
    const compareListBtn = await screen.findByRole("button", { name: /Comparer les sources/i });
    expect(compareListBtn.parentElement?.closest("button")).toBeNull();

    fireEvent.click(compareListBtn);
    expect(await screen.findByText(/Comparaison depuis FeedStream/i)).toBeTruthy();
  });

  it("R4 dans BulletinAtelierView : intervalles 6h/12h/24h, Suggérer Top 10, Valider et Rejeter en 1 clic", async () => {
    const decidePayloads: Array<{ url: string; body: Record<string, unknown> }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/bulletin/starred")) {
        return jsonResponse({
          items: [],
          count: 0,
          draft: { edition: "Mi-Journée", period_filter: "all", density_mode: "complet", chief_note: "" },
          quality: { status: "ready", readiness_score: 100, total_included: 0, checks: [] },
        });
      }
      if (url.includes("/api/bulletin/archives")) return jsonResponse([]);
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({ cached: false, cache_key: "r4_top10:12h:mi-journée", cached_at: null, data: null });
      }
      if (/\/api\/ai\/bulletin-top10\/\d+\/decide/.test(url)) {
        const parsed = JSON.parse(String(init?.body || "{}"));
        decidePayloads.push({ url, body: parsed });
        return jsonResponse({
          article_id: url.includes("/201/") ? 201 : 202,
          decision: parsed.decision === "accept" ? "accepted" : "rejected",
          rubrique: parsed.rubrique || "",
          workflow_status: "validated",
          is_bookmarked: parsed.decision === "accept",
        });
      }
      if (url.includes("/api/ai/bulletin-top10")) {
        const body = JSON.parse(String(init?.body || "{}"));
        return jsonResponse({
          edition_resume: `Top 10 calculé sur ${body.hours}h.`,
          suggestions: [
            {
              article_id: 201,
              rubrique: SDAT_RUBRIQUES[0],
              justification: "Alerte sécuritaire prioritaire.",
              priorite_rang: 1,
              decision: "pending",
              title: "Dépêche sécurité #201",
              source_name: "La Nation",
              published_at: "2026-12-23T08:00:00Z",
            },
            {
              article_id: 202,
              rubrique: SDAT_RUBRIQUES[2],
              justification: "Sommet diplomatique IGAD.",
              priorite_rang: 2,
              decision: "pending",
              title: "Dépêche diplomatie #202",
              source_name: "ADI",
              published_at: "2026-12-23T07:00:00Z",
            },
          ],
          cache_key: `r4_top10:${body.hours}h:mi_journee`,
          hours: body.hours,
          edition: body.edition,
          cached: false,
          cached_at: "2026-12-23T11:20:00Z",
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<BulletinAtelierView />));

    const winGroup = await screen.findByRole("group", { name: /Fenêtre d'analyse Top 10 IA/i });
    expect(within(winGroup).getByRole("button", { name: "6h" })).toBeTruthy();
    expect(within(winGroup).getByRole("button", { name: "12h" })).toBeTruthy();
    expect(within(winGroup).getByRole("button", { name: "24h" })).toBeTruthy();

    fireEvent.click(within(winGroup).getByRole("button", { name: "6h" }));
    fireEvent.click(screen.getByRole("button", { name: /Suggérer Top 10/i }));

    expect(await screen.findByText("Dépêche sécurité #201")).toBeTruthy();
    expect(screen.getByText("Alerte sécuritaire prioritaire.")).toBeTruthy();
    expect(screen.getByText(SDAT_RUBRIQUES[0])).toBeTruthy();
    expect(screen.getByText(SDAT_RUBRIQUES[2])).toBeTruthy();

    // Valider la première suggestion et rejeter la seconde
    const validerButtons = screen.getAllByRole("button", { name: "Valider" });
    fireEvent.click(validerButtons[0]);
    await waitFor(() => {
      expect(screen.getByText("Retenue")).toBeTruthy();
    });

    const rejeterButtons = screen.getAllByRole("button", { name: "Rejeter" });
    fireEvent.click(rejeterButtons[1]);
    await waitFor(() => {
      expect(screen.getAllByText("Rejetée").length).toBeGreaterThanOrEqual(1);
    });

    expect(decidePayloads[0].body.decision).toBe("accept");
    expect(decidePayloads[0].body.rubrique).toBe(SDAT_RUBRIQUES[0]);
    expect(decidePayloads[1].body.decision).toBe("reject");
  });

  it("R4 cache normalisé (r4_top10:12h:mi_journee), restauration passive accepted/rejected et préservation chiefNote", async () => {
    const cacheKeysSeen: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/bulletin/starred")) {
        return jsonResponse({
          items: [],
          count: 0,
          draft: { edition: "Mi-Journée", period_filter: "all", density_mode: "complet", chief_note: "Note initiale serveur" },
          quality: { status: "ready", readiness_score: 100, total_included: 0, checks: [] },
        });
      }
      if (url.includes("/api/bulletin/archives")) return jsonResponse([]);
      if (url.includes("/api/ai/modules/cache")) {
        const parsed = new URL(url, "http://localhost");
        const ck = parsed.searchParams.get("cache_key") || "";
        cacheKeysSeen.push(ck);
        if (ck === "r4_top10:12h:mi_journee") {
          return jsonResponse({
            cached: true,
            cache_key: ck,
            cached_at: "2026-12-23T11:15:00Z",
            data: {
              edition_resume: "Cache Top 10 restauré passivement.",
              suggestions: [
                {
                  article_id: 401,
                  rubrique: SDAT_RUBRIQUES[0],
                  justification: "Déjà validée lors d'une session précédente.",
                  priorite_rang: 1,
                  decision: "accepted",
                  title: "Dépêche restaurée acceptée #401",
                  source_name: "La Nation",
                  published_at: "2026-12-23T08:00:00Z",
                },
                {
                  article_id: 402,
                  rubrique: SDAT_RUBRIQUES[1],
                  justification: "Écartée précédemment.",
                  priorite_rang: 2,
                  decision: "rejected",
                  title: "Dépêche restaurée rejetée #402",
                  source_name: "ADI",
                  published_at: "2026-12-23T07:30:00Z",
                },
              ],
              cache_key: ck,
              hours: 12,
              edition: "Mi-Journée",
              cached: true,
              cached_at: "2026-12-23T11:15:00Z",
            },
          });
        }
        return jsonResponse({ cached: false, cache_key: ck, cached_at: null, data: null });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(wrap(<BulletinAtelierView />));

    // Vérifie la clé normalisée ASCII r4_top10:12h:mi_journee (et non mi-journée) + restauration passive des états
    expect(await screen.findByText("Dépêche restaurée acceptée #401")).toBeTruthy();
    expect(screen.getByText("Dépêche restaurée rejetée #402")).toBeTruthy();
    expect(screen.getByText("Retenue")).toBeTruthy();
    expect(screen.getAllByText("Rejetée").length).toBeGreaterThanOrEqual(1);
    expect(cacheKeysSeen).toContain("r4_top10:12h:mi_journee");
    expect(cacheKeysSeen.some((k) => k.includes("mi-journ"))).toBe(false);

    // Modifier chiefNote sans enregistrer, puis basculer 6h / 12h / 24h : la note non enregistrée doit être préservée
    const noteInput = screen.getByLabelText(/Note d'Orientation du Chef de Veille/i) as HTMLTextAreaElement;
    await waitFor(() => {
      expect(noteInput.value).toBe("Note initiale serveur");
    });
    fireEvent.change(noteInput, { target: { value: "Brouillon non sauvegardé SDAT" } });

    const winGroup = screen.getByRole("group", { name: /Fenêtre d'analyse Top 10 IA/i });
    fireEvent.click(within(winGroup).getByRole("button", { name: "6h" }));
    fireEvent.click(within(winGroup).getByRole("button", { name: "24h" }));
    fireEvent.click(within(winGroup).getByRole("button", { name: "12h" }));

    expect(noteInput.value).toBe("Brouillon non sauvegardé SDAT");
    // Aucun POST automatique déclenché par les bascules 6h/12h/24h
    expect(fetchMock.mock.calls.some(([u]) => /\/api\/ai\/bulletin-top10/.test(String(u)))).toBe(false);
  });

  it("R5 dans EntityGraphPanel : 6h/12h/24h, marqueurs SVG orientés, extra_nodes et filtres calque/type", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/intelligence/graph")) {
        return jsonResponse({
          nodes: [
            {
              id: "IGAD",
              label: "IGAD",
              category: "Organisation",
              color: "#4c90f0",
              mentions: 8,
              mentions_24h: 3,
              velocity: 1.2,
              is_surging: false,
            },
            {
              id: "Doraleh",
              label: "Doraleh",
              category: "Infrastructure",
              color: "#10b981",
              mentions: 5,
              mentions_24h: 2,
              velocity: 1.0,
              is_surging: false,
            },
          ],
          edges: [{ source: "IGAD", target: "Doraleh", weight: 2 }],
        });
      }
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({ cached: false, cache_key: "r5_semantic:24h", cached_at: null, data: null });
      }
      if (url.includes("/api/ai/entities/semantic-graph")) {
        const body = JSON.parse(String(init?.body || "{}"));
        return jsonResponse({
          summary: `Relations extraites sur ${body.hours}h.`,
          relations: [
            {
              source_actor: "IGAD",
              relation_label: "accord",
              relation_category: "diplomatie",
              target_actor: "Port Berbera",
              evidence: "Signature confirmée dans [#101].",
              article_ids: [101],
            },
            {
              source_actor: "Groupe Z",
              relation_label: "revendique frappe",
              relation_category: "hostile",
              target_actor: "Doraleh",
              evidence: "Revendication publiée [#102].",
              article_ids: [102],
            },
          ],
          extra_nodes: [
            {
              id: "Port Berbera",
              label: "Port Berbera",
              category: "Autre",
              color: "#94a3b8",
              mentions: 2,
              is_ai_node: true,
            },
            {
              id: "Groupe Z",
              label: "Groupe Z",
              category: "Autre",
              color: "#94a3b8",
              mentions: 1,
              is_ai_node: true,
            },
          ],
          cache_key: `r5_semantic:${body.hours}h`,
          hours: body.hours,
          articles_analyzed: 4,
          cached: false,
          cached_at: "2026-12-23T11:30:00Z",
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(wrap(<EntityGraphPanel days={14} />));

    const winGroup = await screen.findByRole("group", { name: /Fenêtre d'extraction sémantique IA/i });
    expect(within(winGroup).getByRole("button", { name: "6h" })).toBeTruthy();
    expect(within(winGroup).getByRole("button", { name: "12h" })).toBeTruthy();
    expect(within(winGroup).getByRole("button", { name: "24h" })).toBeTruthy();

    fireEvent.click(within(winGroup).getByRole("button", { name: "12h" }));
    fireEvent.click(screen.getByRole("button", { name: /Extraire relations IA/i }));

    // Marqueurs fléchés orientés + étiquettes + extra_nodes dans le SVG
    expect(await screen.findByText("[accord]")).toBeTruthy();
    expect(screen.getByText("[revendique frappe]")).toBeTruthy();
    expect(screen.getByText("Port Berbera")).toBeTruthy();
    expect(screen.getByText("Groupe Z")).toBeTruthy();
    expect(container.querySelector('marker[id="ov-sem-arrow-diplomatie"]')).not.toBeNull();
    expect(container.querySelector('path[marker-end="url(#ov-sem-arrow-diplomatie)"]')).not.toBeNull();

    // Filtre par type de relation : hostile masque [accord] et garde [revendique frappe]
    fireEvent.change(screen.getByLabelText(/Filtrer par type de relation IA/i), {
      target: { value: "hostile" },
    });
    expect(screen.queryByText("[accord]")).toBeNull();
    expect(screen.getByText("[revendique frappe]")).toBeTruthy();

    // Basculer sur Co-occurrences masque les arcs sémantiques
    fireEvent.click(screen.getByRole("button", { name: "Co-occurrences" }));
    expect(screen.queryByText("[revendique frappe]")).toBeNull();

    // Revenir sur Relations IA et cliquer sur l'arc pour afficher la preuve et [#102]
    fireEvent.click(screen.getByRole("button", { name: "Relations IA" }));
    const edgeLabel = await screen.findByText("[revendique frappe]");
    fireEvent.click(edgeLabel);
    expect(await screen.findByText(/Revendication publiée/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Ouvrir la dépêche #102" })).toBeTruthy();
  });

  it("R6 gestion d'erreur gracieuse en français sur réponse HTTP 503 (IA désactivée)", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({ cached: false, cache_key: "k", cached_at: null, data: null });
      }
      if (url.includes("/api/ai/sitrep-narratives")) {
        return jsonResponse(
          { detail: "Le moteur IA est actuellement désactivé. Activez Ollama ou une API." },
          503
        );
      }
      if (url.includes("/api/bulletin/starred")) {
        return jsonResponse({
          items: [],
          count: 0,
          draft: { edition: "Mi-Journée", period_filter: "all", density_mode: "complet", chief_note: "" },
          quality: { status: "ready", readiness_score: 100, total_included: 0, checks: [] },
        });
      }
      if (url.includes("/api/bulletin/archives")) return jsonResponse([]);
      if (url.includes("/api/ai/bulletin-top10")) {
        return jsonResponse({ detail: "Moteur IA désactivé." }, 503);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    // 1. SitrepNarrativesPanel -> 503
    const { unmount } = render(wrap(<BulletinAtelierView />));
    fireEvent.click(await screen.findByRole("button", { name: /Suggérer Top 10/i }));
    const alertR4 = await screen.findByRole("alert");
    expect(alertR4.textContent).toMatch(/désactivé|indisponible|503/i);
    unmount();

    // 2. SitrepView (Narratifs) -> 503
    const fetchSitrep503 = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/sitrep?")) {
        return jsonResponse({
          period_hours: 24,
          kpis: { total_period: 0, priority_alerts_count: 0, clusters_count: 0, weak_signals_count: 0, telegram_period: 0, web_feed_period: 0 },
          trends: { series: [], top_theaters: [], weak_signals: [] },
          theaters_pressure: [],
          top_entities: [],
          clusters: [],
          priority_alerts: [],
        });
      }
      if (url.includes("/api/ai/modules/cache")) {
        return jsonResponse({ cached: false, cache_key: "r1_narratives:24h", cached_at: null, data: null });
      }
      if (url.includes("/api/ai/sitrep-narratives")) {
        return jsonResponse({ detail: "Le moteur IA est actuellement désactivé." }, 503);
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchSitrep503);

    render(wrap(<SitrepView />));
    fireEvent.click(screen.getByRole("tab", { name: "Narratifs" }));
    fireEvent.click(await screen.findByRole("button", { name: /Analyser les narratifs \(24h\)|Analyser les narratifs$/i }));
    const alertR1 = await screen.findByRole("alert");
    expect(alertR1.textContent).toMatch(/IA désactivée ou indisponible \(503\)/i);
  });
});
