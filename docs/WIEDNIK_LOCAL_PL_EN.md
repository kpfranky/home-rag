# Lokalny kandydat Wiednika PL/EN

Kandydat używa projektu Compose `wiednik-pl-en-local`, adresu
`http://127.0.0.1:8767` i katalogu `.wiednik-local/state-pl-en`.
Nakładka włącza profil EN obok domyślnego PL. Dziedziczy lokalny obraz CPU,
montowania PL i E5 tylko do odczytu, UID/GID, limity, rotację logów oraz
montowanie sekretu spoza repozytorium tylko do odczytu.
Wariant PL nadal korzysta z osobnego projektu `wiednik-pl-local`,
portu 8766 i dotychczasowego katalogu stanu.

Kod, UI i oba profile kandydata pochodzą z migawki
`.wiednik-local/code-pl-en/`. Plik `SNAPSHOT.json` zapisuje ich SHA256
i rewizję importu. Kandydat montuje migawkę tylko do odczytu. Działający
wariant PL montuje kod, UI i profile z checkoutu, więc zmiany w checkoutcie
mogą wpływać na PL. Odświeżanie migawki kandydata jest osobną operacją.

Dla adresu kandydata runtime dopuszcza dokładnie `Host: 127.0.0.1:8767`
i, jeśli nagłówek `Origin` jest obecny przy POST,
`Origin: http://127.0.0.1:8767`. Używaj tego adresu w przeglądarce.
Runtime dopuszcza też swoje domyślne adresy loopback na wewnętrznym
porcie 8766. Port kandydata jest publikowany wyłącznie na IPv4 loopback.

## Plan osobnej dostawy EN

Źródło obu plików to lokalny katalog
`home-rag/data/indexes/wiednik_en/eca_2023_28_v010/`.
Cel to `.wiednik-local/inputs/index-en/` w `home-rag-public`. Indeks
powstał lokalnie i nie jest blobem Git. Sumy i rozmiary odpowiadają
wpisom `eto_en_index` i `eto_en_embedding_report` w
[manifeście](../imports/wiednik-pl.json).

| Plik | Bajty | SHA256 |
| --- | ---: | --- |
| `embeddings.jsonl` | 8 714 163 | `cbda517da7f895f1c6ad67e5bc099a11bbc25b66cc32b758a77647d798445916` |
| `embedding_report.json` | 95 137 | `34458407d0724b5c4a433643aa0a876b27f38c3d9460c53be180ab6013a214a3` |

PDF EN ma SHA256 `620c6d6798c08f27dbf2d36f5c8bc24f593dc0fc1391be23dd79bcf5db671e00`.
Raport wiąże 849 znormalizowanych wektorów 384D z E5
`intfloat/multilingual-e5-small` w rewizji `614241f622f53c4eeff9890bdc4f31cfecc418b3`
i z wejściem o SHA256 `128bcc64687590acdd8e977ce1cf2779485598e162a6eca12707ab713b22edd1`.

1. Po zatwierdzeniu dostawy do **użytku lokalnego** sprawdź SHA256 i rozmiar
   obu źródeł. Sprawdź przez `lstat` pliki i składowe ścieżek źródłowych
   oraz docelowych. Odrzuć dowiązania, pliki nieregularne oraz istniejący
   katalog docelowy lub istniejące potwierdzenie.
2. Przygotuj prywatny katalog roboczy obok celu i skopiuj tam oba pliki
   bez przekształceń. Dołącz [atrybucję ETO](ETO_ATTRIBUTION.md) jako
   `ETO_ATTRIBUTION.md`. Sprawdź te same sumy i rozmiary w katalogu
   roboczym, a następnie opublikuj cały katalog pod `index-en` operacją
   bez nadpisywania. Ponownie porównaj zawartość w docelowej lokalizacji.
