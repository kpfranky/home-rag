# Wdrożenie Wiednika PL na VPS

## Stan wdrożenia z 1 grudnia 2026 r.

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

## Odtworzenie konfiguracji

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
