import { beforeEach, describe, expect, it } from "vitest";
import { shouldIgnoreKeyboardShortcut } from "../hooks/useKeyboardShortcuts";
import { useDeskStore } from "../stores/useDeskStore";
import { detectTtsLang, getCleanArticleUrl, sanitizeHexColor } from "../utils/safe";

describe("Utilitaires sécurité & URL", () => {
  it("bloque strictement les schémas dangereux (javascript:, data:, vbscript:)", () => {
    expect(getCleanArticleUrl("javascript:alert(1)")).toBe("#");
    expect(getCleanArticleUrl("JAVASCRIPT:alert(document.cookie)")).toBe("#");
    expect(getCleanArticleUrl("data:text/html,<script>alert(1)</script>")).toBe("#");
    expect(getCleanArticleUrl("vbscript:msgbox(1)")).toBe("#");
    expect(getCleanArticleUrl("file:///etc/passwd")).toBe("#");
    expect(getCleanArticleUrl("")).toBe("#");
    expect(getCleanArticleUrl(null)).toBe("#");
  });

  it("déballe consent.google.com et refuse un continue=javascript:", () => {
    const good = "https://consent.google.com/m?continue=https%3A%2F%2Fwww.rfi.fr%2Ffr%2Fafrique%2Fdjibouti";
    expect(getCleanArticleUrl(good)).toBe("https://www.rfi.fr/fr/afrique/djibouti");

    const evil = "https://consent.google.com/m?continue=javascript%3Aalert(1)";
    expect(getCleanArticleUrl(evil)).toBe("#");
  });

  it("valide les couleurs hexadécimales pour éviter l'injection CSS", () => {
    expect(sanitizeHexColor("#ef4444")).toBe("#ef4444");
    expect(sanitizeHexColor("#0af")).toBe("#0af");
    expect(sanitizeHexColor("red; background:url(javascript:alert(1))")).toBe("#3b82f6");
    expect(sanitizeHexColor(undefined, "#10b981")).toBe("#10b981");
  });

  it("détecte la langue TTS selon le mode VF/VO et le script", () => {
    expect(detectTtsLang("Djibouti security meeting", true)).toBe("fr-FR");
    expect(detectTtsLang("جيبوتي والبحر الأحمر", false)).toBe("ar-SA");
    expect(detectTtsLang("ጂቡቲ እና ኢትዮጵያ", false)).toBe("am-ET");
    expect(detectTtsLang("The security forces met the president", false)).toBe("en-US");
  });
});

describe("Store Zustand useDeskStore", () => {
  beforeEach(() => {
    useDeskStore.getState().resetAllFilters(false);
    useDeskStore.setState({ expandedFolders: [], selectedArticleId: null });
  });

  it("resetAllFilters efface tous les filtres y compris source, reliability, entity, hasNote et engine", () => {
    const store = useDeskStore.getState();
    store.patchFilters({
      source: "La Nation",
      reliability: "A1",
      entity: "Al-Shabaab",
      hasNote: true,
      engine: "telegram",
      corroboratedOnly: true,
      clusterId: "cluster-123",
      search: "Doraleh",
    });

    expect(useDeskStore.getState().filters.source).toBe("La Nation");
    useDeskStore.getState().resetAllFilters(false);

    const f = useDeskStore.getState().filters;
    expect(f.source).toBeNull();
    expect(f.reliability).toBe("");
    expect(f.entity).toBeNull();
    expect(f.hasNote).toBeNull();
    expect(f.engine).toBeNull();
    expect(f.corroboratedOnly).toBe(false);
    expect(f.clusterId).toBeNull();
    expect(f.search).toBe("");
  });

  it("préserve l'état des dossiers dépliés sans perte", () => {
    useDeskStore.getState().toggleFolderExpanded(42);
    useDeskStore.getState().toggleFolderExpanded(7);
    expect(useDeskStore.getState().expandedFolders).toEqual([42, 7]);
    useDeskStore.getState().toggleFolderExpanded(42);
    expect(useDeskStore.getState().expandedFolders).toEqual([7]);
  });
});

describe("Garde raccourcis clavier (non-interception navigateur)", () => {
  it("ignore les combinaisons Ctrl/Cmd/Alt", () => {
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: true, metaKey: false, altKey: false, target: document.body })).toBe(true);
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: true, altKey: false, target: document.body })).toBe(true);
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: false, altKey: true, target: document.body })).toBe(true);
  });

  it("ignore la saisie dans input/textarea/select mais accepte une touche simple sur body", () => {
    const input = document.createElement("input");
    const textarea = document.createElement("textarea");
    const select = document.createElement("select");
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: false, altKey: false, target: input })).toBe(true);
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: false, altKey: false, target: textarea })).toBe(true);
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: false, altKey: false, target: select })).toBe(true);
    expect(shouldIgnoreKeyboardShortcut({ ctrlKey: false, metaKey: false, altKey: false, target: document.body })).toBe(false);
  });
});
