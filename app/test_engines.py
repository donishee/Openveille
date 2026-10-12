import urllib.parse
import re
from datetime import datetime, timezone
import httpx
import feedparser
from bs4 import BeautifulSoup

headers_browser = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7'
}

class YahooEntry:
    def __init__(self, title, link, summary, source_name, image_url=None, published_str=None):
        self.title = title
        self.link = link
        self.summary = summary
        self.news_source = source_name
        self.news_image = image_url
        self.published = published_str or datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
        self._openveille_engine = "yahoo"

def get_bing_news(term: str):
    encoded = urllib.parse.quote(term)
    urls = [
        f'https://www.bing.com/news/search?q={encoded}&format=rss&setmkt=fr-FR&setlang=fr',
        f'https://www.bing.com/news/search?q={encoded}&format=rss&setmkt=en-US&setlang=en',
        f'https://www.bing.com/news/search?q={encoded}&format=rss'
    ]
    entries = []
    seen = set()
    with httpx.Client(headers=headers_browser, follow_redirects=True, timeout=8.0, verify=False) as client:
        for u in urls:
            try:
                r = client.get(u)
                if r.status_code == 200:
                    feed = feedparser.parse(r.text)
                    for e in feed.entries:
                        link = e.get('link')
                        if link and link not in seen:
                            seen.add(link)
                            setattr(e, '_openveille_engine', 'bing')
                            entries.append(e)
            except Exception as exc:
                print('Bing err:', exc)
    return entries

def get_yahoo_news(term: str):
    encoded = urllib.parse.quote(term)
    urls = [
        f'https://fr.news.search.yahoo.com/search?p={encoded}',
        f'https://uk.news.search.yahoo.com/search?p={encoded}',
        f'https://ca.news.search.yahoo.com/search?p={encoded}'
    ]
    entries = []
    seen = set()
    with httpx.Client(headers=headers_browser, follow_redirects=True, timeout=8.0, verify=False) as client:
        for u in urls:
            try:
                r = client.get(u)
                if r.status_code == 200:
                    soup = BeautifulSoup(r.text, 'html.parser')
                    for c in soup.select('li.ov-a, div.NewsArticle, .dd.NewsArticle, #web div.dd'):
                        title_el = c.find('h4') or c.find('h3') or c.find('a', class_='thmb')
                        link_el = c.find('a', href=True)
                        if not title_el or not link_el:
                            continue
                        title = title_el.get_text(strip=True)
                        href = link_el['href']
                        if '/RU=' in href:
                            m = re.search(r'/RU=([^/]+)/', href)
                            if m:
                                href = urllib.parse.unquote(m.group(1))
                        if href in seen:
                            continue
                        seen.add(href)
                        source_el = c.select_one('span.s-source, span.source, .cite')
                        src = source_el.get_text(strip=True) if source_el else 'Presse'
                        summary_el = c.select_one('p.s-desc, p.desc, div.compText')
                        desc = summary_el.get_text(strip=True) if summary_el else ''
                        img_el = c.find('img')
                        img_url = img_el.get('src') or img_el.get('data-src') if img_el else None
                        time_el = c.select_one('span.s-time, span.time')
                        tm = time_el.get_text(strip=True) if time_el else ''
                        entries.append(YahooEntry(title, href, desc, src, img_url, tm))
            except Exception as exc:
                print('Yahoo err:', exc)
    return entries

bing_res = get_bing_news('Djibouti')
yahoo_res = get_yahoo_news('Djibouti')
print(f'Collected: Bing = {len(bing_res)}, Yahoo = {len(yahoo_res)}')