3. Po kontroli zapisz wyłącznie nowe
   `.wiednik-local/receipts/eto-index-en.json`. Podaj czas w UTC,
   podstawę zgody, zakres `local-use-only`, źródłowe i docelowe ścieżki,
   rozmiary i SHA256 obu plików, SHA256 PDF-u, rewizję E5 oraz ścieżkę
   i SHA256 dołączonej atrybucji. Oba statusy dystrybucji w manifeście
   pozostają `pending`. Potwierdzenie jest odrębne od potwierdzeń importu
   runtime’u i dostawy PL.

## Kontrole przed startem, bez OpenAI

Uruchamiaj polecenia z katalogu głównego `home-rag-public`.
Ustawienia zmiennych dotyczą tylko bieżącej powłoki. Wskaż ścieżkę
istniejącego sekretu, jeżeli jest inna niż w przykładzie.

```bash
export WIEDNIK_IMAGE=sha256:c3fae3d1ad9b0b9471d1d136dc72a4a4dd299b1a82b587e9c3a0ba2c1ed923a4
export WIEDNIK_PLATFORM=linux/amd64
export WIEDNIK_UID="$(id -u)" WIEDNIK_GID="$(id -g)"
export WIEDNIK_KEY_FILE="$HOME/.config/wiednik/openai.env"
export WIEDNIK_SOURCE_COMMIT="$(python3 -B -c 'import json; print(json.load(open("imports/wiednik-pl.json"))["source_commit"])')"

docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' "$WIEDNIK_IMAGE"
lsof -nP -iTCP:8767 -sTCP:LISTEN
docker compose --env-file /dev/null --project-directory . \
  -f deploy/wiednik/compose.yaml -f deploy/wiednik/compose.local.pl-en.yaml config --quiet
git check-ignore .wiednik-local/inputs/index-en/embeddings.jsonl \
  .wiednik-local/inputs/index-en/embedding_report.json \
  .wiednik-local/inputs/index-en/ETO_ATTRIBUTION.md \
  .wiednik-local/receipts/eto-index-en.json .wiednik-local/state-pl-en/
```

Brak wyniku `lsof` z kodem 1 oznacza, że polecenie nie wykryło procesu
nasłuchującego. Sprawdź port ponownie tuż przed uruchomieniem.
Po dostawie sprawdź sumy obu plików w `.wiednik-local/inputs/index-en/`
poleceniem `shasum -a 256` i porównaj je z tabelą. Przygotuj osobny katalog
stanu z uprawnieniami dla wskazanego UID/GID, np.
`mkdir -m 700 .wiednik-local/state-pl-en` jeżeli jeszcze nie istnieje.
Odrzuć dowiązania. Weryfikuj ścieżkę, właściciela i tryb sekretu przez
metadane, bez odczytywania jego treści.

Po dostawie uruchom po jednym wyszukiwaniu CHG01 dla każdego indeksu.
Kontenery testowe mają te same limity oraz UID/GID co kandydat. Nie mają
sieci, sekretu ani dostępu do katalogów stanu. Sprawdź, czy dowód z pkt 36
jest pierwszym wynikiem, na stronie 21 PL i 18 EN.

```bash
wiednik_retrieval() {
  docker run --rm --pull=never --network none --read-only --tmpfs /tmp \
    --platform "$WIEDNIK_PLATFORM" --user "$WIEDNIK_UID:$WIEDNIK_GID" \
    --cpus 2 --memory 2g --memory-swap 2g --pids-limit 256 \
    -e HOME=/tmp -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
    --mount "type=bind,src=$PWD/.wiednik-local/code-pl-en/scripts,dst=/work/scripts,readonly" \
    --mount "type=bind,src=$PWD/.wiednik-local/inputs/$1,dst=/index,readonly" \
    --mount "type=bind,src=$PWD/.wiednik-local/inputs/e5,dst=/e5,readonly" \
    --workdir /work --entrypoint python "$WIEDNIK_IMAGE" -B scripts/search_chunks.py \
    /index/embeddings.jsonl --embedding-report /index/embedding_report.json \
    --model-dir /e5 --threads 2 --top-k 1 --query "$2"
}

wiednik_retrieval index 'Jak zmienił się udział postępowań z jedną ofertą między 2011 a 2021 rokiem?' &&
wiednik_retrieval index-en 'How did the EU single bidding rate change between 2011 and 2021?'
```

