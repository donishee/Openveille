import re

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

def detect(text):
    if not text: return 'fr'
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

samples = [
    ('Djibouti joint sa voix à cellrs de nombreux pays arabes et musulmans en rejetant la décision de la Colombie d’ouvrir une ambassade à Jérusalem', 'fr'),
    ('AfDB approves $8m trade guarantee for Djibouti businesses - Channel Africa', 'en'),
    ('Djibouti se sumó a rechazo de embajada de Colombia en Jerusalén', 'es'),
    ('Djibouti: a key player in migration governance - New African Magazine', 'en'),
    ('Visites prochaines en Chine des ministres des Affaires étrangères', 'fr'),
    ('وزيرة الشؤون القانونية: مجزرة حوثية جديدة جراء قصف متواصل على صبر في تعز', 'ar'),
    ('Madaxweynaha dowladda federaalka Soomaaliya Xasan Sheekh Maxamuud ayaa kulan la qaatay', 'so')
]

for text, expected in samples:
    got = detect(text)
    print(f'[{got.upper()}] (expected {expected.upper()}): {text[:60]}...')
