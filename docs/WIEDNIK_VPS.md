# Wdrożenie Wiednika na VPS

## Publiczne wdrożenie PL/EN z 5 grudnia 2026 r.

| Element | Wartość |
| --- | --- |
| Publiczny adres | [wiednik-demo.57element.com](https://wiednik-demo.57element.com/) |
| Wydanie z home-rag-public | `6c3e6c41750a5d6341740e86f0a7cf6efcae9ff6` |
| Źródłowa rewizja runtime’u | `7aa772b8275117cc34b37e6ca9a32f013df34eb3` |
| Projekt Compose | `wiednik-pl-en-vps-6c3e6c41` |
| Port | `127.0.0.1:8768 → 8766/tcp` |
| Dopuszczone originy zewnętrzne | `http://127.0.0.1:8768`, `https://wiednik-demo.57element.com` |
| CPU, RAM i PID | 1 CPU, 2 GiB RAM bez dodatkowego swapu, 256 PID-ów |
| Rotacja i restart | `json-file`, 10 MB na plik, maks. 3 pliki, `unless-stopped` w Compose |
| SHA256 indeksu PL | `c3cbcf9c39aa11a7b1af783d5dea12dbf52b6d9ac963bf5b6f056064ab2d84c7` |
| SHA256 indeksu EN | `cbda517da7f895f1c6ad67e5bc099a11bbc25b66cc32b758a77647d798445916` |

Przełączenie publicznego HTTPS na 8768 zakończyło się pomyślnie.
Kontrola 5 grudnia potwierdziła HTTP 200 na `/health`, `/version`
i stronie głównej. `/version` zwrócił oczekiwaną rewizję i sumy obu
indeksów. Dotychczasowy PL nadal nasłuchiwał na 8767.

Operator zatwierdził **publiczne użycie wydania EN w tym demo**. Zgoda
obejmuje obsługę zapytań i zwracanie cytatów w ramach demo. Pełny indeks
EN i jego raport embeddingów nadal mają status dystrybucji `pending`.
Pliki są dostarczane osobno i pozostają poza Gitem oraz paczką kodu.
[Atrybucja i pochodzenie treści ETO](ETO_ATTRIBUTION.md).

### Zakres weryfikacji

- **Offline, lokalnie**. 123 testy obejmowały 110 testów importowanego
  runtime’u, 5 publicznego UI i 8 istniejącego demo syntetycznego.
  [Wyniki lokalnego kandydata](WIEDNIK_LOCAL_PL_EN.md#wyniki-weryfikacji).
- **VPS, smoke HTTP z OpenAI**. 5 grudnia zaliczono **12/12** prób,
  po CHG01, GEO01 i MISS01 dla każdej kombinacji wydania i języka
  odpowiedzi. Każdy przypadek wysłano raz. Czasy HTTP wyniosły
  16,37–21,19 s. Raport jest w
  `state/smoke/PL-EN-20261205T190134+0100/summary.json` względem
  katalogu wydania VPS.
- **Publiczny HTTPS po przełączeniu**. W WebKit sprawdzono 7 stanów
  interfejsu, niezależność wyboru wydania, języka odpowiedzi i języka
  interfejsu oraz próg w przykładzie GEO01. Formularza nie wysłano.
  `/health` sprawdza gotowość HTTP po lokalnym preflight i raportuje
  `upstream_api_checked: false`.

Wiednik przeszukuje osobny indeks PL lub EN lokalnie, a pytanie oraz
wybrane fragmenty raportu przesyła do OpenAI w celu wyboru dowodów.
Publiczne demo obejmuje jeden raport ETO w dwóch wydaniach. Smoke
potwierdza wyniki wybranych pytań i odmów. Jakość odpowiedzi poza
sprawdzonym zakresem zależy od retrievalu i wyboru dowodów.

### Odtworzenie konfiguracji PL/EN

[Osobna nakładka Compose](../deploy/wiednik/compose.vps.pl-en.yaml)
odpowiada bajtowo plikowi używanemu na VPS. SHA256 nakładki to
`35d120eab5eacc1f0e76242c9f29f91a7be3acd0ae4488b5bea7f11fed871981`.
Przygotuj rozpakowane wydanie `6c3e6c4` i dane w oddzielnych
katalogach oraz użyj Compose z obsługą `!override` (sprawdzono 5.8.1).
Paczka kodu zawiera bazowy Compose, kod, UI, profile i atrybucję.
Dane wejściowe dostarcza operator. Sekret ma pozostać poza wydaniem
i mieć tryb `0600` oraz właściciela zgodnego z UID kontenera.

```bash
base=/home/admin/wiednik-demo/candidates/home-rag-public-6c3e6c41-8768
release="$base/release"
repo=/ścieżka/do/home-rag-public

export WIEDNIK_IMAGE=sha256:2d5148a5cb3391af0eb9337129031034e8ff229510bde65c0bc55a0eae83275a
export WIEDNIK_PLATFORM=linux/amd64
export WIEDNIK_SOURCE_COMMIT=7aa772b8275117cc34b37e6ca9a32f013df34eb3
export WIEDNIK_UID="$(id -u)" WIEDNIK_GID="$(id -g)"
export WIEDNIK_KEY_FILE=/home/admin/wiednik-demo/secrets/openai.env
export WIEDNIK_VPS_INDEX_DIR=/home/admin/wiednik-demo/releases/b7126ab-20261125T222615_593840Z/data/indexes/wiednik_pl/eca_2023_28_v010
export WIEDNIK_VPS_E5_DIR=/home/admin/wiednik-benchmark/run-20261124-hfm5q_5_/data/models/multilingual-e5-small

wiednik_compose() {
  sudo --preserve-env=WIEDNIK_IMAGE,WIEDNIK_PLATFORM,WIEDNIK_SOURCE_COMMIT,WIEDNIK_UID,WIEDNIK_GID,WIEDNIK_KEY_FILE,WIEDNIK_VPS_INDEX_DIR,WIEDNIK_VPS_E5_DIR \
    docker compose --env-file /dev/null --project-directory "$release" \
    -p wiednik-pl-en-vps-6c3e6c41 -f "$release/deploy/wiednik/compose.yaml" \
    -f "$repo/deploy/wiednik/compose.vps.pl-en.yaml" "$@"
}
wiednik_compose config --quiet
```

Indeks EN i jego raport umieść w `$base/inputs/index-en`. Kod, UI,
profile, PL/EN, E5 i sekret są montowane RO. Jedyny zapisywalny bind
to `$base/state`. Używany cache E5 ma rewizję
`614241f622f53c4eeff9890bdc4f31cfecc418b3`. Przed odtwarzaniem
sprawdź sumy `FILES.sha256`, docelowe montowania i metadane sekretu
oraz potwierdź lokalne Image ID i platformę. Po zatwierdzeniu startu
użyj `wiednik_compose up -d --no-build --pull never`. Nakładka nie
zarządza publicznym proxy.

### Rollback publicznego HTTPS na PL (8767)

Operator potwierdził kopię czterech plików proxy pod ścieżką
`/var/backups/wiednik/proxy-pre-8768-20261205T183340Z-i5zb2nxc`.
Rollback przywraca działający backend PL na 8767. Skrypt porównuje
konfigurację i kopię z manifestem, wykonuje `nginx -t`, reload oraz
sprawdza publiczne `/health`, `/version` i stronę główną. Rozpoznana
odpowiedź poprzedniego backendu podlega ponowieniu w budżecie 15 s.
Kontenery i ich stan pozostają uruchomione.

Na VPS, po odrębnej zgodzie na rollback, wykonaj:

```bash
printf '%s\n' 'fe5964a81b0a9dcf2ab9ca64a31239b44af8725ff349df7fcb6f0963efb5612b  /home/admin/wiednik-cutover-8768.auMlksJ8.py' | sha256sum -c - &&
sudo python3 -B /home/admin/wiednik-cutover-8768.auMlksJ8.py rollback \
  /var/backups/wiednik/proxy-pre-8768-20261205T183340Z-i5zb2nxc
```

## Historyczne wdrożenie PL z 1 grudnia 2026 r.

| Element | Wartość |
| --- | --- |
| Wydanie z home-rag-public | `7d9df76989a90bedf7bd81283e344172d8be1f2f` |
| Źródłowa rewizja runtime’u | `5b72e0cc09bc3e053c55ab5f2570a5d42e279455` |
| Projekt Compose | `wiednik-pl-vps-7d9df769` |
| Port | `127.0.0.1:8767 → 8766/tcp` |
| Dopuszczone originy zewnętrzne | `http://127.0.0.1:8767`, `https://wiednik-demo.57element.com` |
| Limity | 1 CPU, 2 GiB RAM bez dodatkowego swapu, 256 PID-ów |
| Rotacja logów | `json-file`, 10 MB na plik, maks. 3 pliki |
| Polityka restartu | `unless-stopped` w Compose i w działającym kontenerze (potwierdzenie operatora) |
| Paczka wydania | `wiednik-vps-7d9df769.tar.gz`, SHA256 `7e7dca2621fed2a5c0b40e626f445a5d1e2cbf64662039b74bed80cb63fd8635` |
| Kopia czterech plików proxy | `/var/backups/wiednik/proxy-pre-8767-20261201T122133Z-h668iu1o` |

Smoke VPS z 1 grudnia 2026 r. zaliczył 3/3 prób. CHG01 potwierdził
23,5% → 41,8%, wzrost o 18,3 p.p. (s. 21). GEO01 wskazał Finlandię,
Maltę i Szwecję (s. 22). MISS01 odmówił podania wartości za 2025 r.
Czasy na VPS wyniosły odpowiednio 19,904 s, 15,623 s i 14,765 s.
Raport lokalny względem katalogu kandydata jest pod ścieżką
`state/smoke/20261201T104551+0100_bf008e1c/smoke.json`.

Publiczne `/health` i `/version` zwróciły HTTP 200 po aktualizacji pliku
Compose. `/version` potwierdził przypiętą rewizję i hash indeksu
`c3cbcf9c39aa11a7b1af783d5dea12dbf52b6d9ac963bf5b6f056064ab2d84c7`.

### Odtworzenie konfiguracji starszego PL

Na VPS wskaż checkout zawierający [nakładkę VPS](../deploy/wiednik/compose.vps.yaml)
jako `repo`. Plik bazowy pochodzi z rozpakowanego, przypiętego wydania.
Nakładka wymaga Compose obsługującego `!override`. Zweryfikowano ją na 5.8.1.

```bash
base=/home/admin/wiednik-demo/candidates/home-rag-public-7d9df769-8767
release="$base/release"
repo=/ścieżka/do/home-rag-public

export WIEDNIK_IMAGE=sha256:2d5148a5cb3391af0eb9337129031034e8ff229510bde65c0bc55a0eae83275a
export WIEDNIK_PLATFORM=linux/amd64
export WIEDNIK_SOURCE_COMMIT=5b72e0cc09bc3e053c55ab5f2570a5d42e279455
export WIEDNIK_UID="$(id -u)" WIEDNIK_GID="$(id -g)"
export WIEDNIK_KEY_FILE=/home/admin/wiednik-demo/secrets/openai.env
export WIEDNIK_VPS_INDEX_DIR=/home/admin/wiednik-demo/releases/b7126ab-20261125T222615_593840Z/data/indexes/wiednik_pl/eca_2023_28_v010
export WIEDNIK_VPS_E5_DIR=/home/admin/wiednik-benchmark/run-20261124-hfm5q_5_/data/models/multilingual-e5-small

docker compose --env-file /dev/null --project-directory "$release" \
  -f "$release/deploy/wiednik/compose.yaml" \
  -f "$repo/deploy/wiednik/compose.vps.yaml" config --quiet
```

Kod, indeks, raport, E5 i sekret są montowane tylko do odczytu. Do zapisu
służy `$base/state`. Jeśli potrzeba pojedynczego pliku Compose, zapisz wynik
`config` poza `$release` z uprawnieniami operatora i nadal przekazuj
`--project-directory "$release"`. Zweryfikowane artefakty pozostają
poza Gitem i paczką kodu. Zgoda na ich użycie dotyczy tego wdrożenia.

Rollback proxy na 8011 wymaga najpierw uruchomienia starego backendu
i weryfikacji jego gotowości. Sam powrót portu przywróciłby 502.
