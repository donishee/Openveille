import os
import sqlite3
import re
from pathlib import Path

FRENCH_ACCENTS = re.compile(r'[éèêëàâîïôùûçœæÉÈÊËÀÂÎÏÔÙÛÇ]')
FRENCH_ELISIONS = re.compile(r"\b[cjdlsmnqu]['’][a-zA-Z\u00C0-\u017F]", re.I)

FR_WORDS = {'le','la','les','un','une','des','du','dans','pour','avec','sur','par','est','sont',
            'cette','ces','qui','que','quoi','dont','où','mais','ou','et','donc','au','aux','sa',
            'son','ses','leur','leurs','nous','vous','ils','elles','ont','fait','faire','après',
            'avant','entre','selon','vers','contre','sans','sous','plus','très','nombreux','pays',
            'ministre','président','gouvernement','armée','sécurité','décision','dépêche','accord'}

EN_WORDS = {'the','and','is','are','was','were','has','have','had','with','from','this','that',
            'they','their','for','in','at','on','to','of','by','after','about','said','says',
            'trade','businesses','forces','military','security','president','minister','attack'}

ES_WORDS = {'el','los','las','del','por','para','con','sobre','se','su','sus','pero','sumó',
            'rechazo','embajada','gobierno','nuevo','nueva'}

def detect_lang(text, source_name=''):
    if not text: return 'fr'
    src = (source_name or '').lower()
    if any(k in src for k in ['djiboutienne', 'nation djibouti', 'france 24', 'rfi', 'lemonde', 'lefigaro', 'jeune afrique', 'gabon media', 'saba net sanaa (fr)']):
        return 'fr'
    t = text.strip()
    if re.search(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]', t): return 'ar'
    if re.search(r'[\u1200-\u137F]', t): return 'am'
    if re.search(r'[\u0400-\u04FF]', t): return 'ru'
    if re.search(r'[\u4e00-\u9fff]', t): return 'zh'
    if re.search(r'\b(iyo|kuwaas|waxaa|sida|madaxweynaha|ciidamada|ayaa|somalia|soomaaliya|dagaal)\b', t, re.I): return 'so'
    
    words = set(re.findall(r'\b[a-zA-Z\u00C0-\u017F]{2,}\b', t.lower()))
    fr_score = len(FRENCH_ACCENTS.findall(t)) * 3 + len(FRENCH_ELISIONS.findall(t)) * 3 + len(words.intersection(FR_WORDS))
    en_score = len(words.intersection(EN_WORDS)) * 2
    es_score = len(words.intersection(ES_WORDS)) * 2 + (3 if re.search(r'[ñ¿¡]', t) else 0)
    
    scores = {'fr': fr_score, 'en': en_score, 'es': es_score}
    best = max(scores, key=scores.get)
    if scores[best] == 0: return 'fr'
    return best

def main():
    db_path = os.environ.get("DATABASE_PATH") or str(Path(__file__).resolve().parent.parent / "data" / "veille.db")
    conn = sqlite3.connect(db_path, timeout=30.0)
    cur = conn.cursor()
    cur.execute('SELECT id, title, summary, source_name, title_fr, translation_status FROM articles')
    rows = cur.fetchall()
    print(f'Total articles in db: {len(rows)}')
    
    fr_count = 0
    foreign_count = 0
    
    for row in rows:
        art_id, title, summary, src_name, title_fr, status = row
        sample = f"{title or ''} {(summary or '')[:300]}"
        lang = detect_lang(sample, src_name)
        
        if lang == 'fr':
            fr_count += 1
            # Sanctuariser en français natif : pas de modification du texte original
            cur.execute('''
                UPDATE articles 
                SET translation_status = 'french_native',
                    title_fr = title,
                    content_fr = COALESCE(content_clean, summary, '')
                WHERE id = ?
            ''', (art_id,))
        else:
            foreign_count += 1
            # Si c'était faussement marqué french_native
            if status == 'french_native':
                cur.execute('''
                    UPDATE articles 
                    SET translation_status = NULL,
                        title_fr = NULL,
                        content_fr = NULL
                    WHERE id = ?
                ''', (art_id,))
    
    conn.commit()
    conn.close()
    print(f'Done! French native: {fr_count}, Foreign: {foreign_count}')

if __name__ == '__main__':
    main()
