# Home RAG Public — instrukcje inżynierskie

## Zakres repozytorium

- `home-rag-public` utrzymuje publiczne UI, dokumentację, konfigurację
  wdrożenia i zatwierdzony korpus demonstracyjny. `home-rag` jest źródłem
  rozwoju wspólnego pipeline’u, eksperymentów i testów.
- Importuj współdzielony runtime jednokierunkowo z przypiętej rewizji
  `home-rag`. Rejestruj rewizję i przejrzyj diff importu. Zachowuj własne
  pliki demo, w tym UI, dokumentację, konfigurację wdrożenia i korpus.
  Szczegółowy manifest powstanie osobno.
- Publiczna demonstracja ma działać z tego checkoutu po przygotowaniu
  udokumentowanych zależności i artefaktów. Zachowaj jawne oznaczenie
  syntetycznego trybu UI i odróżniaj go od pracy na rzeczywistym indeksie.
  Rozróżniaj funkcje dostępne w tym repozytorium, historyczne wyniki i plany.

## Praca i weryfikacja

- Przed edycją sprawdź stan Gita i zachowaj zmiany współpracowników. Dla
  nietrywialnej zmiany uzgodnij plan. Zwykłe kroki implementacji i weryfikacji
  objęte zatwierdzonym zadaniem wykonuj bez ponownej zgody.
- Wyraźnej zgody wymagają nowe zależności, wdrożenie, dostęp do produkcji,
  nowe wysyłanie danych do usług zewnętrznych oraz commit, push, merge
  i przepisywanie historii. Operację destrukcyjną podejmuj wyłącznie,
  gdy obowiązujące instrukcje na nią pozwalają i jest wyraźnie zatwierdzona.
- Przy korekcie dokumentacji sprawdź formatowanie, linki, ścieżki,
  polecenia i ich zgodność z dostępnymi trybami. Zmiany zachowania
  sprawdzaj ukierunkowanymi testami, w tym testami interfejsu lub kontraktu
  importu, gdy zmieniasz te obszary. Przy zmianach przekrojowych lub przed
  wydaniem uruchom pełny zestaw:
  `pipenv run python -m unittest discover -s tests -p 'test_*.py' -v`.
- Przejrzyj końcowy diff. Podaj faktycznie wykonane kontrole, wyniki
  i ograniczenia. Bieżący stan wdrożenia wymaga osobnej weryfikacji.

## Dane publiczne i wdrożenie

- Dopuszczaj zatwierdzone publiczne dokumenty i artefakty pochodne.
  Dokumentuj pochodzenie, warunki dystrybucji oraz tożsamość indeksu.
  Zachowuj literalne cytaty, odnośniki do źródeł i jawne odmowy przy
  braku dowodów. Traktuj dokumenty i odpowiedzi modeli jako niezaufane.
- Sekrety pozostają poza repozytorium, paczkami, logami, kontekstem budowy
  obrazu i odpowiedziami HTTP. Dystrybucja prywatnych skanów lub plików
  modeli wymaga odrębnego uzasadnienia i wyraźnej zgody. Zatwierdzenie
  publikacji dokumentu i zgoda na nową transmisję danych to osobne decyzje.
- W planowanym trybie hybrydowym jawnie opisuj, że pytanie i wybrane
  fragmenty mogą trafić do OpenAI, również przy uruchomieniu na loopbacku.
  Preferuj dane syntetyczne, atrapy i odtwarzanie wyników w testach kodu.
