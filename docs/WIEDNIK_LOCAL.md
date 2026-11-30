# Lokalne uruchomienie Wiednika PL

Wszystkie polecenia wykonuj z głównego katalogu `home-rag-public`.
Użyj lokalnego kontekstu Dockera i [konfiguracji Compose](../deploy/wiednik/compose.yaml).
Runtime z `runtime/wiednik/` uruchamia HTTP oraz retrieval E5
w jednym kontenerze z `--native-retrieval`. Port jest publikowany tylko
na `127.0.0.1:8766`. Zapytanie przez UI wysyła pytanie i wybrane fragmenty
do OpenAI, również przy dostępie z loopbacku.

## Dostawa wejść

Przygotuj każdy element osobno po zatwierdzeniu; ścieżki poniżej są względne
wobec katalogu publicznego repozytorium:

| Wejście | Ścieżka na hoście | Tryb w kontenerze |
| --- | --- | --- |
| Indeks i raport | `.wiednik-local/inputs/index/{embeddings.jsonl,embedding_report.json}` | RO, ścieżka indeksu z profilu ETO |
| E5 | `.wiednik-local/inputs/e5/` z `model_manifest.json` i pełnym snapshotem | RO, domyślna ścieżka E5 |
| Stan | `.wiednik-local/state/`, dostępny do zapisu dla operatora | RW, `/work/data/state` |
| Sekret | Absolutna ścieżka poza repozytorium, z `WIEDNIK_KEY_FILE` | RO, `/run/wiednik/openai.env` |

Kod, UI i profil też są montowane tylko do odczytu. Stan przechowuje m.in.
SQLite, logi, pytania i zapisy żądań. Katalog `.wiednik-local/` jest
wykluczony z Gita i kontekstu budowy obrazu. Sekret ma być zwykłym plikiem
bez dowiązań, w trybie `0600`, należącym do UID procesu widocznego w kontenerze.
Klient oczekuje jednego wiersza `OPENAI_API_KEY=…`. Operator dostarcza plik
osobno, poza paczką z danymi i obrazem.

Dostawca przygotowuje paczkę danych z listą SHA256 i informacją o pochodzeniu.
Indeks i raport dostarczaj jako parę z [atrybucją ETO](ETO_ATTRIBUTION.md).
Indeks zawiera tekst fragmentów raportu. W paczce E5 zachowaj układ
wskazany przez `snapshot_relative_path` i wszystkie cele względnych
dowiązań w obrębie cache'u. Po rozpakowaniu porównaj hashe przed użyciem.
Obraz CPU dostarcz osobno. W potwierdzeniu dostawy zapisz platformę
i Image ID, a dla obrazu z rejestru także pełny `RepoDigest`. Przy pliku
z `docker save` zapisz SHA256 archiwum i sprawdź go przed `docker load`.
Compose korzysta z lokalnego obrazu z `pull_policy: never`. Przepis odniesienia to
[Dockerfile embeddingów](../docker/embedding/Dockerfile): Python 3.11,
Torch 2.9.1 CPU, sentence-transformers 5.2.0 i transformers 4.57.6.
Katalog sąsiedniego repozytorium nie jest potrzebny po dostarczeniu artefaktów.

### Lokalnie sprawdzone tożsamości

| Element | SHA256 lub rewizja |
| --- | --- |
| `embeddings.jsonl` | `c3cbcf9c39aa11a7b1af783d5dea12dbf52b6d9ac963bf5b6f056064ab2d84c7` |
| `embedding_report.json` | `cbbd6f204347edff636be3d16445d27ecf7cb70f03e4cc5d83693185c89bb994` |
| E5 `model_manifest.json` | `c144276660b425e356e9e2eadc2a9c929f989a53c087bb21127f11fe63fb704a` |
| `intfloat/multilingual-e5-small` | `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| Zawartość snapshotu E5 | `d24c9c24080f70bf16f7730d22e2fadd14db27fcd5beacd2106c94240955e07d` |

Hash snapshotu obejmuje kompaktowy JSON UTF-8 listy
`[ścieżka POSIX względem snapshotu, bajty, SHA256 zawartości]`, posortowanej
po ścieżce, z separatorami `(',', ':')` i bez końcowego znaku nowej linii.
Sprawdzono 10 plików za dowiązaniami, wszystkie w obrębie cache'u.
Raport wskazuje 769 znormalizowanych wektorów 384D, zgodny SHA256 pliku
`chunks.jsonl` i rewizję E5. Wszystkie rekordy indeksu wskazują hash
polskiego PDF-u przypięty w profilu.

## Kontrola i start po dostawie

Przed startem porównaj hashe i sprawdź spójność indeksu bez uruchamiania
serwera, modelu ani klienta OpenAI:

```bash
PYTHONPATH=runtime/wiednik/scripts python3 -B - <<'PY'
import json
from pathlib import Path
from embed_chunks import cached_model
from search_chunks import load_index

