/**
 * OpenVeille Desk — Contrôleur Frontend Réactif & Moteur Inoreader Pro
 * Conforme aux règles strictes de sécurité XSS (DOM textContent & createElement)
 * Intègre les raccourcis clavier Inoreader (j/k/s/v/o/m/1/2/3/?) et la synthèse vocale TTS
 */

document.addEventListener("DOMContentLoaded", () => {
  // ÉTAT GLOBAL DE L'APPLICATION
  const state = {
    period: "24h",
    startDate: null,
    endDate: null,
    keywordId: "",
    sourceId: "", // Filtre par source directe ID (Chantier 1)
    folderId: null, // Filtre par dossier de flux (Inoreader Pro)
    tagId: null, // Filtre par tag d'investigation (Inoreader Pro)
    search: "",
    source: "", // Filtre par agence/journal source textuel style Inoreader
    engine: "", // Filtre par moteur d'acquisition (google, bing, yahoo, direct)
    bookmarkedOnly: false,
    corroboratedOnly: false,
    reliability: "", // Filtre par cotation OTAN (ex: A1, B2, graded)
    hasNote: null, // Filtre par dépêches annotées (true / null)
    entity: "", // Filtre par entité stratégique (NER FlashText)
    lastPriorityAlertId: null,
    layout: (function() {
      try {
        return localStorage.getItem("openveille_layout") || "cards";
      } catch (e) {
        return "cards";
      }
    })(), // 'cards' (grille 3 par ligne par défaut), 'magazine', 'list'
    page: 1,
    limit: 48, // '48', '100', '250', ou 'all'
    isLoadingMore: false,
    keywords: [],
    sources: [], // Liste des sources directes
    folders: [], // Liste des dossiers
    tags: [], // Liste des tags
    rules: [], // Liste des règles d'automatisation
    savedViews: [], // Liste des vues personnalisées sauvegardées (Inoreader Pro)
    activeSavedViewId: null, // ID de la vue sauvegardée active
    stats: null,
    articles: [],
    totalCount: 0,
    activeArticle: null,
    selectedIndex: -1, // Pour la navigation clavier j/k
    isSpeaking: false,
    readerShowingFr: false
  };

  // ÉLÉMENTS DU DOM
  const searchInput = document.getElementById("searchInput");
  const clearSearchBtn = document.getElementById("clearSearchBtn");
  const refreshBtn = document.getElementById("refreshBtn");
  const openKeywordsModalBtn = document.getElementById("openKeywordsModalBtn");
  const closeKeywordsModalBtn = document.getElementById("closeKeywordsModalBtn");
  const keywordsModal = document.getElementById("keywordsModal");

  // Inoreader Pro : Sidebar, Dossiers, Tags, Règles
  const inoreaderSidebar = document.getElementById("inoreaderSidebar");
  const sidebarToggleBtn = document.getElementById("sidebarToggleBtn");
  const sidebarFoldersTree = document.getElementById("sidebarFoldersTree");
  const sidebarTagsList = document.getElementById("sidebarTagsList");
  const sidebarBadgeAll = document.getElementById("sidebarBadgeAll");
  const sidebarBadgeUnread = document.getElementById("sidebarBadgeUnread");
  const navAllFeeds = document.getElementById("navAllFeeds");
  const navUnreadFeeds = document.getElementById("navUnreadFeeds");
  const navBookmarks = document.getElementById("navBookmarks");

  const btnOpenNewFolderModal = document.getElementById("btnOpenNewFolderModal");
  const btnOpenNewTagModal = document.getElementById("btnOpenNewTagModal");
  const btnOpenRulesModal = document.getElementById("openRulesModalBtn");

  // Vues Sauvegardées (Saved Views)
  const sidebarSavedViewsList = document.getElementById("sidebarSavedViewsList");
  const btnOpenSaveViewModal = document.getElementById("btnOpenSaveViewModal");
  const btnSaveCurrentViewBar = document.getElementById("btnSaveCurrentViewBar");
  const modalSaveView = document.getElementById("modalSaveView");
  const closeSaveViewModalBtn = document.getElementById("closeSaveViewModalBtn");
  const cancelSaveViewBtn = document.getElementById("cancelSaveViewBtn");
  const saveViewForm = document.getElementById("saveViewForm");
  const saveViewName = document.getElementById("saveViewName");
  const viewIconPicker = document.getElementById("viewIconPicker");
  const viewFiltersPreview = document.getElementById("viewFiltersPreview");

  // Modal Édition de Source
  const modalEditSource = document.getElementById("modalEditSource");
  const closeSourceEditModalBtn = document.getElementById("closeSourceEditModalBtn");
  const cancelSourceEditBtn = document.getElementById("cancelSourceEditBtn");
  const editSourceForm = document.getElementById("editSourceForm");
  const editSourceId = document.getElementById("editSourceId");
  const editSourceName = document.getElementById("editSourceName");
  const editSourceFeedUrl = document.getElementById("editSourceFeedUrl");
  const editSourceSiteUrl = document.getElementById("editSourceSiteUrl");
  const editSourceCategory = document.getElementById("editSourceCategory");
  const editSourceFolder = document.getElementById("editSourceFolder");

  // Panneau de lecture immédiat et ergonomique (Volet latéral / 3e colonne)
  const readerPane = document.getElementById("readerPane");
  const readerPaneContent = document.getElementById("readerPaneContent");
  const readerScrollableBody = document.getElementById("readerScrollableBody");
  const readerPaneBookmarkBtn = document.getElementById("readerPaneBookmarkBtn");
  const readerPaneReadBtn = document.getElementById("readerPaneReadBtn");
  const readerPaneTagBtn = document.getElementById("readerPaneTagBtn");
  const readerPaneTranslateBtn = document.getElementById("readerPaneTranslateBtn");
  const readerPaneTranslateText = document.getElementById("readerPaneTranslateText");
  const readerPaneTtsBtn = document.getElementById("readerPaneTtsBtn");
  const readerCopyFlashBtn = document.getElementById("readerCopyFlashBtn");
  const readerCopyFlashText = document.getElementById("readerCopyFlashText");
  const readerFicheA4Btn = document.getElementById("readerFicheA4Btn");
  const readerExtractFullBtn = document.getElementById("readerExtractFullBtn");
  const readerExtractFullText = document.getElementById("readerExtractFullText");
  const readerToggleNoteBtn = document.getElementById("readerToggleNoteBtn");
  const readerAnalystNoteBox = document.getElementById("readerAnalystNoteBox");
  const readerReliabilitySelect = document.getElementById("readerReliabilitySelect");
  const readerAnalystNoteInput = document.getElementById("readerAnalystNoteInput");
  const readerSaveNoteBtn = document.getElementById("readerSaveNoteBtn");
  const btnSaveCurrentView = document.getElementById("btnSaveCurrentView");
  const openSitrepModalBtn = document.getElementById("openSitrepModalBtn");
  const sitrepModal = document.getElementById("sitrepModal");
  const closeSitrepModalBtn = document.getElementById("closeSitrepModalBtn");
  const sitrepHoursSelect = document.getElementById("sitrepHoursSelect");
  const sitrepModalBody = document.getElementById("sitrepModalBody");
  const readerPaneTopSourceBtn = document.getElementById("readerPaneTopSourceBtn");
  const readerPaneZenBtn = document.getElementById("readerPaneZenBtn");
  const readerPaneCloseBtn = document.getElementById("readerPaneCloseBtn");
  const readerPaneFavicon = document.getElementById("readerPaneFavicon");
  const readerPaneSource = document.getElementById("readerPaneSource");
  const readerPaneDate = document.getElementById("readerPaneDate");
  const readerPaneReadingTime = document.getElementById("readerPaneReadingTime");
  const readerPaneEngineBadge = document.getElementById("readerPaneEngineBadge");
  const readerPaneTagsWrap = document.getElementById("readerPaneTagsWrap");
  const readerPaneTitle = document.getElementById("readerPaneTitle");
  const readerPaneTitleLink = document.getElementById("readerPaneTitleLink");
  const readerPaneHeroImage = document.getElementById("readerPaneHeroImage");
  const readerPaneImageWrap = document.getElementById("readerPaneImageWrap");
  const readerPaneImageLink = document.getElementById("readerPaneImageLink");
  const readerPaneBodyText = document.getElementById("readerPaneBodyText");
  const readerPaneSourceCallout = document.getElementById("readerPaneSourceCallout");
  const readerPaneCalloutSource = document.getElementById("readerPaneCalloutSource");
  const readerPaneCalloutBtn = document.getElementById("readerPaneCalloutBtn");

  // Bouton de bascule du volet dans la barre d'état du flux
  const btnToggleReaderPane = document.getElementById("btnToggleReaderPane");
  const btnToggleReaderPaneLabel = document.getElementById("btnToggleReaderPaneLabel");

  // Modales Dossiers, Tags, Règles
  const folderModal = document.getElementById("folderModal");
  const closeFolderModalBtn = document.getElementById("closeFolderModalBtn");
  const cancelFolderModalBtn = document.getElementById("cancelFolderModalBtn");
  const createFolderForm = document.getElementById("createFolderForm");
  const folderNameInput = document.getElementById("folderNameInput");
  const folderIconSelect = document.getElementById("folderIconSelect");

  const tagModal = document.getElementById("tagModal");
  const closeTagModalBtn = document.getElementById("closeTagModalBtn");
  const cancelTagModalBtn = document.getElementById("cancelTagModalBtn");
  const createTagForm = document.getElementById("createTagForm");
  const tagNameInput = document.getElementById("tagNameInput");
  const tagColorInput = document.getElementById("tagColorInput");

  const assignTagModal = document.getElementById("assignTagModal");
  const closeAssignTagModalBtn = document.getElementById("closeAssignTagModalBtn");
  const assignTagsGrid = document.getElementById("assignTagsGrid");

  const rulesModal = document.getElementById("rulesModal");
  const closeRulesModalBtn = document.getElementById("closeRulesModalBtn");
  const createRuleForm = document.getElementById("createRuleForm");
  const ruleNameInput = document.getElementById("ruleNameInput");
  const ruleKeywordInput = document.getElementById("ruleKeywordInput");
  const ruleActionSelect = document.getElementById("ruleActionSelect");
  const ruleTagSelectWrap = document.getElementById("ruleTagSelectWrap");
  const ruleTagSelect = document.getElementById("ruleTagSelect");
  const rulesTableBody = document.getElementById("rulesTableBody");

  // Chantier 5 V4 : Éléments DOM Cibles d'Intérêt (NER FlashText) & Filtres Qualification
  const openEntitiesModalBtn = document.getElementById("openEntitiesModalBtn");
  const entitiesModal = document.getElementById("entitiesModal");
  const closeEntitiesModalBtn = document.getElementById("closeEntitiesModalBtn");
  const createEntityForm = document.getElementById("createEntityForm");
  const entityCanonicalInput = document.getElementById("entityCanonicalInput");
  const entityAliasInput = document.getElementById("entityAliasInput");
  const entityCategorySelect = document.getElementById("entityCategorySelect");
  const entityColorInput = document.getElementById("entityColorInput");
  const entitiesTableBody = document.getElementById("entitiesTableBody");
  const entitiesCountBadge = document.getElementById("entitiesCountBadge");
  const searchEntitiesInput = document.getElementById("searchEntitiesInput");
  const btnReindexEntities = document.getElementById("btnReindexEntities");
  const filterReliabilitySelect = document.getElementById("filterReliabilitySelect");
  const filterHasNoteBtn = document.getElementById("filterHasNoteBtn");

  // Chantier 1 : Éléments DOM Sources & OPML
  const openSourcesModalBtn = document.getElementById("openSourcesModalBtn");
  const closeSourcesModalBtn = document.getElementById("closeSourcesModalBtn");
  const sourcesModal = document.getElementById("sourcesModal");
  const sourcesHeaderBadge = document.getElementById("sourcesHeaderBadge");
  const sourcesChipsContainer = document.getElementById("sourcesChipsContainer");
  const allSourcesChip = document.getElementById("allSourcesChip");
  const quickCatalogBtn = document.getElementById("quickCatalogBtn");
  const sourcesTableBody = document.getElementById("sourcesTableBody");
  const sourcesTableCount = document.getElementById("sourcesTableCount");
  const btnSyncAllSources = document.getElementById("btnSyncAllSources");
  const discoverFeedForm = document.getElementById("discoverFeedForm");
  const discoverUrlInput = document.getElementById("discoverUrlInput");
  const btnRunDiscovery = document.getElementById("btnRunDiscovery");
  const feedDiscoveryResult = document.getElementById("feedDiscoveryResult");
  const catalogGrid = document.getElementById("catalogGrid");
  const btnInstallAllCatalog = document.getElementById("btnInstallAllCatalog");
  const opmlFileInput = document.getElementById("opmlFileInput");
  const opmlDropzone = document.getElementById("opmlDropzone");
  const opmlFileName = document.getElementById("opmlFileName");
  const btnSubmitOpml = document.getElementById("btnSubmitOpml");

  // Chantier 2 & 3 : Éléments DOM Multi-Moteurs
  const engineCountAll = document.getElementById("engineCountAll");
  const engineCountGdelt = document.getElementById("engineCountGdelt");
  const engineCountTelegram = document.getElementById("engineCountTelegram");
  const engineCountGoogle = document.getElementById("engineCountGoogle");
  const engineCountBing = document.getElementById("engineCountBing");
  const engineCountYahoo = document.getElementById("engineCountYahoo");
  const engineCountDirect = document.getElementById("engineCountDirect");

  const ribbonCountAll = document.getElementById("ribbonCountAll");
  const ribbonCountGdelt = document.getElementById("ribbonCountGdelt");
  const ribbonCountTelegram = document.getElementById("ribbonCountTelegram");
  const ribbonCountBing = document.getElementById("ribbonCountBing");
  const ribbonCountGoogle = document.getElementById("ribbonCountGoogle");
  const ribbonCountYahoo = document.getElementById("ribbonCountYahoo");
  const ribbonCountDirect = document.getElementById("ribbonCountDirect");
  const readerEngineBadge = document.getElementById("readerEngineBadge");

  const timeButtons = document.querySelectorAll(".time-btn[data-period]");
  const customDateToggleBtn = document.getElementById("customDateToggleBtn");
  const customPeriodBtnLabel = document.getElementById("customPeriodBtnLabel");
  const customDatePopover = document.getElementById("customDatePopover");
  const startDateInput = document.getElementById("startDate");
  const endDateInput = document.getElementById("endDate");
  const applyCustomDateBtn = document.getElementById("applyCustomDateBtn");
  const cancelCustomDateBtn = document.getElementById("cancelCustomDateBtn");
  const tabRelBtn = document.getElementById("tabRelBtn");
  const tabCalBtn = document.getElementById("tabCalBtn");
  const popoverTabRelative = document.getElementById("popoverTabRelative");
  const popoverTabCalendar = document.getElementById("popoverTabCalendar");
  const applyCustomRelativeBtn = document.getElementById("applyCustomRelativeBtn");
  const customRelativeValue = document.getElementById("customRelativeValue");
  const customRelativeUnit = document.getElementById("customRelativeUnit");

  // Filtres statut de lecture & Source
  const filterAllStatusBtn = document.getElementById("filterAllStatusBtn");
  const filterUnreadStatusBtn = document.getElementById("filterUnreadStatusBtn");
  const bookmarkFilterBtn = document.getElementById("bookmarkFilterBtn");
  const bookmarkCountEl = document.getElementById("bookmarkCount");
  const markAllReadBtn = document.getElementById("markAllReadBtn");

  const activeSourcePill = document.getElementById("activeSourcePill");
  const activeSourceName = document.getElementById("activeSourceName");
  const clearSourceBtn = document.getElementById("clearSourceBtn");
  const topicTagsBar = document.getElementById("topicTagsBar");

  // Bascule des 3 Vues
  const viewMagazineBtn = document.getElementById("viewMagazineBtn");
  const viewCardsBtn = document.getElementById("viewCardsBtn");
  const viewListBtn = document.getElementById("viewListBtn");

  // Raccourcis
  const shortcutsHelpBtn = document.getElementById("shortcutsHelpBtn");
  const shortcutsModal = document.getElementById("shortcutsModal");
  const closeShortcutsModalBtn = document.getElementById("closeShortcutsModalBtn");

  const keywordsChipsContainer = document.getElementById("keywordsChipsContainer");
  const totalArticlesBadge = document.getElementById("totalArticlesBadge");

  const currentFeedTitle = document.getElementById("currentFeedTitle");
  const feedCounter = document.getElementById("feedCounter");
  const articlesContainer = document.getElementById("articlesContainer");
  const feedArticlesScrollable = document.getElementById("feedArticlesScrollable");
  const emptyState = document.getElementById("emptyState");
  const loadingState = document.getElementById("loadingState");
  const resetFiltersBtn = document.getElementById("resetFiltersBtn");

  // Densité d'affichage & Pagination de flux
  const limitButtons = document.querySelectorAll(".limit-btn[data-limit]");
  const streamPaginationBar = document.getElementById("streamPaginationBar");
  const paginationCountText = document.getElementById("paginationCountText");
  const paginationProgressFill = document.getElementById("paginationProgressFill");
  const btnLoadMoreArticles = document.getElementById("btnLoadMoreArticles");
  const btnLoadAllArticles = document.getElementById("btnLoadAllArticles");
  const btnLoadAllCount = document.getElementById("btnLoadAllCount");

  // Lecteur Immersif Zen
  const articleModal = document.getElementById("articleModal");
  const closeReaderBtn = document.getElementById("closeReaderBtn");
  const closeReaderBottomBtn = document.getElementById("closeReaderBottomBtn");
  const readerBadge = document.getElementById("readerBadge");
  const readerReadingTime = document.getElementById("readerReadingTime");
  const readerDate = document.getElementById("readerDate");
  const readerTitle = document.getElementById("readerTitle");
  const readerFavicon = document.getElementById("readerFavicon");
  const readerSourceName = document.getElementById("readerSourceName");
  const readerOriginalLink = document.getElementById("readerOriginalLink");
  const readerTtsBtn = document.getElementById("readerTtsBtn");
  const readerBookmarkBtn = document.getElementById("readerBookmarkBtn");
  const readerHeroImage = document.getElementById("readerHeroImage");
  const readerBodyText = document.getElementById("readerBodyText");

  // Formulaire Mots-clés & Prévisualisation en direct
  const addKeywordForm = document.getElementById("addKeywordForm");
  const kwTermInput = document.getElementById("kwTermInput");
  const kwEditionSelect = document.getElementById("kwEditionSelect");
  const kwCategorySelect = document.getElementById("kwCategorySelect");
  const kwColorInput = document.getElementById("kwColorInput");
  const previewKeywordBtn = document.getElementById("previewKeywordBtn");
  const keywordPreviewBox = document.getElementById("keywordPreviewBox");
  const previewArticlesList = document.getElementById("previewArticlesList");
  const previewBoxCount = document.getElementById("previewBoxCount");
  const keywordsTableBody = document.getElementById("keywordsTableBody");
  const toastContainer = document.getElementById("toastContainer");

  // --------------------------------------------------------------------------
  // 1. GESTION DES TOASTS
  // --------------------------------------------------------------------------
  function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    
    const icon = document.createElement("span");
    icon.textContent = type === "success" ? "✓" : (type === "error" ? "✕" : "ℹ");
    
    const text = document.createElement("span");
    text.textContent = message;

    toast.appendChild(icon);
    toast.appendChild(text);
    toastContainer.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(100%)";
      setTimeout(() => toast.remove(), 300);
    }, 4500);
  }

  // Fonction utilitaire d'échappement HTML anti-XSS
  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // --------------------------------------------------------------------------
  // 1.5. MODAL DE CONFIRMATION UNIVERSELLE (TACTILE & DESKTOP)
  // --------------------------------------------------------------------------
  const confirmModal = document.getElementById("confirmModal");
  const confirmModalTitle = document.getElementById("confirmModalTitle");
  const confirmModalMessage = document.getElementById("confirmModalMessage");
  const confirmModalDetails = document.getElementById("confirmModalDetails");
  const confirmModalIcon = document.getElementById("confirmModalIcon");
  const confirmModalCancelBtn = document.getElementById("confirmModalCancelBtn");
  const confirmModalSubmitBtn = document.getElementById("confirmModalSubmitBtn");
  const closeConfirmModalBtn = document.getElementById("closeConfirmModalBtn");

  let confirmModalResolver = null;

  function showConfirmDialog({
    title = "Confirmer la suppression",
    message = "Êtes-vous sûr de vouloir effectuer cette action ?",
    details = "",
    confirmText = "Supprimer définitivement",
    cancelText = "Annuler",
    isDanger = true,
    icon = "🗑️"
  } = {}) {
    return new Promise((resolve) => {
      confirmModalResolver = resolve;
      if (!confirmModal) {
        resolve(window.confirm(message));
        return;
      }

      if (confirmModalTitle) confirmModalTitle.textContent = title;
      if (confirmModalMessage) confirmModalMessage.textContent = message;
      if (confirmModalIcon) confirmModalIcon.textContent = icon;
      if (confirmModalSubmitBtn) confirmModalSubmitBtn.textContent = confirmText;
      if (confirmModalCancelBtn) confirmModalCancelBtn.textContent = cancelText;

      if (confirmModalDetails) {
        if (details) {
          confirmModalDetails.textContent = details;
          confirmModalDetails.style.display = "block";
        } else {
          confirmModalDetails.style.display = "none";
        }
      }

      if (confirmModalSubmitBtn) {
        confirmModalSubmitBtn.className = isDanger ? "btn btn-danger-action" : "btn btn-primary";
      }

      confirmModal.style.display = "flex";
    });
  }

  function closeConfirmDialog(result = false) {
    if (confirmModal) {
      confirmModal.style.display = "none";
    }
    if (confirmModalResolver) {
      const resolve = confirmModalResolver;
      confirmModalResolver = null;
      resolve(result);
    }
  }

  if (confirmModalCancelBtn) {
    confirmModalCancelBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      closeConfirmDialog(false);
    });
  }
  if (closeConfirmModalBtn) {
    closeConfirmModalBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      closeConfirmDialog(false);
    });
  }
  if (confirmModalSubmitBtn) {
    confirmModalSubmitBtn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      closeConfirmDialog(true);
    });
  }
  if (confirmModal) {
    confirmModal.addEventListener("click", (e) => {
      if (e.target === confirmModal) {
        e.preventDefault();
        e.stopPropagation();
        closeConfirmDialog(false);
      }
    });
  }

  // --------------------------------------------------------------------------
  // 1.6. MODAL AVANCÉ SUPPRESSION & PURGE DE SOURCE
  // --------------------------------------------------------------------------
  const sourceDeleteModal = document.getElementById("sourceDeleteModal");
  const closeSourceDeleteModalBtn = document.getElementById("closeSourceDeleteModalBtn");
  const sourceDeleteCancelBtn = document.getElementById("sourceDeleteCancelBtn");
  const sourceDeleteSubmitBtn = document.getElementById("sourceDeleteSubmitBtn");
  const sourceDeleteName = document.getElementById("sourceDeleteName");
  const sourceDeleteUrl = document.getElementById("sourceDeleteUrl");
  const sourceDeleteIcon = document.getElementById("sourceDeleteIcon");
  const sourceDeleteArticlesBadge = document.getElementById("sourceDeleteArticlesBadge");
  const sourceDeleteBookmarksBadge = document.getElementById("sourceDeleteBookmarksBadge");
  const sourceDeleteGuardBox = document.getElementById("sourceDeleteGuardBox");
  const sourceDeleteKeepBookmarks = document.getElementById("sourceDeleteKeepBookmarks");
  const optDeleteFeedOnly = document.getElementById("optDeleteFeedOnly");

  let currentSourceToDelete = null;

  function updateSourceDeleteModalUI() {
    if (!currentSourceToDelete) return;
    const artCount = Number(currentSourceToDelete.articles_count || 0);
    const selectedAction = document.querySelector('input[name="sourceDeleteAction"]:checked')?.value || "feed_only";

    document.querySelectorAll(".source-delete-opt-card").forEach(card => {
      const radio = card.querySelector('input[type="radio"]');
      if (radio && radio.checked) {
        card.classList.add("active");
      } else {
        card.classList.remove("active");
      }
    });

    if (selectedAction === "feed_only") {
      if (sourceDeleteGuardBox) sourceDeleteGuardBox.style.display = "none";
      if (sourceDeleteSubmitBtn) {
        sourceDeleteSubmitBtn.className = "btn btn-danger-action";
        sourceDeleteSubmitBtn.innerHTML = "<span>🗑️ Supprimer le flux seul</span>";
      }
    } else if (selectedAction === "feed_and_articles") {
      if (sourceDeleteGuardBox) sourceDeleteGuardBox.style.display = "block";
      if (sourceDeleteSubmitBtn) {
        sourceDeleteSubmitBtn.className = "btn btn-danger-action";
        sourceDeleteSubmitBtn.innerHTML = `<span>💥 Supprimer flux + ${artCount} dépêche${artCount > 1 ? "s" : ""}</span>`;
      }
    } else if (selectedAction === "articles_only") {
      if (sourceDeleteGuardBox) sourceDeleteGuardBox.style.display = "block";
      if (sourceDeleteSubmitBtn) {
        sourceDeleteSubmitBtn.className = "btn btn-warning-action";
        sourceDeleteSubmitBtn.innerHTML = `<span>🧹 Purger ${artCount} dépêche${artCount > 1 ? "s" : ""}</span>`;
      }
    }
  }

  function openSourceDeleteModal(src) {
    if (!sourceDeleteModal || !src) return;
    currentSourceToDelete = src;

    if (sourceDeleteName) sourceDeleteName.textContent = src.name;
    if (sourceDeleteUrl) sourceDeleteUrl.textContent = src.feed_url || src.site_url || "URL non spécifiée";

    if (sourceDeleteIcon) {
      if (src.favicon_url) {
        sourceDeleteIcon.innerHTML = `<img src="${src.favicon_url}" style="width: 20px; height: 20px; border-radius: 4px; object-fit: contain;">`;
      } else {
        sourceDeleteIcon.textContent = "📡";
      }
    }

    const artCount = Number(src.articles_count || 0);
    const bkCount = Number(src.bookmarks_count || 0);

    if (sourceDeleteArticlesBadge) {
      sourceDeleteArticlesBadge.textContent = `${artCount} dépêche${artCount > 1 ? "s" : ""} archivée${artCount > 1 ? "s" : ""}`;
    }

    if (sourceDeleteBookmarksBadge) {
      if (bkCount > 0) {
        sourceDeleteBookmarksBadge.style.display = "inline-flex";
        sourceDeleteBookmarksBadge.textContent = `⭐ ${bkCount} favori${bkCount > 1 ? "s" : ""}`;
      } else {
        sourceDeleteBookmarksBadge.style.display = "none";
      }
    }

    document.querySelectorAll(".source-delete-modal-box .dyn-art-count").forEach(el => {
      el.textContent = artCount;
    });

    if (optDeleteFeedOnly) optDeleteFeedOnly.checked = true;
    if (sourceDeleteKeepBookmarks) sourceDeleteKeepBookmarks.checked = true;

    updateSourceDeleteModalUI();

    if (sourceDeleteSubmitBtn) sourceDeleteSubmitBtn.disabled = false;
    sourceDeleteModal.style.display = "flex";
  }

  function closeSourceDeleteModal() {
    if (sourceDeleteModal) sourceDeleteModal.style.display = "none";
    currentSourceToDelete = null;
  }

  document.querySelectorAll('input[name="sourceDeleteAction"]').forEach(radio => {
    radio.addEventListener("change", updateSourceDeleteModalUI);
  });

  if (closeSourceDeleteModalBtn) {
    closeSourceDeleteModalBtn.addEventListener("click", (e) => {
      e.preventDefault();
      closeSourceDeleteModal();
    });
  }
  if (sourceDeleteCancelBtn) {
    sourceDeleteCancelBtn.addEventListener("click", (e) => {
      e.preventDefault();
      closeSourceDeleteModal();
    });
  }
  if (sourceDeleteModal) {
    sourceDeleteModal.addEventListener("click", (e) => {
      if (e.target === sourceDeleteModal) {
        closeSourceDeleteModal();
      }
    });
  }

  if (sourceDeleteSubmitBtn) {
    sourceDeleteSubmitBtn.addEventListener("click", async (e) => {
      e.preventDefault();
      if (!currentSourceToDelete) return;
      const src = currentSourceToDelete;
      const selectedAction = document.querySelector('input[name="sourceDeleteAction"]:checked')?.value || "feed_only";
      const keepBm = sourceDeleteKeepBookmarks ? sourceDeleteKeepBookmarks.checked : true;

      sourceDeleteSubmitBtn.disabled = true;
      const origText = sourceDeleteSubmitBtn.innerHTML;
      sourceDeleteSubmitBtn.innerHTML = "<span>Traitement en cours...</span>";

      try {
        let res, data;
        if (selectedAction === "feed_only") {
          res = await fetch(`/api/sources/${src.id}?delete_articles=false`, { method: "DELETE" });
          data = await res.json();
          if (res.ok) {
            showToast(`Source « ${src.name} » supprimée (dépêches conservées).`, "info");
            if (String(state.sourceId) === String(src.id)) state.sourceId = "";
          }
        } else if (selectedAction === "feed_and_articles") {
          res = await fetch(`/api/sources/${src.id}?delete_articles=true&keep_bookmarked=${keepBm}`, { method: "DELETE" });
          data = await res.json();
          if (res.ok) {
            const count = data.deleted_articles || 0;
            showToast(`Source « ${src.name} » et ${count} dépêche(s) supprimées avec succès.`, "info");
            if (String(state.sourceId) === String(src.id)) state.sourceId = "";
          }
        } else if (selectedAction === "articles_only") {
          res = await fetch(`/api/sources/${src.id}/articles?keep_bookmarked=${keepBm}`, { method: "DELETE" });
          data = await res.json();
          if (res.ok) {
            const count = data.deleted_articles || 0;
            showToast(`${count} dépêche(s) de « ${src.name} » purgée(s) avec succès.`, "info");
          }
        }

        if (res && res.ok) {
          closeSourceDeleteModal();
          await Promise.all([loadSources(), loadArticles(true), loadFolders(), loadStats()]);
        } else {
          showToast(data?.detail || "Erreur lors de l'opération.", "error");
          sourceDeleteSubmitBtn.disabled = false;
          sourceDeleteSubmitBtn.innerHTML = origText;
        }
      } catch (err) {
        showToast("Erreur réseau lors de la suppression.", "error");
        sourceDeleteSubmitBtn.disabled = false;
        sourceDeleteSubmitBtn.innerHTML = origText;
      }
    });
  }

  // Fonctions utilitaires d'assainissement d'URL et d'extraction de domaine
  function getCleanArticleUrl(rawUrl) {
    if (!rawUrl) return "#";
    let url = String(rawUrl).trim();
    if (url.includes("consent.google.com")) {
      try {
        const parsed = new URL(url);
        const cont = parsed.searchParams.get("continue");
        if (cont) url = cont;
      } catch (e) {}
    }
    if (url.includes("google.com/url")) {
      try {
        const parsed = new URL(url);
        const q = parsed.searchParams.get("url") || parsed.searchParams.get("q");
        if (q) url = q;
      } catch (e) {}
    }
    return url;
  }

  function getDomainFromUrl(url) {
    try {
      const u = new URL(url);
      return u.hostname.replace(/^www\./, "");
    } catch (e) {
      return "";
    }
  }

  // --------------------------------------------------------------------------
  // --------------------------------------------------------------------------
  // 2. CHARGEMENT DES STATISTIQUES GLOBALES & CALCUL DES VOLUMES PAR PÉRIODE
  // --------------------------------------------------------------------------
  function getCountForPeriod(item, period) {
    if (!item) return 0;
    if (period === "5m" || period === "5min") return item.articles_5m ?? 0;
    if (period === "15m" || period === "15min") return item.articles_15m ?? 0;
    if (period === "30m" || period === "30min") return item.articles_30m ?? 0;
    if (period === "1h") return item.articles_1h ?? 0;
    if (period === "3h") return item.articles_3h ?? 0;
    if (period === "8h") return item.articles_8h ?? 0;
    if (period === "24h") return item.articles_24h ?? 0;
    if (period === "all" || period === "48h") return item.articles_total ?? item.articles_48h ?? 0;
    if (item.articles_24h !== undefined && (String(period).endsWith("m") || String(period).endsWith("min"))) {
      return item.articles_24h;
    }
    return item.articles_48h ?? (item.articles_total ?? 0);
  }

  function formatPeriodDisplay(period, startDate, endDate) {
    if (period === "custom") {
      return `Du ${startDate || "..."} au ${endDate || "..."}`;
    }
    if (period === "all") {
      return "Tout le stock (48h max + Favoris ⭐)";
    }
    if (period === "48h") {
      return "48h (Rétention max)";
    }
    const match = String(period).match(/^(\d+)(m|min|h|d|j)$/);
    if (match) {
      const val = match[1];
      const unit = match[2];
      if (unit === "m" || unit === "min") return `${val} min`;
      if (unit === "h") return `${val}h`;
      return `${val}h`;
    }
    return period;
  }

  function updateBadgesPeriod() {
    const currentPeriod = state.period;

    // Badge "Tous les sujets"
    const totalBadge = document.getElementById("totalArticlesBadge");
    if (totalBadge) {
      const count = state.stats ? getCountForPeriod(state.stats, currentPeriod) : (state.totalCount || 0);
      totalBadge.textContent = count;
      const totalAll = state.stats ? state.stats.articles_total : count;
      totalBadge.title = `${count} dépêche(s) sur ${currentPeriod === "all" ? "toute la base" : currentPeriod} (${totalAll} au total en base)`;
    }

    // Badges des mots-clés
    const chips = keywordsChipsContainer.querySelectorAll(".keyword-chip[data-keyword-id]");
    chips.forEach(chip => {
      const kwId = chip.dataset.keywordId;
      if (!kwId) return; // 'Tous les sujets' a kwId = ""
      const kw = state.keywords.find(k => String(k.id) === String(kwId));
      if (kw) {
        const countEl = chip.querySelector(".chip-count");
        if (countEl) {
          const count = getCountForPeriod(kw, currentPeriod);
          countEl.textContent = count;
          countEl.title = `${count} dépêche(s) sur ${currentPeriod === "all" ? "toute la base" : currentPeriod} (${kw.articles_count || 0} archivées au total)`;
        }
      }
    });

    // Mise à jour synchrone des compteurs des théâtres d'opérations
    renderSidebarFolders();
  }

  async function loadStats() {
    try {
      const resp = await fetch("/api/stats");
      if (resp.ok) {
        state.stats = await resp.json();
        if (bookmarkCountEl) bookmarkCountEl.textContent = state.stats.bookmarked_count || 0;
        if (sidebarBadgeAll) sidebarBadgeAll.textContent = state.stats.articles_total || 0;
        if (sidebarBadgeUnread) sidebarBadgeUnread.textContent = state.stats.unread_total || 0;

        // Mise à jour des compteurs par moteur d'acquisition
        if (state.stats.by_engine) {
          const be = state.stats.by_engine;
          const totalArt = state.stats.articles_total || 0;
          if (engineCountAll) engineCountAll.textContent = totalArt;
          if (engineCountGdelt) engineCountGdelt.textContent = be.gdelt || 0;
          if (engineCountTelegram) engineCountTelegram.textContent = be.telegram || 0;
          if (engineCountGoogle) engineCountGoogle.textContent = be.google || 0;
          if (engineCountBing) engineCountBing.textContent = be.bing || 0;
          if (engineCountYahoo) engineCountYahoo.textContent = be.yahoo || 0;
          if (engineCountDirect) engineCountDirect.textContent = be.direct || 0;

          if (ribbonCountAll) ribbonCountAll.textContent = totalArt;
          if (ribbonCountGdelt) ribbonCountGdelt.textContent = be.gdelt || 0;
          if (ribbonCountTelegram) ribbonCountTelegram.textContent = be.telegram || 0;
          if (ribbonCountBing) ribbonCountBing.textContent = be.bing || 0;
          if (ribbonCountGoogle) ribbonCountGoogle.textContent = be.google || 0;
          if (ribbonCountYahoo) ribbonCountYahoo.textContent = be.yahoo || 0;
          if (ribbonCountDirect) ribbonCountDirect.textContent = be.direct || 0;
        }

        updateBadgesPeriod();
      }
    } catch (e) {
      console.error("Erreur stats:", e);
    }
  }

  // --------------------------------------------------------------------------
  // 3. CHARGEMENT ET RENDU DES MOTS-CLÉS
  // --------------------------------------------------------------------------
  async function loadKeywords() {
    try {
      const resp = await fetch("/api/keywords");
      if (!resp.ok) throw new Error("Erreur serveur lors de la récupération des mots-clés");
      state.keywords = await resp.json();
      renderKeywordsChips();
      renderKeywordsTable();
    } catch (e) {
      showToast("Impossible de charger les mots-clés", "error");
    }
  }

  function renderKeywordsChips() {
    keywordsChipsContainer.replaceChildren();

    const currentPeriod = state.period;

    // Chips pour chaque mot-clé actif (Cibles de veille ciblées)
    state.keywords.forEach(kw => {
      if (!kw.is_active) return;

      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = `keyword-chip ${String(state.keywordId) === String(kw.id) ? "active" : ""}`;
      chip.dataset.keywordId = String(kw.id);

      const leftWrap = document.createElement("div");
      leftWrap.className = "chip-left";

      const dot = document.createElement("span");
      dot.className = "chip-color-dot";
      dot.style.backgroundColor = kw.color || "#3b82f6";

      const text = document.createElement("span");
      text.className = "chip-text";
      text.textContent = kw.term;

      leftWrap.appendChild(dot);
      leftWrap.appendChild(text);

      const count = document.createElement("span");
      count.className = "chip-count";
      const kwPeriodCount = getCountForPeriod(kw, currentPeriod);
      count.textContent = kwPeriodCount;
      count.title = `${kwPeriodCount} dépêche(s) sur ${currentPeriod === "all" ? "toute la base" : currentPeriod} (${kw.articles_count || 0} archivées au total)`;

      chip.appendChild(leftWrap);
      chip.appendChild(count);

      chip.addEventListener("click", (e) => {
        e.preventDefault();
        resetNavActiveStates();
        state.keywordId = kw.id;
        state.sourceId = "";
        state.folderId = null;
        state.tagId = null;
        state.bookmarkedOnly = false;
        state.unreadOnly = false;
        state.engine = "";
        if (bookmarkFilterBtn) bookmarkFilterBtn.classList.remove("active");
        if (allSourcesChip) allSourcesChip.classList.add("active");
        if (sourcesChipsContainer) {
          sourcesChipsContainer.querySelectorAll(".source-chip").forEach(c => c.classList.remove("active"));
        }
        updateActiveChip();
        loadArticles();
      });

      keywordsChipsContainer.appendChild(chip);
    });
  }

  function updateActiveChip() {
    const chips = keywordsChipsContainer.querySelectorAll(".keyword-chip");
    chips.forEach(c => {
      if (String(c.dataset.keywordId || "") === String(state.keywordId || "")) {
        c.classList.add("active");
      } else {
        c.classList.remove("active");
      }
    });
  }

  function renderKeywordsTable() {
    keywordsTableBody.replaceChildren();

    state.keywords.forEach(kw => {
      const tr = document.createElement("tr");

      // Colonne Statut (Toggle Switch)
      const tdStatus = document.createElement("td");
      const labelSwitch = document.createElement("label");
      labelSwitch.className = "toggle-switch";

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.checked = Boolean(kw.is_active);
      chk.addEventListener("change", async () => {
        try {
          const res = await fetch(`/api/keywords/${kw.id}/toggle`, { method: "PATCH" });
          if (res.ok) {
            showToast(`Mot-clé '${kw.term}' ${chk.checked ? "activé" : "désactivé"}.`, "info");
            loadKeywords();
            loadArticles();
          }
        } catch (e) {
          chk.checked = !chk.checked;
          showToast("Erreur lors de la modification du statut.", "error");
        }
      });

      const spanSlider = document.createElement("span");
      spanSlider.className = "toggle-slider";

      labelSwitch.appendChild(chk);
      labelSwitch.appendChild(spanSlider);
      tdStatus.appendChild(labelSwitch);

      // Colonne Mot-clé
      const tdTerm = document.createElement("td");
      const kwPill = document.createElement("span");
      kwPill.className = "kw-pill";

      const dot = document.createElement("span");
      dot.className = "kw-badge-dot";
      dot.style.backgroundColor = kw.color || "#3b82f6";

      const termText = document.createElement("span");
      termText.textContent = kw.term;

      kwPill.appendChild(dot);
      kwPill.appendChild(termText);
      tdTerm.appendChild(kwPill);

      // Colonne Catégorie
      const tdCat = document.createElement("td");
      tdCat.textContent = kw.category || "Général";

      // Colonne Cadence (48h)
      const tdCadence = document.createElement("td");
      const cadencePill = document.createElement("span");
      cadencePill.className = "cadence-pill";
      const art48h = kw.articles_48h || 0;
      if (art48h > 15) {
        cadencePill.innerHTML = `🔥 <strong>${art48h}</strong> / 48h`;
        cadencePill.classList.add("high");
      } else if (art48h > 0) {
        cadencePill.innerHTML = `⚡ <strong>${art48h}</strong> / 48h`;
      } else {
        cadencePill.innerHTML = `<span style="color:var(--text-muted);">0 / 48h</span>`;
      }
      tdCadence.appendChild(cadencePill);

      // Colonne Compte Dépêches
      const tdCount = document.createElement("td");
      tdCount.innerHTML = `<strong>${kw.articles_24h || 0}</strong> <small style="color:var(--text-muted);">(24h)</small> · <strong>${kw.articles_count}</strong> <small style="color:var(--text-muted);">(tot.)</small>`;

      // Colonne Dernière Synchro
      const tdSync = document.createElement("td");
      tdSync.textContent = kw.last_synced_at ? kw.last_synced_at.slice(0, 16).replace("T", " ") : "En attente";

      // Colonne Actions (Synchro & Supprimer)
      const tdActions = document.createElement("td");
      const btnSync = document.createElement("button");
      btnSync.className = "btn-sync-kw";
      btnSync.style.cssText = "background:none; border:none; cursor:pointer; font-size:14px; margin-right:8px;";
      btnSync.title = "Forcer la synchronisation multi-sources maintenant";
      btnSync.textContent = "🔄";
      btnSync.addEventListener("click", async () => {
        try {
          btnSync.textContent = "⏳";
          const res = await fetch(`/api/keywords/${kw.id}/sync`, { method: "POST" });
          if (res.ok) {
            showToast(`Synchronisation multi-sources lancée pour '${kw.term}'...`, "info");
            setTimeout(() => {
              loadKeywords();
              loadArticles();
              btnSync.textContent = "🔄";
            }, 3000);
          }
        } catch (e) {
          btnSync.textContent = "🔄";
        }
      });
      tdActions.appendChild(btnSync);

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "btn-delete-kw";
      btnDel.title = "Supprimer ce sujet de veille";
      btnDel.textContent = "🗑️";
      btnDel.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        const confirmed = await showConfirmDialog({
          title: "Supprimer le sujet de veille",
          message: `Supprimer la veille sur « ${kw.term} » ?`,
          details: `Les dépêches archivées resteront disponibles dans l'historique global.`,
          confirmText: "🗑️ Supprimer le sujet",
          isDanger: true,
          icon: "🏷️"
        });

        if (confirmed) {
          try {
            const res = await fetch(`/api/keywords/${kw.id}`, { method: "DELETE" });
            if (res.ok) {
              showToast(`Mot-clé '${kw.term}' supprimé.`, "info");
              if (String(state.keywordId) === String(kw.id)) {
                state.keywordId = "";
              }
              loadKeywords();
              loadArticles();
            }
          } catch (e) {
            showToast("Erreur lors de la suppression.", "error");
          }
        }
      });
      tdActions.appendChild(btnDel);

      tr.appendChild(tdStatus);
      tr.appendChild(tdTerm);
      tr.appendChild(tdCat);
      tr.appendChild(tdCadence);
      tr.appendChild(tdCount);
      tr.appendChild(tdSync);
      tr.appendChild(tdActions);

      keywordsTableBody.appendChild(tr);
    });
  }

  // --------------------------------------------------------------------------
  // 4. CHARGEMENT ET RENDU DES ARTICLES
  // --------------------------------------------------------------------------
  async function loadArticles(silent = false, append = false, loadAll = false) {
    if (append && state.isLoadingMore) return;

    if (append) {
      state.isLoadingMore = true;
      if (btnLoadMoreArticles) {
        btnLoadMoreArticles.disabled = true;
        btnLoadMoreArticles.innerHTML = "<span>⏳ Chargement...</span>";
      }
    } else if (!silent) {
      loadingState.style.display = "block";
      articlesContainer.style.display = "none";
      emptyState.style.display = "none";
      if (streamPaginationBar) streamPaginationBar.style.display = "none";
    }

    try {
      const params = new URLSearchParams();
      params.set("period", state.period);
      if (state.period === "custom") {
        if (state.startDate) params.set("start_date", state.startDate);
        if (state.endDate) params.set("end_date", state.endDate);
      }
      if (state.keywordId) {
        params.set("keyword_id", state.keywordId);
      }
      if (state.sourceId) {
        params.set("source_id", state.sourceId);
      }
      if (state.folderId) {
        params.set("folder_id", state.folderId);
      }
      if (state.tagId) {
        params.set("tag_id", state.tagId);
      }
      if (state.search.trim()) {
        params.set("search", state.search.trim());
      }
      if (state.source) {
        params.set("source", state.source);
      }
      if (state.engine) {
        params.set("engine", state.engine);
      }
      if (state.bookmarkedOnly) {
        params.set("bookmarked_only", "true");
      }
      if (state.unreadOnly) {
        params.set("unread_only", "true");
      }
      if (state.corroboratedOnly) {
        params.set("corroborated_only", "true");
      }
      if (state.reliability) {
        params.set("reliability", state.reliability);
      }
      if (state.hasNote !== null && state.hasNote !== undefined) {
        params.set("has_note", state.hasNote ? "true" : "false");
      }
      if (state.entity) {
        params.set("entity", state.entity);
      }

      let fetchLimit = 48;
      let targetPage = 1;

      if (loadAll || state.limit === "all") {
        fetchLimit = 2000;
        targetPage = 1;
        state.limit = "all";
        state.page = 1;
      } else {
        fetchLimit = parseInt(state.limit, 10) || 48;
        if (append) {
          targetPage = (state.page || 1) + 1;
        } else {
          targetPage = 1;
          state.page = 1;
        }
      }

      params.set("page", String(targetPage));
      params.set("limit", String(fetchLimit));

      const resp = await fetch(`/api/articles?${params.toString()}`);
      if (!resp.ok) throw new Error("Erreur de récupération des articles");
      const data = await resp.json();

      const newItems = data.items || [];
      state.totalCount = data.total || 0;

      if (append) {
        state.page = targetPage;
        const startIndex = state.articles.length;
        state.articles = state.articles.concat(newItems);
        appendArticleCards(newItems, startIndex);
      } else {
        state.page = 1;
        state.articles = newItems;
        state.selectedIndex = -1; // Reset keyboard selection
        renderArticles();
      }

      updateFeedHeader();
      updatePaginationUI();
      loadStats();
      updateBadgesPeriod();

    } catch (e) {
      if (!silent) {
        showToast("Erreur lors du chargement des dépêches.", "error");
      }
    } finally {
      state.isLoadingMore = false;
      if (btnLoadMoreArticles) {
        btnLoadMoreArticles.disabled = false;
        btnLoadMoreArticles.innerHTML = "<span>📥 Charger les suivantes (+48)</span>";
      }
      if (!silent) {
        loadingState.style.display = "none";
      }
    }
  }

  function updateFeedHeader() {
    let title = "";
    if (state.bookmarkedOnly) {
      title = "⭐ Sélection pour la Revue de Presse";
    } else if (state.folderId) {
      const f = state.folders.find(x => String(x.id) === String(state.folderId));
      title = f ? `🌍 Théâtre : ${f.name}` : "Théâtre d'opérations";
    } else if (state.tagId) {
      const t = state.tags.find(x => String(x.id) === String(state.tagId));
      title = t ? `🏷️ Tag : #${t.name}` : "Tag d'investigation";
    } else if (state.unreadOnly) {
      title = "📬 Dépêches non lues";
    } else if (state.sourceId) {
      const activeSrc = state.sources.find(s => String(s.id) === String(state.sourceId));
      title = activeSrc ? `Flux direct : ${activeSrc.name}` : "Source sélectionnée";
    } else if (state.keywordId) {
      const activeKw = state.keywords.find(k => String(k.id) === String(state.keywordId));
      title = activeKw ? `Veille sur : ${activeKw.term}` : "Sujet sélectionné";
    } else if (state.engine) {
      const engMap = { google: "Google News", bing: "Bing News", gdelt: "GDELT Doc 2.0", telegram: "Telegram OSINT", yahoo: "Yahoo News", direct: "Flux Directs" };
      title = `🌐 Flux ${engMap[state.engine] || state.engine}`;
    } else {
      title = "Flux global de la Cellule de Veille";
    }

    let periodLabel = ` • ${formatPeriodDisplay(state.period, state.startDate, state.endDate)}`;

    if (state.unreadOnly) {
      periodLabel += " (Non lus uniquement)";
    }

    if (state.engine && (state.keywordId || state.sourceId || state.folderId || state.tagId)) {
      const engMap = { google: "Google News", bing: "Bing News", gdelt: "GDELT Doc 2.0", telegram: "Telegram OSINT", yahoo: "Yahoo News", direct: "Flux Direct" };
      periodLabel += ` • Moteur : ${engMap[state.engine] || state.engine}`;
    }

    currentFeedTitle.textContent = title + periodLabel;
    feedCounter.textContent = `${state.totalCount} dépêche(s) disponible(s)`;

    updateTimeButtonsUI();
    updateActiveFilterTags();
  }

  function resetAllFilters() {
    state.period = "24h";
    state.startDate = "";
    state.endDate = "";
    state.keywordId = "";
    state.sourceId = "";
    state.folderId = null;
    state.tagId = null;
    state.engine = "";
    state.search = "";
    state.source = "";
    state.bookmarkedOnly = false;
    state.unreadOnly = false;
    if (searchInput) searchInput.value = "";
    if (clearSearchBtn) clearSearchBtn.style.display = "none";
    updateTimeButtonsUI();
    resetNavActiveStates();
    if (navAllFeeds) navAllFeeds.classList.add("active");
    if (filterAllStatusBtn) filterAllStatusBtn.classList.add("active");
    if (filterUnreadStatusBtn) filterUnreadStatusBtn.classList.remove("active");
    if (bookmarkFilterBtn) bookmarkFilterBtn.classList.remove("active");
    if (allSourcesChip) allSourcesChip.classList.add("active");
    if (sourcesChipsContainer) {
      sourcesChipsContainer.querySelectorAll(".source-chip").forEach(c => c.classList.remove("active"));
    }
    document.querySelectorAll(".engine-filter-chip").forEach(chip => {
      chip.classList.toggle("active", (chip.dataset.engine || "") === "");
    });
    updateActiveChip();
    loadArticles();
  }

  function updateActiveFilterTags() {
    const container = document.getElementById("activeFilterTags");
    if (!container) return;
    container.replaceChildren();

    const activeFilters = [];

    // 1. Filtre Mot-clé
    if (state.keywordId) {
      const kw = state.keywords.find(k => String(k.id) === String(state.keywordId));
      if (kw) {
        activeFilters.push({
          type: "keyword",
          label: "Sujet",
          value: kw.term,
          clear: () => {
            state.keywordId = "";
            updateActiveChip();
            loadArticles();
          }
        });
      }
    }

    // 2. Filtre Source Directe
    if (state.sourceId) {
      const src = state.sources.find(s => String(s.id) === String(state.sourceId));
      if (src) {
        activeFilters.push({
          type: "source",
          label: "Média",
          value: src.name,
          clear: () => {
            state.sourceId = "";
            if (allSourcesChip) allSourcesChip.classList.add("active");
            if (sourcesChipsContainer) {
              sourcesChipsContainer.querySelectorAll(".source-chip").forEach(c => c.classList.remove("active"));
            }
            loadArticles();
          }
        });
      }
    }

    // 3. Filtre Moteur
    if (state.engine) {
      const engMap = { google: "Google News", bing: "Bing News", gdelt: "GDELT Doc 2.0", telegram: "Telegram OSINT", yahoo: "Yahoo News", direct: "Flux Direct" };
      activeFilters.push({
        type: "engine",
        label: "Moteur",
        value: engMap[state.engine] || state.engine,
        clear: () => {
          state.engine = "";
          document.querySelectorAll(".sidebar-nav-item[data-engine]").forEach(el => {
            el.classList.toggle("active", (el.dataset.engine || "") === "");
          });
          document.querySelectorAll(".engine-filter-chip").forEach(chip => {
            chip.classList.toggle("active", (chip.dataset.engine || "") === "");
          });
          loadArticles();
        }
      });
    }

    // 4. Filtre Recherche
    if (state.search && state.search.trim()) {
      activeFilters.push({
        type: "search",
        label: "Recherche",
        value: state.search.trim(),
        clear: () => {
          state.search = "";
          if (searchInput) searchInput.value = "";
          if (clearSearchBtn) clearSearchBtn.style.display = "none";
          loadArticles();
        }
      });
    }

    // 5. Filtre Non Lus
    if (state.unreadOnly) {
      activeFilters.push({
        type: "status",
        label: "Statut",
        value: "Non lus",
        clear: () => {
          state.unreadOnly = false;
          if (navAllFeeds) navAllFeeds.classList.add("active");
          if (navUnreadFeeds) navUnreadFeeds.classList.remove("active");
          if (filterAllStatusBtn) filterAllStatusBtn.classList.add("active");
          if (filterUnreadStatusBtn) filterUnreadStatusBtn.classList.remove("active");
          loadArticles();
        }
      });
    }

    // 6. Filtre Revue
    if (state.bookmarkedOnly) {
      activeFilters.push({
        type: "status",
        label: "Revue",
        value: "⭐ Retenus",
        clear: () => {
          state.bookmarkedOnly = false;
          if (navBookmarks) navBookmarks.classList.remove("active");
          if (navAllFeeds) navAllFeeds.classList.add("active");
          if (bookmarkFilterBtn) bookmarkFilterBtn.classList.remove("active");
          loadArticles();
        }
      });
    }

    // 7. Filtre Temporel (si différent du 24h par défaut)
    if (state.period !== "24h") {
      activeFilters.push({
        type: "period",
        label: "Période",
        value: formatPeriodDisplay(state.period, state.startDate, state.endDate),
        clear: () => {
          state.period = "24h";
          state.startDate = "";
          state.endDate = "";
          updateTimeButtonsUI();
          updateBadgesPeriod();
          loadArticles();
        }
      });
    }

    if (activeFilters.length === 0) {
      container.style.display = "none";
      return;
    }

    container.style.display = "flex";

    activeFilters.forEach(f => {
      const pill = document.createElement("div");
      pill.className = `active-filter-pill active-pill-${f.type}`;
      
      const label = document.createElement("span");
      label.className = "filter-pill-label";
      label.textContent = `${f.label}:`;

      const val = document.createElement("span");
      val.className = "filter-pill-val";
      val.textContent = f.value;

      const btn = document.createElement("button");
      btn.className = "filter-pill-clear";
      btn.innerHTML = "&times;";
      btn.title = `Retirer le filtre ${f.label}`;
      btn.onclick = (e) => {
        e.stopPropagation();
        f.clear();
      };

      pill.appendChild(label);
      pill.appendChild(val);
      pill.appendChild(btn);
      container.appendChild(pill);
    });

    const clearAllBtn = document.createElement("button");
    clearAllBtn.className = "btn-clear-all-filters";
    clearAllBtn.innerHTML = "<span>Tout effacer</span>";
    clearAllBtn.title = "Revenir au flux global sans aucun filtre";
    clearAllBtn.onclick = () => {
      resetAllFilters();
    };
    container.appendChild(clearAllBtn);
  }

  // --------------------------------------------------------------------------
  // DÉTECTION LINGUISTIQUE & AUTO-TRADUCTION IMMÉDIATE (Axe 4 & Bilingue)
  // --------------------------------------------------------------------------
  function detectSourceLanguage(text) {
    if (!text || typeof text !== "string") return "fr";
    const s = text.trim();
    if (!s) return "fr";

    // 1. Arabe
    if (/[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]/.test(s)) return "ar";

    // 2. Amharique / Ge'ez
    if (/[\u1200-\u137F]/.test(s)) return "am";

    // 3. Cyrillique
    if (/[\u0400-\u04FF]/.test(s)) return "ru";

    // 4. Chinois
    if (/[\u4e00-\u9fff]/.test(s)) return "zh";

    // 5. Somali (mots clés caractéristiques)
    if (/\b(iyo|kuwaas|waxaa|sida|madaxweynaha|ciidamada|ayaa|somalia|soomaaliya|dagaal|waxay|hay'adda|wasaaradda|kulan|gobolka|degmada)\b/i.test(s)) return "so";

    // 6. Turc
    if (/[ğışĞİŞ]/.test(s)) return "tr";

    // 7. Scoring pondéré haute précision
    const hasFrAccents = (s.match(/[éèêëàâîïôùûçœæÉÈÊËÀÂÎÏÔÙÛÇ]/g) || []).length;
    const hasFrElisions = (s.match(/\b[cjdlsmnqu]['’][a-zA-Z\u00C0-\u017F]/gi) || []).length;
    const lower = s.toLowerCase();
    const frWords = (lower.match(/\b(le|la|les|un|une|des|du|de|dans|pour|avec|sur|par|est|sont|cette|ces|ce|cet|qui|que|quoi|dont|où|mais|ou|et|donc|au|aux|à|sa|son|ses|leur|leurs|nous|vous|ils|elles|ont|fait|faire|après|avant|entre|selon|vers|contre|sans|sous|plus|très|pays|ministre|président|gouvernement|armée|sécurité|décision|dépêche|accord|djiboutienne)\b/gi) || []).length;
    const enWords = (lower.match(/\b(the|and|is|are|was|were|been|has|have|had|with|from|this|that|these|those|they|their|which|about|would|could|should|said|says|statement|forces|military|for|in|at|on|to|of|by|after|trade|businesses|security|president|minister|ministers|attack|governance|player|report|news)\b/gi) || []).length;
    const esWords = (lower.match(/\b(el|los|las|del|por|para|con|sobre|este|esta|estos|estas|pero|gobierno|se|su|sus|sumó|rechazo|embajada|nuevo|nueva|acuerdo|seguridad|relaciones|exteriores)\b/gi) || []).length;
    const esSpecial = (s.match(/[ñ¿¡]/g) || []).length;

    const frScore = hasFrAccents * 3 + hasFrElisions * 3 + frWords;
    const enScore = enWords * 2;
    const esScore = esWords * 2 + esSpecial * 3;

    if (frScore > enScore && frScore > esScore) return "fr";
    if (enScore > frScore && enScore > esScore) return "en";
    if (esScore > frScore && esScore > enScore) return "es";

    if (enScore > 0 && enScore >= frScore) return "en";
    if (esScore > 0 && esScore >= frScore) return "es";

    return "fr";
  }

  function isLikelyForeignArticle(art) {
    if (!art) return false;
    // Si explicitement marqué comme français natif, ce n'est PAS un article étranger
    if (art.translation_status === "french_native") return false;
    // Si la source est une source francophone connue
    const src = (art.source_name || "").toLowerCase();
    const url = (art.url || "").toLowerCase();
    if (src.includes("djiboutienne") || src.includes("nation djibouti") || src.includes("france 24") || src.includes("rfi") || src.includes("lemonde") || src.includes("jeune afrique") || src.includes("gabon media") || url.includes(".dj") || url.includes("france24.com") || url.includes("rfi.fr")) {
      return false;
    }
    // Si le titre contient des caractères non-latins (arabe, amharique, cyrillique, chinois)
    if (/[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\u1200-\u137F\u0400-\u04FF\u4e00-\u9fff]/.test(art.title || "")) {
      return true;
    }
    const sample = `${art.title || ""} ${art.summary || ""}`;
    const lang = detectSourceLanguage(sample);
    if (lang === "fr") return false;
    if (lang === "ar" || lang === "so" || lang === "am" || lang === "en" || lang === "tr" || lang === "es" || lang === "ru" || lang === "zh") {
      return true;
    }
    return false;
  }

  async function autoTranslateArticlesBatch(articlesList) {
    if (!articlesList || articlesList.length === 0) return;
    const ids = articlesList.map(a => a.id).filter(Boolean);
    if (ids.length === 0) return;

    try {
      const resp = await fetch("/api/articles/translate-batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ article_ids: ids })
      });
      if (!resp.ok) return;
      const data = await resp.json();
      const translatedMap = data.translated || {};

      Object.keys(translatedMap).forEach(idStr => {
        const item = translatedMap[idStr];
        if (item && item.title_fr) {
          const art = state.articles.find(a => String(a.id) === String(idStr));
          if (art) {
            art.title_fr = item.title_fr;
            art.content_fr = item.content_fr;
            art.translation_status = item.status;
            // Met à jour la carte dans le flux pour afficher immédiatement la VF
            updateCardTranslationUI(art.id, !art._showingOriginal);
          }
          if (state.activeArticle && String(state.activeArticle.id) === String(idStr)) {
            state.activeArticle.title_fr = item.title_fr;
            state.activeArticle.content_fr = item.content_fr;
            state.activeArticle.translation_status = item.status;
            updateReaderContentTranslation(state.activeArticle);
          }
        }
      });
    } catch (err) {
      console.warn("Échec silencieux auto-traduction batch:", err);
    }
  }

  function renderArticles() {
    articlesContainer.replaceChildren();

    if (state.articles.length === 0) {
      emptyState.style.display = "block";
      articlesContainer.style.display = "none";
      if (streamPaginationBar) streamPaginationBar.style.display = "none";
      
      const emptyTitle = document.getElementById("emptyStateTitle");
      const emptyDesc = document.getElementById("emptyStateDesc");
      const emptyResetBtn = document.getElementById("emptyResetBtn");
      const emptyExpandBtn = document.getElementById("emptyExpandPeriodBtn");

      if (emptyDesc) {
        if (state.keywordId && state.sourceId) {
          const kw = state.keywords.find(k => String(k.id) === String(state.keywordId));
          const src = state.sources.find(s => String(s.id) === String(state.sourceId));
          emptyDesc.innerHTML = `Aucune dépêche trouvée pour le croisement du sujet <strong>${kw ? escapeHtml(kw.term) : ''}</strong> et du média <strong>${src ? escapeHtml(src.name) : ''}</strong> sur cette période.<br><span style="font-size:0.85rem; color:var(--text-muted);">Astuce : Cliquez sur « Tout effacer » pour voir toutes les dépêches de cette source ou de ce sujet.</span>`;
        } else if (state.sourceId) {
          const src = state.sources.find(s => String(s.id) === String(state.sourceId));
          emptyDesc.innerHTML = `Aucune dépêche récente trouvée pour le média <strong>${src ? escapeHtml(src.name) : ''}</strong> sur la période sélectionnée (${escapeHtml(state.period)}).`;
        } else if (state.keywordId) {
          const kw = state.keywords.find(k => String(k.id) === String(state.keywordId));
          emptyDesc.innerHTML = `Aucune actualité récente trouvée pour le sujet <strong>${kw ? escapeHtml(kw.term) : ''}</strong> sur la période sélectionnée (${escapeHtml(state.period)}).`;
        } else {
          emptyDesc.textContent = "Aucun article ne correspond à votre combinaison de filtres temporels et de mots-clés.";
        }
      }

      if (emptyResetBtn) {
        emptyResetBtn.onclick = () => resetAllFilters();
      }
      if (emptyExpandBtn) {
        emptyExpandBtn.onclick = () => {
          state.period = "all";
          timeButtons.forEach(b => b.classList.toggle("active", b.dataset.period === "all"));
          updateBadgesPeriod();
          loadArticles();
        };
      }
      return;
    }

    emptyState.style.display = "none";
    
    // Application du layout sélectionné (Magazine, Cards ou Liste)
    if (state.layout === "magazine") {
      articlesContainer.className = "articles-grid magazine-layout";
      articlesContainer.style.display = "grid";
    } else if (state.layout === "cards") {
      articlesContainer.className = "articles-grid cards-layout";
      articlesContainer.style.display = "grid";
    } else {
      articlesContainer.className = "articles-grid list-layout";
      articlesContainer.style.display = "flex";
    }

    state.articles.forEach((art, index) => {
      const card = createArticleCard(art, index);
      articlesContainer.appendChild(card);
    });

    // Auto-traduction immédiate en tâche de fond des dépêches étrangères visibles
    const pendingForeign = state.articles.filter(a => !a.title_fr && isLikelyForeignArticle(a));
    if (pendingForeign.length > 0) {
      autoTranslateArticlesBatch(pendingForeign.slice(0, 30));
    }
  }

  function appendArticleCards(newItems, startIndex) {
    if (!newItems || newItems.length === 0) return;
    emptyState.style.display = "none";
    if (articlesContainer.style.display === "none") {
      if (state.layout === "magazine") {
        articlesContainer.className = "articles-grid magazine-layout";
        articlesContainer.style.display = "grid";
      } else if (state.layout === "cards") {
        articlesContainer.className = "articles-grid cards-layout";
        articlesContainer.style.display = "grid";
      } else {
        articlesContainer.className = "articles-grid list-layout";
        articlesContainer.style.display = "flex";
      }
    }

    newItems.forEach((art, i) => {
      const card = createArticleCard(art, startIndex + i);
      articlesContainer.appendChild(card);
    });

    const pendingNewForeign = newItems.filter(a => !a.title_fr && isLikelyForeignArticle(a));
    if (pendingNewForeign.length > 0) {
      autoTranslateArticlesBatch(pendingNewForeign.slice(0, 20));
    }
  }

  function createArticleCard(art, index) {
    const card = document.createElement("article");
    card.className = `article-card ${art.is_read ? "read-item" : "unread-item"}`;
    card.dataset.articleId = art.id;
    card.dataset.index = index;

    // Média d'illustration
    const media = document.createElement("div");
    media.className = "card-media";

    const img = document.createElement("img");
    img.className = "card-image";
    img.src = art.local_image_path || art.image_url || "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=800&q=80";
    img.alt = art.title;
    img.loading = "lazy";
    img.onerror = () => {
      img.src = "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=800&q=80";
    };

    // Badge thématique sur l'image
    // Badge de Souveraineté & Théâtre Géopolitique sur l'image
    const badgeOverlay = document.createElement("div");
    badgeOverlay.className = "card-badge-overlay";

    const theaterMeta = {
      "Djibouti": { flag: "🇩🇯", label: "Djibouti", color: "#1d4ed8" },
      "Éthiopie": { flag: "🇪🇹", label: "Éthiopie", color: "#d97706" },
      "Érythrée": { flag: "🇪🇷", label: "Érythrée", color: "#06b6d4" },
      "Eritrea": { flag: "🇪🇷", label: "Érythrée", color: "#06b6d4" },
      "Somalie": { flag: "🇸🇴", label: "Somalie", color: "#059669" },
      "Somaliland": { flag: "🇸🇴", label: "Somaliland", color: "#ec4899" },
      "Yémen": { flag: "🇾🇪", label: "Yémen", color: "#dc2626" },
      "Houthis / Mer Rouge": { flag: "🇾🇪", label: "Mer Rouge", color: "#b91c1c" },
      "Terrorisme": { flag: "🚨", label: "Terrorisme", color: "#991b1b" },
      "Al-Shabaab / Terrorisme": { flag: "🚨", label: "Al-Shabaab", color: "#991b1b" },
      "Corne de l'Afrique": { flag: "🧭", label: "Corne de l'Afrique", color: "#7c3aed" }
    };

    const termKey = art.keyword_term || "";
    const meta = theaterMeta[termKey] || { flag: "📍", label: termKey || "Général", color: art.keyword_color || "#3b82f6" };

    const dot = document.createElement("span");
    dot.className = "chip-color-dot";
    dot.style.backgroundColor = meta.color;

    const badgeText = document.createElement("span");
    badgeText.textContent = `${meta.flag} ${meta.label}`;

    badgeOverlay.appendChild(dot);
    badgeOverlay.appendChild(badgeText);

    // Badge de sélection officielle SDAT
    if (art.is_bookmarked) {
      const sdatBadge = document.createElement("span");
      sdatBadge.className = "badge-sdat-selected";
      sdatBadge.innerHTML = "⭐ SDAT";
      sdatBadge.title = art.sdat_rubrique ? `Retenu pour la revue SDAT : ${art.sdat_rubrique}` : "Retenu pour la revue de presse SDAT";
      badgeOverlay.appendChild(sdatBadge);
    } else if (art.local_image_path) {
      const sancBadge = document.createElement("span");
      sancBadge.className = "badge-sanctuarized";
      sancBadge.innerHTML = "💾 Local";
      sancBadge.title = "Image archivée localement";
      badgeOverlay.appendChild(sancBadge);
    }

    // Badge de recoupement multi-sources (Story Clustering)
    if (art.corroborated_count && art.corroborated_count >= 2) {
      const clusterBadge = document.createElement("span");
      clusterBadge.className = "badge-sanctuarized badge-cluster-interactive";
      clusterBadge.style.cssText = "background: rgba(16, 185, 129, 0.9); color: #fff; font-weight: 700; margin-left: 4px; cursor: pointer;";
      clusterBadge.textContent = `🔗 ${art.corroborated_count} sources`;
      clusterBadge.title = `Information recoupée par ${art.corroborated_count} sources distinctes. Cliquer pour voir les dépêches associées.`;
      clusterBadge.addEventListener("click", (e) => {
        e.stopPropagation();
        openReaderPane(art.id, { scrollToCorrob: true });
      });
      badgeOverlay.appendChild(clusterBadge);
    }

    // Bouton ⭐ Favori / Revue de presse
    const bookmarkBtn = document.createElement("button");
    bookmarkBtn.className = `btn-card-bookmark ${art.is_bookmarked ? "bookmarked" : ""}`;
    bookmarkBtn.title = art.is_bookmarked ? "Retirer de la revue" : "Retenir pour le bulletin";
    bookmarkBtn.textContent = "⭐";
    bookmarkBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await toggleBookmark(art.id, bookmarkBtn);
    });

    media.appendChild(img);
    media.appendChild(badgeOverlay);
    media.appendChild(bookmarkBtn);

    // Corps de la carte
    const body = document.createElement("div");
    body.className = "card-body";

    // Barre de source & date
    const sourceBar = document.createElement("div");
    sourceBar.className = "card-source-bar";

    if (art.source_favicon) {
      const fav = document.createElement("img");
      fav.className = "card-favicon";
      fav.src = art.source_favicon;
      fav.alt = "";
      fav.onerror = () => fav.style.display = "none";
      sourceBar.appendChild(fav);
    }

    const sourceName = document.createElement("span");
    sourceName.className = "card-source-name";
    sourceName.textContent = art.source_name || "Presse";
    sourceName.title = `Filtrer les dépêches de : ${art.source_name || "cette source"}`;
    sourceName.style.cursor = "pointer";
    sourceName.addEventListener("click", (e) => {
      e.stopPropagation();
      state.source = art.source_name;
      loadArticles();
    });

    // Badge typologie de source (Axe 5)
    if (art.source_type && art.source_type !== "presse_indep") {
      const stBadge = document.createElement("span");
      stBadge.className = "badge-source-type";
      const stMap = {
        "officiel": "🏛️ Officiel",
        "agence": "📡 Agence",
        "partisan_propagande": "⚠️ Partisan",
        "osint_terrain": "🕵️ OSINT"
      };
      stBadge.textContent = stMap[art.source_type] || art.source_type;
      sourceBar.appendChild(stBadge);
    }

    // Badge moteur d'acquisition (Google, Bing, Yahoo, Direct, GDELT, Telegram)
    const engineBadge = document.createElement("span");
    const eng = (art.engine || "google").toLowerCase();
    engineBadge.className = `badge-engine badge-engine-${eng}`;
    if (eng === "bing") {
      engineBadge.textContent = "Bing";
      engineBadge.title = "Acquis via Bing News Search — Cliquer pour filtrer";
    } else if (eng === "yahoo") {
      engineBadge.textContent = "Yahoo";
      engineBadge.title = "Acquis via Yahoo News RSS — Cliquer pour filtrer";
    } else if (eng === "direct") {
      engineBadge.textContent = "Direct RSS";
      engineBadge.title = "Flux RSS direct de l'éditeur — Cliquer pour filtrer";
    } else if (eng === "gdelt") {
      engineBadge.textContent = "🌐 GDELT";
      engineBadge.title = "Acquis via GDELT Project Doc 2.0 API — Cliquer pour filtrer";
    } else if (eng === "telegram") {
      engineBadge.textContent = "✈️ TG";
      engineBadge.title = "Scrapé en direct sur canal Telegram OSINT — Cliquer pour filtrer";
    } else {
      engineBadge.textContent = "G News";
      engineBadge.title = "Acquis via Google News — Cliquer pour filtrer";
    }
    engineBadge.style.cursor = "pointer";
    engineBadge.addEventListener("click", (e) => {
      e.stopPropagation();
      setEngineFilter(eng);
    });

    const cleanUrl = getCleanArticleUrl(art.url);
    const domain = getDomainFromUrl(cleanUrl);

    const timeText = document.createElement("span");
    timeText.className = "card-time";
    timeText.textContent = art.published_relative || "";

    // Bouton d'accès direct au site officiel sur la barre de source
    const extLink = document.createElement("a");
    extLink.href = cleanUrl;
    extLink.target = "_blank";
    extLink.rel = "noopener noreferrer";
    extLink.className = "card-ext-link-btn";
    extLink.title = `Ouvrir directement sur ${domain || art.source_name || "le site source"}`;
    extLink.innerHTML = "<span>↗ Ouvrir</span>";
    extLink.addEventListener("click", (e) => {
      e.stopPropagation();
    });

    sourceBar.appendChild(sourceName);
    sourceBar.appendChild(engineBadge);
    sourceBar.appendChild(timeText);
    sourceBar.appendChild(extLink);

    // Détermination stricte : Français natif certifié vs Article étranger à traduire
    const isNativeFrench = (art.translation_status === "french_native") || (!isLikelyForeignArticle(art));
    const isForeign = !isNativeFrench;
    const showFr = Boolean(isForeign && art.title_fr && !art._showingOriginal);

    const title = document.createElement("h3");
    title.className = "card-title";
    // Pour le français natif : texte STRICTEMENT d'origine sans aucune altération !
    title.textContent = isNativeFrench ? art.title : (showFr && art.title_fr ? art.title_fr : art.title);

    // Résumé
    const summary = document.createElement("p");
    summary.className = "card-summary";
    summary.textContent = isNativeFrench
      ? (art.summary || "Consultez l'article pour le point complet.")
      : (showFr && art.content_fr ? (art.content_fr.slice(0, 200) + '...') : (art.summary || "Consultez l'article pour le point complet."));

    // Entités détectées (Axe 5) — Cliquables pour filtrer en 1 clic
    if (art.detected_entities_json) {
      try {
        const ents = JSON.parse(art.detected_entities_json);
        if (Array.isArray(ents) && ents.length > 0) {
          const entRow = document.createElement("div");
          entRow.className = "card-entities-row";
          ents.slice(0, 3).forEach(ent => {
            const entChip = document.createElement("span");
            entChip.className = "card-entity-chip";
            entChip.textContent = ent.name;
            entChip.title = `Cliquer pour filtrer toutes les dépêches mentionnant « ${ent.name} »`;
            entChip.style.cursor = "pointer";
            if (ent.color) entChip.style.borderColor = ent.color;
            entChip.addEventListener("click", (ev) => {
              ev.stopPropagation();
              const qTerm = ent.name.includes("/") ? ent.name.split("/")[0].trim() : ent.name;
              state.search = `"${qTerm}"`;
              if (searchInput) searchInput.value = state.search;
              if (clearSearchBtn) clearSearchBtn.style.display = "block";
              showToast(`Filtre entité activé : ${ent.name}`, "info");
              loadArticles(true);
            });
            entRow.appendChild(entChip);
          });
          body.appendChild(entRow);
        }
      } catch (e) {}
    }

    // Pied de carte ergonomique avec bouton de langue originale / version française
    const footer = document.createElement("div");
    footer.className = "card-footer";

    const footerLeft = document.createElement("div");
    footerLeft.className = "card-footer-left";

    const readTime = document.createElement("div");
    readTime.className = "card-read-time";
    readTime.textContent = `⏱️ ${art.reading_time_min || 2} min`;

    // Bouton de langue originale / traduction (Axe 4 & Demande utilisateur)
    const transBtn = document.createElement("button");
    transBtn.className = "btn-translate-card";

    if (isNativeFrench) {
      // Si c'est en français, c'est en français : badge sobre indicatif sans altération
      transBtn.classList.add("btn-native-fr");
      transBtn.innerHTML = "<span>🇫🇷 FR</span>";
      transBtn.title = "Article rédigé nativement en français — Aucun changement";
      transBtn.style.cursor = "default";
      transBtn.style.opacity = "0.75";
      transBtn.addEventListener("click", (e) => {
        e.stopPropagation();
      });
    } else if (art.title_fr) {
      if (art._showingOriginal) {
        transBtn.classList.add("btn-showing-orig");
        transBtn.innerHTML = "<span>🇫🇷 Version française</span>";
        transBtn.title = "Basculer sur la traduction française (VF)";
      } else {
        transBtn.classList.add("btn-lang-orig");
        transBtn.innerHTML = "<span>🌐 Langue originale</span>";
        transBtn.title = "Consulter le texte dans sa langue d'origine";
      }
      transBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleArticleTranslation(art.id);
      });
    } else {
      transBtn.classList.add("loading");
      transBtn.innerHTML = "<span>⏳ Traduction FR...</span>";
      transBtn.title = "Traduction automatique en cours...";
      transBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleArticleTranslation(art.id);
      });
    }

    const directLinkBtn = document.createElement("a");
    directLinkBtn.href = cleanUrl;
    directLinkBtn.target = "_blank";
    directLinkBtn.rel = "noopener noreferrer";
    directLinkBtn.className = "card-direct-source-btn";
    directLinkBtn.title = `Visiter l'article d'origine sur ${domain || art.source_name || "le web"}`;
    directLinkBtn.innerHTML = "<span>🌐 Source ↗</span>";
    directLinkBtn.addEventListener("click", (e) => {
      e.stopPropagation();
    });

    footerLeft.appendChild(readTime);
    footerLeft.appendChild(transBtn);
    footerLeft.appendChild(directLinkBtn);

    const actionHint = document.createElement("div");
    actionHint.className = "card-action-hint";
    actionHint.innerHTML = "Lire l'analyse &rarr;";

    footer.appendChild(footerLeft);
    footer.appendChild(actionHint);

    body.appendChild(sourceBar);
    body.appendChild(title);
    body.appendChild(summary);
    body.appendChild(footer);

    card.appendChild(media);
    card.appendChild(body);

    // Clic carte -> Définir index actif + Ouvrir dans le panneau de lecture 3 colonnes sans scroll parasite
    card.addEventListener("click", () => {
      setKeyboardActiveIndex(index, true, true);
    });

    return card;
  }

  function updatePaginationUI() {
    if (!streamPaginationBar) return;

    const displayed = state.articles.length;
    const total = state.totalCount || 0;

    // Mise à jour de l'état actif des boutons de limite
    limitButtons.forEach(btn => {
      btn.classList.toggle("active", String(btn.dataset.limit) === String(state.limit));
    });

    if (total === 0 || displayed === 0) {
      streamPaginationBar.style.display = "none";
      return;
    }

    streamPaginationBar.style.display = "flex";

    if (paginationCountText) {
      paginationCountText.textContent = `Affichage de ${displayed} sur ${total} dépêche(s)`;
    }

    if (paginationProgressFill) {
      const pct = Math.min(100, Math.round((displayed / Math.max(1, total)) * 100));
      paginationProgressFill.style.width = `${pct}%`;
    }

    if (btnLoadAllCount) {
      btnLoadAllCount.textContent = total;
    }

    const hasMore = displayed < total && state.limit !== "all";

    if (btnLoadMoreArticles) {
      btnLoadMoreArticles.style.display = hasMore ? "inline-flex" : "none";
    }

    if (btnLoadAllArticles) {
      btnLoadAllArticles.style.display = hasMore ? "inline-flex" : "none";
    }
  }

  // --------------------------------------------------------------------------
  // 5. NAVIGATION CLAVIER (j / k STYLE INOREADER / GOOGLE READER)
  // --------------------------------------------------------------------------
  function setKeyboardActiveIndex(newIndex, autoOpen = true, isUserClick = false) {
    const cards = articlesContainer.querySelectorAll(".article-card");
    if (cards.length === 0) return;

    if (newIndex < 0) newIndex = 0;
    if (newIndex >= cards.length) newIndex = cards.length - 1;

    state.selectedIndex = newIndex;

    cards.forEach((card, idx) => {
      if (idx === newIndex) {
        card.classList.add("keyboard-active");
        card.classList.add("active-article");
        if (!isUserClick) {
          card.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      } else {
        card.classList.remove("keyboard-active");
        card.classList.remove("active-article");
      }
    });

    if (autoOpen && state.articles[newIndex]) {
      openReaderPane(state.articles[newIndex].id);
    }
  }

  function getActiveCardArticle() {
    if (state.selectedIndex >= 0 && state.selectedIndex < state.articles.length) {
      return state.articles[state.selectedIndex];
    }
    return null;
  }

  // Écoute des touches clavier globales
  document.addEventListener("keydown", (e) => {
    // Si l'utilisateur est en train de taper dans un champ de saisie, ne pas intercepter
    const tag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
    if (tag === "input" || tag === "select" || tag === "textarea") {
      if (e.key === "Escape") {
        document.activeElement.blur();
      }
      return;
    }

    // Raccourci Shift + A : Tout marquer comme lu
    if (e.shiftKey && (e.key === "A" || e.key === "a")) {
      e.preventDefault();
      markAllAsRead();
      return;
    }

    // Touches simples
    switch (e.key) {
      case "j": // Suivant
      case "ArrowDown":
        e.preventDefault();
        setKeyboardActiveIndex(state.selectedIndex + 1, true);
        break;

      case "k": // Précédent
      case "ArrowUp":
        e.preventDefault();
        setKeyboardActiveIndex(state.selectedIndex - 1, true);
        break;

      case "o": // Basculer le volet latéral
        e.preventDefault();
        if (readerPane && readerPane.classList.contains("open")) {
          closeReaderPane();
        } else {
          const art = state.activeArticle || getActiveCardArticle() || state.articles[0];
          if (art) openReaderPane(art.id);
        }
        break;

      case "z": // Plein écran Zen
        e.preventDefault();
        if (readerPane) {
          if (!readerPane.classList.contains("open")) {
            const artZ = state.activeArticle || getActiveCardArticle() || state.articles[0];
            if (artZ) openReaderPane(artZ.id);
          }
          readerPane.classList.toggle("fullscreen");
        }
        break;

      case "s": // Star / Bookmark
        e.preventDefault();
        const artS = state.activeArticle || getActiveCardArticle();
        if (artS) toggleBookmark(artS.id);
        break;

      case "m": // Basculer Lu / Non lu
        e.preventDefault();
        const artM = state.activeArticle || getActiveCardArticle();
        if (artM) toggleRead(artM.id);
        break;

      case "t": // Attribuer un tag
        e.preventDefault();
        const artT = state.activeArticle || getActiveCardArticle();
        if (artT) openAssignTagModal(artT.id);
        break;

      case "f": // Traduire en français à la volée (VF / VO)
        e.preventDefault();
        const artF = state.activeArticle || getActiveCardArticle();
        if (artF) toggleArticleTranslation(artF.id);
        break;

      case "c": // Copier Fiche Flash Renseignement
        e.preventDefault();
        const artC = state.activeArticle || getActiveCardArticle();
        if (artC) copyFlashIntelNote(artC);
        break;

      case "e": // Extraire le texte intégral + traduire
        e.preventDefault();
        const artE = state.activeArticle || getActiveCardArticle();
        if (artE) extractArticleFullText(artE.id, false);
        break;

      case "n": // Ouvrir / masquer la Note d'Analyste SDAT
        e.preventDefault();
        if (readerAnalystNoteBox) {
          const isHidden = readerAnalystNoteBox.style.display === "none";
          readerAnalystNoteBox.style.display = isHidden ? "block" : "none";
          if (isHidden && readerAnalystNoteInput) {
            readerAnalystNoteInput.focus();
          }
        }
        break;

      case "p": // Fiche d'incident A4 officielle (DGPN/SDAT)
        e.preventDefault();
        const artP = state.activeArticle || getActiveCardArticle();
        if (artP) {
          window.open(`/api/articles/${artP.id}/fiche`, "_blank");
        } else {
          showToast("Sélectionnez d'abord un article", "info");
        }
        break;

      case "[": // Masquer / Afficher barre latérale
        e.preventDefault();
        if (inoreaderSidebar) {
          const isCollapsed = inoreaderSidebar.classList.toggle("collapsed");
          try { localStorage.setItem("openveille_sidebar_collapsed", isCollapsed ? "1" : "0"); } catch (err) {}
        }
        break;

      case "v": // Ouvrir source originale dans un nouvel onglet
        e.preventDefault();
        const artToOpen = state.activeArticle || getActiveCardArticle();
        if (artToOpen && artToOpen.url) {
          window.open(getCleanArticleUrl(artToOpen.url), "_blank", "noopener,noreferrer");
        }
        break;

      case "/": // Recherche booléenne FTS5
        e.preventDefault();
        searchInput.focus();
        break;

      case "1": // Vue Magazine
        setLayout("magazine");
        break;
      case "2": // Vue Cartes
        setLayout("cards");
        break;
      case "3": // Vue Liste
        setLayout("list");
        break;

      case "?": // Aide Raccourcis
        e.preventDefault();
        shortcutsModal.style.display = "flex";
        break;

      case "Escape":
        if (sourceDeleteModal && sourceDeleteModal.style.display === "flex") {
          closeSourceDeleteModal();
          break;
        }
        if (confirmModal && confirmModal.style.display === "flex") {
          closeConfirmDialog(false);
          break;
        }
        if (readerPane && readerPane.classList.contains("open")) {
          closeReaderPane();
          break;
        }
        if (articleModal && articleModal.style.display === "flex") closeReader();
        if (rulesModal && rulesModal.style.display === "flex") rulesModal.style.display = "none";
        if (folderModal && folderModal.style.display === "flex") folderModal.style.display = "none";
        if (tagModal && tagModal.style.display === "flex") tagModal.style.display = "none";
        if (assignTagModal && assignTagModal.style.display === "flex") assignTagModal.style.display = "none";
        if (keywordsModal && keywordsModal.style.display === "flex") keywordsModal.style.display = "none";
        if (sourcesModal && sourcesModal.style.display === "flex") sourcesModal.style.display = "none";
        if (shortcutsModal && shortcutsModal.style.display === "flex") shortcutsModal.style.display = "none";
        if (customDatePopover && customDatePopover.style.display === "flex") customDatePopover.style.display = "none";
        document.body.style.overflow = "auto";
        break;
    }
  });

  function setLayout(layoutName) {
    state.layout = layoutName;
    try {
      localStorage.setItem("openveille_layout", layoutName);
    } catch (e) {}
    if (viewMagazineBtn) viewMagazineBtn.classList.toggle("active", layoutName === "magazine");
    if (viewCardsBtn) viewCardsBtn.classList.toggle("active", layoutName === "cards");
    if (viewListBtn) viewListBtn.classList.toggle("active", layoutName === "list");
    renderArticles();
    if (state.selectedIndex >= 0) {
      setKeyboardActiveIndex(state.selectedIndex);
    }
  }

  // --------------------------------------------------------------------------
  // 6. LECTEUR IMMERSIF & DÉLÉGATION ERGONOMIQUE
  // --------------------------------------------------------------------------
  async function openReader(articleId) {
    return openReaderPane(articleId);
  }

  function closeReader() {
    closeReaderPane();
  }

  function updateReaderBookmarkBtn(isBookmarked) {
    if (readerPaneBookmarkBtn) {
      readerPaneBookmarkBtn.classList.toggle("starred", Boolean(isBookmarked));
    }
  }

  async function toggleBookmark(articleId, cardBtn = null) {
    try {
      const resp = await fetch(`/api/articles/${articleId}/bookmark`, { method: "POST" });
      if (resp.ok) {
        const data = await resp.json();
        const isB = data.is_bookmarked;
        if (cardBtn) {
          cardBtn.classList.toggle("bookmarked", isB);
        } else {
          // Mettre à jour le bouton sur la carte
          const bBtn = articlesContainer.querySelector(`.article-card[data-article-id="${articleId}"] .btn-card-bookmark`);
          if (bBtn) bBtn.classList.toggle("bookmarked", isB);
        }
        if (state.activeArticle && state.activeArticle.id === articleId) {
          state.activeArticle.is_bookmarked = isB;
          updateReaderBookmarkBtn(isB);
        }
        showToast(data.message, "success");
        loadStats();
        if (state.bookmarkedOnly && !isB) {
          loadArticles();
        }
      }
    } catch (e) {
      showToast("Erreur lors de la modification du statut.", "error");
    }
  }

  // Synthèse vocale TTS (Text-to-Speech)
  function toggleTextToSpeech() {
    if (!window.speechSynthesis) {
      showToast("Synthèse vocale non supportée par votre navigateur", "error");
      return;
    }

    if (state.isSpeaking) {
      stopTextToSpeech();
    } else {
      if (!state.activeArticle) return;
      const textToRead = `${state.activeArticle.title}. Source : ${state.activeArticle.source_name}. ${state.activeArticle.content_clean || state.activeArticle.summary}`;
      
      const utterance = new SpeechSynthesisUtterance(textToRead);
      utterance.lang = "fr-FR";
      utterance.rate = 1.0;

      utterance.onend = () => stopTextToSpeech();
      utterance.onerror = () => stopTextToSpeech();

      window.speechSynthesis.speak(utterance);
      state.isSpeaking = true;
      if (readerTtsBtn) {
        readerTtsBtn.classList.add("playing");
        const t = readerTtsBtn.querySelector(".tts-text");
        if (t) t.textContent = "Pause";
      }
      if (readerPaneTtsBtn) readerPaneTtsBtn.classList.add("active");
      showToast("Lecture audio de la dépêche en cours...", "info");
    }
  }

  function stopTextToSpeech() {
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    state.isSpeaking = false;
    if (readerTtsBtn) {
      readerTtsBtn.classList.remove("playing");
      const t = readerTtsBtn.querySelector(".tts-text");
      if (t) t.textContent = "Écouter";
    }
    if (readerPaneTtsBtn) readerPaneTtsBtn.classList.remove("active");
  }

  if (readerTtsBtn) readerTtsBtn.addEventListener("click", toggleTextToSpeech);

  // Tout marquer comme lu (Shift + A)
  async function markAllAsRead() {
    try {
      const resp = await fetch("/api/articles/mark-all-read", { method: "POST" });
      if (resp.ok) {
        showToast("Toutes les dépêches ont été marquées comme lues.", "success");
        loadArticles();
      }
    } catch (e) {
      showToast("Erreur lors de l'opération.", "error");
    }
  }

  // --------------------------------------------------------------------------
  // 7. INOREADER PRO : PANNEAU DE LECTURE, DOSSIERS, TAGS & MOTEUR DE RÈGLES
  // --------------------------------------------------------------------------

  // Bascule Lu / Non lu pour un article
  async function toggleRead(articleId) {
    const art = state.articles.find(a => String(a.id) === String(articleId)) || state.activeArticle;
    const newStatus = (art && art.is_read) ? 0 : 1;
    try {
      const resp = await fetch(`/api/articles/${articleId}/read`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_read: newStatus })
      });
      if (resp.ok) {
        if (art) art.is_read = newStatus;
        if (state.activeArticle && String(state.activeArticle.id) === String(articleId)) {
          state.activeArticle.is_read = newStatus;
          if (readerPaneReadBtn) readerPaneReadBtn.classList.toggle("active", Boolean(newStatus));
        }
        const card = articlesContainer.querySelector(`.article-card[data-article-id="${articleId}"]`);
        if (card) {
          card.classList.toggle("unread-item", !newStatus);
          card.classList.toggle("read-item", Boolean(newStatus));
        }
        showToast(newStatus ? "Article marqué comme lu" : "Article marqué comme non lu", "info");
        loadStats();
      }
    } catch (e) {
      showToast("Erreur modification statut de lecture", "error");
    }
  }

  // --------------------------------------------------------------------------
  // TRADUCTION ERGONOMIQUE VF / VO (CARD + READER PANE SYNCHRONISÉS)
  // --------------------------------------------------------------------------
  function updateReaderContentTranslation(art) {
    if (!art) return;
    const isNativeFrench = (art.translation_status === "french_native") || (!isLikelyForeignArticle(art));
    const isForeign = !isNativeFrench;
    const isFr = Boolean(isForeign && art.title_fr && !art._showingOriginal);

    if (readerPaneTitle) {
      readerPaneTitle.textContent = isNativeFrench ? art.title : (isFr && art.title_fr ? art.title_fr : art.title);
    }
    if (readerPaneTranslateBtn) {
      const iconSpan = readerPaneTranslateBtn.querySelector(".tool-icon");
      if (isNativeFrench) {
        // En français natif : masquer le bouton de traduction pour éliminer toute confusion
        readerPaneTranslateBtn.style.display = "none";
      } else {
        readerPaneTranslateBtn.style.display = "inline-flex";
        if (art.title_fr) {
          if (isFr) {
            readerPaneTranslateBtn.classList.remove("active");
            if (iconSpan) iconSpan.textContent = "🌐";
            if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Langue originale";
            readerPaneTranslateBtn.title = "Afficher la dépêche en langue originale";
          } else {
            readerPaneTranslateBtn.classList.add("active");
            if (iconSpan) iconSpan.textContent = "🇫🇷";
            if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Version française";
            readerPaneTranslateBtn.title = "Revenir à la traduction en français";
          }
        } else {
          if (iconSpan) iconSpan.textContent = "⏳";
          if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Traduire";
          readerPaneTranslateBtn.title = "Traduire en français";
        }
      }
    }

    if (readerPaneBodyText) {
      readerPaneBodyText.replaceChildren();
      let rawText = isNativeFrench
        ? (art.content_clean || art.summary || "Contenu textuel indisponible.")
        : (isFr && art.content_fr ? art.content_fr : (art.content_clean || art.summary || "Contenu textuel indisponible."));
      const tLow = rawText.toLowerCase();
      if (tLow.includes("avant d'accéder à google") || tLow.includes("nous utilisons des cookies") || tLow.includes("françaisfrance")) {
        rawText = (art.summary && !art.summary.toLowerCase().includes("cookies"))
          ? art.summary
          : `Dépêche d'actualité : « ${isNativeFrench ? art.title : (isFr && art.title_fr ? art.title_fr : art.title)} ». Consultez le site officiel d'origine pour accéder à l'intégralité du reportage.`;
      }
      const paragraphs = rawText.split("\n").filter(p => p.trim().length > 0);
      paragraphs.forEach(pText => {
        const p = document.createElement("p");
        p.textContent = pText.trim();
        readerPaneBodyText.appendChild(p);
      });
    }
  }

  function updateCardTranslationUI(articleId, isFr) {
    const card = articlesContainer.querySelector(`.article-card[data-article-id="${articleId}"]`);
    if (!card) return;
    const art = state.articles.find(a => String(a.id) === String(articleId));
    if (!art) return;

    const isNativeFrench = (art.translation_status === "french_native") || (!isLikelyForeignArticle(art));
    const titleEl = card.querySelector(".card-title");
    const summaryEl = card.querySelector(".card-summary");
    const transBtn = card.querySelector(".btn-translate-card");

    if (titleEl) {
      titleEl.textContent = isNativeFrench ? art.title : ((isFr && art.title_fr) ? art.title_fr : art.title);
    }
    if (summaryEl) {
      summaryEl.textContent = isNativeFrench 
        ? (art.summary || "") 
        : ((isFr && art.content_fr) ? (art.content_fr.slice(0, 200) + '...') : (art.summary || ""));
    }
    if (transBtn) {
      if (isNativeFrench) {
        transBtn.className = "btn-translate-card btn-native-fr";
        transBtn.innerHTML = "<span>🇫🇷 FR</span>";
        transBtn.title = "Article rédigé nativement en français — Aucun changement";
        transBtn.style.cursor = "default";
        transBtn.style.opacity = "0.75";
      } else if (art.title_fr) {
        if (!isFr) {
          transBtn.className = "btn-translate-card btn-showing-orig";
          transBtn.innerHTML = "<span>🇫🇷 Version française</span>";
          transBtn.title = "Basculer sur la traduction française (VF)";
        } else {
          transBtn.className = "btn-translate-card btn-lang-orig";
          transBtn.innerHTML = "<span>🌐 Langue originale</span>";
          transBtn.title = "Consulter le texte dans sa langue d'origine";
        }
      } else {
        transBtn.className = "btn-translate-card loading";
        transBtn.innerHTML = "<span>⏳ Traduction FR...</span>";
      }
    }
  }

  async function toggleArticleTranslation(articleId) {
    const art = state.articles.find(a => String(a.id) === String(articleId)) || state.activeArticle;
    if (!art) return;

    const isNativeFrench = (art.translation_status === "french_native") || (!isLikelyForeignArticle(art));
    if (isNativeFrench) {
      showToast("Cet article est déjà rédigé nativement en français.", "info");
      return;
    }

    // Si déjà traduit, bascule instantanée entre VO (Langue originale) et VF (Français)
    if (art.title_fr) {
      art._showingOriginal = !art._showingOriginal;
      const isFr = !art._showingOriginal;
      if (state.activeArticle && String(state.activeArticle.id) === String(art.id)) {
        state.activeArticle._showingOriginal = art._showingOriginal;
        updateReaderContentTranslation(state.activeArticle);
      }
      updateCardTranslationUI(art.id, isFr);
      showToast(isFr ? "Version française affichée." : "Version originale affichée.", "info");
      return;
    }

    // Sinon, déclencher la traduction via l'API
    if (readerPaneTranslateText && state.activeArticle && String(state.activeArticle.id) === String(art.id)) {
      readerPaneTranslateText.textContent = "⏳ ...";
    }
    const card = articlesContainer.querySelector(`.article-card[data-article-id="${articleId}"]`);
    const cardTransBtn = card ? card.querySelector(".btn-translate-card") : null;
    if (cardTransBtn) {
      cardTransBtn.className = "btn-translate-card loading";
      cardTransBtn.innerHTML = "<span>⏳ Traduction...</span>";
    }

    try {
      const trResp = await fetch(`/api/articles/${art.id}/translate`, { method: "POST" });
      if (trResp.ok) {
        const trData = await trResp.json();
        if (trData.status === "failed") {
          showToast("Traduction non disponible pour cette source", "warning");
          if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Erreur";
          if (cardTransBtn) cardTransBtn.innerHTML = "<span>❌ Échec</span>";
          return;
        }
        art.title_fr = trData.title_fr;
        art.content_fr = trData.content_fr;
        art._showingOriginal = false;
        if (state.activeArticle && String(state.activeArticle.id) === String(art.id)) {
          state.activeArticle.title_fr = trData.title_fr;
          state.activeArticle.content_fr = trData.content_fr;
          state.activeArticle._showingOriginal = false;
          updateReaderContentTranslation(state.activeArticle);
        }
        updateCardTranslationUI(art.id, true);
        showToast("Traduction française appliquée.", "success");
      } else {
        if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Erreur";
        if (cardTransBtn) cardTransBtn.innerHTML = "<span>❌ Échec</span>";
        showToast("Échec du service de traduction", "error");
      }
    } catch (err) {
      if (readerPaneTranslateText) readerPaneTranslateText.textContent = "Erreur";
      if (cardTransBtn) cardTransBtn.innerHTML = "<span>❌ Échec</span>";
      showToast("Échec du service de traduction", "error");
    }
  }

  // Ouverture instantanée et ergonomique de la dépêche dans le volet latéral (3e colonne)
  async function openReaderPane(articleId, options = {}) {
    try {
      stopTextToSpeech();
      const resp = await fetch(`/api/articles/${articleId}`);
      if (!resp.ok) throw new Error("Article introuvable");
      const art = await resp.json();
      state.activeArticle = art;

      // Afficher le volet de lecture latéral
      if (readerPane) {
        readerPane.style.display = "flex";
        readerPane.classList.add("open");
      }
      if (btnToggleReaderPane) btnToggleReaderPane.classList.add("active");
      if (btnToggleReaderPaneLabel) btnToggleReaderPaneLabel.textContent = "Fermer";
      if (readerPaneContent) readerPaneContent.style.display = "flex";

      // Réinitialiser le défilement vertical du volet tout en haut
      if (readerScrollableBody) {
        readerScrollableBody.scrollTop = 0;
      }

      if (readerPaneSource) readerPaneSource.textContent = art.source_name || "Presse";
      if (readerPaneFavicon) {
        if (art.source_favicon) {
          readerPaneFavicon.src = art.source_favicon;
          readerPaneFavicon.style.display = "inline-block";
        } else {
          readerPaneFavicon.style.display = "none";
        }
      }
      if (readerPaneDate) {
        readerPaneDate.textContent = `${art.published_relative || ""} (${art.published_at ? art.published_at.slice(0, 16).replace("T", " ") : ""})`;
      }
      if (readerPaneReadingTime) {
        readerPaneReadingTime.textContent = `⏱️ ${art.reading_time_min || 2} min`;
      }
      if (readerPaneEngineBadge) {
        const eng = (art.engine || "google").toLowerCase();
        readerPaneEngineBadge.className = `badge-engine badge-engine-${eng}`;
        if (eng === "gdelt") {
          readerPaneEngineBadge.textContent = "GDELT 2.0";
        } else if (eng === "telegram") {
          readerPaneEngineBadge.textContent = "TELEGRAM";
        } else {
          readerPaneEngineBadge.textContent = eng.toUpperCase();
        }
        readerPaneEngineBadge.style.display = "inline-flex";
      }

      // Rendu des tags et entités stratégiques de l'article (Axe 5 & V4 Traçabilité)
      if (readerPaneTagsWrap) {
        readerPaneTagsWrap.replaceChildren();
        if (art.tags && art.tags.length > 0) {
          art.tags.forEach(t => {
            const chip = document.createElement("span");
            chip.className = "reader-tag-chip";
            chip.style.backgroundColor = t.color || "#3b82f6";
            if (t.matched_term) {
              chip.textContent = `#${t.name} (⚡ ${t.matched_term})`;
              chip.title = t.rule_name
                ? `Alerte automatique [${t.rule_name}] — Terme détecté : « ${t.matched_term} »`
                : `Détecté automatiquement : « ${t.matched_term} »`;
            } else {
              chip.textContent = `#${t.name}`;
              chip.title = "Tag attribué manuellement";
            }
            readerPaneTagsWrap.appendChild(chip);
          });
        }
        if (art.detected_entities_json) {
          try {
            const ents = JSON.parse(art.detected_entities_json);
            if (Array.isArray(ents)) {
              ents.forEach(ent => {
                const chip = document.createElement("span");
                chip.className = "reader-tag-chip";
                chip.style.backgroundColor = ent.color || "#475569";
                chip.style.cursor = "pointer";
                chip.title = `Cliquer pour filtrer toutes les dépêches mentionnant « ${ent.name} »`;
                chip.textContent = `⚡ ${ent.name}`;
                chip.addEventListener("click", () => {
                  const qTerm = ent.name.includes("/") ? ent.name.split("/")[0].trim() : ent.name;
                  state.search = `"${qTerm}"`;
                  if (searchInput) searchInput.value = state.search;
                  if (clearSearchBtn) clearSearchBtn.style.display = "block";
                  showToast(`Filtre entité activé : ${ent.name}`, "info");
                  loadArticles(true);
                });
                readerPaneTagsWrap.appendChild(chip);
              });
            }
          } catch (e) {}
        }
      }

      // Image à la une (Sanctuarisée en priorité si disponible)
      if (readerPaneHeroImage && readerPaneImageWrap) {
        const imgSrc = art.local_image_path || art.image_url;
        if (imgSrc) {
          readerPaneHeroImage.src = imgSrc;
          readerPaneImageWrap.style.display = "flex";
        } else {
          readerPaneImageWrap.style.display = "none";
        }
      }

      // Nettoyage et injection des liens sources officiels directs
      const cleanUrl = getCleanArticleUrl(art.url);
      const domain = getDomainFromUrl(cleanUrl);

      // 1. Bouton primaire supérieur
      if (readerPaneTopSourceBtn) {
        readerPaneTopSourceBtn.href = cleanUrl;
        readerPaneTopSourceBtn.title = `Ouvrir le site officiel (${domain || art.source_name || "Éditeur"})`;
        const lbl = readerPaneTopSourceBtn.querySelector(".source-btn-label");
        if (lbl) lbl.textContent = domain ? `Ouvrir (${domain}) ↗` : "Ouvrir source ↗";
      }
      // 2. Lien titre cliquable
      if (readerPaneTitleLink) {
        readerPaneTitleLink.href = cleanUrl;
      }
      // 3. Lien image cliquable
      if (readerPaneImageLink) {
        readerPaneImageLink.href = cleanUrl;
      }
      // 4. Encart source en bas de page
      if (readerPaneCalloutBtn) {
        readerPaneCalloutBtn.href = cleanUrl;
      }
      if (readerPaneCalloutSource) {
        readerPaneCalloutSource.textContent = art.source_name || domain || "l'éditeur";
      }

      // État des boutons d'outils
      if (readerPaneBookmarkBtn) {
        readerPaneBookmarkBtn.classList.toggle("starred", Boolean(art.is_bookmarked));
      }
      if (readerPaneReadBtn) {
        readerPaneReadBtn.classList.toggle("active", Boolean(art.is_read));
      }

      // Rendu du texte et du titre (avec affichage en français VF par défaut)
      if (typeof art._showingOriginal === "undefined") {
        art._showingOriginal = false;
      }
      state.activeArticle._showingOriginal = art._showingOriginal;
      updateReaderContentTranslation(art);

      // Remplir l'encadré Note d'Analyste & Cotation SDAT (Chantier 2 V3)
      if (readerAnalystNoteInput) {
        readerAnalystNoteInput.value = art.analyst_note || "";
      }
      if (readerReliabilitySelect) {
        readerReliabilitySelect.value = art.reliability_score || "";
      }
      if (readerAnalystNoteBox) {
        const hasNote = Boolean((art.analyst_note && art.analyst_note.trim()) || (art.reliability_score && art.reliability_score.trim()));
        readerAnalystNoteBox.style.display = hasNote ? "block" : "none";
      }

      // Rendu de l'encart Recoupement Multi-Sources (Story Clustering)
      const corrobBox = document.getElementById("readerPaneCorroborationBox");
      const corrobList = document.getElementById("readerCorrobList");
      const corrobCount = document.getElementById("readerCorrobCount");
      const corrobDesc = document.getElementById("readerCorrobDesc");

      if (corrobBox && corrobList) {
        corrobList.replaceChildren();
        const corrobArts = art.corroborated_articles || [];
        const hasCluster = corrobArts.length > 0;

        if (hasCluster) {
          corrobBox.style.display = "block";
          const distinctSources = new Set(corrobArts.map(c => c.source_name || "Presse"));
          distinctSources.add(art.source_name || "Presse");
          const totalMedias = distinctSources.size;
          const totalDepeches = corrobArts.length + 1;

          if (corrobCount) {
            corrobCount.textContent = `${totalDepeches} dépêches • ${totalMedias} médias`;
          }
          if (corrobDesc) {
            corrobDesc.textContent = `Ce sujet d'actualité a été recoupé et couvert par ${totalMedias} rédactions distinctes :`;
          }

          corrobArts.forEach(cArt => {
            const item = document.createElement("div");
            item.className = "corrob-source-item";
            const cCleanUrl = getCleanArticleUrl(cArt.url);

            item.innerHTML = `
              <div class="corrob-source-info">
                <div class="corrob-source-top">
                  <span class="corrob-source-name">📰 ${escapeHtml(cArt.source_name || "Presse")}</span>
                  <span class="corrob-source-time">🕒 ${escapeHtml(cArt.published_relative || "")}</span>
                </div>
                <div class="corrob-source-title" title="${escapeHtml(cArt.title || '')}">
                  ${escapeHtml(cArt.title || '')}
                </div>
              </div>
              <div class="corrob-source-actions">
                <button type="button" class="btn-corrob-action btn-corrob-read" title="Lire cette version dans le volet">
                  📖 Lire
                </button>
                <a href="${escapeHtml(cCleanUrl)}" target="_blank" rel="noopener noreferrer" class="btn-corrob-action btn-corrob-ext" title="Ouvrir le site officiel">
                  ↗ Lien
                </a>
              </div>
            `;

            const readBtn = item.querySelector(".btn-corrob-read");
            if (readBtn) {
              readBtn.addEventListener("click", () => {
                openReaderPane(cArt.id);
              });
            }

            corrobList.appendChild(item);
          });
        } else {
          corrobBox.style.display = "none";
        }
      }

      if (options.scrollToCorrob && corrobBox && corrobBox.style.display !== "none") {
        setTimeout(() => {
          corrobBox.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 120);
      }

      // Extraction automatique plein texte en tâche de fond si dépêche Google News tronquée (< 220 caractères)
      const currentBodyLen = (art.content_clean || "").trim().length;
      if (currentBodyLen < 220 && art.url && art.url.includes("news.google.com")) {
        extractArticleFullText(art.id, true);
      }

      // Surbrillance de la carte active dans le flux central
      const cards = articlesContainer.querySelectorAll(".article-card");
      cards.forEach(card => {
        if (card.dataset.articleId === String(articleId)) {
          card.classList.add("active-article");
          card.classList.remove("unread-item");
          card.classList.add("read-item");
        } else {
          card.classList.remove("active-article");
        }
      });

      // Marquer automatiquement comme lu dès l'ouverture
      if (!art.is_read) {
        art.is_read = 1;
        fetch(`/api/articles/${articleId}/read`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ is_read: 1 })
        }).then(() => {
          loadStats();
        }).catch(() => {});
      }

    } catch (e) {
      console.error(e);
      showToast("Impossible d'ouvrir l'article dans le volet", "error");
    }
  }

  function closeReaderPane() {
    if (readerPane) {
      readerPane.style.display = "none";
      readerPane.classList.remove("open", "fullscreen");
    }
    if (btnToggleReaderPane) btnToggleReaderPane.classList.remove("active");
    if (btnToggleReaderPaneLabel) btnToggleReaderPaneLabel.textContent = "Volet";
    const cards = articlesContainer.querySelectorAll(".article-card");
    cards.forEach(c => c.classList.remove("active-article", "keyboard-active"));
    state.activeArticle = null;
    stopTextToSpeech();
  }

  // Écouteurs barre d'outils et bascule du volet
  if (btnToggleReaderPane) {
    btnToggleReaderPane.addEventListener("click", () => {
      if (readerPane && readerPane.classList.contains("open")) {
        closeReaderPane();
      } else {
        const art = state.activeArticle || getActiveCardArticle() || state.articles[0];
        if (art) {
          openReaderPane(art.id);
        } else {
          showToast("Sélectionnez d'abord une dépêche pour ouvrir le volet", "info");
        }
      }
    });
  }

  if (readerPaneCloseBtn) {
    readerPaneCloseBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      closeReaderPane();
    });
  }

  if (readerPaneZenBtn) {
    readerPaneZenBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (readerPane) {
        readerPane.classList.toggle("fullscreen");
      }
    });
  }

  if (readerPaneBookmarkBtn) {
    readerPaneBookmarkBtn.addEventListener("click", () => {
      if (state.activeArticle) toggleBookmark(state.activeArticle.id);
    });
  }
  if (readerPaneReadBtn) {
    readerPaneReadBtn.addEventListener("click", () => {
      if (state.activeArticle) toggleRead(state.activeArticle.id);
    });
  }
  if (readerPaneTagBtn) {
    readerPaneTagBtn.addEventListener("click", () => {
      if (state.activeArticle) openAssignTagModal(state.activeArticle.id);
    });
  }
  if (readerPaneTranslateBtn) {
    readerPaneTranslateBtn.addEventListener("click", () => {
      const art = state.activeArticle || getActiveCardArticle();
      if (art) toggleArticleTranslation(art.id);
    });
  }
  if (readerPaneTtsBtn) {
    readerPaneTtsBtn.addEventListener("click", () => {
      toggleTextToSpeech();
    });
  }

  // Accordéon de l'encart Recoupement Multi-Sources
  const readerCorrobHeader = document.getElementById("readerCorrobHeader");
  const btnToggleCorrobList = document.getElementById("btnToggleCorrobList");
  function toggleCorrobAccordion() {
    const list = document.getElementById("readerCorrobList");
    const icon = document.getElementById("corrobToggleIcon");
    if (list) {
      const isHidden = list.style.display === "none";
      list.style.display = isHidden ? "flex" : "none";
      if (icon) icon.textContent = isHidden ? "▼" : "▲";
    }
  }
  if (readerCorrobHeader) readerCorrobHeader.addEventListener("click", toggleCorrobAccordion);
  if (btnToggleCorrobList) btnToggleCorrobList.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleCorrobAccordion();
  });

  async function copyFlashIntelNote(art) {
    if (!art) return;
    const titleVf = art.title_fr || art.title || "Sans titre";
    const theater = art.sdat_rubrique || art.keyword_term || "VEILLE GÉOPOLITIQUE";
    const src = art.source_name || "Presse";
    const pubDate = (art.published_at || "").slice(0, 16).replace("T", " ");
    let entList = "";
    if (art.detected_entities_json) {
      try {
        const parsedEnts = JSON.parse(art.detected_entities_json);
        if (Array.isArray(parsedEnts) && parsedEnts.length > 0) {
          entList = `\n🎯 Acteurs/Zones : ${parsedEnts.map(e => e.name).join(", ")}`;
        }
      } catch (e) {}
    }
    const rawBody = (art.content_fr || art.content_clean || art.summary || "").trim();
    const shortSummary = rawBody.length > 340 ? rawBody.slice(0, 340).trim() + "..." : rawBody;
    const cleanUrl = getCleanArticleUrl(art.url || "");
    const cotationLine = art.reliability_score ? `\n🛡️ Cotation : ${art.reliability_score}` : "";
    const noteLine = art.analyst_note ? `\n💡 Analyse SDAT : ${art.analyst_note}` : "";

    const flashText = `📌 [${theater.toUpperCase()} — ${src}]\n*${titleVf}*\n🕒 ${pubDate}${cotationLine}${entList}\n\n📝 ${shortSummary}${noteLine}\n🔗 ${cleanUrl}`;

    try {
      await navigator.clipboard.writeText(flashText);
      if (readerCopyFlashText) {
        readerCopyFlashText.textContent = "Copié ✓";
        setTimeout(() => { readerCopyFlashText.textContent = "Fiche Flash"; }, 2000);
      }
      showToast("📋 Fiche Flash copiée dans le presse-papiers !", "success");
    } catch (err) {
      showToast("Impossible de copier dans le presse-papiers", "error");
    }
  }

  if (readerCopyFlashBtn) {
    readerCopyFlashBtn.addEventListener("click", () => {
      const art = state.activeArticle || getActiveCardArticle();
      if (art) copyFlashIntelNote(art);
    });
  }

  if (readerFicheA4Btn) {
    readerFicheA4Btn.addEventListener("click", () => {
      const art = state.activeArticle || getActiveCardArticle();
      if (!art) {
        showToast("Sélectionnez d'abord un article", "info");
        return;
      }
      window.open(`/api/articles/${art.id}/fiche`, "_blank");
    });
  }

  // Chantier 1 V3 : Décodage Google News & Extraction Plein Texte + Traduction FR à la demande
  async function extractArticleFullText(articleId, silent = false) {
    if (!articleId) return;
    if (readerExtractFullBtn) readerExtractFullBtn.disabled = true;
    if (readerExtractFullText) readerExtractFullText.textContent = "Extraction...";
    if (!silent) {
      showToast("⚡ Décodage de la source et extraction du texte intégral en cours...", "info");
    }
    try {
      const res = await fetch(`/api/articles/${articleId}/extract-fulltext`, { method: "POST" });
      if (res.ok) {
        const updated = await res.json();
        if (state.activeArticle && String(state.activeArticle.id) === String(articleId)) {
          Object.assign(state.activeArticle, updated);
          updateReaderContentTranslation(state.activeArticle);
          const cleanUrl = getCleanArticleUrl(updated.url);
          const domain = getDomainFromUrl(cleanUrl);
          if (readerPaneTopSourceBtn) {
            readerPaneTopSourceBtn.href = cleanUrl;
            const lbl = readerPaneTopSourceBtn.querySelector(".source-btn-label");
            if (lbl) lbl.textContent = domain ? `Ouvrir (${domain}) ↗` : "Ouvrir source ↗";
          }
          if (readerPaneTitleLink) readerPaneTitleLink.href = cleanUrl;
          if (readerPaneCalloutBtn) readerPaneCalloutBtn.href = cleanUrl;
          if (readerPaneReadingTime) readerPaneReadingTime.textContent = `⏱️ ${updated.reading_time_min || 2} min`;
        }
        const idx = state.articles.findIndex(a => String(a.id) === String(articleId));
        if (idx !== -1) {
          Object.assign(state.articles[idx], updated);
        }
        if (!silent) {
          showToast("✓ Texte intégral extrait et traduit en français !", "success");
        }
      } else if (!silent) {
        showToast("Impossible d'extraire davantage de texte sur cette source", "warning");
      }
    } catch (err) {
      if (!silent) showToast("Erreur lors de l'extraction plein texte", "error");
    } finally {
      if (readerExtractFullBtn) readerExtractFullBtn.disabled = false;
      if (readerExtractFullText) readerExtractFullText.textContent = "Texte intégral";
    }
  }

  if (readerExtractFullBtn) {
    readerExtractFullBtn.addEventListener("click", () => {
      const art = state.activeArticle || getActiveCardArticle();
      if (art) extractArticleFullText(art.id, false);
    });
  }

  if (readerToggleNoteBtn) {
    readerToggleNoteBtn.addEventListener("click", () => {
      if (!readerAnalystNoteBox) return;
      const isHidden = readerAnalystNoteBox.style.display === "none";
      readerAnalystNoteBox.style.display = isHidden ? "block" : "none";
      if (isHidden && readerAnalystNoteInput) {
        readerAnalystNoteInput.focus();
      }
    });
  }

  if (readerSaveNoteBtn) {
    readerSaveNoteBtn.addEventListener("click", async () => {
      const art = state.activeArticle || getActiveCardArticle();
      if (!art) return;
      const noteVal = readerAnalystNoteInput ? readerAnalystNoteInput.value.trim() : "";
      const relVal = readerReliabilitySelect ? readerReliabilitySelect.value : "";
      readerSaveNoteBtn.disabled = true;
      try {
        const res = await fetch(`/api/articles/${art.id}/note`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ analyst_note: noteVal, reliability_score: relVal })
        });
        if (res.ok) {
          art.analyst_note = noteVal;
          art.reliability_score = relVal;
          const idx = state.articles.findIndex(a => String(a.id) === String(art.id));
          if (idx !== -1) {
            state.articles[idx].analyst_note = noteVal;
            state.articles[idx].reliability_score = relVal;
          }
          showToast("💾 Note d'analyste & Cotation SDAT enregistrées !", "success");
        } else {
          showToast("Erreur lors de l'enregistrement de la note", "error");
        }
      } catch (e) {
        showToast("Erreur réseau", "error");
      } finally {
        readerSaveNoteBtn.disabled = false;
      }
    });
  }

  // Attribution d'un Tag à un Article
  async function openAssignTagModal(articleId) {
    if (!articleId) return;
    const art = state.articles.find(a => String(a.id) === String(articleId)) || state.activeArticle;
    if (!art || !assignTagModal || !assignTagsGrid) return;
    assignTagsGrid.replaceChildren();

    if (state.tags.length === 0) {
      assignTagsGrid.innerHTML = `<p style="color: var(--text-muted); font-size: 0.85rem;">Aucun tag disponible. Créez-en un dans la barre latérale.</p>`;
    } else {
      const artTagIds = new Set((art.tags || []).map(t => t.id));

      state.tags.forEach(t => {
        const btn = document.createElement("button");
        const isAssigned = artTagIds.has(t.id);
        btn.className = `btn-assign-tag-item ${isAssigned ? "assigned" : ""}`;
        btn.innerHTML = `<span style="width: 8px; height: 8px; border-radius: 50%; background: ${escapeHtml(t.color || '#3b82f6')};"></span> #${escapeHtml(t.name)} ${isAssigned ? "✓" : ""}`;

        btn.addEventListener("click", async () => {
          btn.disabled = true;
          try {
            if (isAssigned) {
              await fetch(`/api/articles/${articleId}/tags/${t.id}`, { method: "DELETE" });
              showToast(`Tag #${t.name} retiré`, "info");
            } else {
              await fetch(`/api/articles/${articleId}/tags`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ tag_id: t.id })
              });
              showToast(`Tag #${t.name} ajouté`, "success");
            }
            openReaderPane(articleId);
            assignTagModal.style.display = "none";
            loadTags();
          } catch (e) {
            showToast("Erreur modification tag", "error");
          } finally {
            btn.disabled = false;
          }
        });

        assignTagsGrid.appendChild(btn);
      });
    }

    assignTagModal.style.display = "flex";
  }

  if (closeAssignTagModalBtn && assignTagModal) {
    closeAssignTagModalBtn.addEventListener("click", () => {
      assignTagModal.style.display = "none";
    });
    assignTagModal.addEventListener("click", (e) => {
      if (e.target === assignTagModal) assignTagModal.style.display = "none";
    });
  }

  // --------------------------------------------------------------------------
  // CHARGEMENT & GESTION DES DOSSIERS DE FLUX (FOLDERS)
  // --------------------------------------------------------------------------
  async function loadFolders() {
    try {
      const resp = await fetch("/api/folders");
      if (!resp.ok) return;
      state.folders = await resp.json();
      renderSidebarFolders();
      populateFolderDropdowns();
    } catch (e) {
      console.error("Erreur chargement dossiers:", e);
    }
  }

  function populateFolderDropdowns() {
    const selects = [
      document.getElementById("discoverFolderSelect"),
      document.getElementById("telegramFolderSelect"),
      document.getElementById("catalogFolderSelect")
    ];

    selects.forEach(sel => {
      if (!sel) return;
      const prevVal = sel.value;
      sel.replaceChildren();

      const optNone = document.createElement("option");
      optNone.value = "";
      optNone.textContent = "📁 Choisir un théâtre / liste...";
      sel.appendChild(optNone);

      (state.folders || []).forEach(f => {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = `🌍 ${f.name}`;
        sel.appendChild(opt);
      });

      if (prevVal) sel.value = prevVal;
    });
  }

  function resetNavActiveStates() {
    if (navAllFeeds) navAllFeeds.classList.remove("active");
    if (navUnreadFeeds) navUnreadFeeds.classList.remove("active");
    if (navBookmarks) navBookmarks.classList.remove("active");
    document.querySelectorAll(".folder-header").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".sidebar-tag-item").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".sidebar-nav-item[data-engine]").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".sidebar-folders-tree .sidebar-nav-item").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".sidebar-saved-view-item").forEach(el => el.classList.remove("active"));
    state.activeSavedViewId = null;
    state.corroboratedOnly = false;
  }

  function renderSidebarFolders() {
    if (!sidebarFoldersTree) return;
    sidebarFoldersTree.replaceChildren();

    if (state.folders.length === 0) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding: 8px 10px; font-size: 0.8rem; color: var(--text-muted);";
      empty.textContent = "Aucun dossier créé.";
      sidebarFoldersTree.appendChild(empty);
      return;
    }

    state.folders.forEach(folder => {
      const item = document.createElement("div");
      item.className = "folder-tree-item";

      const header = document.createElement("div");
      header.className = `folder-header ${String(state.folderId) === String(folder.id) ? "active" : ""}`;
      header.title = folder.name;

      const arrow = document.createElement("span");
      arrow.className = "folder-toggle-arrow";
      arrow.textContent = "▶";

      const icon = document.createElement("span");
      const folderFlagByName = {
        "Djibouti": "🇩🇯",
        "Éthiopie": "🇪🇹",
        "Érythrée": "🇪🇷",
        "Eritrea": "🇪🇷",
        "Somalie": "🇸🇴",
        "Somaliland": "🇸🇴",
        "Somalie & Somaliland": "🇸🇴",
        "Yémen": "🇾🇪",
        "Yémen & Mer Rouge": "🇾🇪",
        "Terrorisme": "🚨",
        "Terrorisme & Menaces": "🚨",
        "Corne de l'Afrique": "🧭",
        "Corne de l'Afrique (Régional)": "🧭",
        "International": "🌐"
      };
      const iconMap = { 
        compass: "🧭", 
        shield: "🛡️", 
        anchor: "⚓", 
        globe: "🌐", 
        bolt: "⚡", 
        folder: "📁",
        flag: "🇩🇯",
        layers: "🇪🇹",
        "alert-triangle": "🚨",
        target: "🎯",
        fire: "🔥"
      };
      icon.textContent = folderFlagByName[folder.name] || iconMap[folder.icon] || "📁";

      const name = document.createElement("span");
      name.className = "nav-label";
      name.textContent = folder.name;

      // Compteur unifié dynamique (sources directes + veille mondiale Google News/GDELT/Bing)
      let count = folder.articles_count || 0;
      if (state.period === "24h" && folder.count_24h !== undefined) {
        count = folder.count_24h;
      } else if (state.period === "48h" && folder.count_48h !== undefined) {
        count = folder.count_48h;
      } else if (state.period === "15m" || state.period === "1h" || state.period === "8h") {
        count = folder.count_24h !== undefined ? folder.count_24h : (folder.articles_count || 0);
      }

      const badge = document.createElement("span");
      badge.className = `nav-badge ${count > 0 ? "unread-badge" : ""}`;
      badge.textContent = count;
      badge.title = `${folder.count_24h || 0} dépêches sur 24h • ${folder.count_48h || 0} sur 48h • ${folder.articles_count || 0} au total unifié (${folder.sources_count || 0} flux direct(s))`;

      const gearBtn = document.createElement("button");
      gearBtn.className = "folder-gear-btn";
      gearBtn.innerHTML = "⚙️";
      gearBtn.title = `Gérer le théâtre : ${folder.name}`;
      gearBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openManageTheaterModal(folder.id);
      });

      header.appendChild(arrow);
      header.appendChild(icon);
      header.appendChild(name);
      header.appendChild(gearBtn);
      header.appendChild(badge);

      const sourcesList = document.createElement("div");
      sourcesList.className = "folder-sub-sources";

      if (folder.sources && folder.sources.length > 0) {
        folder.sources.forEach(src => {
          const sItem = document.createElement("div");
          sItem.className = `sidebar-nav-item ${String(state.sourceId) === String(src.id) ? "active" : ""}`;
          sItem.style.padding = "4px 8px";
          sItem.style.fontSize = "0.82rem";

          const sIcon = document.createElement("span");
          sIcon.className = "nav-icon";
          if (src.favicon_url) {
            const img = document.createElement("img");
            img.src = src.favicon_url;
            img.style.cssText = "width: 14px; height: 14px; border-radius: 2px;";
            sIcon.appendChild(img);
          } else {
            sIcon.textContent = "📡";
          }

          const sLabel = document.createElement("span");
          sLabel.className = "nav-label";
          sLabel.textContent = src.name;

          sItem.appendChild(sIcon);
          sItem.appendChild(sLabel);

          sItem.addEventListener("click", (e) => {
            e.stopPropagation();
            resetNavActiveStates();
            sItem.classList.add("active");
            state.sourceId = src.id;
            state.folderId = null;
            state.tagId = null;
            state.keywordId = "";
            state.unreadOnly = false;
            state.bookmarkedOnly = false;
            loadArticles();
          });

          sourcesList.appendChild(sItem);
        });
      }

      arrow.addEventListener("click", (e) => {
        e.stopPropagation();
        const isOpen = sourcesList.classList.toggle("open");
        arrow.classList.toggle("open", isOpen);
      });

      header.addEventListener("click", () => {
        resetNavActiveStates();
        header.classList.add("active");
        state.folderId = folder.id;
        state.tagId = null;
        state.sourceId = "";
        state.keywordId = "";
        state.unreadOnly = false;
        state.bookmarkedOnly = false;
        loadArticles();
      });

      item.appendChild(header);
      item.appendChild(sourcesList);
      sidebarFoldersTree.appendChild(item);
    });
  }

  // --------------------------------------------------------------------------
  // MODAL NOUVEAU THÉÂTRE & CONFIGURATION DU THÉÂTRE (INOREADER PRO / SDAT)
  // --------------------------------------------------------------------------
  let currentManagingFolderId = null;

  async function openManageTheaterModal(folderId) {
    currentManagingFolderId = folderId;
    const modal = document.getElementById("manageTheaterModal");
    if (!modal) return;

    let folder = (state.folders || []).find(f => String(f.id) === String(folderId));
    if (!folder) {
      try {
        const r = await fetch("/api/folders");
        if (r.ok) {
          state.folders = await r.json();
          folder = (state.folders || []).find(f => String(f.id) === String(folderId));
        }
      } catch (e) {
        console.error("Erreur récupération théâtre:", e);
      }
    }
    if (!folder) return;

    const titleEl = document.getElementById("manageTheaterTitle");
    if (titleEl) {
      titleEl.textContent = `${folder.name}`;
    }

    renderManageTheaterKeywords(folder);
    renderManageTheaterSources(folder);

    modal.style.display = "flex";
    document.body.style.overflow = "hidden";
  }

  function renderManageTheaterKeywords(folder) {
    const listEl = document.getElementById("manageTheaterKeywordsList");
    if (!listEl) return;
    listEl.replaceChildren();

    const keywords = folder.keywords || [];
    if (keywords.length === 0) {
      const empty = document.createElement("span");
      empty.style.cssText = "font-size: 0.78rem; color: #94a3b8; font-style: italic;";
      empty.textContent = "Aucun mot-clé mondial. Ajoutez-en un ci-dessous.";
      listEl.appendChild(empty);
      return;
    }

    keywords.forEach(kw => {
      const chip = document.createElement("span");
      chip.className = "theater-kw-chip";

      const termSpan = document.createElement("span");
      termSpan.textContent = `🔍 ${kw.term}`;
      chip.appendChild(termSpan);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "kw-del-btn";
      delBtn.innerHTML = "&times;";
      delBtn.title = `Retirer « ${kw.term} » de ce théâtre`;
      delBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        try {
          const res = await fetch(`/api/folders/${folder.id}/keywords/${kw.id}`, { method: "DELETE" });
          if (res.ok) {
            showToast(`Mot-clé « ${kw.term} » retiré du théâtre.`, "info");
            await loadFolders();
            const updated = (state.folders || []).find(f => String(f.id) === String(folder.id));
            if (updated) renderManageTheaterKeywords(updated);
            loadArticles();
          } else {
            showToast("Erreur lors du retrait du mot-clé", "error");
          }
        } catch (err) {
          showToast("Erreur réseau", "error");
        }
      });
      chip.appendChild(delBtn);

      listEl.appendChild(chip);
    });
  }

  function renderManageTheaterSources(folder) {
    const countEl = document.getElementById("manageTheaterSourcesCount");
    const listEl = document.getElementById("manageTheaterSourcesList");
    if (!listEl) return;
    listEl.replaceChildren();

    const sources = folder.sources || [];
    if (countEl) countEl.textContent = sources.length;

    if (sources.length === 0) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding: 10px; font-size: 0.78rem; color: #94a3b8; text-align: center;";
      empty.textContent = "Aucune source directe RSS rattachée à ce théâtre.";
      listEl.appendChild(empty);
      return;
    }

    sources.forEach(src => {
      const row = document.createElement("div");
      row.className = "manage-theater-source-row";

      const left = document.createElement("div");
      left.style.cssText = "display: flex; align-items: center; gap: 8px;";
      if (src.favicon_url) {
        const img = document.createElement("img");
        img.src = src.favicon_url;
        img.style.cssText = "width: 14px; height: 14px; border-radius: 2px;";
        left.appendChild(img);
      } else {
        const ic = document.createElement("span");
        ic.textContent = "📡";
        left.appendChild(ic);
      }
      const label = document.createElement("span");
      label.style.fontWeight = "600";
      label.textContent = src.name;
      left.appendChild(label);

      const detachBtn = document.createElement("button");
      detachBtn.type = "button";
      detachBtn.style.cssText = "background: none; border: 1px solid rgba(255,255,255,0.1); border-radius: 4px; color: #94a3b8; font-size: 0.72rem; padding: 2px 6px; cursor: pointer;";
      detachBtn.textContent = "Détacher";
      detachBtn.title = `Détacher « ${src.name} » de ce théâtre`;
      detachBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        try {
          const res = await fetch(`/api/sources/${src.id}/folder`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ folder_id: null })
          });
          if (res.ok) {
            showToast(`Source « ${src.name} » détachée.`, "info");
            await Promise.all([loadFolders(), loadSources()]);
            const updated = (state.folders || []).find(f => String(f.id) === String(folder.id));
            if (updated) renderManageTheaterSources(updated);
          } else {
            showToast("Erreur lors du détachement", "error");
          }
        } catch (err) {
          showToast("Erreur réseau", "error");
        }
      });

      row.appendChild(left);
      row.appendChild(detachBtn);
      listEl.appendChild(row);
    });
  }

  // Modale Gérer Théâtre - Fermeture & Actions
  const manageTheaterModal = document.getElementById("manageTheaterModal");
  const closeManageTheaterModalBtn = document.getElementById("closeManageTheaterModalBtn");
  const btnCloseManageTheaterModal = document.getElementById("btnCloseManageTheaterModal");

  function closeManageModal() {
    if (manageTheaterModal) {
      manageTheaterModal.style.display = "none";
      document.body.style.overflow = "auto";
    }
  }

  if (closeManageTheaterModalBtn) closeManageTheaterModalBtn.addEventListener("click", closeManageModal);
  if (btnCloseManageTheaterModal) btnCloseManageTheaterModal.addEventListener("click", closeManageModal);
  if (manageTheaterModal) {
    manageTheaterModal.addEventListener("click", (e) => {
      if (e.target === manageTheaterModal) closeManageModal();
    });
  }

  // Ajout mot-clé au théâtre
  const formAddTheaterKeyword = document.getElementById("formAddTheaterKeyword");
  const theaterNewKeywordInput = document.getElementById("theaterNewKeywordInput");
  if (formAddTheaterKeyword) {
    formAddTheaterKeyword.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentManagingFolderId) return;
      const term = theaterNewKeywordInput ? theaterNewKeywordInput.value.trim() : "";
      if (!term) return;
      try {
        const res = await fetch(`/api/folders/${currentManagingFolderId}/keywords`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ term, language: "all" })
        });
        if (res.ok) {
          showToast(`Mot-clé « ${term} » ajouté au théâtre ! Veille mondiale synchronisée.`, "success");
          if (theaterNewKeywordInput) theaterNewKeywordInput.value = "";
          await loadFolders();
          const updated = (state.folders || []).find(f => String(f.id) === String(currentManagingFolderId));
          if (updated) renderManageTheaterKeywords(updated);
          setTimeout(() => loadArticles(), 1200);
        } else {
          showToast("Erreur lors de l'ajout du mot-clé", "error");
        }
      } catch (err) {
        showToast("Erreur réseau", "error");
      }
    });
  }

  // Ouvrir la découverte de source depuis le théâtre
  const btnAddSourceToTheaterBtn = document.getElementById("btnAddSourceToTheaterBtn");
  if (btnAddSourceToTheaterBtn) {
    btnAddSourceToTheaterBtn.addEventListener("click", () => {
      closeManageModal();
      if (sourcesModal) {
        sourcesModal.style.display = "flex";
        document.body.style.overflow = "hidden";
        const discoverFolderSelect = document.getElementById("discoverFolderSelect");
        if (discoverFolderSelect && currentManagingFolderId) {
          discoverFolderSelect.value = String(currentManagingFolderId);
        }
      }
    });
  }

  // Supprimer le théâtre
  const btnDeleteTheater = document.getElementById("btnDeleteTheater");
  if (btnDeleteTheater) {
    btnDeleteTheater.addEventListener("click", async () => {
      if (!currentManagingFolderId) return;
      const folder = (state.folders || []).find(f => String(f.id) === String(currentManagingFolderId));
      const fName = folder ? folder.name : "ce théâtre";
      if (!confirm(`Confirmer la suppression du théâtre d'opérations « ${fName} » ?\n(Les sources et articles existants ne seront pas supprimés, mais détachés).`)) {
        return;
      }
      try {
        const res = await fetch(`/api/folders/${currentManagingFolderId}`, { method: "DELETE" });
        if (res.ok) {
          showToast(`Théâtre « ${fName} » supprimé avec succès.`, "success");
          closeManageModal();
          if (String(state.folderId) === String(currentManagingFolderId)) {
            state.folderId = null;
          }
          await loadFolders();
          loadArticles();
        } else {
          showToast("Erreur lors de la suppression du théâtre", "error");
        }
      } catch (err) {
        showToast("Erreur réseau", "error");
      }
    });
  }

  // Auto-suggestions intelligentes dans le modal Nouveau Théâtre
  const folderKeywordsInput = document.getElementById("folderKeywordsInput");
  const folderSourceUrlInput = document.getElementById("folderSourceUrlInput");

  const THEATER_SUGGESTIONS = {
    "erythr": { flag: "🇪🇷", keywords: "Eritrea, Érythrée, Asmara, Isaias Afwerki" },
    "eritr": { flag: "🇪🇷", keywords: "Eritrea, Érythrée, Asmara, Isaias Afwerki" },
    "djibout": { flag: "🇩🇯", keywords: "Djibouti, Guelleh, Doraleh, Bab-el-Mandeb" },
    "ethiop": { flag: "🇪🇹", keywords: "Ethiopia, Éthiopie, Addis Abeba, Tigray, Oromia, Abiy Ahmed" },
    "éthiop": { flag: "🇪🇹", keywords: "Ethiopia, Éthiopie, Addis Abeba, Tigray, Oromia, Abiy Ahmed" },
    "somal": { flag: "🇸🇴", keywords: "Somalia, Somalie, Mogadishu, Mogadiscio, Al-Shabaab" },
    "somaliland": { flag: "🇸🇴", keywords: "Somaliland, Hargeisa, Berbera, Muse Bihi" },
    "yemen": { flag: "🇾🇪", keywords: "Yemen, Yémen, Sanaa, Houthis, Ansarallah, Bab-el-Mandeb" },
    "yémen": { flag: "🇾🇪", keywords: "Yemen, Yémen, Sanaa, Houthis, Ansarallah, Bab-el-Mandeb" },
    "soudan": { flag: "🇸🇩", keywords: "Sudan, Soudan, Khartoum, Darfour, RSF, SAF, Burhan" },
    "sudan": { flag: "🇸🇩", keywords: "Sudan, Soudan, Khartoum, Darfour, RSF, SAF, Burhan" },
    "kenya": { flag: "🇰🇪", keywords: "Kenya, Nairobi, Ruto, Mombasa, Lamu" },
    "rouge": { flag: "⚓", keywords: "Mer Rouge, Red Sea, Bab el-Mandeb, Golfe d'Aden, Maritime" },
    "maritime": { flag: "⚓", keywords: "Mer Rouge, Bab el-Mandeb, Golfe d'Aden, Détroit" },
    "terror": { flag: "🚨", keywords: "Al-Shabaab, Al-Qaïda, Daech, Terrorisme Corne Afrique" },
    "securit": { flag: "🛡️", keywords: "Sécurité, Défense, Forces armées, Opérations" },
    "sécurit": { flag: "🛡️", keywords: "Sécurité, Défense, Forces armées, Opérations" }
  };

  let autoFilledKeywords = "";

  if (folderNameInput) {
    folderNameInput.addEventListener("input", () => {
      const val = folderNameInput.value.toLowerCase().trim();
      if (!val) return;
      for (const [prefix, sug] of Object.entries(THEATER_SUGGESTIONS)) {
        if (val.includes(prefix)) {
          if (folderIconSelect) {
            folderIconSelect.value = sug.flag;
          }
          if (folderKeywordsInput && (!folderKeywordsInput.value || folderKeywordsInput.value === autoFilledKeywords)) {
            folderKeywordsInput.value = sug.keywords;
            autoFilledKeywords = sug.keywords;
          }
          break;
        }
      }
    });
  }

  // Modale Nouveau Théâtre - Ouverture & Fermeture
  if (btnOpenNewFolderModal && folderModal) {
    btnOpenNewFolderModal.addEventListener("click", () => {
      folderModal.style.display = "flex";
      folderNameInput.value = "";
      if (folderKeywordsInput) folderKeywordsInput.value = "";
      if (folderSourceUrlInput) folderSourceUrlInput.value = "";
      autoFilledKeywords = "";
      folderNameInput.focus();
    });
  }
  if (closeFolderModalBtn && folderModal) {
    closeFolderModalBtn.addEventListener("click", () => { folderModal.style.display = "none"; });
  }
  if (cancelFolderModalBtn && folderModal) {
    cancelFolderModalBtn.addEventListener("click", () => { folderModal.style.display = "none"; });
  }
  if (folderModal) {
    folderModal.addEventListener("click", (e) => {
      if (e.target === folderModal) folderModal.style.display = "none";
    });
  }

  // Soumission Nouveau Théâtre
  if (createFolderForm) {
    createFolderForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = folderNameInput.value.trim();
      const icon = folderIconSelect.value;
      const kwRaw = folderKeywordsInput ? folderKeywordsInput.value.trim() : "";
      const keywords = kwRaw ? kwRaw.split(",").map(k => k.trim()).filter(Boolean) : [];
      const source_url = folderSourceUrlInput ? folderSourceUrlInput.value.trim() : "";

      if (!name) return;

      const submitBtn = document.getElementById("btnSubmitNewTheater");
      if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "⏳ Création & Initialisation...";
      }

      try {
        const resp = await fetch("/api/folders", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, icon, keywords, source_url: source_url || null })
        });
        if (resp.ok) {
          const resData = await resp.json();
          showToast(`Théâtre « ${name} » créé avec succès ! Veille mondiale lancée.`, "success");
          folderModal.style.display = "none";
          folderNameInput.value = "";
          if (folderKeywordsInput) folderKeywordsInput.value = "";
          if (folderSourceUrlInput) folderSourceUrlInput.value = "";
          await Promise.all([loadFolders(), loadSources(), loadArticles(true)]);
        } else {
          const err = await resp.json();
          showToast(err.detail || "Erreur lors de la création du théâtre", "error");
        }
      } catch (e) {
        showToast("Erreur réseau", "error");
      } finally {
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "🚀 Créer & Lancer la Veille";
        }
      }
    });
  }

  // --------------------------------------------------------------------------
  // CHARGEMENT & GESTION DES VUES SAUVEGARDÉES (SAVED VIEWS / INOREADER PRO)
  // --------------------------------------------------------------------------
  let selectedSavedViewIcon = "🔖";

  async function loadSavedViews() {
    try {
      const resp = await fetch("/api/saved-views");
      if (!resp.ok) return;
      state.savedViews = await resp.json();
      renderSavedViews();
    } catch (e) {
      console.error("Erreur chargement des vues sauvegardées:", e);
    }
  }

  function renderSavedViews() {
    if (!sidebarSavedViewsList) return;
    sidebarSavedViewsList.replaceChildren();

    if (!state.savedViews || state.savedViews.length === 0) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding: 6px 12px; font-size: 0.78rem; color: var(--text-muted); font-style: italic;";
      empty.textContent = "Aucune vue enregistrée.";
      sidebarSavedViewsList.appendChild(empty);
      return;
    }

    state.savedViews.forEach(view => {
      const item = document.createElement("div");
      item.className = `sidebar-saved-view-item ${state.activeSavedViewId === view.id ? "active" : ""}`;
      item.title = `Charger la vue « ${view.name} »`;

      const iconSpan = document.createElement("span");
      iconSpan.className = "saved-view-icon";
      iconSpan.textContent = view.icon || "🔖";

      const labelSpan = document.createElement("span");
      labelSpan.className = "saved-view-label";
      labelSpan.textContent = view.name;

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-del-saved-view";
      delBtn.title = `Supprimer la vue « ${view.name} »`;
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (confirm(`Supprimer la vue sauvegardée « ${view.name} » ?`)) {
          try {
            const delRes = await fetch(`/api/saved-views/${view.id}`, { method: "DELETE" });
            if (delRes.ok) {
              showToast(`Vue « ${view.name} » supprimée.`, "info");
              if (state.activeSavedViewId === view.id) state.activeSavedViewId = null;
              loadSavedViews();
            }
          } catch (err) {
            showToast("Erreur lors de la suppression de la vue.", "error");
          }
        }
      });

      item.appendChild(iconSpan);
      item.appendChild(labelSpan);
      item.appendChild(delBtn);

      item.addEventListener("click", (e) => {
        e.preventDefault();
        applySavedView(view);
      });

      sidebarSavedViewsList.appendChild(item);
    });
  }

  function applySavedView(view) {
    try {
      const filters = typeof view.filters_json === "string" ? JSON.parse(view.filters_json) : (view.filters_json || {});
      
      resetNavActiveStates();
      state.activeSavedViewId = view.id;

      if (filters.period) state.period = filters.period;
      if (filters.timeFilter) state.period = filters.timeFilter;
      state.engine = filters.engine || "";
      state.folderId = filters.folderId || filters.folder_id || null;
      state.sourceId = filters.sourceId || filters.source_id || "";
      state.tagId = filters.tagId || filters.tag_id || null;
      state.keywordId = filters.keywordId || filters.keyword_id || "";
      state.search = filters.search || filters.searchQuery || "";
      state.bookmarkedOnly = Boolean(filters.bookmarkedOnly || filters.bookmarked_only);
      state.unreadOnly = Boolean(filters.unreadOnly || filters.unread_only);
      state.corroboratedOnly = Boolean(filters.corroboratedOnly || filters.corroborated_only);
      state.page = 1;

      // Actualiser les pilules de temps
      document.querySelectorAll(".time-pill").forEach(pill => {
        pill.classList.toggle("active", pill.dataset.period === state.period);
      });

      // Mettre à jour la barre de recherche
      if (searchInput) searchInput.value = state.search;
      if (clearSearchBtn) clearSearchBtn.style.display = state.search ? "block" : "none";

      // Titre dynamique
      if (currentFeedTitle) {
        currentFeedTitle.textContent = `${view.icon || "🔖"} ${view.name}`;
      }

      renderSavedViews();
      showToast(`Vue « ${view.name} » activée.`, "info");
      loadArticles(true);
    } catch (err) {
      console.error("Erreur lors de l'application de la vue:", err);
      showToast("Impossible d'appliquer cette vue.", "error");
    }
  }

  function openSaveViewModal() {
    if (!modalSaveView) return;
    
    // Génération automatique d'un libellé clair
    const parts = [];
    if (state.engine) {
      const engMap = { google: "Google News", bing: "Bing News", gdelt: "GDELT Doc 2.0", telegram: "Telegram OSINT", yahoo: "Yahoo News", direct: "Direct RSS" };
      parts.push(engMap[state.engine] || state.engine);
    }
    if (state.folderId) {
      const folder = (state.folders || []).find(f => String(f.id) === String(state.folderId));
      if (folder) parts.push(folder.name);
    }
    if (state.sourceId) {
      const src = (state.sources || []).find(s => String(s.id) === String(state.sourceId));
      if (src) parts.push(src.name);
    }
    if (state.search) {
      parts.push(`"${state.search}"`);
    }
    if (state.period && state.period !== "all") {
      parts.push(state.period);
    }
    if (state.bookmarkedOnly) parts.push("Favoris");
    if (state.unreadOnly) parts.push("Non lus");

    if (saveViewName) {
      saveViewName.value = parts.length > 0 ? parts.join(" • ") : "Ma vue personnalisée";
    }

    if (viewFiltersPreview) {
      viewFiltersPreview.replaceChildren();
      const tags = [];
      tags.push(`Période : ${state.period || "24h"}`);
      if (state.engine) tags.push(`Moteur : ${state.engine.toUpperCase()}`);
      if (state.folderId) {
        const folder = (state.folders || []).find(f => String(f.id) === String(state.folderId));
        tags.push(`Dossier : ${folder ? folder.name : state.folderId}`);
      }
      if (state.sourceId) {
        const src = (state.sources || []).find(s => String(s.id) === String(state.sourceId));
        tags.push(`Source : ${src ? src.name : state.sourceId}`);
      }
      if (state.search) tags.push(`Recherche : ${state.search}`);
      if (state.unreadOnly) tags.push("Filtre : Non lus");
      if (state.bookmarkedOnly) tags.push("Filtre : Revue / Favoris");

      tags.forEach(t => {
        const span = document.createElement("span");
        span.className = "filter-preview-tag";
        span.textContent = t;
        viewFiltersPreview.appendChild(span);
      });
    }

    modalSaveView.style.display = "flex";
  }

  function closeSaveViewModal() {
    if (modalSaveView) modalSaveView.style.display = "none";
  }

  if (viewIconPicker) {
    viewIconPicker.querySelectorAll(".icon-chip").forEach(chip => {
      chip.addEventListener("click", () => {
        viewIconPicker.querySelectorAll(".icon-chip").forEach(c => c.classList.remove("active"));
        chip.classList.add("active");
        selectedSavedViewIcon = chip.dataset.icon || "🔖";
      });
    });
  }

  if (saveViewForm) {
    saveViewForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = saveViewName.value.trim();
      if (!name) return;

      const filters = {
        period: state.period,
        engine: state.engine,
        folderId: state.folderId,
        sourceId: state.sourceId,
        tagId: state.tagId,
        keywordId: state.keywordId,
        search: state.search,
        unreadOnly: state.unreadOnly,
        bookmarkedOnly: state.bookmarkedOnly
      };

      const payload = {
        name: name,
        icon: selectedSavedViewIcon,
        filters_json: JSON.stringify(filters),
        position: (state.savedViews || []).length
      };

      const btn = document.getElementById("confirmSaveViewBtn");
      const origText = btn ? btn.innerHTML : "";
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = "<span>Enregistrement...</span>";
      }

      try {
        const res = await fetch("/api/saved-views", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        if (res.ok) {
          const newView = await res.json();
          showToast(`Vue « ${name} » mémorisée dans la barre latérale !`, "info");
          closeSaveViewModal();
          await loadSavedViews();
          state.activeSavedViewId = newView.id;
          renderSavedViews();
        } else {
          showToast("Erreur lors de l'enregistrement de la vue.", "error");
        }
      } catch (err) {
        showToast("Erreur réseau.", "error");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = origText;
        }
      }
    });
  }

  if (closeSaveViewModalBtn) closeSaveViewModalBtn.addEventListener("click", closeSaveViewModal);
  if (cancelSaveViewBtn) cancelSaveViewBtn.addEventListener("click", closeSaveViewModal);
  if (modalSaveView) {
    modalSaveView.addEventListener("click", (e) => {
      if (e.target === modalSaveView) closeSaveViewModal();
    });
  }
  if (btnOpenSaveViewModal) btnOpenSaveViewModal.addEventListener("click", openSaveViewModal);
  if (btnSaveCurrentViewBar) btnSaveCurrentViewBar.addEventListener("click", openSaveViewModal);

  // --------------------------------------------------------------------------
  // MODAL ÉDITION EN DIRECT D'UNE SOURCE (INOREADER PRO)
  // --------------------------------------------------------------------------
  function openSourceEditModal(src) {
    if (!modalEditSource) return;
    editSourceId.value = src.id;
    editSourceName.value = src.name || "";
    editSourceFeedUrl.value = src.feed_url || "";
    editSourceSiteUrl.value = src.site_url || "";
    editSourceCategory.value = src.category || "Général";

    if (editSourceFolder) {
      editSourceFolder.replaceChildren();
      const optNone = document.createElement("option");
      optNone.value = "";
      optNone.textContent = "(Aucun dossier / Hors dossier)";
      editSourceFolder.appendChild(optNone);

      (state.folders || []).forEach(f => {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = `📁 ${f.name}`;
        if (src.folder_id && String(src.folder_id) === String(f.id)) {
          opt.selected = true;
        }
        editSourceFolder.appendChild(opt);
      });
    }

    modalEditSource.style.display = "flex";
  }

  function closeSourceEditModal() {
    if (modalEditSource) modalEditSource.style.display = "none";
  }

  if (editSourceForm) {
    editSourceForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const sId = editSourceId.value;
      if (!sId) return;

      const payload = {
        name: editSourceName.value.trim(),
        feed_url: editSourceFeedUrl.value.trim(),
        site_url: editSourceSiteUrl.value.trim() || null,
        category: editSourceCategory.value,
        folder_id: editSourceFolder.value ? parseInt(editSourceFolder.value, 10) : 0
      };

      const btn = document.getElementById("saveSourceEditBtn");
      const origText = btn ? btn.innerHTML : "";
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = "<span>Enregistrement...</span>";
      }

      try {
        const res = await fetch(`/api/sources/${sId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok) {
          showToast(`Source « ${payload.name} » mise à jour avec succès.`, "info");
          closeSourceEditModal();
          await Promise.all([loadSources(), loadFolders(), loadArticles(true)]);
        } else {
          showToast(data.detail || "Erreur lors de la mise à jour de la source.", "error");
        }
      } catch (err) {
        showToast("Erreur réseau lors de la mise à jour.", "error");
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = origText;
        }
      }
    });
  }

  if (closeSourceEditModalBtn) closeSourceEditModalBtn.addEventListener("click", closeSourceEditModal);
  if (cancelSourceEditBtn) cancelSourceEditBtn.addEventListener("click", closeSourceEditModal);
  if (modalEditSource) {
    modalEditSource.addEventListener("click", (e) => {
      if (e.target === modalEditSource) closeSourceEditModal();
    });
  }

  // --------------------------------------------------------------------------
  // CHARGEMENT & GESTION DES TAGS D'INVESTIGATION
  // --------------------------------------------------------------------------
  async function loadTags() {
    try {
      const resp = await fetch("/api/tags");
      if (!resp.ok) return;
      state.tags = await resp.json();
      renderSidebarTags();
      populateRuleTagSelect();
    } catch (e) {
      console.error("Erreur chargement tags:", e);
    }
  }

  function renderSidebarTags() {
    if (!sidebarTagsList) return;
    sidebarTagsList.replaceChildren();

    if (state.tags.length === 0) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding: 6px 10px; font-size: 0.8rem; color: var(--text-muted);";
      empty.textContent = "Aucun tag créé.";
      sidebarTagsList.appendChild(empty);
      return;
    }

    state.tags.forEach(tag => {
      const item = document.createElement("div");
      item.className = `sidebar-tag-item ${String(state.tagId) === String(tag.id) ? "active" : ""}`;

      const dot = document.createElement("span");
      dot.className = "tag-pill-dot";
      dot.style.backgroundColor = tag.color || "#3b82f6";

      const label = document.createElement("span");
      label.className = "nav-label";
      label.textContent = `#${tag.name}`;

      const badge = document.createElement("span");
      badge.className = "nav-badge";
      badge.textContent = tag.articles_count || 0;

      item.appendChild(dot);
      item.appendChild(label);
      item.appendChild(badge);

      item.addEventListener("click", () => {
        resetNavActiveStates();
        item.classList.add("active");
        state.tagId = tag.id;
        state.folderId = null;
        state.sourceId = "";
        state.keywordId = "";
        state.unreadOnly = false;
        state.bookmarkedOnly = false;
        loadArticles();
      });

      sidebarTagsList.appendChild(item);
    });
  }

  function populateRuleTagSelect() {
    if (!ruleTagSelect) return;
    ruleTagSelect.replaceChildren();
    state.tags.forEach(t => {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = `#${t.name}`;
      ruleTagSelect.appendChild(opt);
    });
  }

  // Modal Nouveau Tag
  if (btnOpenNewTagModal && tagModal) {
    btnOpenNewTagModal.addEventListener("click", () => {
      tagModal.style.display = "flex";
      tagNameInput.value = "";
      tagNameInput.focus();
    });
  }
  if (closeTagModalBtn && tagModal) {
    closeTagModalBtn.addEventListener("click", () => { tagModal.style.display = "none"; });
  }
  if (cancelTagModalBtn && tagModal) {
    cancelTagModalBtn.addEventListener("click", () => { tagModal.style.display = "none"; });
  }
  if (tagModal) {
    tagModal.addEventListener("click", (e) => {
      if (e.target === tagModal) tagModal.style.display = "none";
    });
  }
  if (createTagForm) {
    createTagForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = tagNameInput.value.trim().replace(/^#+/, "");
      const color = tagColorInput.value;
      if (!name) return;
      try {
        const resp = await fetch("/api/tags", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ name, color })
        });
        if (resp.ok) {
          showToast(`Tag #${name} créé avec succès`, "success");
          tagModal.style.display = "none";
          loadTags();
        } else {
          showToast("Erreur lors de la création du tag", "error");
        }
      } catch (e) {
        showToast("Erreur réseau", "error");
      }
    });
  }

  // --------------------------------------------------------------------------
  // CHARGEMENT & GESTION DES RÈGLES D'AUTOMATISATION
  // --------------------------------------------------------------------------
  async function loadRules() {
    try {
      const resp = await fetch("/api/rules");
      if (!resp.ok) return;
      state.rules = await resp.json();
      renderRulesTable();
    } catch (e) {
      console.error("Erreur chargement règles:", e);
    }
  }

  function renderRulesTable() {
    if (!rulesTableBody) return;
    rulesTableBody.replaceChildren();

    if (state.rules.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
      td.style.textAlign = "center";
      td.style.padding = "20px";
      td.textContent = "Aucune règle d'automatisation active.";
      tr.appendChild(td);
      rulesTableBody.appendChild(tr);
      return;
    }

    state.rules.forEach(rule => {
      const tr = document.createElement("tr");

      const tdStatus = document.createElement("td");
      const toggleBtn = document.createElement("button");
      toggleBtn.className = `btn-status-toggle ${rule.is_active ? "active" : ""}`;
      toggleBtn.textContent = rule.is_active ? "ON" : "OFF";
      toggleBtn.style.cssText = `padding: 2px 8px; border-radius: 10px; font-size: 0.75rem; font-weight: 700; cursor: pointer; border: 1px solid ${rule.is_active ? "#10b981" : "#64748b"}; background: ${rule.is_active ? "#10b98122" : "transparent"}; color: ${rule.is_active ? "#10b981" : "#64748b"};`;
      toggleBtn.addEventListener("click", async () => {
        try {
          const resp = await fetch(`/api/rules/${rule.id}/toggle`, { method: "PATCH" });
          if (resp.ok) {
            loadRules();
            showToast("Statut de la règle modifié", "info");
          }
        } catch (e) {
          showToast("Erreur modification règle", "error");
        }
      });
      tdStatus.appendChild(toggleBtn);

      const tdName = document.createElement("td");
      tdName.innerHTML = `<strong>${escapeHtml(rule.name)}</strong>`;

      const tdCriteria = document.createElement("td");
      try {
        const cond = typeof rule.conditions_json === "string" ? JSON.parse(rule.conditions_json) : rule.conditions_json;
        if (cond.any && Array.isArray(cond.any)) {
          tdCriteria.textContent = `Mots-clés : ${cond.any.slice(0, 5).join(", ")}${cond.any.length > 5 ? "..." : ""}`;
        } else {
          tdCriteria.textContent = `Mot-clé : "${cond.keyword || cond.title_contains || ""}"`;
        }
      } catch (e) {
        tdCriteria.textContent = "-";
      }

      const tdAction = document.createElement("td");
      try {
        const actRaw = typeof rule.actions_json === "string" ? JSON.parse(rule.actions_json) : rule.actions_json;
        const act = Array.isArray(actRaw) ? (actRaw[0] || {}) : (actRaw || {});
        const aType = act.action || act.type || "";
        let tagDisplay = act.tag_name || "";
        if (!tagDisplay && act.tag_id) {
          const foundTag = (state.tags || []).find(t => String(t.id) === String(act.tag_id));
          tagDisplay = foundTag ? foundTag.name : `Tag #${act.tag_id}`;
        }
        const actLabels = { tag: `🏷️ #${tagDisplay}`, bookmark: "⭐ Revue", mark_read: "✓ Marquer lu", exclude: "🚫 Exclure" };
        tdAction.textContent = actLabels[aType] || aType;
      } catch (e) {
        tdAction.textContent = "-";
      }

      const tdHits = document.createElement("td");
      tdHits.textContent = `${rule.hit_count || 0} déclenchement(s)`;

      const tdActions = document.createElement("td");
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-delete-kw";
      delBtn.title = "Supprimer cette règle";
      delBtn.innerHTML = "&times;";
      delBtn.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        const confirmed = await showConfirmDialog({
          title: "Supprimer la règle d'automatisation",
          message: `Supprimer définitivement la règle « ${rule.name} » ?`,
          details: `Cette règle ne sera plus appliquée aux nouvelles dépêches collectées.`,
          confirmText: "🗑️ Supprimer la règle",
          isDanger: true,
          icon: "⚡"
        });
        if (!confirmed) return;
        try {
          const resp = await fetch(`/api/rules/${rule.id}`, { method: "DELETE" });
          if (resp.ok) {
            showToast("Règle supprimée avec succès", "success");
            loadRules();
          }
        } catch (e) {
          showToast("Erreur suppression règle", "error");
        }
      });
      tdActions.appendChild(delBtn);

      tr.appendChild(tdStatus);
      tr.appendChild(tdName);
      tr.appendChild(tdCriteria);
      tr.appendChild(tdAction);
      tr.appendChild(tdHits);
      tr.appendChild(tdActions);
      rulesTableBody.appendChild(tr);
    });
  }

  // Modal Règles
  if (btnOpenRulesModal && rulesModal) {
    btnOpenRulesModal.addEventListener("click", () => {
      rulesModal.style.display = "flex";
      loadRules();
      populateRuleTagSelect();
    });
  }
  if (closeRulesModalBtn && rulesModal) {
    closeRulesModalBtn.addEventListener("click", () => { rulesModal.style.display = "none"; });
  }
  if (rulesModal) {
    rulesModal.addEventListener("click", (e) => {
      if (e.target === rulesModal) rulesModal.style.display = "none";
    });
  }
  if (ruleActionSelect && ruleTagSelectWrap) {
    ruleActionSelect.addEventListener("change", () => {
      ruleTagSelectWrap.style.display = (ruleActionSelect.value === "tag") ? "block" : "none";
    });
  }
  if (createRuleForm) {
    createRuleForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = ruleNameInput.value.trim();
      const kw = ruleKeywordInput.value.trim();
      const actionType = ruleActionSelect.value;
      const tagName = ruleTagSelect ? ruleTagSelect.value : "";
      if (!name || !kw) return;

      const conditions = { keyword: kw };
      const actions = { type: actionType };
      if (actionType === "tag") actions.tag_name = tagName;

      try {
        const resp = await fetch("/api/rules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: name,
            conditions_json: JSON.stringify(conditions),
            actions_json: JSON.stringify(actions)
          })
        });
        if (resp.ok) {
          showToast(`Règle « ${name} » activée !`, "success");
          ruleNameInput.value = "";
          ruleKeywordInput.value = "";
          loadRules();
        } else {
          showToast("Erreur lors de la création de la règle", "error");
        }
      } catch (e) {
        showToast("Erreur réseau", "error");
      }
    });
  }

  // -------------------------------------------------------------
  // CHANTIER 5 V4 : CIBLES D'INTÉRÊT (NER FLASHTEXT) & QUALIFICATION
  // -------------------------------------------------------------
  let entityAliasesList = [];

  async function loadEntityAliases() {
    try {
      const res = await fetch("/api/entities/aliases");
      if (res.ok) {
        entityAliasesList = await res.json();
        renderEntityAliasesTable(searchEntitiesInput ? searchEntitiesInput.value : "");
      }
    } catch (e) {
      console.error("Erreur chargement entités:", e);
    }
  }

  function renderEntityAliasesTable(filterText = "") {
    if (!entitiesTableBody) return;
    entitiesTableBody.replaceChildren();

    const q = (filterText || "").trim().toLowerCase();
    const filtered = q
      ? entityAliasesList.filter(e => (e.canonical_name || "").toLowerCase().includes(q) || (e.alias || "").toLowerCase().includes(q) || (e.category || "").toLowerCase().includes(q))
      : entityAliasesList;

    if (entitiesCountBadge) entitiesCountBadge.textContent = filtered.length;

    if (filtered.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 4;
      td.style.textAlign = "center";
      td.style.color = "var(--text-muted)";
      td.style.padding = "20px";
      td.textContent = "Aucune cible d'intérêt trouvée.";
      tr.appendChild(td);
      entitiesTableBody.appendChild(tr);
      return;
    }

    filtered.forEach(ent => {
      const tr = document.createElement("tr");

      const tdCanon = document.createElement("td");
      tdCanon.style.fontWeight = "700";
      tdCanon.style.color = "var(--text-main)";
      tdCanon.textContent = ent.canonical_name;

      const tdAlias = document.createElement("td");
      const badge = document.createElement("span");
      badge.style.display = "inline-block";
      badge.style.padding = "2px 8px";
      badge.style.borderRadius = "4px";
      badge.style.fontSize = "11.5px";
      badge.style.fontWeight = "700";
      badge.style.background = ent.color || "#475569";
      badge.style.color = "#fff";
      badge.textContent = `🎯 ${ent.alias}`;
      tdAlias.appendChild(badge);

      const tdCat = document.createElement("td");
      tdCat.style.fontSize = "12px";
      tdCat.style.color = "var(--text-muted)";
      tdCat.textContent = ent.category || "Faction";

      const tdAct = document.createElement("td");
      const delBtn = document.createElement("button");
      delBtn.className = "btn-action-delete";
      delBtn.title = "Supprimer cette cible";
      delBtn.textContent = "🗑️";
      delBtn.style.background = "transparent";
      delBtn.style.border = "none";
      delBtn.style.cursor = "pointer";
      delBtn.addEventListener("click", async () => {
        const ok = await showConfirmDialog({
          title: "Supprimer la cible d'intérêt",
          message: `Confirmer la suppression de l'alias « ${ent.alias} » (${ent.canonical_name}) ?`
        });
        if (ok) {
          try {
            const resp = await fetch(`/api/entities/aliases/${ent.id}`, { method: "DELETE" });
            if (resp.ok) {
              showToast(`Cible « ${ent.alias} » supprimée`, "info");
              loadEntityAliases();
            }
          } catch (err) {
            showToast("Erreur lors de la suppression de la cible", "error");
          }
        }
      });
      tdAct.appendChild(delBtn);

      tr.appendChild(tdCanon);
      tr.appendChild(tdAlias);
      tr.appendChild(tdCat);
      tr.appendChild(tdAct);
      entitiesTableBody.appendChild(tr);
    });
  }

  if (openEntitiesModalBtn && entitiesModal) {
    openEntitiesModalBtn.addEventListener("click", () => {
      entitiesModal.style.display = "flex";
      loadEntityAliases();
    });
  }

  if (closeEntitiesModalBtn && entitiesModal) {
    closeEntitiesModalBtn.addEventListener("click", () => {
      entitiesModal.style.display = "none";
    });
  }

  if (entitiesModal) {
    entitiesModal.addEventListener("click", (e) => {
      if (e.target === entitiesModal) entitiesModal.style.display = "none";
    });
  }

  if (searchEntitiesInput) {
    searchEntitiesInput.addEventListener("input", () => {
      renderEntityAliasesTable(searchEntitiesInput.value);
    });
  }

  if (createEntityForm) {
    createEntityForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const canon = entityCanonicalInput ? entityCanonicalInput.value.trim() : "";
      const alias = entityAliasInput ? entityAliasInput.value.trim() : "";
      const cat = entityCategorySelect ? entityCategorySelect.value : "Faction";
      const col = entityColorInput ? entityColorInput.value : "#ef4444";
      if (!canon || !alias) return;

      try {
        const res = await fetch("/api/entities/aliases", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ canonical_name: canon, alias: alias, category: cat, color: col })
        });
        if (res.ok) {
          showToast(`✓ Cible « ${alias} » enregistrée !`, "success");
          if (entityAliasInput) entityAliasInput.value = "";
          loadEntityAliases();
        } else {
          showToast("Erreur lors de l'enregistrement de la cible", "error");
        }
      } catch (err) {
        showToast("Erreur réseau lors de l'enregistrement", "error");
      }
    });
  }

  if (btnReindexEntities) {
    btnReindexEntities.addEventListener("click", async () => {
      btnReindexEntities.disabled = true;
      btnReindexEntities.textContent = "⏳ Ré-indexation...";
      try {
        const res = await fetch("/api/entities/reindex", { method: "POST" });
        if (res.ok) {
          const data = await res.json();
          showToast(`✓ Reconnaissance NER terminée : ${data.articles_updated} dépêches ré-indexées !`, "success");
          loadArticles(true);
        } else {
          showToast("Erreur lors de la ré-indexation", "error");
        }
      } catch (err) {
        showToast("Erreur réseau lors de la ré-indexation", "error");
      } finally {
        btnReindexEntities.disabled = false;
        btnReindexEntities.textContent = "🔄 Ré-indexer toutes les dépêches";
      }
    });
  }

  if (filterReliabilitySelect) {
    filterReliabilitySelect.addEventListener("change", () => {
      state.reliability = filterReliabilitySelect.value || "";
      loadArticles(true);
    });
  }

  if (filterHasNoteBtn) {
    filterHasNoteBtn.addEventListener("click", () => {
      state.hasNote = state.hasNote ? null : true;
      filterHasNoteBtn.classList.toggle("active", Boolean(state.hasNote));
      if (state.hasNote) {
        filterHasNoteBtn.style.background = "#1e3a8a";
        filterHasNoteBtn.style.color = "#fff";
      } else {
        filterHasNoteBtn.style.background = "";
        filterHasNoteBtn.style.color = "";
      }
      loadArticles(true);
    });
  }

  // Écouteurs de la barre latérale Inoreader (avec persistance localStorage)
  if (inoreaderSidebar) {
    try {
      if (localStorage.getItem("openveille_sidebar_collapsed") === "1") {
        inoreaderSidebar.classList.add("collapsed");
      }
    } catch (e) {}
  }
  if (sidebarToggleBtn && inoreaderSidebar) {
    sidebarToggleBtn.addEventListener("click", () => {
      const isCollapsed = inoreaderSidebar.classList.toggle("collapsed");
      try {
        localStorage.setItem("openveille_sidebar_collapsed", isCollapsed ? "1" : "0");
      } catch (e) {}
    });
  }
  if (navAllFeeds) {
    navAllFeeds.addEventListener("click", () => {
      resetNavActiveStates();
      navAllFeeds.classList.add("active");
      state.folderId = null;
      state.tagId = null;
      state.sourceId = "";
      state.keywordId = "";
      state.unreadOnly = false;
      state.bookmarkedOnly = false;
      state.engine = "";
      loadArticles();
    });
  }
  if (navUnreadFeeds) {
    navUnreadFeeds.addEventListener("click", () => {
      resetNavActiveStates();
      navUnreadFeeds.classList.add("active");
      state.unreadOnly = true;
      state.folderId = null;
      state.tagId = null;
      state.sourceId = "";
      state.keywordId = "";
      state.bookmarkedOnly = false;
      state.engine = "";
      loadArticles();
    });
  }
  if (navBookmarks) {
    navBookmarks.addEventListener("click", () => {
      resetNavActiveStates();
      navBookmarks.classList.add("active");
      state.bookmarkedOnly = true;
      state.unreadOnly = false;
      state.folderId = null;
      state.tagId = null;
      state.sourceId = "";
      state.keywordId = "";
      state.engine = "";
      loadArticles();
    });
  }
  const sidebarEngineItems = document.querySelectorAll(".sidebar-nav-item[data-engine]");
  sidebarEngineItems.forEach(item => {
    item.addEventListener("click", () => {
      resetNavActiveStates();
      item.classList.add("active");
      const eng = item.dataset.engine;
      state.engine = (eng === "all") ? "" : eng;
      state.folderId = null;
      state.tagId = null;
      state.sourceId = "";
      state.keywordId = "";
      state.bookmarkedOnly = false;
      state.unreadOnly = false;
      updateActiveChip();
      loadArticles();
    });
  });

  // --------------------------------------------------------------------------
  // 7. ÉVÉNEMENTS & INTERACTIONS
  // --------------------------------------------------------------------------

  // --------------------------------------------------------------------------
  // GESTION DU SYSTÈME DE FILTRES TEMPORELS (MINUTES, HEURES, JOURS, CALENDRIER)
  // --------------------------------------------------------------------------
  function updateTimeButtonsUI() {
    const activePeriod = state.period;
    let matchedStandard = false;

    // Boutons de la barre principale
    timeButtons.forEach(b => {
      const isMatch = b.dataset.period === activePeriod;
      b.classList.toggle("active", isMatch);
      if (isMatch) matchedStandard = true;
    });

    // Pilules de présélection dans le popover
    document.querySelectorAll(".btn-preset-pill").forEach(p => {
      p.classList.toggle("active", p.dataset.period === activePeriod);
    });

    if (customDateToggleBtn) {
      if (matchedStandard && activePeriod !== "custom") {
        customDateToggleBtn.classList.remove("active");
        if (customPeriodBtnLabel) customPeriodBtnLabel.textContent = "⏱️ Chrono & Dates";
      } else {
        customDateToggleBtn.classList.add("active");
        if (customPeriodBtnLabel) {
          if (activePeriod === "custom") {
            const sDate = state.startDate ? state.startDate.slice(5) : "";
            const eDate = state.endDate ? state.endDate.slice(5) : "";
            customPeriodBtnLabel.textContent = `📅 ${sDate} → ${eDate}`;
          } else {
            customPeriodBtnLabel.textContent = `⏱️ ${formatPeriodDisplay(activePeriod)}`;
          }
        }
      }
    }
  }

  // 1. Boutons rapides de la barre supérieure (30m, 1h, 3h, 8h, 24h, 48h, Tout)
  timeButtons.forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      state.period = btn.dataset.period;
      state.startDate = "";
      state.endDate = "";
      if (customDatePopover) customDatePopover.style.display = "none";
      updateTimeButtonsUI();
      updateBadgesPeriod();
      loadArticles();
    });
  });

  function updateCalendarConstraints() {
    if (!startDateInput || !endDateInput) return;
    const now = new Date();
    const minDate = new Date(now.getTime() - 48 * 3600 * 1000);
    const minIso = minDate.toISOString().slice(0, 10);
    const todayIso = now.toISOString().slice(0, 10);
    startDateInput.min = minIso;
    startDateInput.max = todayIso;
    endDateInput.min = minIso;
    endDateInput.max = todayIso;
  }

  // 2. Bascule d'affichage du Popover Personnalisé
  if (customDateToggleBtn && customDatePopover) {
    customDateToggleBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isVisible = customDatePopover.style.display === "flex";
      customDatePopover.style.display = isVisible ? "none" : "flex";
      if (!isVisible) {
        updateCalendarConstraints();
      }
    });
  }

  // 3. Onglets dans le Popover (⏱️ Minutes & Heures vs 📅 Dates Libres)
  if (tabRelBtn && tabCalBtn && popoverTabRelative && popoverTabCalendar) {
    tabRelBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      tabRelBtn.classList.add("active");
      tabCalBtn.classList.remove("active");
      popoverTabRelative.style.display = "flex";
      popoverTabCalendar.style.display = "none";
    });
    tabCalBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      tabCalBtn.classList.add("active");
      tabRelBtn.classList.remove("active");
      popoverTabCalendar.style.display = "flex";
      popoverTabRelative.style.display = "none";
      updateCalendarConstraints();
    });
  }

  // 4. Pilules de présélections relatives (5m, 10m, 15m, 30m, 1h, 2h, 4h, 6h, etc.)
  document.querySelectorAll(".btn-preset-pill").forEach(pill => {
    pill.addEventListener("click", (e) => {
      e.stopPropagation();
      const p = pill.dataset.period;
      state.period = p;
      state.startDate = "";
      state.endDate = "";
      if (customDatePopover) customDatePopover.style.display = "none";
      updateTimeButtonsUI();
      updateBadgesPeriod();
      loadArticles();
      showToast(`Veille activée : Dernières ${formatPeriodDisplay(p)}`, "info");
    });
  });

  // 5. Durée relative sur-mesure (ex: 10 minutes, 5 heures - plafonnée à 48h)
  if (applyCustomRelativeBtn && customRelativeValue && customRelativeUnit) {
    applyCustomRelativeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      let val = parseInt(customRelativeValue.value, 10);
      if (isNaN(val) || val <= 0) {
        showToast("Veuillez saisir un nombre valide", "error");
        return;
      }
      const unit = customRelativeUnit.value || "m";
      if (unit === "h" && val > 48) {
        showToast("La période est plafonnée à 48h (durée de rétention maximale)", "warning");
        val = 48;
        customRelativeValue.value = "48";
      } else if (unit === "m" && val > 2880) {
        showToast("La période est plafonnée à 48h (2880 minutes)", "warning");
        val = 2880;
        customRelativeValue.value = "2880";
      }
      state.period = `${val}${unit}`;
      state.startDate = "";
      state.endDate = "";
      if (customDatePopover) customDatePopover.style.display = "none";
      updateTimeButtonsUI();
      updateBadgesPeriod();
      loadArticles();
      const label = unit === "m" ? "minutes" : "heures";
      showToast(`Veille temporelle : Dernières ${val} ${label}`, "info");
    });
  }

  // 6. Intervalle calendrier absolu (Du ... Au ...) - Borné à la rétention 48h
  if (applyCustomDateBtn) {
    applyCustomDateBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      let start = startDateInput.value;
      let end = endDateInput.value;
      if (!start || !end) {
        showToast("Veuillez sélectionner une date de début et de fin", "error");
        return;
      }
      const now = new Date();
      const minDate = new Date(now.getTime() - 48 * 3600 * 1000);
      const minIso = minDate.toISOString().slice(0, 10);
      if (start < minIso) {
        showToast("Rétention max 48h : les articles antérieurs à 48h sont déjà purgés.", "warning");
        start = minIso;
        startDateInput.value = minIso;
      }
      state.period = "custom";
      state.startDate = start;
      state.endDate = end;
      if (customDatePopover) customDatePopover.style.display = "none";
      updateTimeButtonsUI();
      loadArticles();
      showToast(`Intervalle appliqué : Du ${start} au ${end}`, "info");
    });
  }

  if (cancelCustomDateBtn && customDatePopover) {
    cancelCustomDateBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      customDatePopover.style.display = "none";
    });
  }

  // 7. Fermeture au clic extérieur
  document.addEventListener("click", (e) => {
    if (customDatePopover && customDatePopover.style.display === "flex") {
      if (!customDatePopover.contains(e.target) && !customDateToggleBtn.contains(e.target)) {
        customDatePopover.style.display = "none";
      }
    }
  });

  // 8. Boutons de densité et quantité d'affichage (48, 100, 250, Tout)
  limitButtons.forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const lim = btn.dataset.limit;
      state.limit = lim;
      limitButtons.forEach(b => b.classList.toggle("active", b === btn));
      loadArticles(false, false, lim === "all");
    });
  });

  // 9. Bouton Charger les suivantes (+48)
  if (btnLoadMoreArticles) {
    btnLoadMoreArticles.addEventListener("click", (e) => {
      e.stopPropagation();
      loadArticles(true, true, false);
    });
  }

  // 10. Bouton Tout afficher directement (ex: 506 dépêches)
  if (btnLoadAllArticles) {
    btnLoadAllArticles.addEventListener("click", (e) => {
      e.stopPropagation();
      state.limit = "all";
      limitButtons.forEach(b => b.classList.toggle("active", b.dataset.limit === "all"));
      loadArticles(false, false, true);
    });
  }

  // 11. Défilement infini automatique vers le bas
  if (feedArticlesScrollable) {
    let scrollDebounceTimer = null;
    feedArticlesScrollable.addEventListener("scroll", () => {
      if (scrollDebounceTimer) return;
      scrollDebounceTimer = setTimeout(() => {
        scrollDebounceTimer = null;
        if (state.isLoadingMore || state.limit === "all") return;
        const displayed = state.articles.length;
        if (displayed >= state.totalCount) return;

        const { scrollTop, scrollHeight, clientHeight } = feedArticlesScrollable;
        if (scrollTop + clientHeight >= scrollHeight - 350) {
          loadArticles(true, true, false);
        }
      }, 150);
    });
  }

  // Filtres statut de lecture (Tous vs Non lus)
  if (filterAllStatusBtn) {
    filterAllStatusBtn.addEventListener("click", () => {
      filterAllStatusBtn.classList.add("active");
      if (filterUnreadStatusBtn) filterUnreadStatusBtn.classList.remove("active");
      state.unreadOnly = false;
      loadArticles();
    });
  }

  if (filterUnreadStatusBtn) {
    filterUnreadStatusBtn.addEventListener("click", () => {
      filterUnreadStatusBtn.classList.add("active");
      if (filterAllStatusBtn) filterAllStatusBtn.classList.remove("active");
      state.unreadOnly = true;
      loadArticles();
    });
  }

  if (markAllReadBtn) {
    markAllReadBtn.addEventListener("click", markAllAsRead);
  }

  // Filtre Revue de Presse (⭐)
  if (bookmarkFilterBtn) {
    bookmarkFilterBtn.addEventListener("click", () => {
      state.bookmarkedOnly = !state.bookmarkedOnly;
      bookmarkFilterBtn.classList.toggle("active", state.bookmarkedOnly);
      loadArticles();
    });
  }

  // Filtre par Moteur d'Acquisition (Chantier 2 & 3 : Google, Bing, GDELT 2.0, Telegram, Direct)
  function setEngineFilter(engine) {
    state.engine = engine || "";
    if (state.engine === "bing" || state.engine === "yahoo" || state.engine === "gdelt" || state.engine === "telegram") {
      state.folderId = null;
      state.sourceId = "";
    }
    document.querySelectorAll(".engine-filter-chip, .engine-ribbon-btn").forEach(chip => {
      chip.classList.toggle("active", (chip.dataset.engine || "") === (state.engine || ""));
    });
    document.querySelectorAll(".sidebar-nav-item[data-engine]").forEach(el => {
      el.classList.toggle("active", (el.dataset.engine || "") === (state.engine || ""));
    });
    loadArticles();
  }

  document.querySelectorAll(".engine-filter-chip, .engine-ribbon-btn").forEach(chip => {
    chip.addEventListener("click", () => {
      const eng = chip.dataset.engine || "";
      setEngineFilter(eng);
    });
  });

  // Recherche instantanée avec Debounce
  let searchTimeout = null;
  if (searchInput) {
    searchInput.addEventListener("input", (e) => {
      const val = e.target.value;
      if (clearSearchBtn) clearSearchBtn.style.display = val.length > 0 ? "block" : "none";
      clearTimeout(searchTimeout);
      searchTimeout = setTimeout(() => {
        state.search = val;
        loadArticles();
      }, 300);
    });
  }

  if (clearSearchBtn) {
    clearSearchBtn.addEventListener("click", () => {
      if (searchInput) searchInput.value = "";
      clearSearchBtn.style.display = "none";
      state.search = "";
      loadArticles();
    });
  }

  // Bascule Layouts (Magazine, Cards, List)
  if (viewMagazineBtn) {
    viewMagazineBtn.classList.toggle("active", state.layout === "magazine");
    viewMagazineBtn.addEventListener("click", () => setLayout("magazine"));
  }
  if (viewCardsBtn) {
    viewCardsBtn.classList.toggle("active", state.layout === "cards");
    viewCardsBtn.addEventListener("click", () => setLayout("cards"));
  }
  if (viewListBtn) {
    viewListBtn.classList.toggle("active", state.layout === "list");
    viewListBtn.addEventListener("click", () => setLayout("list"));
  }

  // Bouton Actualiser les flux
  if (refreshBtn) {
    refreshBtn.addEventListener("click", async () => {
      refreshBtn.classList.add("spinning");
      showToast("Synchronisation des dépêches lancée...", "info");
      try {
        await fetch("/api/sync", { method: "POST" });
        setTimeout(() => {
          loadArticles();
          loadKeywords();
          loadStats();
          refreshBtn.classList.remove("spinning");
          showToast("Flux actualisés avec succès.", "success");
        }, 4000);
      } catch (e) {
        refreshBtn.classList.remove("spinning");
        showToast("Erreur lors du déclenchement de la synchro.", "error");
      }
    });
  }

  // Gestion des modales
  if (openKeywordsModalBtn && keywordsModal) {
    openKeywordsModalBtn.addEventListener("click", () => {
      keywordsModal.style.display = "flex";
      document.body.style.overflow = "hidden";
    });
  }

  if (closeKeywordsModalBtn && keywordsModal) {
    closeKeywordsModalBtn.addEventListener("click", () => {
      keywordsModal.style.display = "none";
      document.body.style.overflow = "auto";
    });
  }

  if (shortcutsHelpBtn && shortcutsModal) {
    shortcutsHelpBtn.addEventListener("click", () => {
      shortcutsModal.style.display = "flex";
      document.body.style.overflow = "hidden";
    });
  }

  if (closeShortcutsModalBtn && shortcutsModal) {
    closeShortcutsModalBtn.addEventListener("click", () => {
      shortcutsModal.style.display = "none";
      document.body.style.overflow = "auto";
    });
  }

  if (closeReaderBtn) closeReaderBtn.addEventListener("click", closeReader);
  if (closeReaderBottomBtn) closeReaderBottomBtn.addEventListener("click", closeReader);

  if (readerBookmarkBtn) {
    readerBookmarkBtn.addEventListener("click", () => {
      if (state.activeArticle) {
        toggleBookmark(state.activeArticle.id);
      }
    });
  }

  // Formulaire d'ajout rapide de mot-clé
  if (addKeywordForm) {
    addKeywordForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const term = kwTermInput.value.trim();
      const category = kwCategorySelect.value;
      const edition = document.getElementById("kwEditionSelect") ? document.getElementById("kwEditionSelect").value : "all";
      const color = document.getElementById("kwColorInput") ? document.getElementById("kwColorInput").value : "#3b82f6";

      if (!term) return;

      try {
        const resp = await fetch("/api/keywords", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ term, category, color, language: edition })
        });

      if (resp.ok) {
        showToast(`Veille active sur '${term}'. Aspiration massive multi-sources en cours...`, "success");
        kwTermInput.value = "";
        await loadKeywords();
        keywordsModal.style.display = "none";
        document.body.style.overflow = "auto";
        setTimeout(() => loadArticles(), 1500);
        setTimeout(() => loadArticles(), 4000);
      } else {
        const err = await resp.json();
        showToast(err.detail || "Erreur lors de l'ajout", "error");
      }
    } catch (e) {
      showToast("Erreur réseau lors de l'enregistrement", "error");
    }
    });
  }

  // Filtre source & reset
  if (clearSourceBtn) {
    clearSourceBtn.addEventListener("click", () => {
      state.source = "";
      loadArticles();
    });
  }

  // Tags de tendances (Inoreader Topic Chips)
  document.querySelectorAll(".topic-tag-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const tag = btn.dataset.tag;
      searchInput.value = tag;
      state.search = tag;
      clearSearchBtn.style.display = "block";
      loadArticles();
    });
  });

  // Bouton Tester & Prévisualiser en direct dans la modale Mots-clés
  if (previewKeywordBtn) {
    previewKeywordBtn.addEventListener("click", async () => {
      const term = kwTermInput.value.trim();
      if (!term || term.length < 2) {
        showToast("Saisissez un mot-clé ou une requête à tester (min. 2 caractères).", "error");
        kwTermInput.focus();
        return;
      }

      const edition = kwEditionSelect ? kwEditionSelect.value : "all";
      previewKeywordBtn.disabled = true;
      previewKeywordBtn.innerHTML = "<span>⏳ Aspiration & agrégation Google News multi-sources...</span>";
      previewArticlesList.replaceChildren();

      const loader = document.createElement("div");
      loader.className = "preview-loading";
      loader.textContent = "Interrogation et agrégation en direct (Mondial + Régional + Francophone)...";
      previewArticlesList.appendChild(loader);
      keywordPreviewBox.style.display = "block";

      try {
        const resp = await fetch(`/api/keywords/preview?term=${encodeURIComponent(term)}&language=${encodeURIComponent(edition)}&limit=25`);
        if (!resp.ok) throw new Error("Erreur");
        const data = await resp.json();

        previewArticlesList.replaceChildren();
        const totalAvail = data.total_available || data.count;
        if (previewBoxCount) {
          previewBoxCount.textContent = `${data.count} dépêches affichées (${totalAvail}+ disponibles)`;
        }
        const previewBoxSubhint = document.getElementById("previewBoxSubhint");
        if (previewBoxSubhint) {
          previewBoxSubhint.innerHTML = `✨ <em>Échantillon en direct. Lors de l'enregistrement, l'aspirateur ingurgite et indexe <strong>la totalité (~${totalAvail}+ articles)</strong> dans votre cellule !</em>`;
        }

        if (!data.items || data.items.length === 0) {
          const empty = document.createElement("div");
          empty.className = "preview-empty";
          empty.textContent = "Aucun article récent trouvé pour cette requête.";
          previewArticlesList.appendChild(empty);
        } else {
          data.items.forEach(item => {
            const itemDiv = document.createElement("div");
            itemDiv.className = "preview-article-item";

            const titleEl = document.createElement("h4");
            titleEl.className = "preview-item-title";
            titleEl.textContent = item.title;

            const metaEl = document.createElement("div");
            metaEl.className = "preview-item-meta";
            const dtStr = item.published_at ? item.published_at.slice(0, 10) : "";
            const eng = (item.engine || "google").toLowerCase();
            const engLabels = { google: "G News", bing: "Bing", yahoo: "Yahoo" };
            metaEl.innerHTML = `<span class="preview-item-source">${escapeHtml(item.source_name)}</span> <span class="badge-engine badge-engine-${escapeHtml(eng)}">${escapeHtml(engLabels[eng] || eng)}</span> • <span class="preview-item-date">${escapeHtml(dtStr)}</span>`;

            itemDiv.appendChild(titleEl);
            itemDiv.appendChild(metaEl);

            if (item.summary) {
              const snippetEl = document.createElement("p");
              snippetEl.className = "preview-item-snippet";
              snippetEl.textContent = item.summary;
              itemDiv.appendChild(snippetEl);
            }

            previewArticlesList.appendChild(itemDiv);
          });
        }
      } catch (e) {
        previewArticlesList.replaceChildren();
        const err = document.createElement("div");
        err.className = "preview-error";
        err.textContent = "Impossible d'interroger le flux en direct.";
        previewArticlesList.appendChild(err);
      } finally {
        previewKeywordBtn.disabled = false;
        previewKeywordBtn.innerHTML = "<span>⚡ Tester & Prévisualiser en direct</span>";
      }
    });
  }

  // Réinitialiser les filtres
  if (resetFiltersBtn) {
    resetFiltersBtn.addEventListener("click", () => {
      resetAllFilters();
    });
  }

  // --------------------------------------------------------------------------
  // 9. CHANTIER 1 : GESTION DES SOURCES DIRECTES, AUTO-DISCOVERY & OPML
  // --------------------------------------------------------------------------

  async function loadSources() {
    try {
      const resp = await fetch("/api/sources");
      if (!resp.ok) return;
      state.sources = await resp.json();
      
      // Mettre à jour le badge d'en-tête
      if (sourcesHeaderBadge) {
        sourcesHeaderBadge.textContent = state.sources.filter(s => s.is_active).length;
      }
      if (sourcesTableCount) {
        sourcesTableCount.textContent = state.sources.length;
      }

      renderSourcesChips();
      renderSourcesTable();
    } catch (e) {
      console.error("Erreur chargement sources:", e);
    }
  }

  function renderSourcesChips() {
    if (!sourcesChipsContainer) return;
    sourcesChipsContainer.replaceChildren();

    if (allSourcesChip) {
      allSourcesChip.classList.toggle("active", !state.sourceId);
      allSourcesChip.onclick = () => {
        state.sourceId = "";
        allSourcesChip.classList.add("active");
        const chips = sourcesChipsContainer.querySelectorAll(".source-chip");
        chips.forEach(c => c.classList.remove("active"));
        loadArticles();
      };
    }

    state.sources.forEach(src => {
      if (!src.is_active) return;
      const chip = document.createElement("button");
      chip.className = `source-chip ${String(state.sourceId) === String(src.id) ? "active" : ""}`;
      chip.dataset.sourceId = String(src.id);

      if (src.favicon_url) {
        const icon = document.createElement("img");
        icon.className = "source-chip-favicon";
        icon.src = src.favicon_url;
        icon.alt = "";
        icon.onerror = () => { icon.style.display = "none"; };
        chip.appendChild(icon);
      }

      const nameSpan = document.createElement("span");
      nameSpan.textContent = src.name;
      chip.appendChild(nameSpan);

      const countSpan = document.createElement("span");
      countSpan.className = "source-chip-count";
      const srcPeriodCount = getCountForPeriod(src, state.period);
      countSpan.textContent = srcPeriodCount;
      chip.appendChild(countSpan);

      chip.addEventListener("click", () => {
        if (String(state.sourceId) === String(src.id)) {
          state.sourceId = "";
          chip.classList.remove("active");
          if (allSourcesChip) allSourcesChip.classList.add("active");
        } else {
          state.sourceId = src.id;
          state.keywordId = ""; // Réinitialise le mot-clé pour voir toutes les dépêches de cette source sans conflit !
          state.bookmarkedOnly = false;
          bookmarkFilterBtn.classList.remove("active");
          if (allSourcesChip) allSourcesChip.classList.remove("active");
          const chips = sourcesChipsContainer.querySelectorAll(".source-chip");
          chips.forEach(c => c.classList.toggle("active", c === chip));
          updateActiveChip(); // Remet "Tous les sujets" actif dans la barre des mots-clés
        }
        loadArticles();
      });

      sourcesChipsContainer.appendChild(chip);
    });
  }

  function renderSourcesTable() {
    if (!sourcesTableBody) return;
    sourcesTableBody.replaceChildren();

    if (state.sources.length === 0) {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td colspan="7" style="text-align:center; padding: 24px; color: var(--text-muted);">
        Aucune source directe abonnée pour le moment.<br>
        <span style="font-size: 0.85rem; color: #34d399;">Astuce : Activez les flux du Catalogue Recommandé en 1 clic !</span>
      </td>`;
      sourcesTableBody.appendChild(tr);
      return;
    }

    state.sources.forEach(src => {
      const tr = document.createElement("tr");

      // Colonne Santé
      const tdHealth = document.createElement("td");
      const dot = document.createElement("span");
      const hasError = (src.consecutive_errors || 0) > 0;
      dot.className = `health-dot ${hasError ? "error" : "ok"}`;
      dot.title = hasError ? `Dernière erreur : ${src.last_error}` : "Flux opérationnel (HTTP 200/304)";
      tdHealth.appendChild(dot);
      const healthLabel = document.createElement("span");
      healthLabel.style.fontSize = "0.75rem";
      healthLabel.textContent = hasError ? "Incident" : "Actif";
      healthLabel.style.color = hasError ? "#f87171" : "#34d399";
      tdHealth.appendChild(healthLabel);

      // Colonne Source (Favicon + Nom)
      const tdName = document.createElement("td");
      const nameWrap = document.createElement("div");
      nameWrap.style.cssText = "display: flex; align-items: center; gap: 8px;";
      if (src.favicon_url) {
        const fav = document.createElement("img");
        fav.src = src.favicon_url;
        fav.style.cssText = "width: 16px; height: 16px; border-radius: 2px;";
        fav.onerror = () => { fav.style.display = "none"; };
        nameWrap.appendChild(fav);
      }
      const titleLink = document.createElement("a");
      titleLink.href = src.site_url || src.feed_url;
      titleLink.target = "_blank";
      titleLink.textContent = src.name;
      titleLink.style.cssText = "color: #fff; font-weight: 600; text-decoration: none;";
      titleLink.title = src.feed_url;
      nameWrap.appendChild(titleLink);
      tdName.appendChild(nameWrap);

      // Colonne Théâtre d'affectation (Sélecteur rapide 1-clic)
      const tdFolder = document.createElement("td");
      const folderSelect = document.createElement("select");
      folderSelect.className = "source-folder-quick-select";
      folderSelect.title = "Déplacer ou réaffecter cette source à un théâtre d'opérations en 1 clic";

      const optNone = document.createElement("option");
      optNone.value = "";
      optNone.textContent = "📁 Aucun (Général)";
      folderSelect.appendChild(optNone);

      (state.folders || []).forEach(f => {
        const opt = document.createElement("option");
        opt.value = f.id;
        opt.textContent = `${f.icon && f.icon.length <= 4 ? f.icon : "🌍"} ${f.name}`;
        if (src.folder_id && String(src.folder_id) === String(f.id)) {
          opt.selected = true;
        }
        folderSelect.appendChild(opt);
      });

      folderSelect.addEventListener("change", async (e) => {
        e.stopPropagation();
        const chosenId = folderSelect.value ? parseInt(folderSelect.value, 10) : null;
        try {
          const res = await fetch(`/api/sources/${src.id}/folder`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ folder_id: chosenId })
          });
          if (res.ok) {
            const data = await res.json();
            src.folder_id = chosenId;
            src.folder_name = data.folder_name;
            const destName = data.folder_name ? `« ${data.folder_name} »` : "Général";
            showToast(`✓ Source « ${src.name} » réaffectée à ${destName}`, "success");
            loadFolders();
          } else {
            showToast("Erreur lors du déplacement de la source", "error");
          }
        } catch (err) {
          showToast("Erreur réseau", "error");
        }
      });
      tdFolder.appendChild(folderSelect);

      // Colonne Catégorie
      const tdCat = document.createElement("td");
      const catBadge = document.createElement("span");
      catBadge.style.cssText = "background: rgba(255,255,255,0.06); padding: 3px 8px; border-radius: 4px; font-size: 0.75rem; color: #94a3b8;";
      catBadge.textContent = src.category || "Presse";
      tdCat.appendChild(catBadge);

      // Colonne Dépêches
      const tdCount = document.createElement("td");
      tdCount.innerHTML = `<strong>${src.articles_24h || 0}</strong> <small style="color:var(--text-muted);">(24h)</small> · <strong>${src.articles_count || 0}</strong> <small style="color:var(--text-muted);">(tot.)</small>`;

      // Colonne Dernier relevé
      const tdSync = document.createElement("td");
      tdSync.style.fontSize = "0.78rem";
      tdSync.textContent = src.last_polled_at ? src.last_polled_at.slice(0, 16).replace("T", " ") : "Jamais";

      // Colonne Actions
      const tdActions = document.createElement("td");
      
      const btnSync = document.createElement("button");
      btnSync.type = "button";
      btnSync.className = "btn-table-action";
      btnSync.title = `Synchroniser le flux « ${src.name} » maintenant`;
      btnSync.textContent = "🔄";
      btnSync.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        btnSync.textContent = "⏳";
        try {
          const res = await fetch(`/api/sources/${src.id}/sync`, { method: "POST" });
          if (res.ok) {
            showToast(`Synchronisation de '${src.name}' lancée...`, "info");
            setTimeout(async () => {
              await Promise.all([loadSources(), loadArticles(true)]);
              btnSync.textContent = "🔄";
            }, 3000);
          } else {
            btnSync.textContent = "🔄";
          }
        } catch (e) {
          btnSync.textContent = "🔄";
        }
      });
      tdActions.appendChild(btnSync);

      const btnToggle = document.createElement("button");
      btnToggle.type = "button";
      btnToggle.className = "btn-table-action";
      btnToggle.title = src.is_active ? `Désactiver temporairement « ${src.name} »` : `Réactiver « ${src.name} »`;
      btnToggle.textContent = src.is_active ? "⏸️" : "▶️";
      btnToggle.addEventListener("click", async (e) => {
        e.preventDefault();
        e.stopPropagation();
        try {
          const res = await fetch(`/api/sources/${src.id}/toggle`, { method: "PATCH" });
          if (res.ok) {
            loadSources();
          }
        } catch (e) {
          showToast("Erreur lors de la bascule d'état.", "error");
        }
      });
      tdActions.appendChild(btnToggle);

      const btnEdit = document.createElement("button");
      btnEdit.type = "button";
      btnEdit.className = "btn-table-action";
      btnEdit.title = `Modifier « ${src.name} » (Nom, URL, Dossier)`;
      btnEdit.textContent = "✏️";
      btnEdit.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        openSourceEditModal(src);
      });
      tdActions.appendChild(btnEdit);

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "btn-table-action btn-table-danger";
      btnDel.title = `Supprimer définitivement « ${src.name} »`;
      btnDel.textContent = "🗑️";
      btnDel.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        openSourceDeleteModal(src);
      });
      tdActions.appendChild(btnDel);

      tr.appendChild(tdHealth);
      tr.appendChild(tdName);
      tr.appendChild(tdFolder);
      tr.appendChild(tdCat);
      tr.appendChild(tdCount);
      tr.appendChild(tdSync);
      tr.appendChild(tdActions);

      sourcesTableBody.appendChild(tr);
    });
  }

  async function loadSourcesCatalog() {
    if (!catalogGrid) return;
    try {
      catalogGrid.replaceChildren();
      const loading = document.createElement("div");
      loading.textContent = "Chargement du catalogue...";
      loading.style.color = "var(--text-muted)";
      catalogGrid.appendChild(loading);

      const resp = await fetch("/api/sources/catalog");
      if (!resp.ok) return;
      const catalog = await resp.json();
      catalogGrid.replaceChildren();

      catalog.forEach(item => {
        const card = document.createElement("div");
        card.className = "catalog-card";

        const head = document.createElement("div");
        head.className = "catalog-card-header";
        const title = document.createElement("span");
        title.className = "catalog-source-name";
        title.textContent = item.name;
        const tag = document.createElement("span");
        tag.className = "catalog-tag";
        tag.textContent = item.region || item.category;
        tag.style.backgroundColor = `${item.color || "#3b82f6"}25`;
        tag.style.color = item.color || "#3b82f6";
        head.appendChild(title);
        head.appendChild(tag);

        const desc = document.createElement("p");
        desc.className = "catalog-desc";
        desc.textContent = item.description || "";

        const btn = document.createElement("button");
        btn.className = `btn-catalog-add ${item.is_installed ? "installed" : ""}`;
        btn.textContent = item.is_installed ? "Abonné ✓" : "+ Ajouter ce flux";
        btn.disabled = item.is_installed;

        if (!item.is_installed) {
          btn.addEventListener("click", async () => {
            btn.disabled = true;
            btn.textContent = "Installation...";
            const chosenCatalogFolder = document.getElementById("catalogFolderSelect")?.value;
            try {
              const res = await fetch("/api/sources", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  name: item.name,
                  feed_url: item.feed_url,
                  site_url: item.site_url,
                  category: item.category,
                  color: item.color,
                  folder_id: chosenCatalogFolder ? parseInt(chosenCatalogFolder, 10) : null
                })
              });
              if (res.ok) {
                showToast(`Flux '${item.name}' activé avec succès !`, "success");
                btn.className = "btn-catalog-add installed";
                btn.textContent = "Abonné ✓";
                await Promise.all([loadFolders(), loadSources(), loadArticles(true)]);
              } else {
                const err = await res.json();
                showToast(err.detail || "Erreur d'ajout.", "error");
                btn.disabled = false;
                btn.textContent = "+ Ajouter ce flux";
              }
            } catch (e) {
              btn.disabled = false;
              btn.textContent = "+ Ajouter ce flux";
            }
          });
        }

        card.appendChild(head);
        card.appendChild(desc);
        card.appendChild(btn);
        catalogGrid.appendChild(card);
      });
    } catch (e) {
      console.error("Erreur catalogue:", e);
    }
  }

  // Installation globale en 1 clic
  if (btnInstallAllCatalog) {
    btnInstallAllCatalog.addEventListener("click", async () => {
      btnInstallAllCatalog.disabled = true;
      btnInstallAllCatalog.textContent = "Installation en cours...";
      try {
        const res = await fetch("/api/sources/catalog/install", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({})
        });
        if (res.ok) {
          const data = await res.json();
          showToast(data.message || "Toutes les sources du catalogue ont été installées !", "success");
          await Promise.all([loadSourcesCatalog(), loadSources(), loadArticles(true)]);
        }
      } catch (e) {
        showToast("Erreur lors de l'installation du catalogue.", "error");
      } finally {
        btnInstallAllCatalog.disabled = false;
        btnInstallAllCatalog.innerHTML = "<span>⚡ Tout installer en 1 clic</span>";
      }
    });
  }

  // Détection automatique de flux (Auto-Discovery Live)
  if (discoverFeedForm) {
    discoverFeedForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const url = discoverUrlInput.value.trim();
      if (!url) return;

      btnRunDiscovery.disabled = true;
      btnRunDiscovery.innerHTML = "<span>🔍 Analyse en cours...</span>";
      feedDiscoveryResult.style.display = "block";
      feedDiscoveryResult.replaceChildren();

      const loadingEl = document.createElement("div");
      loadingEl.style.cssText = "text-align: center; padding: 20px; color: var(--text-muted);";
      loadingEl.innerHTML = `<div class="spinner" style="margin: 0 auto 10px auto;"></div> Inspection de la page HTML et détection des flux RSS...`;
      feedDiscoveryResult.appendChild(loadingEl);

      try {
        const resp = await fetch("/api/sources/discover", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: url })
        });
        const data = await resp.json();
        feedDiscoveryResult.replaceChildren();

        if (data.success && data.discovered_feeds && data.discovered_feeds.length > 0) {
          // Entête du site détecté
          const siteHead = document.createElement("div");
          siteHead.className = "discovery-site-header";
          if (data.favicon_url) {
            const fav = document.createElement("img");
            fav.className = "discovery-favicon";
            fav.src = data.favicon_url;
            siteHead.appendChild(fav);
          }
          const siteInfo = document.createElement("div");
          siteInfo.innerHTML = `<div class="discovery-site-title">${data.site_title || "Site détecté"}</div>
                                <div class="discovery-site-url">${data.site_url}</div>`;
          siteHead.appendChild(siteInfo);
          feedDiscoveryResult.appendChild(siteHead);

          const listWrap = document.createElement("div");
          listWrap.className = "discovery-feeds-list";

          data.discovered_feeds.forEach(f => {
            const feedCard = document.createElement("div");
            feedCard.className = "discovered-feed-card";

            const top = document.createElement("div");
            top.className = "feed-card-top";
            const fTitle = document.createElement("div");
            fTitle.className = "feed-card-title";
            fTitle.textContent = f.name;
            const badge = document.createElement("span");
            badge.className = "feed-card-badge";
            badge.textContent = `${f.type.toUpperCase()} • ${f.entries_count} dépêches`;
            top.appendChild(fTitle);
            top.appendChild(badge);
            feedCard.appendChild(top);

            // Bouton d'abonnement immédiat avec affectation au théâtre choisi
            const subBtn = document.createElement("button");
            subBtn.type = "button";
            subBtn.className = "btn-subscribe-feed";
            subBtn.textContent = `✓ S'abonner à « ${f.name} »`;
            subBtn.addEventListener("click", async () => {
              subBtn.disabled = true;
              subBtn.textContent = "Abonnement...";
              const chosenFolderId = document.getElementById("discoverFolderSelect")?.value;
              try {
                const addRes = await fetch("/api/sources", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    name: f.name,
                    feed_url: f.feed_url,
                    site_url: data.site_url,
                    favicon_url: data.favicon_url,
                    category: "Presse Directe",
                    color: "#10b981",
                    folder_id: chosenFolderId ? parseInt(chosenFolderId, 10) : null
                  })
                });
                if (addRes.ok) {
                  showToast(`Abonnement réussi à '${f.name}' !`, "success");
                  subBtn.textContent = "Abonné ✓";
                  discoverUrlInput.value = "";
                  feedDiscoveryResult.style.display = "none";
                  await Promise.all([loadFolders(), loadSources(), loadArticles(true)]);
                } else {
                  const errD = await addRes.json();
                  showToast(errD.detail || "Erreur lors de l'abonnement.", "error");
                  subBtn.disabled = false;
                  subBtn.textContent = `✓ S'abonner à « ${f.name} »`;
                }
              } catch (e) {
                subBtn.disabled = false;
              }
            });

            // Échantillon des 5 derniers articles
            if (f.sample_articles && f.sample_articles.length > 0) {
              const sampleWrap = document.createElement("div");
              sampleWrap.style.cssText = "margin: 12px 0; display: flex; flex-direction: column; gap: 6px;";
              const sampleLabel = document.createElement("div");
              sampleLabel.style.cssText = "font-size: 0.74rem; font-weight: 700; color: #94a3b8; text-transform: uppercase;";
              sampleLabel.textContent = "Dépêches récentes détectées :";
              sampleWrap.appendChild(sampleLabel);

              f.sample_articles.forEach(art => {
                const aItem = document.createElement("div");
                aItem.style.cssText = "font-size: 0.8rem; color: #cbd5e1; padding: 4px 8px; background: rgba(255,255,255,0.03); border-radius: 4px;";
                aItem.textContent = `• ${art.title}`;
                sampleWrap.appendChild(aItem);
              });
              feedCard.appendChild(sampleWrap);
            }

            feedCard.appendChild(subBtn);
            listWrap.appendChild(feedCard);
          });

          feedDiscoveryResult.appendChild(listWrap);
        } else {
          feedDiscoveryResult.innerHTML = `<div style="text-align:center; padding: 16px; color: #f87171;">
            ⚠️ ${data.message || "Aucun flux RSS ou Atom n'a pu être détecté à cette adresse."}
          </div>`;
        }
      } catch (e) {
        feedDiscoveryResult.innerHTML = `<div style="text-align:center; padding: 16px; color: #f87171;">
          ⚠️ Erreur de connexion au serveur pour l'auto-découverte.
        </div>`;
      } finally {
        btnRunDiscovery.disabled = false;
        btnRunDiscovery.innerHTML = "<span>🔍 Détecter le flux</span>";
      }
    });
  }

  // Import OPML
  if (opmlDropzone && opmlFileInput) {
    opmlDropzone.addEventListener("click", () => opmlFileInput.click());
    opmlDropzone.addEventListener("dragover", (e) => {
      e.preventDefault();
      opmlDropzone.style.borderColor = "#34d399";
    });
    opmlDropzone.addEventListener("dragleave", () => {
      opmlDropzone.style.borderColor = "";
    });
    opmlDropzone.addEventListener("drop", (e) => {
      e.preventDefault();
      opmlDropzone.style.borderColor = "";
      if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        opmlFileInput.files = e.dataTransfer.files;
        handleOpmlFileSelected(e.dataTransfer.files[0]);
      }
    });
    opmlFileInput.addEventListener("change", () => {
      if (opmlFileInput.files && opmlFileInput.files.length > 0) {
        handleOpmlFileSelected(opmlFileInput.files[0]);
      }
    });
  }

  function handleOpmlFileSelected(file) {
    if (opmlFileName && btnSubmitOpml) {
      opmlFileName.textContent = `Fichier sélectionné : ${file.name} (${(file.size / 1024).toFixed(1)} Ko)`;
      btnSubmitOpml.disabled = false;
    }
  }

  if (btnSubmitOpml && opmlFileInput) {
    btnSubmitOpml.addEventListener("click", async () => {
      if (!opmlFileInput.files || opmlFileInput.files.length === 0) return;
      btnSubmitOpml.disabled = true;
      btnSubmitOpml.textContent = "Importation des flux en cours...";

      const formData = new FormData();
      formData.append("file", opmlFileInput.files[0]);

      try {
        const resp = await fetch("/api/sources/opml-import", {
          method: "POST",
          body: formData
        });
        const data = await resp.json();
        if (resp.ok) {
          showToast(data.message || `${data.imported_count} flux importés avec succès !`, "success");
          opmlFileInput.value = "";
          if (opmlFileName) opmlFileName.textContent = "";
          btnSubmitOpml.textContent = "Importer les flux";
          await Promise.all([loadSources(), loadArticles(true)]);
        } else {
          showToast(data.detail || "Erreur lors de l'import OPML.", "error");
          btnSubmitOpml.disabled = false;
          btnSubmitOpml.textContent = "Importer les flux";
        }
      } catch (e) {
        showToast("Erreur réseau lors de l'import OPML.", "error");
        btnSubmitOpml.disabled = false;
        btnSubmitOpml.textContent = "Importer les flux";
      }
    });
  }

  // Onglets dans sourcesModal
  const sourceTabButtons = document.querySelectorAll(".source-tab-btn");
  sourceTabButtons.forEach(btn => {
    btn.addEventListener("click", () => {
      sourceTabButtons.forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const targetTab = btn.dataset.tab;
      document.querySelectorAll(".source-tab-content").forEach(c => {
        c.style.display = (c.id === targetTab) ? "block" : "none";
      });
      if (targetTab === "tab-catalog") {
        loadSourcesCatalog();
      }
    });
  });

  // Ouverture / Fermeture sourcesModal
  if (openSourcesModalBtn && sourcesModal && closeSourcesModalBtn) {
    openSourcesModalBtn.addEventListener("click", () => {
      sourcesModal.style.display = "flex";
      loadSources();
      populateFolderDropdowns();
    });
    closeSourcesModalBtn.addEventListener("click", () => {
      sourcesModal.style.display = "none";
    });
    sourcesModal.addEventListener("click", (e) => {
      if (e.target === sourcesModal) {
        sourcesModal.style.display = "none";
      }
    });
  }

  if (quickCatalogBtn) {
    quickCatalogBtn.addEventListener("click", () => {
      if (sourcesModal) {
        sourcesModal.style.display = "flex";
        // Activer l'onglet catalogue
        sourceTabButtons.forEach(b => {
          b.classList.toggle("active", b.dataset.tab === "tab-catalog");
        });
        document.querySelectorAll(".source-tab-content").forEach(c => {
          c.style.display = (c.id === "tab-catalog") ? "block" : "none";
        });
        loadSourcesCatalog();
      }
    });
  }

  if (btnSyncAllSources) {
    btnSyncAllSources.addEventListener("click", async () => {
      btnSyncAllSources.disabled = true;
      btnSyncAllSources.innerHTML = "<span>🔄 Collecte lancée...</span>";
      showToast("Actualisation de tous les flux directs lancée en arrière-plan...", "info");
      triggerBackgroundSync();
      setTimeout(() => {
        btnSyncAllSources.disabled = false;
        btnSyncAllSources.innerHTML = "<span>🔄 Actualiser tous les flux</span>";
      }, 3000);
    });
  }

  // --------------------------------------------------------------------------
  // 8. SYNCHRONISATION AUTOMATIQUE AU CHARGEMENT & AU RETOUR SUR L'ONGLET
  // --------------------------------------------------------------------------
  let lastTabFocusTime = Date.now();
  let isAutoSyncing = false;

  async function triggerBackgroundSync() {
    if (isAutoSyncing) return;
    isAutoSyncing = true;
    try {
      await fetch("/api/sync", { method: "POST" });
      // Première passe rapide à 3.5s
      setTimeout(async () => {
        await Promise.all([loadArticles(true), loadKeywords(), loadSources(), loadStats()]);
      }, 3500);
      // Deuxième passe à 8s
      setTimeout(async () => {
        await Promise.all([loadArticles(true), loadKeywords(), loadSources(), loadStats()]);
        isAutoSyncing = false;
      }, 8000);
    } catch (e) {
      isAutoSyncing = false;
    }
  }

  // Détection du retour sur l'onglet (Visibilité ou Focus de fenêtre)
  async function handleTabReturn() {
    const now = Date.now();
    // Dès qu'on revient sur l'onglet après au moins 20 secondes d'absence
    if (now - lastTabFocusTime > 20000) {
      lastTabFocusTime = now;
      // Rafraîchir les dépêches silencieusement
      await Promise.all([loadArticles(true), loadKeywords(), loadSources(), loadFolders(), loadTags(), loadStats(), loadSavedViews()]);
      // Déclencher une collecte d'arrière-plan
      triggerBackgroundSync();
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      handleTabReturn();
    }
  });

  window.addEventListener("focus", handleTabReturn);

  // --------------------------------------------------------------------------
  // 9. CHANTIER 3 (CH-03) : GESTION REVUE DE PRESSE SDAT & TELEGRAM
  // --------------------------------------------------------------------------

  // Formulaire d'abonnement Telegram direct (Axe 3)
  const addTelegramForm = document.getElementById("addTelegramForm");
  const telegramChannelInput = document.getElementById("telegramChannelInput");
  const telegramNameInput = document.getElementById("telegramNameInput");
  const btnAddTelegramBtn = document.getElementById("btnAddTelegramBtn");

  if (addTelegramForm) {
    addTelegramForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const channel = telegramChannelInput.value.trim();
      const name = telegramNameInput ? telegramNameInput.value.trim() : "";
      if (!channel) return;

      if (btnAddTelegramBtn) {
        btnAddTelegramBtn.disabled = true;
        btnAddTelegramBtn.textContent = "Abonnement...";
      }

      const chosenTelegramFolder = document.getElementById("telegramFolderSelect")?.value;
      try {
        const resp = await fetch("/api/sources/telegram/add", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            channel,
            name: name || null,
            category: "OSINT Terrain",
            folder_id: chosenTelegramFolder ? parseInt(chosenTelegramFolder, 10) : null
          })
        });
        const data = await resp.json();
        if (resp.ok) {
          showToast(data.message || "Canal Telegram abonné avec succès !", "success");
          telegramChannelInput.value = "";
          if (telegramNameInput) telegramNameInput.value = "";
          await Promise.all([loadFolders(), loadSources(), loadArticles(true)]);
        } else {
          showToast(data.detail || "Erreur ajout Telegram.", "error");
        }
      } catch (err) {
        showToast("Erreur réseau ajout Telegram.", "error");
      } finally {
        if (btnAddTelegramBtn) {
          btnAddTelegramBtn.disabled = false;
          btnAddTelegramBtn.textContent = "Abonner";
        }
      }
    });
  }

  // =============================================================
  // MODALE REVUE DE PRESSE SDAT — PHASE V5
  // =============================================================
  const openBulletinModalBtn = document.getElementById("openBulletinModalBtn");
  const sdatBulletinModal = document.getElementById("sdatBulletinModal");
  const closeSdatBulletinModalBtn = document.getElementById("closeSdatBulletinModalBtn");
  const closeSdatModalBottomBtn = document.getElementById("closeSdatModalBottomBtn");

  const tabBtnBulletinEditor = document.getElementById("tabBtnBulletinEditor");
  const tabBtnBulletinArchives = document.getElementById("tabBtnBulletinArchives");
  const bulletinEditorTabContent = document.getElementById("bulletinEditorTabContent");
  const bulletinArchivesTabContent = document.getElementById("bulletinArchivesTabContent");

  const sdatStarredArticlesList = document.getElementById("sdatStarredArticlesList");
  const bulletinStarredCountBadge = document.getElementById("bulletinStarredCountBadge");
  const bulletinEditionSelect = document.getElementById("bulletinEditionSelect");
  const bulletinPeriodSelect = document.getElementById("bulletinPeriodSelect");
  const bulletinDensitySelect = document.getElementById("bulletinDensitySelect");
  const bulletinChiefNote = document.getElementById("bulletinChiefNote");
  const chiefNoteSaveStatus = document.getElementById("chiefNoteSaveStatus");

  const btnPrepareAllBulletin = document.getElementById("btnPrepareAllBulletin");
  const btnCopyMessagingSummary = document.getElementById("btnCopyMessagingSummary");
  const btnPreviewBulletinHtml = document.getElementById("btnPreviewBulletinHtml");
  const btnExportBulletinDocx = document.getElementById("btnExportBulletinDocx");
  const btnArchiveBulletin = document.getElementById("btnArchiveBulletin");

  const btnRefreshArchivesList = document.getElementById("btnRefreshArchivesList");
  const sdatArchivesListContainer = document.getElementById("sdatArchivesListContainer");

  const SDAT_RUBRIQUES_LIST = [
    "DJIBOUTI & SÛRETÉ NATIONALE",
    "SOMALIE & CORNE DE L'AFRIQUE",
    "ÉTHIOPIE & DIPLOMATIE RÉGIONALE",
    "YÉMEN & MER ROUGE / BAB-EL-MANDEB",
    "ACTUALITÉ INTERNATIONALE & TERRORISME"
  ];

  let chiefNoteDebounceTimer = null;
  let activeBulletinArticles = [];

  // Gestion des Onglets Atelier vs Archives
  if (tabBtnBulletinEditor && tabBtnBulletinArchives) {
    tabBtnBulletinEditor.addEventListener("click", () => {
      tabBtnBulletinEditor.classList.add("active");
      tabBtnBulletinArchives.classList.remove("active");
      if (bulletinEditorTabContent) bulletinEditorTabContent.style.display = "flex";
      if (bulletinArchivesTabContent) bulletinArchivesTabContent.style.display = "none";
    });

    tabBtnBulletinArchives.addEventListener("click", () => {
      tabBtnBulletinArchives.classList.add("active");
      tabBtnBulletinEditor.classList.remove("active");
      if (bulletinArchivesTabContent) bulletinArchivesTabContent.style.display = "flex";
      if (bulletinEditorTabContent) bulletinEditorTabContent.style.display = "none";
      loadSdatArchives();
    });
  }

  async function openSdatBulletinModal() {
    if (!sdatBulletinModal) return;
    sdatBulletinModal.style.display = "flex";
    
    // Par défaut sur l'atelier
    if (tabBtnBulletinEditor) tabBtnBulletinEditor.click();

    // Charger les métadonnées de brouillon existantes
    await loadBulletinDraftMeta();
    await loadSdatStarredArticles();
  }

  function closeSdatBulletinModal() {
    if (sdatBulletinModal) sdatBulletinModal.style.display = "none";
  }

  async function loadBulletinDraftMeta() {
    try {
      const resp = await fetch("/api/bulletin/draft-meta");
      if (!resp.ok) return;
      const data = await resp.json();
      if (bulletinEditionSelect && data.edition) bulletinEditionSelect.value = data.edition;
      if (bulletinPeriodSelect && data.period_filter) bulletinPeriodSelect.value = data.period_filter;
      if (bulletinDensitySelect && data.density_mode) bulletinDensitySelect.value = data.density_mode;
      if (bulletinChiefNote) bulletinChiefNote.value = data.chief_note || "";
    } catch (e) {
      console.warn("Impossible de charger les métadonnées de brouillon du bulletin:", e);
    }
  }

  async function saveBulletinDraftMeta() {
    if (!bulletinEditionSelect || !bulletinPeriodSelect || !bulletinDensitySelect || !bulletinChiefNote) return;
    try {
      if (chiefNoteSaveStatus) chiefNoteSaveStatus.textContent = "Sauvegarde...";
      await fetch("/api/bulletin/draft-meta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          edition: bulletinEditionSelect.value,
          period_filter: bulletinPeriodSelect.value,
          density_mode: bulletinDensitySelect.value,
          chief_note: bulletinChiefNote.value
        })
      });
      if (chiefNoteSaveStatus) chiefNoteSaveStatus.textContent = "Enregistré ✓";
      setTimeout(() => {
        if (chiefNoteSaveStatus) chiefNoteSaveStatus.textContent = "Enregistrement automatique";
      }, 2000);
    } catch (e) {
      if (chiefNoteSaveStatus) chiefNoteSaveStatus.textContent = "Erreur de sauvegarde";
    }
  }

  // Écouteurs de mise à jour du brouillon
  if (bulletinChiefNote) {
    bulletinChiefNote.addEventListener("input", () => {
      clearTimeout(chiefNoteDebounceTimer);
      chiefNoteDebounceTimer = setTimeout(saveBulletinDraftMeta, 600);
    });
  }

  if (bulletinEditionSelect) {
    bulletinEditionSelect.addEventListener("change", saveBulletinDraftMeta);
  }

  if (bulletinDensitySelect) {
    bulletinDensitySelect.addEventListener("change", saveBulletinDraftMeta);
  }

  if (bulletinPeriodSelect) {
    bulletinPeriodSelect.addEventListener("change", async () => {
      await saveBulletinDraftMeta();
      await loadSdatStarredArticles();
    });
  }

  // Chargement et affichage des articles de l'atelier
  async function loadSdatStarredArticles() {
    if (!sdatStarredArticlesList) return;
    sdatStarredArticlesList.innerHTML = "<div style='text-align:center; padding:30px; color:#94a3b8;'>Chargement des dépêches sélectionnées...</div>";

    const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";

    try {
      const resp = await fetch(`/api/bulletin/starred?period=${encodeURIComponent(period)}&include_excluded=1`);
      const data = await resp.json();
      const articles = data.items || [];
      const rubriques = data.rubriques || SDAT_RUBRIQUES_LIST;
      activeBulletinArticles = articles;

      const activeCount = articles.filter(a => a.bulletin_included !== 0).length;
      if (bulletinStarredCountBadge) {
        bulletinStarredCountBadge.textContent = `${activeCount}/${articles.length} dépêche(s) retenue(s) ⭐`;
      }

      if (articles.length === 0) {
        sdatStarredArticlesList.innerHTML = `
          <div style="text-align: center; padding: 40px; color: #94a3b8;">
            <p style="font-size: 1.05rem; margin-bottom: 8px;">Aucune dépêche étoilée trouvée pour la fenêtre temporelle choisie (${period}).</p>
            <p style="font-size: 0.85rem; color: #64748b;">Marquez d'une étoile (⭐) des dépêches importantes dans le flux ou élargissez la fenêtre temporelle.</p>
          </div>
        `;
        return;
      }

      sdatStarredArticlesList.replaceChildren();

      articles.forEach((art, idx) => {
        const item = document.createElement("div");
        item.className = "sdat-article-item" + (art.bulletin_included === 0 ? " excluded" : "");
        item.id = `bulletin-art-${art.id}`;

        // Conteneur principal gauche : ordre & flèches & case d'inclusion
        const orderDiv = document.createElement("div");
        orderDiv.className = "sdat-item-order";

        const inclCheckbox = document.createElement("input");
        inclCheckbox.type = "checkbox";
        inclCheckbox.checked = art.bulletin_included !== 0;
        inclCheckbox.title = "Inclure ou exclure de cette édition";
        inclCheckbox.style.cursor = "pointer";
        inclCheckbox.addEventListener("change", async () => {
          const isInc = inclCheckbox.checked ? 1 : 0;
          art.bulletin_included = isInc;
          item.classList.toggle("excluded", !inclCheckbox.checked);
          await fetch(`/api/articles/${art.id}/bulletin-meta`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ bulletin_included: isInc })
          });
          const newActive = activeBulletinArticles.filter(a => a.bulletin_included !== 0).length;
          if (bulletinStarredCountBadge) {
            bulletinStarredCountBadge.textContent = `${newActive}/${activeBulletinArticles.length} dépêche(s) retenue(s) ⭐`;
          }
        });

        const orderBadge = document.createElement("span");
        orderBadge.className = "sdat-order-badge";
        orderBadge.textContent = `#${idx + 1}`;

        const arrowDiv = document.createElement("div");
        arrowDiv.className = "sdat-order-arrows";

        const upBtn = document.createElement("button");
        upBtn.className = "sdat-arrow-btn";
        upBtn.innerHTML = "▲";
        upBtn.title = "Monter";
        upBtn.disabled = idx === 0;
        upBtn.addEventListener("click", () => swapArticleOrder(idx, idx - 1));

        const downBtn = document.createElement("button");
        downBtn.className = "sdat-arrow-btn";
        downBtn.innerHTML = "▼";
        downBtn.title = "Descendre";
        downBtn.disabled = idx === articles.length - 1;
        downBtn.addEventListener("click", () => swapArticleOrder(idx, idx + 1));

        arrowDiv.appendChild(upBtn);
        arrowDiv.appendChild(downBtn);

        orderDiv.appendChild(inclCheckbox);
        orderDiv.appendChild(orderBadge);
        orderDiv.appendChild(arrowDiv);

        // Thumbnail
        const thumb = document.createElement("img");
        thumb.className = "sdat-item-thumb";
        thumb.src = art.local_image_path || art.image_url || "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=200&q=80";
        thumb.onerror = () => { thumb.src = "https://images.unsplash.com/photo-1451187580459-43490279c0fa?auto=format&fit=crop&w=200&q=80"; };

        // Main info
        const mainDiv = document.createElement("div");
        mainDiv.className = "sdat-item-main";

        const titleH4 = document.createElement("h4");
        titleH4.className = "sdat-item-title";
        titleH4.textContent = art.display_title || art.title;
        if (art.bulletin_title_override) {
          titleH4.title = `Titre original : ${art.title}`;
        }

        const metaDiv = document.createElement("div");
        metaDiv.className = "sdat-item-meta";
        const pubDate = (art.published_at || "").slice(0, 16).replace("T", " ");

        // Badges qualité
        const fulltextBadge = art.has_fulltext 
          ? `<span class="badge-quality-ok">🟢 Texte OK</span>` 
          : `<span class="badge-quality-warn">⚠️ Court</span>`;
        const transBadge = art.is_translated 
          ? `<span class="badge-lang-vf">🇫🇷 VF</span>` 
          : `<span class="badge-quality-warn">🌐 VO</span>`;
        const mediaBadge = art.has_local_jpeg 
          ? `<span class="badge-quality-ok">📸 JPEG</span>` 
          : `<span class="badge-quality-warn">☁️ Distant</span>`;
        const natoBadge = art.reliability_score 
          ? `<span class="badge-nato-score">Cote: ${escapeHtml(art.reliability_score)}</span>` 
          : "";

        metaDiv.innerHTML = `
          <span>${escapeHtml(art.source_name)}</span> &bull; 
          <span>${escapeHtml(pubDate)}</span> &bull; 
          ${fulltextBadge}
          ${transBadge}
          ${mediaBadge}
          ${natoBadge}
        `;

        mainDiv.appendChild(titleH4);
        mainDiv.appendChild(metaDiv);

        // Alerte doublon si détectée
        if (art.duplicate_warning_with) {
          const dupBanner = document.createElement("div");
          dupBanner.className = "duplicate-warning-banner";
          dupBanner.innerHTML = `⚠️ Recoupement / doublon thématique détecté avec : <em>${escapeHtml(art.duplicate_warning_with)}</em>`;
          mainDiv.appendChild(dupBanner);
        }

        // Actions côté droit : Rubrique + Bouton Éditer + Désétoiler
        const rightDiv = document.createElement("div");
        rightDiv.style.display = "flex";
        rightDiv.style.flexDirection = "column";
        rightDiv.style.alignItems = "flex-end";
        rightDiv.style.gap = "6px";

        const rubSelect = document.createElement("select");
        rubSelect.className = "sdat-rubrique-select";
        rubriques.forEach(rub => {
          const opt = document.createElement("option");
          opt.value = rub;
          opt.textContent = rub;
          if (rub === art.sdat_rubrique) opt.selected = true;
          rubSelect.appendChild(opt);
        });

        rubSelect.addEventListener("change", async () => {
          const newRub = rubSelect.value;
          art.sdat_rubrique = newRub;
          await fetch(`/api/articles/${art.id}/bulletin-meta`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ sdat_rubrique: newRub })
          });
          showToast(`Rubrique mise à jour : ${newRub}`, "success");
        });

        const btnRow = document.createElement("div");
        btnRow.style.display = "flex";
        btnRow.style.gap = "6px";

        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "btn-sdat-action";
        editBtn.style.background = "#334155";
        editBtn.style.color = "#f8fafc";
        editBtn.style.padding = "4px 8px";
        editBtn.style.fontSize = "0.75rem";
        editBtn.textContent = "✏️ Éditer";
        editBtn.title = "Modifier le titre ou résumé pour la revue, la note ou la cote";

        const unstarBtn = document.createElement("button");
        unstarBtn.type = "button";
        unstarBtn.className = "btn-sdat-action";
        unstarBtn.style.background = "transparent";
        unstarBtn.style.border = "1px solid rgba(255,255,255,0.15)";
        unstarBtn.style.color = "#f87171";
        unstarBtn.style.padding = "4px 8px";
        unstarBtn.style.fontSize = "0.75rem";
        unstarBtn.textContent = "🗑️";
        unstarBtn.title = "Retirer l'étoile";
        unstarBtn.addEventListener("click", async () => {
          await toggleBookmark(art.id);
          await loadSdatStarredArticles();
        });

        btnRow.appendChild(editBtn);
        btnRow.appendChild(unstarBtn);

        rightDiv.appendChild(rubSelect);
        rightDiv.appendChild(btnRow);

        // Tiroir d'édition inline (collapsible)
        const drawer = document.createElement("div");
        drawer.className = "bulletin-edit-drawer";
        drawer.style.display = "none";
        drawer.innerHTML = `
          <div class="drawer-field">
            <label class="drawer-label">Titre pour le bulletin (surcharge) :</label>
            <input type="text" class="drawer-input inp-title-override" value="${escapeHtml(art.bulletin_title_override || '')}" placeholder="${escapeHtml(art.title_fr || art.title)}">
          </div>
          <div class="drawer-field">
            <label class="drawer-label">Résumé / Chapeau pour le bulletin (surcharge) :</label>
            <textarea class="drawer-input inp-summary-override" rows="3" placeholder="Surcharge facultative du résumé">${escapeHtml(art.bulletin_summary_override || '')}</textarea>
          </div>
          <div style="display:flex; gap:12px; flex-wrap:wrap;">
            <div class="drawer-field" style="flex:1;">
              <label class="drawer-label">Commentaire d'Analyse SDAT :</label>
              <input type="text" class="drawer-input inp-analyst-note" value="${escapeHtml(art.analyst_note || '')}" placeholder="Observation de l'officier">
            </div>
            <div class="drawer-field" style="width:140px;">
              <label class="drawer-label">Cotation OTAN :</label>
              <select class="drawer-input inp-reliability-score">
                <option value="">(Non coté)</option>
                <option value="A1" ${art.reliability_score === 'A1' ? 'selected' : ''}>A1 (Certifié)</option>
                <option value="A2" ${art.reliability_score === 'A2' ? 'selected' : ''}>A2 (Très probable)</option>
                <option value="B1" ${art.reliability_score === 'B1' ? 'selected' : ''}>B1 (Fiable/Confirmé)</option>
                <option value="B2" ${art.reliability_score === 'B2' ? 'selected' : ''}>B2 (Fiable/Probable)</option>
                <option value="C3" ${art.reliability_score === 'C3' ? 'selected' : ''}>C3 (Possible)</option>
                <option value="D4" ${art.reliability_score === 'D4' ? 'selected' : ''}>D4 (Douteux)</option>
                <option value="F6" ${art.reliability_score === 'F6' ? 'selected' : ''}>F6 (Non vérifiable)</option>
              </select>
            </div>
          </div>
          <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:6px;">
            <button type="button" class="btn-sdat-action btn-cancel-drawer" style="background:#334155; color:#cbd5e1;">Annuler</button>
            <button type="button" class="btn-sdat-action btn-save-drawer" style="background:#2563eb; color:#fff;">💾 Enregistrer</button>
          </div>
        `;

        editBtn.addEventListener("click", () => {
          drawer.style.display = drawer.style.display === "none" ? "flex" : "none";
        });

        drawer.querySelector(".btn-cancel-drawer").addEventListener("click", () => {
          drawer.style.display = "none";
        });

        drawer.querySelector(".btn-save-drawer").addEventListener("click", async () => {
          const tOver = drawer.querySelector(".inp-title-override").value.trim();
          const sOver = drawer.querySelector(".inp-summary-override").value.trim();
          const aNote = drawer.querySelector(".inp-analyst-note").value.trim();
          const rScore = drawer.querySelector(".inp-reliability-score").value;

          await fetch(`/api/articles/${art.id}/bulletin-meta`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              bulletin_title_override: tOver,
              bulletin_summary_override: sOver,
              analyst_note: aNote,
              reliability_score: rScore
            })
          });

          art.bulletin_title_override = tOver;
          art.bulletin_summary_override = sOver;
          art.analyst_note = aNote;
          art.reliability_score = rScore;
          art.display_title = tOver || art.title_fr || art.title;

          titleH4.textContent = art.display_title;
          drawer.style.display = "none";
          showToast("Dépêche mise à jour pour la revue de presse !", "success");
          await loadSdatStarredArticles();
        });

        // Structure rangée
        const rowTop = document.createElement("div");
        rowTop.style.display = "flex";
        rowTop.style.alignItems = "center";
        rowTop.style.gap = "14px";
        rowTop.style.width = "100%";

        rowTop.appendChild(orderDiv);
        rowTop.appendChild(thumb);
        rowTop.appendChild(mainDiv);
        rowTop.appendChild(rightDiv);

        item.appendChild(rowTop);
        item.appendChild(drawer);

        sdatStarredArticlesList.appendChild(item);
      });

    } catch (e) {
      console.error("Erreur lors de la récupération des articles du bulletin:", e);
      sdatStarredArticlesList.innerHTML = `<div style='color:#ef4444; padding:20px;'>Erreur lors de la récupération des articles : ${escapeHtml(e.message || String(e))}</div>`;
    }
  }

  // Permuter l'ordre de 2 articles
  async function swapArticleOrder(fromIdx, toIdx) {
    if (fromIdx < 0 || toIdx < 0 || fromIdx >= activeBulletinArticles.length || toIdx >= activeBulletinArticles.length) return;
    const temp = activeBulletinArticles[fromIdx];
    activeBulletinArticles[fromIdx] = activeBulletinArticles[toIdx];
    activeBulletinArticles[toIdx] = temp;

    const orderedIds = activeBulletinArticles.map(a => a.id);
    await fetch("/api/bulletin/reorder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ordered_ids: orderedIds })
    });
    await loadSdatStarredArticles();
  }

  // Action 1-clic : Préparer et Traduire tout
  if (btnPrepareAllBulletin) {
    btnPrepareAllBulletin.addEventListener("click", async () => {
      const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";
      btnPrepareAllBulletin.disabled = true;
      const originalText = btnPrepareAllBulletin.innerHTML;
      btnPrepareAllBulletin.innerHTML = "<span>⏳ Traitement en cours...</span>";
      showToast("Enrichissement, sanctuarisation et traduction en cours...", "info");

      try {
        const resp = await fetch(`/api/bulletin/prepare-all?period=${encodeURIComponent(period)}`, {
          method: "POST"
        });
        const data = await resp.json();
        showToast(`Préparation 1-clic terminée : ${data.fulltext_extracted || 0} texte(s) extrait(s), ${data.translated || 0} traduction(s), ${data.media_sanctuarized || 0} image(s) JPEG.`, "success");
        await loadSdatStarredArticles();
      } catch (e) {
        showToast("Erreur lors de la préparation 1-clic.", "error");
      } finally {
        btnPrepareAllBulletin.disabled = false;
        btnPrepareAllBulletin.innerHTML = originalText;
      }
    });
  }

  // Copier le Sommaire formaté pour WhatsApp / Telegram
  if (btnCopyMessagingSummary) {
    btnCopyMessagingSummary.addEventListener("click", async () => {
      const edition = bulletinEditionSelect ? bulletinEditionSelect.value : "Matinée";
      const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";
      try {
        const resp = await fetch(`/api/bulletin/messaging-summary?edition=${encodeURIComponent(edition)}&period=${encodeURIComponent(period)}`);
        const data = await resp.json();
        if (data.text) {
          await navigator.clipboard.writeText(data.text);
          showToast("📲 Sommaire WhatsApp / Telegram copié dans le presse-papier !", "success");
        } else {
          showToast("Aucun sommaire généré.", "warning");
        }
      } catch (e) {
        showToast("Impossible de copier le sommaire messagerie.", "error");
      }
    });
  }

  // Clôturer & Archiver l'édition
  if (btnArchiveBulletin) {
    btnArchiveBulletin.addEventListener("click", async () => {
      const edition = bulletinEditionSelect ? bulletinEditionSelect.value : "Matinée";
      const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";
      const density = bulletinDensitySelect ? bulletinDensitySelect.value : "complet";
      const chiefNote = bulletinChiefNote ? bulletinChiefNote.value : "";

      const confirmArchive = confirm(`Voulez-vous clôturer et sceller l'édition « ${edition} » ?\nLe fichier Word officiel sera archivé et l'état des articles sera figé.`);
      if (!confirmArchive) return;

      const unstarAfter = confirm("Voulez-vous réinitialiser les étoiles (⭐) des articles clôturés pour préparer la prochaine vacation ?");

      btnArchiveBulletin.disabled = true;
      try {
        const resp = await fetch("/api/bulletin/archive", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            edition: edition,
            period_filter: period,
            density_mode: density,
            chief_note: chiefNote,
            unstar_after: unstarAfter
          })
        });

        if (!resp.ok) {
          const err = await resp.json();
          showToast(err.detail || "Erreur lors de l'archivage.", "error");
          return;
        }

        const res = await resp.json();
        showToast(res.message || "Édition archivée avec succès !", "success");

        // Basculer sur l'onglet Archives
        if (tabBtnBulletinArchives) tabBtnBulletinArchives.click();
      } catch (e) {
        showToast("Erreur réseau lors de l'archivage.", "error");
      } finally {
        btnArchiveBulletin.disabled = false;
      }
    });
  }

  // Chargement des revues archivées
  async function loadSdatArchives() {
    if (!sdatArchivesListContainer) return;
    sdatArchivesListContainer.innerHTML = "<div style='text-align:center; padding:30px; color:#94a3b8;'>Chargement des archives...</div>";

    try {
      const resp = await fetch("/api/bulletin/archives");
      const archives = await resp.json();

      if (!archives || archives.length === 0) {
        sdatArchivesListContainer.innerHTML = `
          <div style="text-align: center; padding: 40px; color: #94a3b8;">
            <p style="font-size: 1.05rem; margin-bottom: 8px;">Aucune revue de presse n'a encore été archivée.</p>
            <p style="font-size: 0.85rem; color: #64748b;">Utilisez le bouton « 📦 Clôturer &amp; Archiver » dans l'atelier pour enregistrer une édition.</p>
          </div>
        `;
        return;
      }

      let rowsHtml = "";
      archives.forEach(arc => {
        const cNote = arc.chief_note ? `<em>« ${escapeHtml(arc.chief_note.slice(0, 50))}${arc.chief_note.length > 50 ? '...' : ''} »</em>` : '<span style="color:#64748b;">—</span>';
        rowsHtml += `
          <tr>
            <td style="font-weight:700; color:#60a5fa;">${escapeHtml(arc.ref_code)}</td>
            <td>${escapeHtml(arc.edition)}</td>
            <td>${escapeHtml(arc.edition_date)}</td>
            <td><span class="badge-quality-ok">${arc.articles_count} dépêche(s)</span></td>
            <td>${cNote}</td>
            <td style="text-align:right; white-space:nowrap;">
              <a href="/api/bulletin/archives/${arc.id}/preview" target="_blank" class="btn-sdat-action btn-preview-html" style="padding:4px 8px; font-size:0.75rem; text-decoration:none; display:inline-flex;">👁️ A4</a>
              <a href="/api/bulletin/archives/${arc.id}/docx" class="btn-sdat-action btn-export-docx" style="padding:4px 8px; font-size:0.75rem; text-decoration:none; display:inline-flex;">📥 Word</a>
              <button type="button" class="btn-sdat-action btn-del-archive" data-id="${arc.id}" style="background:transparent; border:1px solid rgba(255,255,255,0.15); color:#f87171; padding:4px 8px; font-size:0.75rem;">🗑️</button>
            </td>
          </tr>
        `;
      });

      sdatArchivesListContainer.innerHTML = `
        <table class="archives-table">
          <thead>
            <tr>
              <th>Référence SDAT</th>
              <th>Édition</th>
              <th>Date</th>
              <th>Dépêches</th>
              <th>Point Chef de Quart</th>
              <th style="text-align:right;">Actions</th>
            </tr>
          </thead>
          <tbody>
            ${rowsHtml}
          </tbody>
        </table>
      `;

      // Écouteurs suppression d'archive
      sdatArchivesListContainer.querySelectorAll(".btn-del-archive").forEach(btn => {
        btn.addEventListener("click", async () => {
          const arcId = btn.getAttribute("data-id");
          if (!confirm("Voulez-vous supprimer définitivement cette archive de revue de presse ?")) return;
          try {
            const delResp = await fetch(`/api/bulletin/archives/${arcId}`, { method: "DELETE" });
            if (delResp.ok) {
              showToast("Archive supprimée avec succès.", "success");
              await loadSdatArchives();
            } else {
              showToast("Impossible de supprimer l'archive.", "error");
            }
          } catch (e) {
            showToast("Erreur lors de la suppression.", "error");
          }
        });
      });

    } catch (e) {
      sdatArchivesListContainer.innerHTML = "<div style='color:#ef4444; padding:20px;'>Erreur lors du chargement des archives.</div>";
    }
  }

  if (btnRefreshArchivesList) {
    btnRefreshArchivesList.addEventListener("click", loadSdatArchives);
  }

  // Événements globaux d'ouverture et fermeture modale
  if (openBulletinModalBtn) {
    openBulletinModalBtn.addEventListener("click", openSdatBulletinModal);
  }
  const streamBulletinBtn = document.getElementById("streamBulletinBtn");
  if (streamBulletinBtn) {
    streamBulletinBtn.addEventListener("click", openSdatBulletinModal);
  }
  if (closeSdatBulletinModalBtn) {
    closeSdatBulletinModalBtn.addEventListener("click", closeSdatBulletinModal);
  }
  if (closeSdatModalBottomBtn) {
    closeSdatModalBottomBtn.addEventListener("click", closeSdatBulletinModal);
  }
  if (sdatBulletinModal) {
    sdatBulletinModal.addEventListener("click", (e) => {
      if (e.target === sdatBulletinModal) closeSdatBulletinModal();
    });
  }

  if (btnPreviewBulletinHtml) {
    btnPreviewBulletinHtml.addEventListener("click", () => {
      const edition = bulletinEditionSelect ? bulletinEditionSelect.value : "Matinée";
      const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";
      const density = bulletinDensitySelect ? bulletinDensitySelect.value : "complet";
      window.open(`/api/bulletin/preview?edition=${encodeURIComponent(edition)}&period=${encodeURIComponent(period)}&density=${encodeURIComponent(density)}`, "_blank");
    });
  }

  if (btnExportBulletinDocx) {
    btnExportBulletinDocx.addEventListener("click", () => {
      const edition = bulletinEditionSelect ? bulletinEditionSelect.value : "Matinée";
      const period = bulletinPeriodSelect ? bulletinPeriodSelect.value : "all";
      const density = bulletinDensitySelect ? bulletinDensitySelect.value : "complet";
      window.location.href = `/api/bulletin/export/docx?edition=${encodeURIComponent(edition)}&period=${encodeURIComponent(period)}&density=${encodeURIComponent(density)}`;
    });
  }

  // Chantier 4 V3 : Sauvegarde rapide de la vue active depuis la Sidebar
  if (btnSaveCurrentView) {
    btnSaveCurrentView.addEventListener("click", async () => {
      if (modalSaveView) {
        openSaveViewModal();
        return;
      }
      const defaultName = state.search ? `Recherche : ${state.search}` : (state.engine ? `Moteur ${state.engine.toUpperCase()}` : "Vue Opérationnelle");
      const name = prompt("Nom de la nouvelle Vue Opérationnelle à mémoriser dans la barre latérale :", defaultName);
      if (!name || !name.trim()) return;
      const filters = {
        period: state.period,
        engine: state.engine,
        folder_id: state.folderId,
        source_id: state.sourceId,
        tag_id: state.tagId,
        keyword_id: state.keywordId,
        search: state.search,
        unread_only: state.unreadOnly,
        bookmarked_only: state.bookmarkedOnly,
        corroborated_only: state.corroboratedOnly
      };
      try {
        const res = await fetch("/api/saved-views", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: name.trim(),
            icon: "🔖",
            filters_json: JSON.stringify(filters),
            position: (state.savedViews || []).length + 1
          })
        });
        if (res.ok) {
          showToast(`🔖 Vue « ${name.trim()} » ajoutée à la barre latérale !`, "success");
          loadSavedViews();
        }
      } catch (e) {
        showToast("Erreur lors de la création de la vue", "error");
      }
    });
  }

  // Chantier 3 V3 : Cockpit Géopolitique SITREP 24h/48h
  async function openSitrepModal() {
    if (!sitrepModal || !sitrepModalBody) return;
    sitrepModal.style.display = "flex";
    const hours = sitrepHoursSelect ? (parseInt(sitrepHoursSelect.value, 10) || 24) : 24;
    sitrepModalBody.innerHTML = `<div style="padding: 36px; text-align: center; color: #94a3b8;">⏳ Compilation du SITREP Géopolitique (${hours}h) en cours...</div>`;
    try {
      const res = await fetch(`/api/sitrep?hours=${hours}`);
      if (!res.ok) throw new Error("Erreur API SITREP");
      const data = await res.json();
      renderSitrepDashboard(data);
    } catch (e) {
      sitrepModalBody.innerHTML = `<div style="padding: 24px; color: #ef4444;">Erreur lors du chargement du Cockpit SITREP.</div>`;
    }
  }

  function renderSitrepDashboard(data) {
    if (!sitrepModalBody || !data) return;
    const sum = data.summary || {};
    const theaters = data.theaters || [];
    const topEnts = data.top_entities || [];
    const clusters = data.story_clusters || [];
    const alerts = data.priority_alerts || [];

    sitrepModalBody.replaceChildren();

    // 1. Bandeau KPIs exécutifs
    const kpiGrid = document.createElement("div");
    kpiGrid.style.cssText = "display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 18px;";
    const kpis = [
      { label: `Volume (${data.hours}h)`, val: sum.total_period || 0, sub: `${sum.unread_period || 0} non lues`, color: "#3b82f6", icon: "📡" },
      { label: "Événements Corroborés", val: sum.clusters_count || 0, sub: "Recoupés par ≥ 2 médias", color: "#10b981", icon: "🔗" },
      { label: "Alertes Prioritaires", val: sum.priority_alerts_count || 0, sub: "Souveraineté & Mer Rouge", color: "#ef4444", icon: "🚨" },
      { label: "Capteurs Actifs", val: Object.keys(sum.by_engine || {}).length, sub: "Google·Direct·Bing·GDELT·TG·Yahoo", color: "#a855f7", icon: "🌐" }
    ];
    kpis.forEach(k => {
      const card = document.createElement("div");
      card.style.cssText = `background: rgba(15, 23, 42, 0.7); border: 1px solid rgba(148, 163, 184, 0.16); border-left: 4px solid ${k.color}; border-radius: 8px; padding: 12px 14px;`;
      card.innerHTML = `
        <div style="font-size: 0.76rem; color: #94a3b8; font-weight: 600; text-transform: uppercase;">${k.icon} ${k.label}</div>
        <div style="font-size: 1.55rem; font-weight: 800; color: #f8fafc; margin: 4px 0 2px 0;">${k.val}</div>
        <div style="font-size: 0.74rem; color: #64748b;">${k.sub}</div>
      `;
      kpiGrid.appendChild(card);
    });
    sitrepModalBody.appendChild(kpiGrid);

    // 2. Grille principale 2 colonnes : Théâtres d'Opérations + Radar Entités NER
    const midGrid = document.createElement("div");
    midGrid.style.cssText = "display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; margin-bottom: 18px;";

    // Colonne A : Météo des 7 Théâtres Géopolitiques
    const thBox = document.createElement("div");
    thBox.style.cssText = "background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 8px; padding: 14px;";
    thBox.innerHTML = `<div style="font-size: 0.86rem; font-weight: 700; color: #e2e8f0; margin-bottom: 10px;">🌍 Pression Opérationnelle par Théâtre (Cliquer pour filtrer)</div>`;
    const maxTh = Math.max(1, ...theaters.map(t => t.count_24h || 1));
    theaters.forEach(th => {
      const pct = Math.min(100, Math.round(((th.count_24h || 0) / maxTh) * 100));
      const row = document.createElement("div");
      row.style.cssText = "padding: 7px 8px; border-radius: 6px; cursor: pointer; margin-bottom: 6px; background: rgba(30, 41, 59, 0.5); transition: background 0.15s;";
      row.innerHTML = `
        <div style="display: flex; justify-content: space-between; font-size: 0.82rem; font-weight: 600; color: #f1f5f9; margin-bottom: 4px;">
          <span>${escapeHtml(th.name)}</span>
          <span style="color: #93c5fd;"><strong>${th.count_24h || 0}</strong> (24h) &bull; <small style="color:#64748b;">${th.articles_count || 0} tot.</small></span>
        </div>
        <div style="height: 5px; background: #1e293b; border-radius: 3px; overflow: hidden;">
          <div style="width: ${pct}%; height: 100%; background: linear-gradient(90deg, #3b82f6, #14b8a6);"></div>
        </div>
      `;
      row.addEventListener("click", () => {
        sitrepModal.style.display = "none";
        resetNavActiveStates();
        state.folderId = th.id;
        if (currentFeedTitle) currentFeedTitle.textContent = th.name;
        loadArticles(true);
      });
      thBox.appendChild(row);
    });
    midGrid.appendChild(thBox);

    // Colonne B : Radar des Entités Dominantes (NER FlashText)
    const entBox = document.createElement("div");
    entBox.style.cssText = "background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 8px; padding: 14px;";
    entBox.innerHTML = `<div style="font-size: 0.86rem; font-weight: 700; color: #e2e8f0; margin-bottom: 10px;">🎯 Radar des Acteurs, Ports &amp; Forces Détectés (Cliquer pour filtrer)</div>`;
    const chipsWrap = document.createElement("div");
    chipsWrap.style.cssText = "display: flex; flex-wrap: wrap; gap: 7px;";
    topEnts.forEach(ent => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.style.cssText = `background: ${ent.color || "#3b82f6"}22; border: 1px solid ${ent.color || "#3b82f6"}88; color: #f8fafc; border-radius: 999px; padding: 5px 11px; font-size: 0.78rem; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 6px;`;
      btn.innerHTML = `<span>⚡ ${escapeHtml(ent.name)}</span><span style="background:${escapeHtml(ent.color || "#3b82f6")}; color:#fff; border-radius:999px; padding:1px 6px; font-size:0.7rem;">${escapeHtml(ent.count)}</span>`;
      btn.addEventListener("click", () => {
        sitrepModal.style.display = "none";
        const qTerm = ent.name.includes("/") ? ent.name.split("/")[0].trim() : ent.name;
        state.search = `"${qTerm}"`;
        if (searchInput) searchInput.value = state.search;
        if (clearSearchBtn) clearSearchBtn.style.display = "block";
        loadArticles(true);
      });
      chipsWrap.appendChild(btn);
    });
    entBox.appendChild(chipsWrap);
    midGrid.appendChild(entBox);
    sitrepModalBody.appendChild(midGrid);

    // 3. Sujets Majeurs Corroborés (Story Clusters >= 2 sources)
    const clBox = document.createElement("div");
    clBox.style.cssText = "background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(148, 163, 184, 0.16); border-radius: 8px; padding: 14px; margin-bottom: 16px;";
    clBox.innerHTML = `<div style="font-size: 0.86rem; font-weight: 700; color: #10b981; margin-bottom: 10px;">🔗 Événements Majeurs Corroborés (Recoupement Multi-Agences — Cliquer pour déplier)</div>`;
    if (clusters.length === 0) {
      clBox.innerHTML += `<div style="color: #64748b; font-size: 0.82rem;">Aucun cluster multi-sources sur cette fenêtre.</div>`;
    } else {
      clusters.forEach((c) => {
        const clusterCard = document.createElement("div");
        clusterCard.className = "sitrep-cluster-card";

        const header = document.createElement("div");
        header.className = "sitrep-cluster-header";
        header.innerHTML = `
          <div style="flex: 1; min-width: 0;">
            <div style="font-size: 0.86rem; font-weight: 700; color: #f8fafc; line-height: 1.35;">${escapeHtml(c.title)}</div>
            <div style="font-size: 0.75rem; color: #94a3b8; margin-top: 4px;">
              📡 <strong>${c.sources_count} sources :</strong> ${escapeHtml((c.sources || []).join(" · "))} &bull; 🕒 ${escapeHtml(c.published_relative || "")}
            </div>
          </div>
          <div style="display: flex; align-items: center; gap: 8px; flex-shrink: 0;">
            <span style="background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4); border-radius: 999px; padding: 3px 10px; font-size: 0.75rem; font-weight: 700; white-space: nowrap;">🔗 ${c.sources_count} médias</span>
            <span class="sitrep-cluster-chevron" style="color: #64748b; font-size: 0.8rem; transition: transform 0.2s ease;">▼</span>
          </div>
        `;

        const body = document.createElement("div");
        body.className = "sitrep-cluster-body";
        body.style.display = "none"; // initialement replié

        const arts = c.articles || [];
        if (arts.length === 0) {
          body.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: center; padding: 6px 8px;">
              <span style="font-size: 0.78rem; color: #94a3b8; font-style: italic;">Consulter l'article leader du sujet :</span>
              <button type="button" class="btn-corrob-action btn-corrob-read" style="padding: 4px 10px;">📖 Ouvrir dans le volet</button>
            </div>
          `;
          const openBtn = body.querySelector(".btn-corrob-read");
          if (openBtn) {
            openBtn.addEventListener("click", () => {
              sitrepModal.style.display = "none";
              openReaderPane(c.lead_id, { scrollToCorrob: true });
            });
          }
        } else {
          arts.forEach(mArt => {
            const row = document.createElement("div");
            row.style.cssText = "display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 6px 10px; background: rgba(30, 41, 59, 0.7); border-radius: 5px; border: 1px solid rgba(255,255,255,0.06);";
            const mCleanUrl = getCleanArticleUrl(mArt.url);

            row.innerHTML = `
              <div style="flex: 1; min-width: 0;">
                <div style="font-size: 0.74rem; font-weight: 700; color: #60a5fa; margin-bottom: 2px;">
                  📰 ${escapeHtml(mArt.source_name || "Presse")} 
                  <span style="font-weight: 400; color: #64748b; margin-left: 6px;">🕒 ${escapeHtml(mArt.published_relative || "")}</span>
                </div>
                <div style="font-size: 0.81rem; font-weight: 600; color: #f1f5f9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(mArt.title)}">
                  ${escapeHtml(mArt.title)}
                </div>
              </div>
              <div style="display: flex; gap: 6px; flex-shrink: 0;">
                <button type="button" class="btn-corrob-action btn-corrob-read" title="Lire cette dépêche dans le lecteur">
                  📖 Volet
                </button>
                <a href="${escapeHtml(mCleanUrl)}" target="_blank" rel="noopener noreferrer" class="btn-corrob-action btn-corrob-ext" title="Ouvrir sur le site officiel">
                  ↗ Lien
                </a>
              </div>
            `;

            const readBtn = row.querySelector(".btn-corrob-read");
            if (readBtn) {
              readBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                sitrepModal.style.display = "none";
                openReaderPane(mArt.id, { scrollToCorrob: true });
              });
            }

            body.appendChild(row);
          });
        }

        // Action au clic sur l'en-tête : basculer l'accordéon
        header.addEventListener("click", () => {
          const isCollapsed = body.style.display === "none";
          body.style.display = isCollapsed ? "flex" : "none";
          const chev = header.querySelector(".sitrep-cluster-chevron");
          if (chev) {
            chev.textContent = isCollapsed ? "▲" : "▼";
            chev.style.color = isCollapsed ? "#34d399" : "#64748b";
          }
        });

        clusterCard.appendChild(header);
        clusterCard.appendChild(body);
        clBox.appendChild(clusterCard);
      });
    }
    sitrepModalBody.appendChild(clBox);

    // 4. Dernières Alertes #Prioritaire & #Sécurité Maritime
    const alBox = document.createElement("div");
    alBox.style.cssText = "background: rgba(15, 23, 42, 0.55); border: 1px solid rgba(239, 68, 68, 0.28); border-radius: 8px; padding: 14px;";
    alBox.innerHTML = `<div style="font-size: 0.86rem; font-weight: 700; color: #f87171; margin-bottom: 10px;">🚨 Dernières Dépêches Qualifiées (#Prioritaire &amp; #Sécurité Maritime)</div>`;
    alerts.slice(0, 8).forEach(al => {
      const row = document.createElement("div");
      row.style.cssText = "padding: 7px 10px; border-bottom: 1px solid rgba(148, 163, 184, 0.1); cursor: pointer; display: flex; justify-content: space-between; align-items: center; gap: 10px; font-size: 0.82rem;";
      row.innerHTML = `
        <div style="color: #f1f5f9;">
          <span style="background:${escapeHtml(al.tag_color || '#ef4444')}; color:#fff; border-radius:4px; padding:1px 6px; font-size:0.7rem; font-weight:700; margin-right:6px;">#${escapeHtml(al.tag_name)}</span>
          <strong>${escapeHtml(al.title_fr || al.title)}</strong>
          <span style="color:#94a3b8; font-size:0.75rem;"> — ${escapeHtml(al.source_name || 'OSINT')}</span>
        </div>
        <span style="color:#64748b; font-size:0.74rem; white-space:nowrap;">${escapeHtml(al.published_relative || "")}</span>
      `;
      row.addEventListener("click", () => {
        sitrepModal.style.display = "none";
        openReaderPane(al.id);
      });
      alBox.appendChild(row);
    });
    sitrepModalBody.appendChild(alBox);
  }

  if (openSitrepModalBtn) {
    openSitrepModalBtn.addEventListener("click", openSitrepModal);
  }
  if (closeSitrepModalBtn) {
    closeSitrepModalBtn.addEventListener("click", () => {
      if (sitrepModal) sitrepModal.style.display = "none";
    });
  }
  if (sitrepHoursSelect) {
    sitrepHoursSelect.addEventListener("change", openSitrepModal);
  }
  if (sitrepModal) {
    sitrepModal.addEventListener("click", (e) => {
      if (e.target === sitrepModal) sitrepModal.style.display = "none";
    });
  }

  // Chantier 5 V3 : Surveillance Temps Réel des Alertes #Prioritaire sur le Poste de Quart
  async function checkPriorityAlertNotifications(isInitial = false) {
    try {
      const res = await fetch("/api/articles?tag_id=1&period=24h&limit=1");
      if (!res.ok) return;
      const data = await res.json();
      const topAlert = (data.items || [])[0];
      if (!topAlert) return;
      if (isInitial || state.lastPriorityAlertId === null) {
        state.lastPriorityAlertId = topAlert.id;
        return;
      }
      if (topAlert.id > state.lastPriorityAlertId) {
        state.lastPriorityAlertId = topAlert.id;
        const alertTitle = topAlert.title_fr || topAlert.title;
        showToast(`🚨 ALERTE PRIORITAIRE SDAT : ${alertTitle}`, "error");
        if ("Notification" in window && Notification.permission === "granted") {
          const n = new Notification("🚨 Alerte Prioritaire SDAT — OpenVeille", {
            body: `${topAlert.source_name || "OSINT"} : ${alertTitle}`
          });
          n.onclick = () => {
            window.focus();
            openReaderPane(topAlert.id);
          };
        }
      }
    } catch (e) {}
  }

  // Initialisation au chargement de page (F5) : affichage immédiat + synchro d'arrière-plan
  loadKeywords();
  loadSources();
  loadFolders();
  loadTags();
  loadRules();
  loadSavedViews();
  loadArticles();
  loadStats();
  checkPriorityAlertNotifications(true);
  setInterval(() => checkPriorityAlertNotifications(false), 60000);
  triggerBackgroundSync();
});

