import { Fragment } from "react";
import { useDeskStore } from "../../stores/useDeskStore";

export interface CitedTextProps {
  text: string;
  onSelectArticle?: (articleId: number) => void;
  className?: string;
}

/**
 * Rendu React pur (zéro dangerouslySetInnerHTML) convertissant les références [#123]
 * en pilules cliquables Blueprint ouvrant la dépêche cible dans le Desk.
 */
export function CitedText({ text, onSelectArticle, className }: CitedTextProps) {
  const parts = (text ?? "").split(/(\[#\d+\])/g);

  const handleSelect = (articleId: number) => {
    if (onSelectArticle) {
      onSelectArticle(articleId);
      return;
    }
    const store = useDeskStore.getState();
    store.setActiveSection("desk");
    store.selectArticle(articleId);
  };

  const content = parts.map((part, idx) => {
    const match = part.match(/^\[#(\d+)\]$/);
    if (match) {
      const articleId = Number(match[1]);
      return (
        <button
          key={`${idx}-${articleId}`}
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            handleSelect(articleId);
          }}
          title={`Ouvrir la dépêche #${articleId}`}
          aria-label={`Ouvrir la dépêche #${articleId}`}
          className="mx-0.5 inline-flex items-center rounded-[3px] border border-[#4c90f0]/45 bg-[#4c90f0]/15 px-1.5 py-0.5 font-mono ov-tabular text-[11px] font-semibold text-[#8abbff] hover:border-[#4c90f0] hover:bg-[#4c90f0]/30 hover:text-white transition-colors align-baseline cursor-pointer"
        >
          #{articleId}
        </button>
      );
    }
    return <Fragment key={idx}>{part}</Fragment>;
  });

  if (className) {
    return <span className={className}>{content}</span>;
  }

  return <>{content}</>;
}
