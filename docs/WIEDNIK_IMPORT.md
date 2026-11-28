# Import runtime’u Wiednik PL

[Manifest](../imports/wiednik-pl.json) opisuje pierwszy import z przypiętego
commita `home-rag` do `home-rag-public`. Zawiera mapę wejść, ścieżek docelowych
i hashy. Import wykonuje skrypt opisany poniżej. Konfiguracja wdrożenia
pozostaje osobnym zadaniem.

## Własność i aktualizacja

- Pliki `managed` mają źródło w `home-rag`. Aktualizacja jest jednokierunkowa.
  Pliki weryfikacyjne są oddzielone od listy runtime’u i od paczki uruchomieniowej.
- UI i profil ETO są `bootstrap-only`. Po pierwszym imporcie oba pliki
  utrzymuje `home-rag-public`. Kolejne eksporty zachowują ich treść i zapis
  pochodzenia. Pliki ze statusem zgody `pending` wymagają odrębnej decyzji
  przed skopiowaniem lub dystrybucją.
- Chronione ścieżki obejmują m.in. główny pokaz syntetyczny, jego testy,
  instrukcje, dokumentację i materiały portfolio. Oddzielny katalog aplikacji
  pozwala zachować oba zestawy skryptów. Zmiany chronionych ścieżek należą
  do osobnych zadań w repo publicznym.

Przed zapisem importer odczytuje pliki bezpośrednio z obiektów Git
w przypiętym commicie, sprawdza ich typ i SHA256 oraz pokazuje diff.
Przy pierwszym imporcie `previous_target_sha256: null` oznacza oczekiwany
brak celu. Przy kolejnym imporcie zarządzany cel musi zgadzać się z hashem
z poprzedniego potwierdzenia. Rozbieżność zatrzymuje import przed zapisem.
Nadpisywanie istniejących `bootstrap-only` i ścieżek chronionych jest zabronione.

Importer odrzuca ścieżki absolutne, niekanoniczne, wychodzące poza
właściwy katalog, zduplikowane źródła lub cele, kolizje po ujednoliceniu
wielkości liter oraz niezatwierdzone dowiązania. Kontrola obejmuje tryb bloba
Git i składniki ścieżki docelowej. Ten manifest nie dopuszcza żadnych
dowiązań w ścieżkach importu.

## Użycie importera

Uruchom z głównego katalogu publicznego repozytorium na Linuxie lub macOS.
Domyślny tryb pokazuje plan, diff i blokady bez zapisu.

### Podgląd

    python3 -B scripts/import_wiednik.py --source-repo ../home-rag

Domyślny zakres to runtime i pliki bootstrap-only. Opcja
`--scope verification` wybiera pliki weryfikacyjne i sprawdza ich
zależności spoza tego zakresu w repo docelowym. `--scope all` łączy oba
zakresy. Artefakty z `external_artifacts` są dostarczane osobno.
Wybrany plik ze statusem `pending` pojawia się w planie jako blokada.
Zatwierdzony zapis wymaga jawnego `--apply`. Importer nie interpretuje
tej flagi jako zgody na pliki `pending`.

### Potwierdzenie i kolejne importy

Po udanym zapisie importer tworzy `imports/wiednik-pl.receipt.json`.
Potwierdzenie zawiera SHA256 użytego manifestu, commit źródłowy, listę
plików skopiowanych w tym przebiegu i rejestr hashy dotychczasowych plików.
Przy kolejnej operacji wpisz SHA256 bajtów poprzedniego potwierdzenia jako
`previous_import`. Dla aktualizowanych plików zarządzanych wpisz ich
wcześniejsze hashe jako `previous_target_sha256`. Dla nowych plików
zachowaj `null`. Pliki już zainicjalizowane jako bootstrap-only importer
oznacza `KEEP`, także po ich edycji przez właściciela. Sam importer
pozostawia manifest i zgody bez zmian. `target_base_commit` dokumentuje
historyczny punkt odniesienia. Bieżący HEAD może wskazywać późniejszy
commit, w tym commit dodający manifest.

Importer nie usuwa plików pominiętych w późniejszym manifeście.
Przed zapisem weryfikuje cały zakres, a potwierdzenie zapisuje na końcu.
Przy błędzie cofa własne zapisy. Rozpoznaną równoczesną zmianę użytkownika
zachowuje, a przy niepełnym wycofaniu podaje ścieżkę do kopii zapasowych.
Blokada obejmuje równoległe uruchomienia importera. Na czas zapisu
pozostaw pliki i katalogi docelowe bez zmian z innych procesów. Operacja
wymaga jednego systemu plików dla repozytorium i celów zapisu. Nagłe
zakończenie procesu lub awaria systemu może wymagać ręcznego odzyskania.

## Katalog roboczy i granice uruchomienia

Wspierany zakres to Wiednik HTTP z `--native-retrieval`. Katalog roboczy
i katalog aplikacji to `runtime/wiednik`. W przygotowanym środowisku CPU
`scripts/serve_wiednik.py` uruchamia workera, który uruchamia
`scripts/search_chunks.py` tym samym interpreterem. Konfiguracja przyszłego
wdrożenia ma przekazywać `--native-retrieval` jawnie. Przepis obrazu CPU
i profil dostarczają parametrów odniesienia. Digest obrazu i platforma
pozostają do potwierdzenia.

