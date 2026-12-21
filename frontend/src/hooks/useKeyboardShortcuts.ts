import { useEffect } from "react";
import { type InfiniteData, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { useDeskStore } from "../stores/useDeskStore";
import type { ArticleDetail, ArticlesPageResponse } from "../types/api";
import { getCleanArticleUrl } from "../utils/safe";

/**
 * Garde de sécurité absolue pour les raccourcis clavier mono-touche :
 * NE JAMAIS intercepter Ctrl / Cmd / Alt (ex: Cmd+R, Ctrl+C, Ctrl+S, Ctrl+F),
 * ni la saisie dans un champ formulaire, ni l'état d'une modale `<dialog>` ouverte.
 */
export function shouldIgnoreKeyboardShortcut(e: Pick<KeyboardEvent, "ctrlKey" | "metaKey" | "altKey" | "target">): boolean {
  if (e.ctrlKey || e.metaKey || e.altKey) return true;
  const target = e.target as HTMLElement | null;
  if (target) {
    const tag = target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (target.isContentEditable) return true;
  }
  if (typeof document !== "undefined" && document.querySelector("dialog[open]")) {
    return true;
  }
  return false;
}

export function useKeyboardShortcuts(searchInputRef: React.RefObject<HTMLInputElement | null>) {
  const queryClient = useQueryClient();

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Palette de Commandes globale (Ctrl+K / Cmd+K) — accessible partout
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        const st = useDeskStore.getState();
        st.setShowCommandPalette(!st.showCommandPalette);
        return;
      }

      if (shouldIgnoreKeyboardShortcut(e)) return;

      const state = useDeskStore.getState();
      const key = e.key;

      // Aide raccourcis globale
      if (key === "?") {
        e.preventDefault();
        state.setShowShortcutsModal(true);
        return;
      }

      // Échap : quitte d'abord le mode Zen plein écran, sinon ferme le volet de lecture
      if (key === "Escape") {
        if (state.readerFullscreen) {
          state.setReaderFullscreen(false);
        } else if (state.selectedArticleId !== null) {
          state.selectArticle(null);
        }
        return;
      }

      // Les raccourcis suivants opèrent sur le Desk principal
      if (state.activeSection !== "desk") return;

      if (key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
        return;
      }

      if (key === "[") {
        e.preventDefault();
        state.toggleSidebar();
        return;
      }

      if (key === "1") {
        e.preventDefault();
        state.setLayout("cards");
        return;
      }
      if (key === "2") {
        e.preventDefault();
        state.setLayout("magazine");
        return;
      }
      if (key === "3") {
        e.preventDefault();
        state.setLayout("list");
        return;
      }

      if (key === "r") {
        e.preventDefault();
        api
          .triggerSync()
          .then((res) => state.pushToast(res.message || "Synchronisation lancée.", "success"))
          .catch((err: Error) => state.pushToast(err.message, "error"));
        return;
      }

      // Navigation j / k dans le flux courant
      if (key === "j" || key === "k") {
        const cached = queryClient.getQueryData<InfiniteData<ArticlesPageResponse>>(["articles", state.filters]);
        const items = cached?.pages.flatMap((p) => p.items) ?? [];
        if (items.length === 0) return;

        e.preventDefault();
        const curIdx = items.findIndex((a) => a.id === state.selectedArticleId);
        let nextIdx = 0;
        if (key === "j") {
          nextIdx = curIdx < 0 ? 0 : Math.min(curIdx + 1, items.length - 1);
        } else {
          nextIdx = curIdx <= 0 ? 0 : curIdx - 1;
        }
        state.selectArticle(items[nextIdx].id);
        return;
      }

      // Actions sur l'article sélectionné
      const selectedId = state.selectedArticleId;
      if (selectedId === null) return;

      if (key === "s") {
        e.preventDefault();
        api
          .toggleBookmark(selectedId)
          .then((res) => {
            queryClient.invalidateQueries({ queryKey: ["article", selectedId] });
            queryClient.invalidateQueries({ queryKey: ["articles"] });
            queryClient.invalidateQueries({ queryKey: ["stats"] });
            queryClient.invalidateQueries({ queryKey: ["bulletin"] });
            state.pushToast(res.message, res.is_bookmarked ? "success" : "info");
          })
          .catch((err: Error) => state.pushToast(err.message, "error"));
        return;
      }

      if (key === "m") {
        e.preventDefault();
        const detail = queryClient.getQueryData<ArticleDetail>(["article", selectedId]);
        const nextRead = detail ? !detail.is_read : true;
        api
          .setArticleRead(selectedId, nextRead)
          .then((res) => {
            queryClient.invalidateQueries({ queryKey: ["article", selectedId] });
            queryClient.invalidateQueries({ queryKey: ["articles"] });
            queryClient.invalidateQueries({ queryKey: ["stats"] });
            state.pushToast(res.is_read ? "Marqué comme lu." : "Marqué comme non lu.", "info");
          })
          .catch((err: Error) => state.pushToast(err.message, "error"));
        return;
      }

      if (key === "z") {
        e.preventDefault();
        state.setReaderFullscreen(!state.readerFullscreen);
        return;
      }

      if (key === "v") {
        const detail = queryClient.getQueryData<ArticleDetail>(["article", selectedId]);
        const href = getCleanArticleUrl(detail?.original_resolved_url || detail?.url);
        if (href !== "#") {
          e.preventDefault();
          window.open(href, "_blank", "noopener,noreferrer");
        }
        return;
      }

      if (key === "p") {
        e.preventDefault();
        window.open(`/api/articles/${selectedId}/fiche`, "_blank", "noopener,noreferrer");
        return;
      }

      if (key === "f") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("openveille:reader-action", { detail: "toggle-lang" }));
        return;
      }

      if (key === "e") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("openveille:reader-action", { detail: "extract-fulltext" }));
        return;
      }

      if (key === "t") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("openveille:reader-action", { detail: "toggle-tags" }));
        return;
      }

      if (key === "c") {
        e.preventDefault();
        window.dispatchEvent(new CustomEvent("openveille:reader-action", { detail: "copy-flash" }));
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [queryClient, searchInputRef]);
}
