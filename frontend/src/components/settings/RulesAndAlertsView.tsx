import { useEffect, useState } from "react";
import { Bell, Clock, Mail, Plus, Send, ShieldAlert, Trash2, Webhook } from "lucide-react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { useDeskStore } from "../../stores/useDeskStore";
import { formatRelativeTime } from "../../utils/safe";
import { EntityWatchRulesPanel } from "./EntityWatchRulesPanel";

export function RulesAndAlertsView() {
  const [tab, setTab] = useState<"channels" | "targets" | "rules">("channels");

  // Nouvelle règle
  const [rName, setRName] = useState("");
  const [rAny, setRAny] = useState("");
  const [rReq, setRReq] = useState("");
  const [rNone, setRNone] = useState("");
  const [rAction, setRAction] = useState("tag");
  const [rTagId, setRTagId] = useState<number | "">("");

  // Nouveau canal
  const [cName, setCName] = useState("");
  const [cType, setCType] = useState<"telegram" | "email" | "webhook">("telegram");
  const [cTrigPrio, setCTrigPrio] = useState(true);
  const [cTrigDigest, setCTrigDigest] = useState(true);
  const [cTrigSitrep, setCTrigSitrep] = useState(true);
  const [tgToken, setTgToken] = useState("");
  const [tgChat, setTgChat] = useState("");
  const [smtpHost, setSmtpHost] = useState("");
  const [smtpPort, setSmtpPort] = useState(587);
  const [smtpUser, setSmtpUser] = useState("");
  const [smtpPass, setSmtpPass] = useState("");
  const [smtpRecipients, setSmtpRecipients] = useState("");
  const [whUrl, setWhUrl] = useState("");

  // Digest matinal
  const [digestEnabled, setDigestEnabled] = useState(false);
  const [digestHour, setDigestHour] = useState(7);
  const [digestEdition, setDigestEdition] = useState("Matinée");

  const pushToast = useDeskStore((s) => s.pushToast);
  const queryClient = useQueryClient();

  const rulesQuery = useQuery({ queryKey: ["rules"], queryFn: () => api.getRules() });
  const tagsQuery = useQuery({ queryKey: ["tags"], queryFn: ({ signal }) => api.getTags(signal) });
  const channelsQuery = useQuery({ queryKey: ["notif-channels"], queryFn: () => api.getNotificationChannels() });
  const logsQuery = useQuery({ queryKey: ["notif-logs"], queryFn: () => api.getNotificationLogs() });
  const digestQuery = useQuery({ queryKey: ["digest-settings"], queryFn: () => api.getDigestSettings() });

  useEffect(() => {
    if (digestQuery.data) {
      setDigestEnabled(digestQuery.data.enabled);
      setDigestHour(digestQuery.data.hour_eat);
      setDigestEdition(digestQuery.data.edition);
    }
  }, [digestQuery.data]);

  const createRuleMut = useMutation({
    mutationFn: () => {
      const cond: Record<string, unknown> = {
        scope: "headline",
        any: rAny.split(",").map((s) => s.trim()).filter(Boolean),
      };
      if (rReq.trim()) cond.require_any = rReq.split(",").map((s) => s.trim()).filter(Boolean);
      if (rNone.trim()) cond.none = rNone.split(",").map((s) => s.trim()).filter(Boolean);
      const actions =
        rAction === "tag" && rTagId
          ? [{ action: "tag", tag_id: Number(rTagId) }]
          : [{ action: rAction }];
      return api.createRule({
        name: rName.trim(),
        conditions_json: JSON.stringify(cond),
        actions_json: JSON.stringify(actions),
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["rules"] });
      pushToast(`Règle « ${rName} » enregistrée.`, "success");
      setRName("");
      setRAny("");
      setRReq("");
      setRNone("");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const toggleRuleMut = useMutation({
    mutationFn: (id: number) => api.toggleRule(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["rules"] }),
  });

  const delRuleMut = useMutation({
    mutationFn: (id: number) => api.deleteRule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["rules"] });
      pushToast("Règle supprimée.", "info");
    },
  });

  const createChannelMut = useMutation({
    mutationFn: () => {
      let config: Record<string, unknown> = {};
      if (cType === "telegram") config = { bot_token: tgToken.trim(), chat_id: tgChat.trim() };
      else if (cType === "email")
        config = {
          smtp_host: smtpHost.trim(),
          smtp_port: Number(smtpPort),
          smtp_user: smtpUser.trim(),
          smtp_password: smtpPass,
          recipients: smtpRecipients.trim(),
          smtp_use_tls: true,
        };
      else config = { url: whUrl.trim() };

      return api.createNotificationChannel({
        name: cName.trim(),
        channel_type: cType,
        config,
        is_active: true,
        trigger_priority: cTrigPrio,
        trigger_digest: cTrigDigest,
        trigger_sitrep: cTrigSitrep,
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["notif-channels"] });
      pushToast(`Canal « ${cName} » configuré.`, "success");
      setCName("");
      setTgToken("");
      setTgChat("");
      setWhUrl("");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const testChannelMut = useMutation({
    mutationFn: (id: number) => api.testNotificationChannel(id),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["notif-logs"] });
      pushToast(res.detail, res.success ? "success" : "error");
    },
    onError: (e: Error) => pushToast(e.message, "error"),
  });

  const delChannelMut = useMutation({
    mutationFn: (id: number) => api.deleteNotificationChannel(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["notif-channels"] });
      pushToast("Canal supprimé.", "info");
    },
  });

  const saveDigestMut = useMutation({
    mutationFn: () =>
      api.updateDigestSettings({
        enabled: digestEnabled,
        hour_eat: digestHour,
        edition: digestEdition,
        period_filter: "24h",
        include_docx: true,
      }),
    onSuccess: () => pushToast("Planification du digest matinal sauvegardée.", "success"),
  });

  const sendDigestNowMut = useMutation({
    mutationFn: () => api.sendDigestNow(digestEdition, "24h"),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["notif-logs"] });
      pushToast(`Digest diffusé : ${res.sent}/${res.channels_targeted} canal(aux).`, res.sent > 0 ? "success" : "warning");
    },
  });

  const tags = tagsQuery.data ?? [];

  return (
    <main className="flex-1 overflow-y-auto p-5 max-w-7xl mx-auto w-full space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-extrabold text-white flex items-center gap-2">
            <Bell className="h-5 w-5 text-rose-400" aria-hidden="true" />
            Alertes Temps Réel, Diffusion Proactive &amp; Règles SDAT
          </h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Alertez immédiatement la cellule via Telegram Bot, Email SMTP (avec Word joint) ou Webhook, et automatisez le triage des flux.
          </p>
        </div>

        <div role="tablist" className="flex flex-wrap rounded-xl border border-slate-800 bg-slate-900 p-1 gap-1">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "channels"}
            onClick={() => setTab("channels")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              tab === "channels" ? "bg-sky-600 text-white" : "text-slate-300"
            }`}
          >
            Canaux &amp; Digest ({channelsQuery.data?.length ?? 0})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "targets"}
            onClick={() => setTab("targets")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              tab === "targets" ? "bg-rose-600 text-white" : "text-slate-300"
            }`}
          >
            Surveillance Cibles (Pics)
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "rules"}
            onClick={() => setTab("rules")}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
              tab === "rules" ? "bg-sky-600 text-white" : "text-slate-300"
            }`}
          >
            Règles SDAT ({rulesQuery.data?.length ?? 0})
          </button>
        </div>
      </div>

      {/* ONGLET 2 : SURVEILLANCE PAR CIBLES (T2.2) */}
      {tab === "targets" && <EntityWatchRulesPanel />}

      {/* ONGLET 1 : CANAUX & DIGEST */}
      {tab === "channels" && (
        <div className="space-y-5">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Formulaire ajout canal */}
            <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Plus className="h-4 w-4 text-sky-400" aria-hidden="true" />
                Configurer un Canal d'Alerte / Diffusion
              </h2>
              <form
                className="space-y-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (cName.trim()) createChannelMut.mutate();
                }}
              >
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-300 mb-1">Nom du canal *</label>
                    <input
                      required
                      value={cName}
                      onChange={(e) => setCName(e.target.value)}
                      placeholder="ex: Groupe Telegram SDAT"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-300 mb-1">Protocole</label>
                    <select
                      value={cType}
                      onChange={(e) => setCType(e.target.value as "telegram" | "email" | "webhook")}
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                    >
                      <option value="telegram">Telegram Bot</option>
                      <option value="email">Email SMTP (+ .docx)</option>
                      <option value="webhook">Webhook HTTPS (Anti-SSRF)</option>
                    </select>
                  </div>
                </div>

                {cType === "telegram" && (
                  <div className="grid grid-cols-2 gap-2.5">
                    <input
                      required
                      type="password"
                      value={tgToken}
                      onChange={(e) => setTgToken(e.target.value)}
                      placeholder="Bot Token (BotFather)"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <input
                      required
                      value={tgChat}
                      onChange={(e) => setTgChat(e.target.value)}
                      placeholder="Chat ID (ex: -1001234567890)"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                  </div>
                )}

                {cType === "email" && (
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      required
                      value={smtpHost}
                      onChange={(e) => setSmtpHost(e.target.value)}
                      placeholder="Serveur SMTP (ex: smtp.service.dj)"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <input
                      type="number"
                      value={smtpPort}
                      onChange={(e) => setSmtpPort(Number(e.target.value))}
                      placeholder="Port (587)"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <input
                      value={smtpUser}
                      onChange={(e) => setSmtpUser(e.target.value)}
                      placeholder="Utilisateur SMTP"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <input
                      type="password"
                      value={smtpPass}
                      onChange={(e) => setSmtpPass(e.target.value)}
                      placeholder="Mot de passe SMTP"
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                    <input
                      required
                      value={smtpRecipients}
                      onChange={(e) => setSmtpRecipients(e.target.value)}
                      placeholder="Destinataires (séparés par virgule)"
                      className="col-span-2 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                    />
                  </div>
                )}

                {cType === "webhook" && (
                  <input
                    required
                    type="url"
                    value={whUrl}
                    onChange={(e) => setWhUrl(e.target.value)}
                    placeholder="https://hooks.exemple.org/sdat-alerts"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                  />
                )}

                <div className="flex flex-wrap gap-4 text-xs text-slate-200">
                  <label className="flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={cTrigPrio}
                      onChange={(e) => setCTrigPrio(e.target.checked)}
                      className="accent-rose-500"
                    />
                    Alertes #Prioritaire temps réel
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={cTrigDigest}
                      onChange={(e) => setCTrigDigest(e.target.checked)}
                      className="accent-sky-500"
                    />
                    Recevoir le Digest / Revue SDAT
                  </label>
                  <label className="flex items-center gap-1.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={cTrigSitrep}
                      onChange={(e) => setCTrigSitrep(e.target.checked)}
                      className="accent-emerald-500"
                    />
                    Recevoir le SITREP automatique 07h EAT (avec carte PNG)
                  </label>
                </div>

                <button
                  type="submit"
                  className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  Ajouter le canal
                </button>
              </form>
            </section>

            {/* Planification Digest Matinal */}
            <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Clock className="h-4 w-4 text-amber-400" aria-hidden="true" />
                Diffusion Planifiée du Bulletin Matinal (Heure Djibouti EAT / UTC+3)
              </h2>
              <p className="text-xs text-slate-400">
                Génère et envoie automatiquement la synthèse quotidienne (et le Word `.docx` par email) aux canaux abonnés.
              </p>
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-100 cursor-pointer">
                <input
                  type="checkbox"
                  checked={digestEnabled}
                  onChange={(e) => setDigestEnabled(e.target.checked)}
                  className="h-4 w-4 accent-emerald-500"
                />
                Activer la diffusion quotidienne automatique
              </label>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Heure d'envoi (EAT UTC+3)</label>
                  <select
                    value={digestHour}
                    onChange={(e) => setDigestHour(Number(e.target.value))}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                  >
                    {Array.from({ length: 24 }).map((_, h) => (
                      <option key={h} value={h}>
                        {String(h).padStart(2, "0")}h00 EAT
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Édition</label>
                  <select
                    value={digestEdition}
                    onChange={(e) => setDigestEdition(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                  >
                    <option value="Matinée">Matinée</option>
                    <option value="Mi-Journée">Mi-Journée</option>
                    <option value="Soir">Soir</option>
                  </select>
                </div>
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => saveDigestMut.mutate()}
                  className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
                >
                  Enregistrer le planning
                </button>
                <button
                  type="button"
                  onClick={() => sendDigestNowMut.mutate()}
                  disabled={sendDigestNowMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
                >
                  <Send className="h-3.5 w-3.5" aria-hidden="true" />
                  Envoyer le digest maintenant
                </button>
              </div>
            </section>
          </div>

          {/* Liste des canaux actifs */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {(channelsQuery.data ?? []).map((ch) => (
              <div key={ch.id} className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 font-bold text-xs text-slate-100">
                    {ch.channel_type === "telegram" ? (
                      <Send className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                    ) : ch.channel_type === "email" ? (
                      <Mail className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    ) : (
                      <Webhook className="h-3.5 w-3.5 text-violet-400" aria-hidden="true" />
                    )}
                    {ch.name}
                  </div>
                  <button
                    type="button"
                    onClick={() => delChannelMut.mutate(ch.id)}
                    aria-label={`Supprimer ${ch.name}`}
                    className="text-slate-400 hover:text-rose-400"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
                <div className="flex gap-1.5 text-[10px]">
                  {ch.trigger_priority === 1 && (
                    <span className="rounded bg-rose-500/20 px-2 py-0.5 font-semibold text-rose-300">Alertes temps réel</span>
                  )}
                  {ch.trigger_digest === 1 && (
                    <span className="rounded bg-sky-500/20 px-2 py-0.5 font-semibold text-sky-300">Digest matinal</span>
                  )}
                </div>
                {ch.last_error && <p className="text-[10px] text-rose-400 truncate">{ch.last_error}</p>}
                <div className="pt-2 border-t border-slate-800 flex items-center justify-between">
                  <span className="text-[10px] text-slate-400">
                    {ch.last_sent_at ? `Dernier : ${formatRelativeTime(ch.last_sent_at)}` : "Jamais envoyé"}
                  </span>
                  <button
                    type="button"
                    onClick={() => testChannelMut.mutate(ch.id)}
                    className="rounded-md bg-slate-800 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-700"
                  >
                    Tester l'envoi
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Journal des envois */}
          {logsQuery.data && logsQuery.data.length > 0 && (
            <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                Journal récent des diffusions
              </h2>
              <div className="space-y-1 text-xs">
                {logsQuery.data.slice(0, 10).map((lg) => (
                  <div key={lg.id} className="flex items-center justify-between border-b border-slate-800/50 py-1">
                    <span>
                      <span className={lg.status === "sent" ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                        [{lg.status.toUpperCase()}]
                      </span>{" "}
                      {lg.channel_name || "Webhook direct"} — {lg.event_type}
                      {lg.error_msg ? ` (${lg.error_msg})` : ""}
                    </span>
                    <span className="text-[10px] text-slate-500">{formatRelativeTime(lg.sent_at)}</span>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {/* ONGLET 2 : RÈGLES SDAT */}
      {tab === "rules" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <section className="rounded-xl border border-slate-800 bg-slate-900/75 p-4 space-y-3">
            <h2 className="text-sm font-bold text-white flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-amber-400" aria-hidden="true" />
              Nouvelle Règle Automatique
            </h2>
            <form
              className="space-y-2.5"
              onSubmit={(e) => {
                e.preventDefault();
                if (rName.trim() && rAny.trim()) createRuleMut.mutate();
              }}
            >
              <input
                required
                value={rName}
                onChange={(e) => setRName(e.target.value)}
                placeholder="Nom de la règle *"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                required
                value={rAny}
                onChange={(e) => setRAny(e.target.value)}
                placeholder="Mots-clés déclencheurs (virgules) *"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                value={rReq}
                onChange={(e) => setRReq(e.target.value)}
                placeholder="Double verrou obligatoire (optionnel)"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                value={rNone}
                onChange={(e) => setRNone(e.target.value)}
                placeholder="Exclusions (ex: football, mercato)"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={rAction}
                  onChange={(e) => setRAction(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="tag">Appliquer un tag</option>
                  <option value="bookmark">Retenir Revue ⭐</option>
                  <option value="mark_read">Marquer lu (bruit)</option>
                  <option value="exclude">Exclure / Supprimer</option>
                </select>
                {rAction === "tag" && (
                  <select
                    required
                    value={rTagId}
                    onChange={(e) => setRTagId(e.target.value ? Number(e.target.value) : "")}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                  >
                    <option value="">Choisir tag...</option>
                    {tags.map((t) => (
                      <option key={t.id} value={t.id}>
                        #{t.name}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <button
                type="submit"
                className="w-full rounded-lg bg-sky-600 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
              >
                Enregistrer la règle
              </button>
            </form>
          </section>

          <section className="lg:col-span-2 space-y-2.5">
            {(rulesQuery.data ?? []).map((r) => (
              <div
                key={r.id}
                className={`rounded-xl border border-slate-800 bg-slate-900/75 p-3.5 flex items-center justify-between gap-3 ${
                  !r.is_active ? "opacity-55" : ""
                }`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-slate-100">{r.name}</span>
                    <span className="rounded-full bg-slate-800 px-2 py-0.2 text-[10px] font-semibold text-sky-300">
                      {r.hit_count} déclenchement(s)
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400 font-mono truncate mt-1">{r.conditions_json}</p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => toggleRuleMut.mutate(r.id)}
                    className="rounded border border-slate-700 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-slate-800"
                  >
                    {r.is_active ? "Actif" : "Inactif"}
                  </button>
                  <button
                    type="button"
                    onClick={() => delRuleMut.mutate(r.id)}
                    aria-label={`Supprimer règle ${r.name}`}
                    className="rounded border border-rose-500/30 p-1.5 text-rose-400 hover:bg-rose-500/20"
                  >
                    <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                </div>
              </div>
            ))}
          </section>
        </div>
      )}
    </main>
  );
}