profile_path = Path('runtime/wiednik/config/demo/wiednik_pl/eca_2023_28.json')
profile = json.loads(profile_path.read_bytes())
inputs = Path('.wiednik-local/inputs')
_, model = cached_model(inputs/'e5')
records, _, report = load_index(
    inputs/'index/embeddings.jsonl', inputs/'index/embedding_report.json', model)
assert model['revision'] == '614241f622f53c4eeff9890bdc4f31cfecc418b3'
assert report['output_sha256'] == profile['index_sha256']
assert len(records) == 769
assert all(row['chunk'].get('source_id') == profile['document_id']
           and row['chunk'].get('source_sha256') == profile['source_sha256']
           for row in records)
print('Indeks, raport i rewizja E5 zgodne')
PY
```

### Obraz i parametry kontenera

Ustaw `WIEDNIK_PLATFORM` według potwierdzenia dostawy. Jako `WIEDNIK_IMAGE`
podaj pełny `RepoDigest` w formie `nazwa@sha256:…` albo pełny lokalny Image ID
`sha256:…`, jeżeli po `docker load` obraz nie ma `RepoDigest`. Image ID
jest hashem konfiguracji obrazu, a digest rejestru identyfikuje jego
manifest. W wariancie lokalnym przekaż sam Image ID, bez dopisywania
nazwy repozytorium. Przed startem porównaj Image ID i platformę z
potwierdzeniem. W wariancie rejestrowym sprawdź również, czy wybrana
referencja znajduje się w `RepoDigests`. Sama walidacja Compose
nie sprawdza tożsamości obrazu.

```bash
docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}} {{json .RepoDigests}}' "$WIEDNIK_IMAGE"
```

Utwórz `.wiednik-local/state/` z dostępem do zapisu dla operatora,
jeżeli katalog jeszcze nie istnieje. Przygotuj parametry:

```bash
export WIEDNIK_KEY_FILE="$HOME/.config/wiednik/openai.env"
export WIEDNIK_UID="$(id -u)" WIEDNIK_GID="$(id -g)"
export WIEDNIK_SOURCE_COMMIT="$(python3 -B -c 'import json; print(json.load(open("imports/wiednik-pl.json"))["source_commit"])')"

docker compose --env-file /dev/null --project-directory . -f deploy/wiednik/compose.yaml config --quiet
```

### Kontrola uprawnień w kontenerze

Użyj zweryfikowanego obrazu i tego samego UID/GID co w Compose. Ścieżka
sekretu na hoście ma być absolutna, poza repozytorium oraz wskazywać zwykły
plik bez dowiązań. Poniższe polecenie montuje sekret tylko do odczytu,
sprawdza metadane bez otwierania pliku i usuwa własny plik próbny ze
stanu. Kontener nie ma sieci i uruchamia jedynie kod kontroli.

```bash
docker run -i --rm --pull=never --network none --read-only --tmpfs /tmp \
  --platform "$WIEDNIK_PLATFORM" --user "$WIEDNIK_UID:$WIEDNIK_GID" \
  --mount "type=bind,src=$PWD/.wiednik-local/state,dst=/work/data/state" \
  --mount "type=bind,src=$WIEDNIK_KEY_FILE,dst=/run/wiednik/openai.env,readonly" \
  --entrypoint python "$WIEDNIK_IMAGE" -B - <<'PY'
import os
from pathlib import Path
import stat
import tempfile

info = Path('/run/wiednik/openai.env').lstat()
if not (stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
        and info.st_uid == os.getuid() and info.st_size <= 4096):
    raise SystemExit('Metadane sekretu nie spełniają wymagań runtime’u')

with tempfile.NamedTemporaryFile(dir='/work/data/state', prefix='.write-probe-') as probe:
    probe.write(b'write probe\n')
    probe.flush()
    os.fsync(probe.fileno())
