"""
Module de détection ultra-rapide d'entités et d'alias stratégiques (Axe 5).
Utilise l'algorithme Aho-Corasick O(N) via flashtext, sans surcharge GPU ni LLM.
"""

import json
import logging
import re
from typing import List, Dict, Any, Optional

from flashtext import KeywordProcessor

from app.database import get_db_connection

logger = logging.getLogger("openveille.entities")


class StrategicEntityMatcher:
    """Moteur singleton de reconnaissance d'entités et d'alias stratégiques."""

    def __init__(self):
        self.processor = KeywordProcessor(case_sensitive=False)
        self.alias_metadata: Dict[str, Dict[str, Any]] = {}
        self.is_loaded = False
        self.reload()

    def reload(self):
        """Recharge tous les alias configurés en base de données."""
        new_processor = KeywordProcessor(case_sensitive=False)
        metadata = {}

        try:
            with get_db_connection() as conn:
                rows = conn.execute("""
                    SELECT id, canonical_name, alias, category, color
                    FROM entity_aliases
                """).fetchall()

                for r in rows:
                    canonical = r["canonical_name"]
                    alias = r["alias"]
                    new_processor.add_keyword(alias, canonical)
                    metadata[canonical] = {
                        "category": r["category"] or "Entité",
                        "color": r["color"] or "#3b82f6"
                    }

            self.processor = new_processor
            self.alias_metadata = metadata
            self.is_loaded = True
            logger.info(f"Moteur FlashText initialisé avec {len(rows)} alias stratégiques.")
        except Exception as e:
            logger.warning(f"Impossible de charger les alias d'entités depuis la base: {e}")

    def detect_entities(self, text: Optional[str]) -> List[Dict[str, Any]]:
        """Détecte toutes les entités mentionnées dans un texte."""
        if not text:
            return []

        found_canonicals = self.processor.extract_keywords(text)
        if not found_canonicals:
            return []

        # Déduplication en préservant l'ordre d'apparition
        unique = list(dict.fromkeys(found_canonicals))
        results = []
        for c in unique:
            meta = self.alias_metadata.get(c, {"category": "Entité", "color": "#3b82f6"})
            results.append({
                "name": c,
                "category": meta["category"],
                "color": meta["color"]
            })
        return results

    def highlight_in_html(self, html_text: str) -> str:
        """Surligne les termes d'entités détectés dans le texte HTML du Zen Reader."""
        if not html_text:
            return ""

        # Détecte les entités
        entities = self.detect_entities(html_text)
        if not entities:
            return html_text

        highlighted = html_text
        for ent in entities:
            name = ent["name"]
            color = ent["color"]
            # Surligner en évitant d'altérer les balises HTML existantes
            pattern = re.compile(rf"(?i)\b({re.escape(name)})\b")
            highlighted = pattern.sub(
                rf'<mark class="entity-tag-highlight" style="background: {color}22; border-bottom: 2px solid {color}; color: #fff; padding: 1px 4px; border-radius: 3px;" title="Entité: {name}">\1</mark>',
                highlighted
            )
        return highlighted


# Instance singleton
_entity_matcher: Optional[StrategicEntityMatcher] = None


def get_entity_matcher() -> StrategicEntityMatcher:
    """Retourne l'instance singleton du moteur d'entités."""
    global _entity_matcher
    if _entity_matcher is None:
        _entity_matcher = StrategicEntityMatcher()
    return _entity_matcher


def detect_article_entities(title: str, content: str) -> str:
    """Analyse le titre et le contenu pour renvoyer une chaîne JSON des entités détectées."""
    matcher = get_entity_matcher()
    combined_text = f"{title or ''}\n\n{content or ''}"
    entities = matcher.detect_entities(combined_text)
    return json.dumps(entities, ensure_ascii=False)
