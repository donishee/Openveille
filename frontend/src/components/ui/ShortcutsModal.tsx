import { useDeskStore } from "../../stores/useDeskStore";
import { ModalDialog } from "./ModalDialog";

const SHORTCUT_GROUPS: Array<{ title: string; items: Array<{ keys: string; desc: string }> }> = [
  {
    title: "Navigation & Affichage Desk",
    items: [
      { keys: "Ctrl+K / ⌘K", desc: "Ouvrir la Palette de Commandes globale" },
      { keys: "j / k", desc: "Dépêche suivante / précédente" },
      { keys: "/", desc: "Activer la recherche plein texte FTS5" },
      { keys: "[", desc: "Afficher ou replier la barre latérale" },
      { keys: "1 / 2 / 3", desc: "Basculer Vue Grille / Magazine / Liste" },
      { keys: "r", desc: "Déclencher une synchronisation immédiate" },
      { keys: "?", desc: "Afficher cette aide des raccourcis" },
    ],
  },
  {
    title: "Actions Lecteur & Qualification SDAT",
    items: [
      { keys: "s", desc: "Retenir / retirer de la Revue de Presse SDAT" },
      { keys: "m", desc: "Basculer l'état Lu / Non lu" },
      { keys: "f", desc: "Basculer Traduction VF / Version Originale" },
      { keys: "e", desc: "Extraire le texte intégral + traduire" },
      { keys: "t", desc: "Ouvrir le sélecteur de tags tactiques" },
      { keys: "c", desc: "Copier la Fiche Flash dans le presse-papiers" },
      { keys: "p", desc: "Ouvrir la Fiche d'Incident A4 officielle" },
      { keys: "v", desc: "Ouvrir la source originale dans un onglet" },
      { keys: "z", desc: "Activer / quitter le mode Zen plein écran" },
      { keys: "Échap", desc: "Quitter le mode Zen ou fermer le lecteur" },
    ],
  },
];

export function ShortcutsModal() {
  const open = useDeskStore((s) => s.showShortcutsModal);
  const setOpen = useDeskStore((s) => s.setShowShortcutsModal);

  return (
    <ModalDialog
      open={open}
      onClose={() => setOpen(false)}
      title="Raccourcis clavier — OpenVeille V9.5 · SDAT"
      subtitle="Conçus pour le triage rapide façon Inoreader sans jamais bloquer Cmd/Ctrl+C, Cmd/Ctrl+R ou la saisie."
      maxWidthClass="w-full max-w-2xl"
    >
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {SHORTCUT_GROUPS.map((grp) => (
          <section key={grp.title} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-sky-300 mb-3">{grp.title}</h2>
            <ul className="space-y-2">
              {grp.items.map((item) => (
                <li key={item.keys} className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-slate-300">{item.desc}</span>
                  <kbd className="rounded-md border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[11px] font-bold text-slate-100 shrink-0">
                    {item.keys}
                  </kbd>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </ModalDialog>
  );
}
