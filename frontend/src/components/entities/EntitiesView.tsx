import { useState } from "react";
import { LayoutGrid, Network, Plus, RefreshCw, Search, Trash2, Users } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { sanitizeHexColor } from "../../utils/safe";
import { ModalDialog } from "../ui/ModalDialog";
import { EntityGraphPanel } from "./EntityGraphPanel";

const CATEGORIES = ["Toutes", "Leader", "Faction", "Infrastructure", "Organisation", "Région"];

export function EntitiesView() {
  const [viewMode, setViewMode] = useState<"directory" | "graph">("directory");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("Toutes");
  const [addOpen, setAddOpen] = useState(false);

  const [canonicalName, setCanonicalName] = useState("");
  const [alias, setAlias] = useState("");
  const [entCat, setEntCat] = useState("Leader");
  const [entColor, setEntColor] = useState("#3b82f6");
  const [entRole, setEntRole] = useState("");

  const openEntityDossier = useDeskStore((s) => s.openEntityDossier);
  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const dirQuery = useQuery({
    queryKey: ["entities-directory"],
    queryFn: () => api.getEntitiesDirectory(14),
  });

  const aliasesQuery = useQuery({
    queryKey: ["entity-aliases"],
    queryFn: () => api.getEntityAliases(),
  });

  const addAliasMut = useMutation({
    mutationFn: () =>
      api.createEntityAlias({
        canonical_name: canonicalName.trim(),
        alias: alias.trim(),
        category: entCat,
        color: entColor,
        entity_role: entRole.trim(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["entities-directory"] });
      queryClient.invalidateQueries({ queryKey: ["entity-aliases"] });
      pushToast(`Alias « ${alias} » ajouté sur la cible « ${canonicalName} ».`, "success");
      setCanonicalName("");
      setAlias("");
      setEntRole("");
      setAddOpen(false);
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const delAliasMut = useMutation({
    mutationFn: (id: number) => api.deleteEntityAlias(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["entities-directory"] });
      queryClient.invalidateQueries({ queryKey: ["entity-aliases"] });
      pushToast("Alias supprimé.", "info");
    },
  });

  const reindexMut = useMutation({
    mutationFn: () => api.reindexEntities(),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["entities-directory"] });
      queryClient.invalidateQueries({ queryKey: ["articles"] });
      pushToast(res.message, "success");
    },
  });

  const items = (dirQuery.data ?? []).filter((it) => {
    const matchCat = category === "Toutes" || it.category === category;
    const q = search.trim().toLowerCase();
    const matchSearch =
      !q ||
      it.canonical_name.toLowerCase().includes(q) ||
      it.entity_role.toLowerCase().includes(q) ||
      it.aliases.some((a) => a.toLowerCase().includes(q));
    return matchCat && matchSearch;
  });

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-7xl mx-auto w-full space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
            <Users className="h-5 w-5 text-sky-400" aria-hidden="true" />
            Répertoire des Cibles &amp; Entités Stratégiques (NER Multilingue)
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Cliquez sur une cible pour ouvrir sa Fiche Dossier (timeline 14 jours, co-occurrences, sources et dépêches).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div role="tablist" className="flex rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "directory"}
              onClick={() => setViewMode("directory")}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold ${
                viewMode === "directory" ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
              }`}
            >
              <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />
              Répertoire
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "graph"}
              onClick={() => setViewMode("graph")}
              className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold ${
                viewMode === "graph" ? "bg-sky-600 text-white" : "text-slate-300 hover:text-white"
              }`}
            >
              <Network className="h-3.5 w-3.5" aria-hidden="true" />
              Graphe Relationnel
            </button>
          </div>

          <button
            type="button"
            onClick={() => reindexMut.mutate()}
            disabled={reindexMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${reindexMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
            Réindexer NER (VO + VF)
          </button>
          <button
            type="button"
            onClick={() => setAddOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            Nouvelle cible / alias
          </button>
        </div>
      </div>

      {viewMode === "graph" ? (
        <EntityGraphPanel days={14} />
      ) : (
        <>
      {/* Filtres */}
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filtrer par nom, alias arabe/latin ou rôle..."
            className="w-full rounded-lg border border-slate-800 bg-slate-900 py-1.5 pl-9 pr-3 text-xs text-slate-100"
          />
        </div>
        <div className="flex flex-wrap gap-1">
          {CATEGORIES.map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCategory(c)}
              className={`rounded-lg px-2.5 py-1 text-xs font-semibold ${
                category === c ? "bg-sky-600 text-white" : "bg-slate-900 text-slate-300 border border-slate-800 hover:bg-slate-800"
              }`}
            >
              {c}
            </button>
          ))}
        </div>
      </div>

      {/* Grille des Fiches Cibles */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
        {items.map((ent) => (
          <button
            key={ent.canonical_name}
            type="button"
            onClick={() => openEntityDossier(ent.canonical_name)}
            className="text-left rounded-xl border border-slate-800 bg-slate-900/75 p-4 hover:border-sky-500/60 transition-all flex flex-col gap-2"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <span
                  className="h-3 w-3 rounded-full shrink-0"
                  style={{ backgroundColor: sanitizeHexColor(ent.color) }}
                />
                <h2 className="text-sm font-bold text-slate-100">{ent.canonical_name}</h2>
              </div>
              <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-300">
                {ent.category}
              </span>
            </div>

            {ent.entity_role && <p className="text-xs text-slate-400">{ent.entity_role}</p>}

            <div className="flex flex-wrap gap-1 mt-1">
              {ent.aliases.slice(0, 6).map((a) => (
                <span key={a} className="rounded border border-slate-800 bg-slate-950 px-1.5 py-0.5 text-[10px] text-slate-300">
                  {a}
                </span>
              ))}
            </div>

            <div className="mt-auto pt-2 border-t border-slate-800/70 flex items-center justify-between text-[11px] text-slate-400">
              <span>
                <strong className="text-sky-300">{ent.mentions_24h}</strong> / 24h •{" "}
                <strong className="text-slate-200">{ent.mentions_period}</strong> / 14j
              </span>
              <span className="text-sky-400 font-semibold">Ouvrir dossier →</span>
            </div>
          </button>
        ))}
      </div>

      {/* Table compacte des alias enregistrés (pour suppression rapide) */}
      {aliasesQuery.data && aliasesQuery.data.length > 0 && (
        <details className="rounded-xl border border-slate-800 bg-slate-900/50 p-4">
          <summary className="cursor-pointer text-xs font-bold text-slate-300">
            Gérer les {aliasesQuery.data.length} alias bruts configurés (FR / EN / AR / AM / SO)
          </summary>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th scope="col" className="py-1.5 pr-3">Cible canonique</th>
                  <th scope="col" className="py-1.5 pr-3">Alias détecté</th>
                  <th scope="col" className="py-1.5 pr-3">Catégorie</th>
                  <th scope="col" className="py-1.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {aliasesQuery.data.map((al) => (
                  <tr key={al.id}>
                    <td className="py-1.5 pr-3 font-semibold text-slate-200">{al.canonical_name}</td>
                    <td className="py-1.5 pr-3 font-mono text-sky-300">{al.alias}</td>
                    <td className="py-1.5 pr-3 text-slate-400">{al.category}</td>
                    <td className="py-1.5 text-right">
                      <button
                        type="button"
                        onClick={() => delAliasMut.mutate(al.id)}
                        aria-label={`Supprimer l'alias ${al.alias}`}
                        className="rounded p-1 text-slate-400 hover:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
        </>
      )}

      {/* Modale Ajout Alias */}
      <ModalDialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title="Ajouter une Cible ou un Alias Stratégique"
        subtitle="Supporte le français, l'anglais, l'arabe, l'amharique et le somali."
        maxWidthClass="w-full max-w-md"
      >
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (canonicalName.trim() && alias.trim()) addAliasMut.mutate();
          }}
        >
          <div>
            <label htmlFor="ent-canon" className="block text-xs font-semibold text-slate-300 mb-1">
              Nom canonique de la cible *
            </label>
            <input
              id="ent-canon"
              required
              value={canonicalName}
              onChange={(e) => setCanonicalName(e.target.value)}
              placeholder="ex: Houthis / Ansar Allah"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="ent-alias" className="block text-xs font-semibold text-slate-300 mb-1">
              Terme / Alias exact à détecter *
            </label>
            <input
              id="ent-alias"
              required
              value={alias}
              onChange={(e) => setAlias(e.target.value)}
              placeholder="ex: الحوثي ou Abdel Malik al-Houthi"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="ent-cat" className="block text-xs font-semibold text-slate-300 mb-1">
                Catégorie
              </label>
              <select
                id="ent-cat"
                value={entCat}
                onChange={(e) => setEntCat(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100"
              >
                {CATEGORIES.filter((c) => c !== "Toutes").map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ent-col" className="block text-xs font-semibold text-slate-300 mb-1">
                Couleur
              </label>
              <input
                id="ent-col"
                type="color"
                value={entColor}
                onChange={(e) => setEntColor(e.target.value)}
                className="h-9 w-full cursor-pointer rounded border border-slate-700 bg-slate-950"
              />
            </div>
          </div>
          <div>
            <label htmlFor="ent-role" className="block text-xs font-semibold text-slate-300 mb-1">
              Rôle / Fonction (affiché sur la Fiche Cible)
            </label>
            <input
              id="ent-role"
              value={entRole}
              onChange={(e) => setEntRole(e.target.value)}
              placeholder="ex: Chef de mouvement armé / Infrastructure portuaire"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setAddOpen(false)}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300"
            >
              Annuler
            </button>
            <button
              type="submit"
              disabled={addAliasMut.isPending}
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Enregistrer
            </button>
          </div>
        </form>
      </ModalDialog>
    </main>
  );
}
