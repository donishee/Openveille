import { useEffect, useState } from "react";
import { CheckCircle2, Languages, RefreshCw, ShieldCheck, Terminal } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";

type TrProvider = "local_nllb" | "ollama" | "unofficial_legacy" | "disabled";

export function TranslationSettingsPanel() {
  const [provider, setProvider] = useState<TrProvider>("unofficial_legacy");
  const [allowFallback, setAllowFallback] = useState(true);
  const [disableMyMemory, setDisableMyMemory] = useState(true);
  const [twoSpeed, setTwoSpeed] = useState(true);
  const [modelDir, setModelDir] = useState("./models/nllb-200-distilled-600M-ct2-int8");
  const [nllbUrl, setNllbUrl] = useState("");

  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const trQuery = useQuery({
    queryKey: ["translation-status"],
    queryFn: () => api.getTranslationStatus(),
  });

  useEffect(() => {
    const st = trQuery.data;
    if (st) {
      setProvider(st.provider);
      setAllowFallback(st.allow_unofficial_fallback);
      setDisableMyMemory(st.disable_mymemory);
      setTwoSpeed(st.two_speed);
      setModelDir(st.nllb.model_dir || "./models/nllb-200-distilled-600M-ct2-int8");
      setNllbUrl(st.nllb.http_base_url || "");
    }
  }, [trQuery.data]);

  const saveMut = useMutation({
    mutationFn: () =>
      api.updateTranslationSettings({
        provider,
        allow_unofficial_fallback: allowFallback,
        disable_mymemory: disableMyMemory,
        two_speed: twoSpeed,
        nllb_model_dir: modelDir.trim(),
        nllb_base_url: nllbUrl.trim(),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["translation-status"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      pushToast("Politique de traduction souveraine enregistrée.", "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const retryFailedMut = useMutation({
    mutationFn: () => api.retryFailedTranslations(),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["translation-status"] });
      queryClient.invalidateQueries({ queryKey: ["stats"] });
      pushToast(res.message, "success");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const st = trQuery.data;

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-extrabold text-white flex items-center gap-2">
            <Languages className="h-5 w-5 text-sky-400" aria-hidden="true" />
            Moteur de Traduction Souverain (CPU — EN / AR / AM / SO → FR)
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            NLLB-200 CTranslate2 <code className="text-slate-300">int8</code> sur CPU (sans GPU) avec stratégie 2 vitesses (<code className="text-slate-300">title_only → completed</code>) et cache SQLite.
          </p>
        </div>

        <button
          type="button"
          onClick={() => retryFailedMut.mutate()}
          disabled={retryFailedMut.isPending || (st?.failed ?? 0) === 0}
          className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/20 disabled:opacity-40"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${retryFailedMut.isPending ? "animate-spin" : ""}`} aria-hidden="true" />
          Relancer les échecs ({st?.failed ?? 0})
        </button>
      </div>

      {/* KPIs temps réel */}
      {st && (
        <div className="grid grid-cols-2 sm:grid-cols-6 gap-2 text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">Traduits complets</div>
            <div className="text-lg font-extrabold text-emerald-300">{st.completed}</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">Titre rapide (Passe 1)</div>
            <div className="text-lg font-extrabold text-sky-300">{st.title_only}</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">En échec</div>
            <div className="text-lg font-extrabold text-rose-400">{st.failed}</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">En attente</div>
            <div className="text-lg font-extrabold text-amber-300">{st.pending}</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">Taux succès</div>
            <div className="text-lg font-extrabold text-slate-100">{st.success_rate_pct}%</div>
          </div>
          <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            <div className="text-[10px] text-slate-400">Cache SQLite</div>
            <div className="text-lg font-extrabold text-violet-300">{st.cache_entries}</div>
          </div>
        </div>
      )}

      {/* Diagnostic NLLB local CPU */}
      {st && (
        <div
          className={`rounded-lg border p-3 text-xs flex flex-wrap items-center justify-between gap-2 ${
            st.nllb.ready
              ? "border-emerald-500/40 bg-emerald-950/20 text-emerald-200"
              : "border-amber-500/30 bg-amber-950/15 text-amber-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {st.nllb.ready ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
            ) : (
              <Terminal className="h-4 w-4 text-amber-400 shrink-0" aria-hidden="true" />
            )}
            <span>
              {st.nllb.ready ? (
                <>
                  Moteur souverain <strong>NLLB-200 int8 CPU prêt</strong> (mode{" "}
                  <code>{st.nllb.mode}</code>).
                </>
              ) : (
                <>
                  Modèle local NLLB-200 non encore provisionné sur ce poste. Sur la tour Windows, exécutez une fois :{" "}
                  <code className="bg-slate-950 px-1.5 py-0.5 rounded text-amber-100">
                    python scripts/setup_local_nllb.py
                  </code>
                </>
              )}
            </span>
          </div>
          {st.disable_mymemory && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[10px] font-bold text-emerald-200">
              <ShieldCheck className="h-3 w-3" aria-hidden="true" />
              MyMemory coupé
            </span>
          )}
        </div>
      )}

      {/* Formulaire de réglage */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          saveMut.mutate();
        }}
        className="space-y-3"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label htmlFor="tr-provider" className="block text-xs font-semibold text-slate-300 mb-1">
              Fournisseur de traduction actif
            </label>
            <select
              id="tr-provider"
              value={provider}
              onChange={(e) => setProvider(e.target.value as TrProvider)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            >
              <option value="local_nllb">NLLB-200 CTranslate2 int8 (100 % Local Souverain CPU — AR/AM/SO/EN)</option>
              <option value="ollama">Ollama Local Souverain (LLM CPU)</option>
              <option value="unofficial_legacy">Google GTX transitoire (sans MyMemory)</option>
              <option value="disabled">Désactivé (aucune traduction automatique)</option>
            </select>
          </div>

          <div>
            <label htmlFor="tr-model-dir" className="block text-xs font-semibold text-slate-300 mb-1">
              Dossier local du modèle NLLB-200 int8 (natif Windows/Mac)
            </label>
            <input
              id="tr-model-dir"
              value={modelDir}
              onChange={(e) => setModelDir(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
        </div>

        <div>
          <label htmlFor="tr-nllb-url" className="block text-xs font-semibold text-slate-300 mb-1">
            URL micro-service HTTP NLLB optionnelle (laisser vide en mode natif Windows)
          </label>
          <input
            id="tr-nllb-url"
            value={nllbUrl}
            onChange={(e) => setNllbUrl(e.target.value)}
            placeholder="Ex: http://translator-nllb:8090 (optionnel Docker)"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
          />
        </div>

        <div className="flex flex-wrap gap-4 pt-1 text-xs text-slate-300">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={!allowFallback}
              onChange={(e) => setAllowFallback(!e.target.checked)}
              className="rounded border-slate-600 bg-slate-950"
            />
            <span>Mode 100 % souverain (interdire tout repli vers Google)</span>
          </label>

          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={disableMyMemory}
              onChange={(e) => setDisableMyMemory(e.target.checked)}
              className="rounded border-slate-600 bg-slate-950"
            />
            <span>Couper définitivement MyMemory</span>
          </label>

          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={twoSpeed}
              onChange={(e) => setTwoSpeed(e.target.checked)}
              className="rounded border-slate-600 bg-slate-950"
            />
            <span>Stratégie 2 vitesses CPU (titre rapide puis corps complet à la lecture)</span>
          </label>
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saveMut.isPending}
            className="rounded-lg bg-sky-600 px-4 py-2 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-50"
          >
            {saveMut.isPending ? "Enregistrement..." : "Enregistrer le moteur de traduction"}
          </button>
        </div>
      </form>
    </section>
  );
}