Po osobno zatwierdzonym starcie `GET /health` i `GET /version` na porcie
8767 pozwolą sprawdzić gotowość HTTP, rewizję oraz oba hashe w polu
`indexes`. Wczytanie E5 potwierdzają próby retrievalu powyżej.
Użycie `/api/ask` wysyła pytanie i wybrane fragmenty do OpenAI.


## Wyniki weryfikacji

- **Offline, 2 grudnia 2026 r.** Przeszły 123 testy w odizolowanej
  kopii repozytorium. Na wynik składa się 110 testów importowanego
  runtime’u, 5 publicznego UI i 8 istniejącego demo syntetycznego. Testy nie wywoływały
  zewnętrznego API. Raport i logi są w
  `.wiednik-local/state/import-validation/20261202T231113+0100/`.
- **Retrieval offline, 3 grudnia 2026 r.** CHG01 zwrócił jako pierwszy
  wynik pkt 36 na stronie 21 PL i 18 EN. Potwierdzono sumy obu indeksów
  i rewizję E5. Próby wykonano bez sieci i sekretu. Raport jest w
  `.wiednik-local/state-pl-en/retrieval/CHG01-20261203T174328+0100/`.
- **Start i UI, 3 grudnia 2026 r.** `/health`, `/version` i strona główna
  zwróciły HTTP 200. Potwierdzono rewizję runtime’u, oba profile i ich
  hashe, publikację wyłącznie na loopbacku oraz zapis osobnej bazy SQLite.
  W WebKit sprawdzono 7 stanów przełączników, w tym niezależność języka
  interfejsu, wydania raportu i języka odpowiedzi. Formularz nie został
  wysłany. Raporty są w
  `.wiednik-local/state-pl-en/start-check-20261203T205120+0100/`.
- **Live HTTP z OpenAI, 3 grudnia 2026 r.** Zaliczone **12/12** obejmuje
  CHG01, GEO01 i MISS01 dla każdej kombinacji wydania PL/EN i języka
  odpowiedzi PL/EN. Pierwszy przebieg zapisał dwa żądania PL→PL i zatrzymał
  się po fałszywym odrzuceniu GEO01 przez lokalny walidator. Zapisana
  odpowiedź poprawnie wymieniała państwa, w tym Maltę w formie „Malcie”.
  Ocenę skorygowano offline. Sprawdzono formy „Malta”, „Malcie” i „Malty”
  oraz odrzucenie przykładu bez Malty. Drugi przebieg wykonał tylko
  dziesięć pozostałych przypadków. Każdy z 12 przypadków wysłano raz.
  Czasy HTTP wyniosły 9,440–12,564 s. Oba zestawy identyfikatorów żądań
  mają po 12 unikalnych wartości. Raport zbiorczy `combined.json`
  łączy oba przebiegi i odsyła do pierwotnego raportu oraz korekty oceny.

Katalogi przebiegów live znajdują się pod
`.wiednik-local/state-pl-en/live-validation/`.

- `PL-EN-20261203T212006+0100/` zawiera raport pierwszych dwóch żądań
  i osobną korektę `offline-review.json`.
- `PL-EN-resume-20261203T213013+0100/` zawiera raport kontynuacji,
  `offline-validator.json` i `combined.json`.

Testy HTTP dotyczyły migawki z rewizją runtime’u
`7aa772b8275117cc34b37e6ca9a32f013df34eb3`.
SHA256 jej pliku `SNAPSHOT.json` to
`5d9634ff5b5c64cfd0f79ce7e3bf78f842283f625c6357332c99f1686e86991d`.
Podczas przeglądu wszystkie 37 plików w checkoutcie miało te same hashe
co migawka. Raporty, migawka i potwierdzenia lokalnych dostaw pozostają
w ignorowanym `.wiednik-local/`.
