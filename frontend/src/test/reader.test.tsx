import { act } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReaderPane } from "../components/desk/ReaderPane";
import { useDeskStore } from "../stores/useDeskStore";

describe("ReaderPane — ouverture/fermeture sans crash React Hooks", () => {
  let container: HTMLDivElement;

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    useDeskStore.setState({ selectedArticleId: null, readerFullscreen: false, autoTranslateEnabled: false });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/tags")) {
          return new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            id: 42,
            title: "IGAD summit in Djibouti",
            title_fr: "Sommet de l'IGAD à Djibouti",
            summary: "Résumé de test",
            content_clean: "Full text content",
            content_fr: "Contenu intégral traduit en français.",
            url: "https://www.lanation.dj/article-42",
            source_name: "La Nation",
            published_at: "2026-12-15T06:00:00Z",
            engine: "direct",
            is_read: true,
            is_bookmarked: false,
            is_sanctuarized: false,
            translation_status: "completed",
            reading_time_min: 2,
            reliability_score: "A1",
            analyst_note: "",
            corroboration_count: 0,
            tags: [],
            entities: [],
            corroborated_articles: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      })
    );
  });

  afterEach(() => {
    container.remove();
    vi.unstubAllGlobals();
  });

  it("transitionne proprement de null -> article sélectionné -> null sans erreur de hooks", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const root = createRoot(container);

    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <ReaderPane />
        </QueryClientProvider>
      );
    });
    expect(container.innerHTML).toBe("");

    await act(async () => {
      useDeskStore.getState().selectArticle(42);
    });
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });

    expect(container.textContent).toContain("Sommet de l'IGAD à Djibouti");
    expect(container.textContent).toContain("Contenu intégral traduit en français.");
    // Bouton unique « Retenir · Revue » synchronisé — aucun doublon « Proposer à la Revue »
    expect(container.textContent).toContain("Retenir · Revue");
    expect(container.textContent).not.toContain("Proposer à la Revue");

    await act(async () => {
      useDeskStore.getState().selectArticle(null);
    });
    expect(container.innerHTML).toBe("");

    await act(async () => {
      root.unmount();
    });
  });
});
