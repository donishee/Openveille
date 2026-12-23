import { useEffect, useState } from "react";
import { CheckCircle2, Cloud, Cpu, Lock, PowerOff, Server } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { TranslationSettingsPanel } from "./TranslationSettingsPanel";

type ProviderMode = "disabled" | "ollama" | "gemini" | "openai_compat";

export function AiSettingsView() {
  const [provider, setProvider] = useState<ProviderMode>("disabled");
  const [ollamaUrl, setOllamaUrl] = useState("http://127.0.0.1:11434");
  const [ollamaModel, setOllamaModel] = useState("mistral:7b-instruct");
  const [geminiKey, setGeminiKey] = useState("");
  const [geminiModel, setGeminiModel] = useState("gemini-4-hydrogen");
  const [oaUrl, setOaUrl] = useState("");
  const [oaKey, setOaKey] = useState("");
  const [oaModel, setOaModel] = useState("");

  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["ai-status"],
    queryFn: () => api.getAiStatus(),
  });

  useEffect(() => {
    const cfg = statusQuery.data?.config;
    if (cfg) {
      setProvider(cfg.provider);
      setOllamaUrl(cfg.ollama_base_url || "http://127.0.0.1:11434");
      setOllamaModel(cfg.ollama_model || "mistral:7b-instruct");
      setGeminiKey(cfg.gemini_api_key || "");
      setGeminiModel(cfg.gemini_model || "gemini-4-hydrogen");
      setOaUrl(cfg.openai_compat_base_url || "");
      setOaKey(cfg.openai_compat_api_key || "");
      setOaModel(cfg.openai_compat_model || "");
    }
  }, [statusQuery.data]);

  const saveMut = useMutation({
    mutationFn: () =>
      api.updateAiSettings({
        provider,
        ollama_base_url: ollamaUrl,
        ollama_model: ollamaModel,
        gemini_api_key: geminiKey,
        gemini_model: geminiModel,
        openai_compat_base_url: oaUrl,
        openai_compat_api_key: oaKey,
        openai_compat_model: oaModel,
      }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["ai-status"] });
      pushToast(res.status.detail || "Configuration IA mise à jour.", res.status.available || provider === "disabled" ? "success" : "warning");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const st = statusQuery.data;

  const MODES: Array<{ id: ProviderMode; title: string; desc: string; icon: typeof Server; badge: string }> = [
    {
      id: "ollama",
      title: "Ollama Local Souverain",
      desc: "Modèle exécuté 100 % sur votre serveur Linux (Mistral, Llama 3, Qwen). Zéro sortie réseau.",
      icon: Server,
      badge: "Souverain 100 %",
    },
    {
      id: "gemini",
      title: "Google Gemini API",
      desc: "Modèles Gemini 4 (gemini-4-hydrogen / gemini-4-argon) avec store=False (zéro rétention serveur).",
      icon: Cloud,
      badge: "Optionnel • Haute Qualité",
    },
    {
      id: "openai_compat",
      title: "API Compatible OpenAI",
      desc: "Mammouth.ai, Mistral API, OpenAI, vLLM ou LM Studio (tout fournisseur /v1/chat/completions).",
      icon: Cpu,
      badge: "Mammouth.ai / Flexible",
    },
    {
      id: "disabled",
      title: "Désactivé (Hors IA)",
      desc: "Fonctionnement 100 % déterministe sans appel LLM (collecte, traduction, NER, clustering actifs).",
      icon: PowerOff,
      badge: "Mode léger",
    },
  ];

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-5xl mx-auto w-full space-y-5">
      <div>
        <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
          <Cpu className="h-5 w-5 text-violet-400" aria-hidden="true" />
          Moteur IA Hybride
        </h1>
        <p className="text-xs text-slate-400 mt-0.5">
          Alimente l'analyse 1-clic des dépêches, la pré-rédaction de la Note Chef de Veille et la synthèse exécutive SITREP.
        </p>
      </div>

      {/* Statut courant */}
      {st && (
        <div
          className={`rounded-xl border p-4 flex flex-wrap items-center justify-between gap-3 ${
            st.available
              ? "border-emerald-500/40 bg-emerald-950/20"
              : "border-slate-700 bg-slate-900/75"
          }`}
        >
          <div className="flex items-center gap-2.5 text-xs">
            <CheckCircle2
              className={`h-4 w-4 ${st.available ? "text-emerald-400" : "text-slate-400"}`}
              aria-hidden="true"
            />
            <div>
              <div className="font-bold text-slate-100">Statut actuel : {st.provider.toUpperCase()}</div>
              <div className="text-slate-300">{st.detail}</div>
            </div>
          </div>
          {st.sovereign_local && (
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/20 px-3 py-1 text-[11px] font-bold text-emerald-300">
              <Lock className="h-3 w-3" aria-hidden="true" />
              100 % Local Souverain
            </span>
          )}
        </div>
      )}

      {/* Cartes sélection fournisseur */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {MODES.map((m) => {
          const Icon = m.icon;
          const active = provider === m.id;
          return (
            <button
              key={m.id}
              type="button"
              onClick={() => setProvider(m.id)}
              className={`text-left rounded-xl border p-4 transition-all ${
                active
                  ? "border-violet-500 bg-violet-950/30 ring-1 ring-violet-500/40"
                  : "border-slate-800 bg-slate-900/70 hover:border-slate-700"
              }`}
            >
              <div className="flex items-center justify-between mb-1.5">
                <span className="inline-flex items-center gap-2 text-sm font-bold text-white">
                  <Icon className="h-4 w-4 text-violet-400" aria-hidden="true" />
                  {m.title}
                </span>
                <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-300">
                  {m.badge}
                </span>
              </div>
              <p className="text-xs text-slate-400">{m.desc}</p>
            </button>
          );
        })}
      </div>

      {/* Formulaire spécifique au fournisseur choisi */}
      <form
        className="rounded-xl border border-slate-800 bg-slate-900/75 p-5 space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          saveMut.mutate();
        }}
      >
        {provider === "ollama" && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label htmlFor="ollama-url" className="block text-xs font-semibold text-slate-300 mb-1">
                URL du serveur Ollama local
              </label>
              <input
                id="ollama-url"
                value={ollamaUrl}
                onChange={(e) => setOllamaUrl(e.target.value)}
                placeholder="http://127.0.0.1:11434"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label htmlFor="ollama-model" className="block text-xs font-semibold text-slate-300 mb-1">
                Modèle Ollama
              </label>
              <input
                id="ollama-model"
                value={ollamaModel}
                onChange={(e) => setOllamaModel(e.target.value)}
                list="ollama-models-list"
                placeholder="mistral:7b-instruct ou llama3.1:8b"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
              {st?.ollama_models && st.ollama_models.length > 0 && (
                <datalist id="ollama-models-list">
                  {st.ollama_models.map((m) => (
                    <option key={m} value={m} />
                  ))}
                </datalist>
              )}
            </div>
          </div>
        )}

        {provider === "gemini" && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label htmlFor="gem-key" className="block text-xs font-semibold text-slate-300 mb-1">
                Clé API Gemini (`GEMINI_API_KEY`)
              </label>
              <input
                id="gem-key"
                type="password"
                value={geminiKey}
                onChange={(e) => setGeminiKey(e.target.value)}
                placeholder="AIza..."
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              />
            </div>
            <div>
              <label htmlFor="gem-model" className="block text-xs font-semibold text-slate-300 mb-1">
                Modèle Gemini (`store=False` activé par défaut)
              </label>
              <select
                id="gem-model"
                value={geminiModel}
                onChange={(e) => setGeminiModel(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
              >
                <option value="gemini-4-hydrogen">gemini-4-hydrogen (Rapide &amp; équilibré — Recommandé)</option>
                <option value="gemini-4-argon">gemini-4-argon (Raisonnement rapide)</option>
                <option value="gemini-4-neon">gemini-4-neon (Haute précision analytique)</option>
                <option value="gemini-3.5-flash-lite">gemini-3.5-flash-lite (Très haut débit)</option>
              </select>
            </div>
          </div>
        )}

        {provider === "openai_compat" && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className="text-slate-400 font-medium">Préréglages rapides :</span>
              <button
                type="button"
                onClick={() => {
                  setOaUrl("https://api.mammouth.ai/v1");
                  if (!oaModel || oaModel === "mistral-small-latest") setOaModel("gpt-4.1");
                }}
                className="rounded-[4px] border border-[#2d72d2]/60 bg-[#18283e] px-2 py-0.5 font-medium text-[#8abbff] hover:bg-[#1f3552]"
              >
                Mammouth.ai
              </button>
              <button
                type="button"
                onClick={() => {
                  setOaUrl("https://api.mistral.ai/v1");
                  setOaModel("mistral-small-latest");
                }}
                className="rounded-[4px] border border-slate-700 bg-slate-950 px-2 py-0.5 text-slate-300 hover:text-white"
              >
                Mistral API
              </button>
              <button
                type="button"
                onClick={() => {
                  setOaUrl("http://127.0.0.1:1234/v1");
                  if (!oaModel) setOaModel("local-model");
                }}
                className="rounded-[4px] border border-slate-700 bg-slate-950 px-2 py-0.5 text-slate-300 hover:text-white"
              >
                LM Studio / vLLM local
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <label htmlFor="oa-url" className="block text-xs font-semibold text-slate-300 mb-1">
                  Base URL (<code>/v1</code>)
                </label>
                <input
                  id="oa-url"
                  value={oaUrl}
                  onChange={(e) => setOaUrl(e.target.value)}
                  placeholder="https://api.mammouth.ai/v1"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
              </div>
              <div>
                <label htmlFor="oa-model" className="block text-xs font-semibold text-slate-300 mb-1">
                  Identifiant du modèle
                </label>
                <input
                  id="oa-model"
                  value={oaModel}
                  onChange={(e) => setOaModel(e.target.value)}
                  list="openai-models-list"
                  placeholder="gpt-4.1, claude-sonnet-5-5, gemini-4-hydrogen..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
                <datalist id="openai-models-list">
                  {Array.from(
                    new Set([
                      ...(st?.openai_models || []),
                      "gpt-4.1",
                      "claude-sonnet-5-5",
                      "gemini-4-hydrogen",
                      "mistral-large-4",
                      "mammouth-recommended",
                    ])
                  ).map((m) => (
                    <option key={m} value={m} />
                  ))}
                </datalist>
              </div>
              <div>
                <label htmlFor="oa-key" className="block text-xs font-semibold text-slate-300 mb-1">
                  Clé API (Bearer Token)
                </label>
                <input
                  id="oa-key"
                  type="password"
                  value={oaKey}
                  onChange={(e) => setOaKey(e.target.value)}
                  placeholder="sk-..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
                />
              </div>
            </div>
            <p className="text-[11px] text-slate-400">
              Pour <strong>Mammouth.ai</strong> : saisissez <code>https://api.mammouth.ai/v1</code>, choisissez le modèle voulu puis collez votre clé API. Le test de connexion interroge <code>/v1/models</code> et charge la liste réelle des modèles de votre compte.
            </p>
          </div>
        )}

        {provider === "disabled" && (
          <p className="text-xs text-slate-400">
            Le moteur IA est en veille. Vous pouvez réactiver Ollama local ou Gemini à tout moment sans redémarrer le serveur.
          </p>
        )}

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saveMut.isPending}
            className="rounded-lg bg-violet-600 px-4 py-2 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
          >
            {saveMut.isPending ? "Enregistrement & test..." : "Enregistrer & vérifier la connexion"}
          </button>
        </div>
      </form>

      {/* Moteur de Traduction Souverain CPU (T2.1) */}
      <TranslationSettingsPanel />
    </main>
  );
}
