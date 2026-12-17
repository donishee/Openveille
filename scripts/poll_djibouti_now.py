import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.collector import poll_direct_source

async def main():
    print("Synchronisation des sources de Djibouti...")
    for s_id in [46, 47, 2]:
        try:
            cnt, err = await poll_direct_source(s_id)
            print(f"Source ID {s_id} -> +{cnt} article(s), statut: {err or 'OK'}")
        except Exception as e:
            print(f"Erreur pour source {s_id}: {e}")

if __name__ == '__main__':
    asyncio.run(main())
