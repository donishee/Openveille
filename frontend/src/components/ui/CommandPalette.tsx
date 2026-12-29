import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bell,
  BookOpen,
  Bot,
  Briefcase,
  Bug,
  Compass,
  CornerDownLeft,
  Cpu,
  FileSearch,
  Film,
  Fingerprint,
  Folder,
  Globe,
  Globe2,
  GlobeLock,
  HelpCircle,
  Languages,
  LayoutList,
  Newspaper,
  Radar,
  RefreshCw,
  Rss,
  Scale,
  ScanFace,
  ScanSearch,
  Search,
  Shield,
  ShieldAlert,
  Terminal,
  UserSearch,
  Users,
  X,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { useSocmintStore } from "../../stores/useSocmintStore";

interface PaletteItem {
  id: string;
  group: "Navigation" | "Cyber & SOCMINT" | "Théâtres" | "Actions";
  label: string;
  hint: string;
  keywords: string;
  icon: typeof Search;
  run: () => void;
}

/**
 * Palette de Commandes souveraine (Ctrl+K / Cmd+K) fondée sur `<dialog>` natif (Modern Web Guidance).
 * Accès < 1s à n'importe quel module, atelier Cyber/SOCMINT, théâtre géopolitique ou recherche FTS5.
 */
export function CommandPalette() {
  const open = useDeskStore((s) => s.showCommandPalette);
  const setOpen = useDeskStore((s) => s.setShowCommandPalette);
  const setActiveSection = useDeskStore((s) => s.setActiveSection);
  const setActiveCyberTab = useDeskStore((s) => s.setActiveCyberTab);
  const resetAllFilters = useDeskStore((s) => s.resetAllFilters);
  const patchFilters = useDeskStore((s) => s.patchFilters);
  const autoTranslateEnabled = useDeskStore((s) => s.autoTranslateEnabled);
  const setAutoTranslateEnabled = useDeskStore((s) => s.setAutoTranslateEnabled);
  const density = useDeskStore((s) => s.density);
  const toggleDensity = useDeskStore((s) => s.toggleDensity);
  const setShowShortcutsModal = useDeskStore((s) => s.setShowShortcutsModal);
  const pushToast = useDeskStore((s) => s.pushToast);
  const setSocmintSubTab = useSocmintStore((s) => s.setSubTab);
  const queryClient = useQueryClient();

  const dialogRef = useRef<HTMLDialogElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);

  const { data: folders = [] } = useQuery({
    queryKey: ["folders"],
    queryFn: ({ signal }) => api.getFolders(signal),
    enabled: open,
    staleTime: 30_000,
  });

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open && !el.open) {
      setQuery("");
      setActiveIdx(0);
      el.showModal();
      window.setTimeout(() => inputRef.current?.focus(), 10);
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    const onClose = () => setOpen(false);
    el.addEventListener("close", onClose);
    return () => el.removeEventListener("close", onClose);
  }, [setOpen]);

  const closeAnd = (fn: () => void) => {
    setOpen(false);
    fn();
  };

  const allItems = useMemo<PaletteItem[]>(() => {
    const navItems: PaletteItem[] = [
      { id: "nav-desk", group: "Navigation", label: "Desk Principal — Veille Géopolitique", hint: "Flux FTS5 & Triage", keywords: "desk accueil articles depeches flux", icon: Newspaper, run: () => setActiveSection("desk") },
      { id: "nav-jarvis", group: "Navigation", label: "Copilote Jarvis — Concordance & Menaces Djibouti", hint: "Mode Jarvis V9.5", keywords: "jarvis copilote concordance menaces djibouti briefing budget", icon: Bot, run: () => setActiveSection("jarvis") },
      { id: "nav-map", group: "Navigation", label: "Carte Tactique — Corne & Mer Rouge", hint: "Géolocalisation foyers", keywords: "carte map geo djibouti mer rouge", icon: Globe2, run: () => setActiveSection("map") },
      { id: "nav-cyber", group: "Navigation", label: "Cellule Cyber, SOCMINT & Forensique", hint: "Console V9.5", keywords: "cyber cti osint socmint", icon: ShieldAlert, run: () => setActiveSection("cyber") },
      { id: "nav-cases", group: "Navigation", label: "Dossiers d'Enquête SDAT", hint: "Affaires & scellés", keywords: "dossiers cases enquetes judiciaire", icon: Briefcase, run: () => setActiveSection("cases") },
      { id: "nav-sitrep", group: "Navigation", label: "SITREP & Synthèse Stratégique", hint: "Briefing matinal & RAG", keywords: "sitrep rapport synthese mensuel", icon: Radar, run: () => setActiveSection("sitrep") },
      { id: "nav-entities", group: "Navigation", label: "Répertoire des Cibles & Graphe", hint: "Acteurs & alias NER", keywords: "cibles entites acteurs graphe", icon: Users, run: () => setActiveSection("entities") },
      { id: "nav-bulletin", group: "Navigation", label: "Atelier Revue de Presse SDAT", hint: "Export DOCX / PDF A4", keywords: "revue bulletin presse docx pdf", icon: BookOpen, run: () => setActiveSection("bulletin") },
      { id: "nav-sources", group: "Navigation", label: "Gestion des Sources & Santé RSS", hint: "RSS, Telegram, Web Feeds", keywords: "sources rss telegram opml sante", icon: Rss, run: () => setActiveSection("sources") },
      { id: "nav-rules", group: "Navigation", label: "Règles, Alertes & Notifications", hint: "Déclencheurs automatiques", keywords: "alertes regles notifications webhooks", icon: Bell, run: () => setActiveSection("rules") },
      { id: "nav-ai", group: "Navigation", label: "Paramètres IA & Traduction Locale", hint: "Ollama / NLLB / Auto-FR", keywords: "ia ai ollama nllb traduction parametres", icon: Cpu, run: () => setActiveSection("ai") },
    ];

    const cyberItems: PaletteItem[] = [
      {
        id: "cyb-fb",
        group: "Cyber & SOCMINT",
        label: "Pages Facebook Publiques — Coffre Médias & Identity Drift",
        hint: "SOCMINT V9.5",
        keywords: "facebook pages fb drift suppressions coffre medias socmint",
        icon: Globe,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("socmint");
          setSocmintSubTab("facebook");
        },
      },
      {
        id: "cyb-hunt",
        group: "Cyber & SOCMINT",
        label: "Chasseur de Pseudos & Empreintes (62 plateformes)",
        hint: "SOCMINT",
        keywords: "chasseur pseudo username email maigret sockpuppet",
        icon: UserSearch,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("socmint");
          setSocmintSubTab("username");
        },
      },
      {
        id: "cyb-avatar",
        group: "Cyber & SOCMINT",
        label: "Autopsie Forensique d'Avatar (YuNet / FFT / C2PA)",
        hint: "Anti-Avatar",
        keywords: "avatar gan ia stylegan yunet fft c2pa photo",
        icon: ScanFace,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("socmint");
          setSocmintSubTab("avatar");
        },
      },
      {
        id: "cyb-stylo",
        group: "Cyber & SOCMINT",
        label: "Stylométrie Würzburg & Chronobiologie 24h×7j",
        hint: "Attribution",
        keywords: "stylometrie chronobiologie fuseau horaire attribution",
        icon: Fingerprint,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("socmint");
          setSocmintSubTab("stylometry");
        },
      },
      {
        id: "cyb-verify",
        group: "Cyber & SOCMINT",
        label: "Vérification Image & Vidéo Inversée",
        hint: "TinEye / Yandex / OCR",
        keywords: "verification image video inversee fake news recyclee",
        icon: ScanSearch,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("verify");
        },
      },
      {
        id: "cyb-videos",
        group: "Cyber & SOCMINT",
        label: "Archiveur Vidéo HD Probatoire (SHA-256)",
        hint: "TikTok / FB / YouTube",
        keywords: "video telecharger archive yt-dlp hd",
        icon: Film,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("videos");
        },
      },
      {
        id: "cyb-pivot",
        group: "Cyber & SOCMINT",
        label: "Pivot OSINT & Générateur de Dorks",
        hint: "Wayback / Recoupement",
        keywords: "pivot dorks wayback google osint",
        icon: Compass,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("pivot");
        },
      },
      {
        id: "cyb-sanctions",
        group: "Cyber & SOCMINT",
        label: "Sanctions ONU / OFAC / UE (Base Offline)",
        hint: "Criblage hors-ligne",
        keywords: "sanctions onu ofac gel avoirs terrorisme",
        icon: Scale,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("sanctions");
        },
      },
      {
        id: "cyb-radar",
        group: "Cyber & SOCMINT",
        label: "Radar CVE, CISA KEV & Ransomware",
        hint: "Veille Vulnérabilités",
        keywords: "cve kev ransomware cert anssi vulnerabilites",
        icon: Bug,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("radar");
        },
      },
      {
        id: "cyb-iocs",
        group: "Cyber & SOCMINT",
        label: "Indicateurs IOC Défangés (STIX / MISP)",
        hint: "IPv4 / Domaines / Hashes",
        keywords: "ioc stix misp ipv4 domaine sha256 crypto",
        icon: Terminal,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("iocs");
        },
      },
      {
        id: "cyb-surface",
        group: "Cyber & SOCMINT",
        label: "Surveillance Surface .dj & Domaines Lookalike",
        hint: "crt.sh / Phishing",
        keywords: "surface dj phishing domaines lookalike crt",
        icon: GlobeLock,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("surface");
        },
      },
      {
        id: "cyb-evidence",
        group: "Cyber & SOCMINT",
        label: "Coffre Preuves Scellées & Forensique EXIF/PDF",
        hint: "Chaîne probante SHA-256",
        keywords: "preuves scelles exif pdf sha256 forensique",
        icon: FileSearch,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("evidence");
        },
      },
      {
        id: "cyb-opsec",
        group: "Cyber & SOCMINT",
        label: "Posture OPSEC, Mode Souverain & Journal Audit",
        hint: "Sécurité & Intégrité",
        keywords: "opsec souverain strict audit journal securite",
        icon: Shield,
        run: () => {
          setActiveSection("cyber");
          setActiveCyberTab("opsec");
        },
      },
    ];

    const theaterItems: PaletteItem[] = folders.map((f) => ({
      id: `folder-${f.id}`,
      group: "Théâtres",
      label: f.name,
      hint: `${f.count_48h || f.articles_count} dépêche(s)`,
      keywords: `theatre dossier zone ${f.name.toLowerCase()}`,
      icon: Folder,
      run: () => {
        setActiveSection("desk");
        resetAllFilters(true);
        patchFilters({ folderId: f.id });
      },
    }));

    const actionItems: PaletteItem[] = [
      {
        id: "act-sync",
        group: "Actions",
        label: "Synchroniser tous les flux OSINT maintenant",
        hint: "Raccourci r",
        keywords: "synchroniser actualiser refresh collecte flux",
        icon: RefreshCw,
        run: () => {
          api
            .triggerSync()
            .then((res) => {
              pushToast(res.message || "Synchronisation lancée.", "success");
              window.setTimeout(() => {
                queryClient.invalidateQueries({ queryKey: ["articles"] });
                queryClient.invalidateQueries({ queryKey: ["stats"] });
              }, 3500);
            })
            .catch((e: Error) => pushToast(e.message, "error"));
        },
      },
      {
        id: "act-density",
        group: "Actions",
        label: density === "compact" ? "Passer en affichage Confort" : "Passer en affichage Compact Ops",
        hint: `Actuel : ${density === "compact" ? "Compact" : "Confort"}`,
        keywords: "densite compact confort affichage ops",
        icon: LayoutList,
        run: () => {
          toggleDensity();
          pushToast(
            density === "compact" ? "Affichage Confort activé." : "Affichage Compact Ops activé.",
            "info"
          );
        },
      },
      {
        id: "act-autofr",
        group: "Actions",
        label: autoTranslateEnabled ? "Désactiver la traduction Auto-FR" : "Activer la traduction Auto-FR",
        hint: autoTranslateEnabled ? "Actif" : "Inactif",
        keywords: "traduction auto fr francais langue",
        icon: Languages,
        run: () => setAutoTranslateEnabled(!autoTranslateEnabled),
      },
      {
        id: "act-shortcuts",
        group: "Actions",
        label: "Afficher l'aide des raccourcis clavier",
        hint: "Touche ?",
        keywords: "raccourcis aide clavier shortcuts",
        icon: HelpCircle,
        run: () => setShowShortcutsModal(true),
      },
    ];

    return [...navItems, ...cyberItems, ...theaterItems, ...actionItems];
  }, [
    folders,
    density,
    autoTranslateEnabled,
    setActiveSection,
    setActiveCyberTab,
    setSocmintSubTab,
    resetAllFilters,
    patchFilters,
    toggleDensity,
    setAutoTranslateEnabled,
    setShowShortcutsModal,
    pushToast,
    queryClient,
  ]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allItems.slice(0, 14);
    const terms = q.split(/\s+/).filter(Boolean);
    const matches = allItems.filter((item) => {
      const hay = `${item.label} ${item.hint} ${item.keywords} ${item.group}`.toLowerCase();
      return terms.every((t) => hay.includes(t));
    });
    // Ajouter option de recherche FTS5 directe sur le Desk
    matches.push({
      id: "direct-fts5",
      group: "Actions",
      label: `Rechercher « ${query.trim()} » dans les dépêches (FTS5)`,
      hint: "Recherche plein texte Desk",
      keywords: q,
      icon: Search,
      run: () => {
        setActiveSection("desk");
        patchFilters({ search: query.trim() });
      },
    });
    return matches.slice(0, 16);
  }, [allItems, query, setActiveSection, patchFilters]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIdx((i) => (filtered.length > 0 ? (i + 1) % filtered.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIdx((i) => (filtered.length > 0 ? (i - 1 + filtered.length) % filtered.length : 0));
    } else if (e.key === "Enter" && filtered[activeIdx]) {
      e.preventDefault();
      closeAnd(filtered[activeIdx].run);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      aria-label="Palette de commandes OpenVeille"
      className="ov-dialog w-full max-w-2xl"
      {...({ closedby: "any" } as Record<string, string>)}
    >
      <div className="flex items-center gap-2.5 border-b border-[#2f343c] bg-[#111418] px-4 py-3">
        <Search className="h-4 w-4 text-[#8f99a8] shrink-0" aria-hidden="true" />
        <input
          ref={inputRef}
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Aller à un module, atelier Cyber/SOCMINT, théâtre ou rechercher en FTS5..."
          className="flex-1 bg-transparent text-sm text-[#f6f7f9] placeholder:text-[#738091] focus:outline-none"
        />
        <kbd className="hidden sm:inline-block rounded border border-[#2f343c] bg-[#1c2127] px-1.5 py-0.5 font-mono text-[10px] text-[#8f99a8]">
          ESC
        </kbd>
        <button
          type="button"
          onClick={() => dialogRef.current?.close()}
          aria-label="Fermer la palette de commandes"
          className="rounded p-1 text-[#8f99a8] hover:bg-[#252a31] hover:text-white"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>

      <div className="max-h-[60dvh] overflow-y-auto p-2 bg-[#1c2127]">
        {filtered.length === 0 ? (
          <p className="py-8 text-center text-xs text-[#8f99a8]">Aucune commande trouvée.</p>
        ) : (
          <ul role="listbox" aria-label="Commandes disponibles" className="space-y-0.5">
            {filtered.map((item, idx) => {
              const Icon = item.icon;
              const selected = idx === activeIdx;
              const prevGroup = idx > 0 ? filtered[idx - 1].group : null;
              const showGroup = item.group !== prevGroup;
              return (
                <li key={item.id}>
                  {showGroup && (
                    <div className="px-2.5 pt-2 pb-1 text-[10px] font-medium uppercase tracking-[0.08em] text-[#738091]">
                      {item.group}
                    </div>
                  )}
                  <button
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => closeAnd(item.run)}
                    className={`w-full flex items-center justify-between gap-3 rounded-[4px] px-3 py-2 text-left text-xs transition-colors ${
                      selected
                        ? "bg-[#252a31] text-[#f6f7f9]"
                        : "text-[#abb3bf] hover:bg-[#252a31]/60"
                    }`}
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <Icon
                        className={`h-4 w-4 shrink-0 ${selected ? "text-[#4c90f0]" : "text-[#738091]"}`}
                        aria-hidden="true"
                      />
                      <span className="font-medium truncate">{item.label}</span>
                    </span>
                    <span className="flex items-center gap-1.5 shrink-0 text-[11px] text-[#738091]">
                      <span>{item.hint}</span>
                      {selected && <CornerDownLeft className="h-3 w-3 text-[#4c90f0]" aria-hidden="true" />}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="border-t border-[#2f343c] bg-[#111418] px-4 py-2 flex items-center justify-between text-[11px] text-[#738091]">
        <span>↑ ↓ sélectionner · Entrée exécuter</span>
        <span className="ov-mono">OpenVeille v9.5</span>
      </div>
    </dialog>
  );
}
