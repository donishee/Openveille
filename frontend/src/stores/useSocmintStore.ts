import { create } from "zustand";
import type {
  AvatarForensicsResponse,
  ChronobiologyResponse,
  SocmintDorksResponse,
  SocmintInvestigationDetail,
  SocialProfileUrlResponse,
  StylometryResponse,
  TelegramScanResponse,
  ThreadAnalyzeResponse,
  UsernameHuntResponse,
} from "../types/api";

export type SocmintTab = "username" | "avatar" | "socmint_net" | "stylometry" | "chrono" | "facebook";

export interface StyloCandidateInput {
  name: string;
  text: string;
}

interface SocmintState {
  subTab: SocmintTab;
  // 1. Chasseur de pseudos
  handleInput: string;
  includeMutations: boolean;
  huntRes: UsernameHuntResponse | null;
  // 2. Autopsie Avatar
  avatarUrlInput: string;
  avatarLabel: string;
  avatarRes: AvatarForensicsResponse | null;
  // 3. SOCMINT Réseaux, Fils & Dorks
  tgHandle: string;
  tgMaxPages: number;
  tgResult: TelegramScanResponse | null;
  socialUrl: string;
  urlResult: SocialProfileUrlResponse | null;
  threadPlatform: string;
  threadText: string;
  threadResult: ThreadAnalyzeResponse | null;
  dorkQuery: string;
  dorkCity: string;
  dorkFrom: string;
  dorksRes: SocmintDorksResponse | null;
  // 4. Stylométrie
  styloUnknownLabel: string;
  styloUnknownText: string;
  styloCandidates: StyloCandidateInput[];
  styloResult: StylometryResponse | null;
  // 5. Chronobiologie
  chronoLabelA: string;
  chronoTsA: string;
  chronoClaimedTz: number;
  chronoInputTz: number;
  chronoLabelB: string;
  chronoTsB: string;
  chronoResult: ChronobiologyResponse | null;

  // 6. Pages Facebook Publiques
  fbSelectedPageId: number | null;
  fbSearchQuery: string;

  setSubTab: (tab: SocmintTab) => void;
  patch: (partial: Partial<SocmintState>) => void;
  applyStyloPrefill: (text: string, label?: string) => void;
  applyThreadPrefill: (text: string, platform?: string) => void;
  loadInvestigationDetail: (detail: SocmintInvestigationDetail) => void;
}

export const useSocmintStore = create<SocmintState>((set) => ({
  subTab: "username",

  handleInput: "",
  includeMutations: false,
  huntRes: null,

  avatarUrlInput: "",
  avatarLabel: "",
  avatarRes: null,

  tgHandle: "",
  tgMaxPages: 5,
  tgResult: null,
  socialUrl: "",
  urlResult: null,
  threadPlatform: "facebook",
  threadText: "",
  threadResult: null,
  dorkQuery: "",
  dorkCity: "Djibouti",
  dorkFrom: "",
  dorksRes: null,

  styloUnknownLabel: "Compte Avatar Anonyme",
  styloUnknownText: "",
  styloCandidates: [
    { name: "Suspect #1 (Compte connu)", text: "" },
    { name: "Suspect #2 (Autre compte)", text: "" },
  ],
  styloResult: null,

  chronoLabelA: "Compte Avatar",
  chronoTsA: "",
  chronoClaimedTz: 3,
  chronoInputTz: 3,
  chronoLabelB: "Compte Suspect B",
  chronoTsB: "",
  chronoResult: null,

  fbSelectedPageId: null,
  fbSearchQuery: "",

  setSubTab: (subTab) => set({ subTab }),
  patch: (partial) => set(partial),

  applyStyloPrefill: (text, label) =>
    set((state) => ({
      styloUnknownText: text,
      styloUnknownLabel: label || state.styloUnknownLabel,
      subTab: "stylometry",
    })),

  applyThreadPrefill: (text, platform = "facebook") =>
    set({
      threadText: text,
      threadPlatform: platform,
      subTab: "socmint_net",
    }),

  loadInvestigationDetail: (detail) =>
    set(() => {
      const payload = (detail.data || {}) as Record<string, unknown>;
      const withInv = { ...payload, investigation: detail };
      switch (detail.target_kind) {
        case "username":
          return {
            subTab: "username",
            handleInput: String(payload.username || detail.target_handle || "").replace(/^@/, ""),
            huntRes: withInv as unknown as UsernameHuntResponse,
          };
        case "avatar":
          return {
            subTab: "avatar",
            avatarLabel: detail.target_handle,
            avatarUrlInput: String(payload.avatar_url || ""),
            avatarRes: withInv as unknown as AvatarForensicsResponse,
          };
        case "telegram":
          return {
            subTab: "socmint_net",
            tgHandle: String(payload.handle || detail.target_handle || "").replace(/^tg:@?/, ""),
            tgResult: withInv as unknown as TelegramScanResponse,
          };
        case "social_url":
          return {
            subTab: "socmint_net",
            socialUrl: String(payload.url || ""),
            urlResult: withInv as unknown as SocialProfileUrlResponse,
          };
        case "thread":
          return {
            subTab: "socmint_net",
            threadPlatform: String(payload.platform || "facebook"),
            threadResult: withInv as unknown as ThreadAnalyzeResponse,
          };
        case "stylometry":
          return {
            subTab: "stylometry",
            styloUnknownLabel: String(payload.unknown_label || detail.target_handle || "Compte Avatar"),
            styloResult: withInv as unknown as StylometryResponse,
          };
        case "chronobiology":
          return {
            subTab: "chrono",
            chronoLabelA: String(payload.label_a || detail.target_handle || "Compte Avatar"),
            chronoResult: withInv as unknown as ChronobiologyResponse,
          };
        default:
          return {};
      }
    }),
}));