Kod, UI, profil, indeks z raportem i cache E5 montuj tylko do odczytu (RO).
Zapisywalny katalog stanu (RW) montuj osobno pod katalogiem aplikacji.
`--output-dir` musi rozwiązywać się wewnątrz tego katalogu. Stan zawiera
SQLite, logi, pytania, wyniki wyszukiwania i zapisy żądań do dostawcy.
Sekret dostarcza operator jako oddzielny plik tylko do odczytu poza
katalogiem aplikacji. Konto procesu musi być jego właścicielem, a tryb
pliku musi wynosić `0600`. Przygotowanie modelu i indeksu odbywa się osobno.
W trybie HTTP pytanie i wybrane fragmenty trafiają do OpenAI, także kiedy
serwer nasłuchuje na loopbacku.

Przed montowaniem danych repo publiczne musi zapewnić wykluczenia dla
`runtime/wiednik/data/` w Git i kontekście budowy obrazu. Istniejące reguły
zakotwiczone w głównym `/data/` nie obejmują tego podkatalogu. Wyklucz też
sekrety i stan operatora, jeśli katalog budowy obejmuje jakąkolwiek ich
lokalizację. PDF, pośrednie dane przygotowania, indeks, baseline i E5 są
oddzielnymi pozycjami manifestu. Żadna z nich nie uzyskuje zgody na
publikację przez sam wpis do manifestu.

Do każdego pakietu lub repozytorium zawierającego fixture’y ETO lub
zestaw regresyjny ETO dołącz [atrybucję i dokumentację pochodzenia](ETO_ATTRIBUTION.md).
Zachowaj oznaczenie praw autorskich, odnośniki do źródła i licencji
oraz opis przekształceń również przy osobnej dystrybucji fixture’ów
lub zestawu regresyjnego. Zestaw opracowano na podstawie pkt 35–37
raportu ETO (s. 20–22 PDF), dodając pytania, parafrazy i wzorce testowe.

Odziedziczone moduły porównawcze, ewaluatory, lokalne CLI i generatory
materiałów wizualnych są częścią domknięcia importów. Wspierana ścieżka
nie uruchamia ich poleceń. Tryb `docker run`, resident retriever, lokalne
CLI Ollamy i uruchamianie eksperymentów pozostają poza zakresem wsparcia.
Późniejsze ograniczenie tych importów wymaga zmiany i testów w `home-rag`.

## Weryfikacja bez API po zatwierdzeniu importu

Testy `test_wiednik_openai.py` i `test_wiednik_openai_live.py` wymagają
lokalnego artefaktu `eto_regression_suite`. Po osobnym zatwierdzeniu
dostarcz plik do
`runtime/wiednik/config/evaluation/wiednik_pl_eca_2023_28_v1.json`.
Pobierz bajty bloba ze źródła i commita wskazanych w manifeście.
Zweryfikuj SHA256 przed zapisem i po nim. Zapisz commit, obie ścieżki
i hash w osobnym potwierdzeniu dostawy
(`imports/wiednik-pl.eto-regression-suite.receipt.json`). Zachowaj
atrybucję ETO. Testy same tworzą roboczy baseline, indeks i audyty
w katalogach tymczasowych.

1. W odizolowanej kopii publicznego repo sprawdź import modułów i ścieżki
   podprocesów bez sąsiedniego checkoutu i dodatkowego `PYTHONPATH`.
   Sprawdź odmowę startu z brakującym profilem, indeksem lub raportem
   oraz z podmienionym indeksem.
2. Uruchom sześć wskazanych w manifeście zestawów `offline-required`
   przy użyciu Pythona 3.11, zatwierdzonych fixture’ów, zapisywalnych
   katalogów tymczasowych i dostępnego loopbacku. Testy HTTP używają
   atrap, a testy nadzorcy uruchamiają lokalne podprocesy z danymi
   testowymi. Blokuj połączenia zewnętrzne. Prawdziwy klucz i działające
   usługi zewnętrzne są zbędne. Testy semantyki korzystają z zapisanych
   danych i nie pobierają modelu.
3. Po osobnym dostarczeniu zatwierdzonego E5 i indeksu sprawdź rzeczywisty
   retrieval z wyłączoną siecią oraz pełną odpowiedź z atrapą OpenAI.
   Zweryfikuj zgodność rewizji modelu, hashy wejść i plików wynikowych.
4. Uruchom istniejący test pokazu syntetycznego z głównego katalogu repo.
   Zachowaj materiały portfolio oraz oba punkty wejścia. Opcjonalny
   `test_wiednik_public_http.py` sprawdza funkcję walidującą odpowiedzi
   offline. CLI `evaluate_wiednik_http.py` ma domyślny publiczny adres.
   Wykonanie jego regresji wymaga osobnego zatwierdzenia, dopasowanego
   baseline’u i świadomie wybranego adresu.
