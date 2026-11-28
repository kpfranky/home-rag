# Atrybucja i pochodzenie danych ETO

Europejski Trybunał Obrachunkowy, *Sprawozdanie specjalne 28/2023:
Zamówienia publiczne w UE — Konkurencja w zamówieniach na roboty, towary
i usługi zmniejszyła się w latach 2011–2021*. © Unia Europejska, 2023.
[Oficjalny polski PDF](https://www.eca.europa.eu/ECAPublications/SR-2023-28/SR-2023-28_PL.pdf).

Nota o prawach autorskich na s. 77 PDF obejmuje treści ETO będące własnością
UE licencją [Creative Commons Uznanie autorstwa 4.0 Międzynarodowe (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/deed.pl),
o ile przy konkretnej treści nie wskazano inaczej. Atrybucja dotyczy
fragmentów raportu użytych w fixture’ach. [Informacja prawna ETO](https://www.eca.europa.eu/pl/legal-notice).

Wiednik jest niezależnym projektem. ETO nie firmuje ani nie popiera projektu.

## Przekształcenia i zakres

Z warstwy tekstowej PDF wyekstrahowano tekst, w tym nagłówki i etykiety
liczbowe. Tekst podzielono na fragmenty i ujednolicono odstępy oraz
podziały wierszy. Projekt dodał pytania, identyfikatory przypadków,
metadane pochodzenia i zapis selekcji dowodów. Część metadanych
`year_context` odtworzono na potrzeby testów.

Przegląd dotyczy obu fixture’ów z przypiętej rewizji
`5b72e0cc09bc3e053c55ab5f2570a5d42e279455`:

| Fixture | Potwierdzony zakres tekstu źródłowego |
| --- | --- |
| `wiednik_native_evidence_v1.json` | 17 unikalnych fragmentów na s. 12, 18, 20–25, 36, 43, 55, 62, 67 i 68 PDF. |
| `wiednik_year_context_v1.json` | Trzy fragmenty na s. 21–22 PDF. |

Każdy fragment odpowiada tekstowi na wskazanej stronie po normalizacji
odstępów i znaków Unicode. Przegląd adnotacji o prawach autorskich oraz
podpisów źródłowych nie wykazał w fixture’ach materiałów oznaczonych jako
utwory osób trzecich. Rys. 5 na s. 21 zawiera ikony Freepik/Flaticon
zastrzeżone w nocie na s. 77. Wykorzystano z niego podpis i dane liczbowe
ETO, bez ikon. Fragment o Walonii i Brukseli na s. 24 to tekst ramki 1.
Mapa bazowa Mapbox/OpenStreetMap wskazana w podpisie tej ramki pozostaje
poza fixture’ami. Przegląd obejmuje te dwa pliki tekstowe. Zasady
udostępnienia PDF, grafik i indeksu wymagają odrębnej oceny.

## Potwierdzenie fragmentu AVG01

Lokalny polski PDF ma SHA256 zgodny z profilem:
`8f6b4de676d1115f973ead3f18f4b2eb97d7eeee71e0e1d6f0238a0362f8d6c5`.
Krótki fragment `AVG01/S2` odpowiada blokowi etykiet **2011 r.**
w rys. 5 na s. 21 PDF. **5,7** oznacza średnią liczbę oferentów,
a **23,5%** odsetek postępowań z jedną ofertą. Ten sam podział
potwierdza pkt 36 nad rysunkiem. Podpis rys. 5 przypisuje dane portalowi
zamówień publicznych opracowanemu przez ETO, zakładka „Competition indicators”.
