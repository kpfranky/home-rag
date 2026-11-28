# Import runtime’u Wiednik PL

[Manifest](../imports/wiednik-pl.json) opisuje pierwszy import z przypiętego
commita `home-rag` do `home-rag-public`. Zawiera mapę wejść, ścieżek docelowych
i hashy. Importer i konfiguracja wdrożenia powstaną w osobnych zadaniach.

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

Przed zapisem przyszły importer ma odczytać pliki bezpośrednio z obiektów
Git w przypiętym commicie, sprawdzić ich typ i SHA256 oraz przygotować diff
do przeglądu. Dla pierwszego importu `previous_target_sha256: null` oznacza
oczekiwany brak celu. Przy kolejnym imporcie każdy zarządzany cel musi
zgadzać się z hashem zapisanym w poprzednim manifeście. Rozbieżność zatrzymuje
cały import przed zapisem. Dodanie lub usunięcie zarządzanej ścieżki wymaga
jawnego wpisu w diffie. Nadpisywanie istniejących `bootstrap-only` i ścieżek
chronionych jest zabronione.

Importer ma odrzucać ścieżki absolutne, niekanoniczne, wychodzące poza
właściwy katalog, zduplikowane źródła lub cele, kolizje po ujednoliceniu
wielkości liter oraz niezatwierdzone dowiązania. Kontrola obejmuje tryb bloba
Git i składniki ścieżki docelowej. Ten manifest nie dopuszcza żadnych
dowiązań w ścieżkach importu.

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

Odziedziczone moduły porównawcze, ewaluatory, lokalne CLI i generatory
materiałów wizualnych są częścią domknięcia importów. Wspierana ścieżka
nie uruchamia ich poleceń. Tryb `docker run`, resident retriever, lokalne
CLI Ollamy i uruchamianie eksperymentów pozostają poza zakresem wsparcia.
Późniejsze ograniczenie tych importów wymaga zmiany i testów w `home-rag`.

## Weryfikacja bez API po zatwierdzeniu importu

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