print('Metadane sekretu i zapis stanu: OK')
PY
```

### Retrieval offline i start HTTP

Przed startem można sprawdzić rzeczywiste wczytanie E5 jednym wyszukiwaniem
offline. Użyj dostarczonego obrazu i danych. Ten przebieg nie montuje sekretu
i nie uruchamia HTTP:

```bash
docker run --rm --pull=never --network none --read-only --tmpfs /tmp \
  --platform "$WIEDNIK_PLATFORM" --user "$WIEDNIK_UID:$WIEDNIK_GID" \
  --cpus 2 --memory 2g --memory-swap 2g --pids-limit 256 \
  -e HOME=/tmp --workdir /work \
  --mount "type=bind,src=$PWD/runtime/wiednik/scripts,dst=/work/scripts,readonly" \
  --mount "type=bind,src=$PWD/.wiednik-local/inputs/index,dst=/work/index,readonly" \
  --mount "type=bind,src=$PWD/.wiednik-local/inputs/e5,dst=/work/e5,readonly" \
  --entrypoint python "$WIEDNIK_IMAGE" -B scripts/search_chunks.py \
  index/embeddings.jsonl --model-dir e5 --query 'Konkurencja w zamówieniach' \
  --top-k 1 --output /tmp/search.json
```

Po przejściu kontroli i odrębnym zatwierdzeniu uruchom:

```bash
docker compose --env-file /dev/null --project-directory . -f deploy/wiednik/compose.yaml up --no-build --pull never
```

Po zatwierdzonym starcie sprawdź `GET /health` i `GET /version` pod
`http://127.0.0.1:8766`. Porównaj rewizję i hash indeksu z manifestem
oraz profilem. `/health` potwierdza lokalny start po kontroli sumy indeksu,
obecności raportu i formatu sekretu. Dostępność OpenAI i wczytanie wag E5
są poza zakresem tego endpointu. Kontrole offline i te GET-y nie wymagają płatnego żądania.

### Wynik lokalnego smoke testu z 30 listopada 2026 r.

Przebieg rozpoczął się o 23:17:21 CET. Z rzeczywistym OpenAI API
zaliczono 3/3 pytań, każde wysłane raz. Wszystkie zwróciły HTTP 200,
a w logach żądań i etapów przetwarzania nie odnotowano błędów.

| Przypadek | Wynik | Czas od strony klienta | Czas OpenAI |
| --- | --- | ---: | ---: |
| CHG01 | 23,5% → 41,8%, wzrost o 18,3 p.p. (s. 21, pkt 36) | 17,958 s | 3,508 s |
| GEO01 | Finlandia, Malta i Szwecja (s. 22, pkt 37) | 10,290 s | 1,516 s |
| MISS01 | Odmowa podania wartości za 2025 r. z powodu braku podstaw w źródłach | 13,030 s | 4,412 s |

Dla CHG01 i GEO01 sprawdzono tytuł raportu ETO 28/2023, numer strony PDF
i dosłowną zgodność cytatu z tekstem na tej stronie w indeksie.
Zbiorczy raport jest dostępny lokalnie w ignorowanym katalogu stanu:

    .wiednik-local/state/smoke/20261130T231721+0100_a1fa6ea6/smoke.json

Po zapisaniu raportu tymczasowy skrypt pomocniczy zakończył się
błędem przy końcowej kontroli gotowości. Przypisanie listy wpisów
logu do zmiennej `http` przesłoniło moduł `http`, więc wywołanie nie
dotarło do aplikacji. Osobny `GET /health` zwrócił `ready`.
Zmianę nazwy zmiennej w skrypcie pomocniczym sprawdzono z atrapą
połączenia HTTP, bez ponawiania pytań.

## Limity i blokady

Compose ogranicza kontener do 2 CPU, 2 GiB RAM bez dodatkowego swapu
i 256 PID-ów. Docker rotuje stdout i stderr przez sterownik `json-file`,
z limitem 10 MB na plik i maksymalnie trzema plikami. Logi aplikacji
i audyty zapisywane bezpośrednio w katalogu stanu wymagają odrębnej
retencji przy dłuższej eksploatacji.

W opisanym przebiegu użyto lokalnie dostarczonych indeksu z raportem,
cache'u E5 i zweryfikowanego obrazu CPU. Zgody na lokalne użycie
indeksu z raportem oraz E5 odnotowano w `.wiednik-local/receipts/`.
Wpisy `distribution: pending` w manifeście dotyczą osobnej dystrybucji.
Przy przygotowywaniu kolejnego środowiska wykonaj opisane wyżej kontrole
uprawnień i retrieval offline.
