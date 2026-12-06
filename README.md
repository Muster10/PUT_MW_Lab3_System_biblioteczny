# System biblioteczny (wypożyczenie, rezerwacja)

Wykonujący: Bartosz Hauff, Adam Musiał

Ostatnia aktualizacja: 06.12.2026

## Uruchomienie projektu

Projekt uruchamia się z czystego klonu repozytorium jedną komendą Docker Compose, bez ręcznych kroków konfiguracyjnych (liczba replik backendu `replicas: 3` jest ustawiona w `docker-compose.yml`, a zmienna `POSTGRES_PASSWORD` ma ustawioną wartość domyślną; opcjonalnie można ją nadpisać w pliku `.env`).

```bash
docker compose up --build -d
```

Po uruchomieniu usługi działają pod adresami:

- **Aplikacja webowa:** `http://localhost`
- **Prometheus (metryki i alerty):** `http://localhost:9090` (`/targets`, `/rules`, `/alerts`)
- **Grafana:** `http://localhost:3000` (logowanie: `admin` / `admin`)

Zatrzymanie usług i wyczyszczenie wolumenu bazy danych:

```bash
docker compose down -v
```

## Architektura systemu

System składa się z sześciu usług połączonych w jawnie zdefiniowanej sieci `biblioteka_net`:

- **Frontend (Nginx + HTML/CSS/JS):** serwuje interfejs webowy na porcie `80` i przekazuje zapytania do backendu pod prefiksem `/api`.
- **Backend (FastAPI + Python):** bezstanowe REST API (`deploy.replicas: 3`), obsługujące logikę aplikacji, walidację, bezpieczne logowanie, zapis historii zmian, metryki biznesowe oraz inicjalizację bazy (z `healthcheck` na `/health`).
- **Baza danych (PostgreSQL 16):** przechowuje dane na nazwanym wolumenie `pgdata` bez opublikowanego portu na zewnątrz (dostępna tylko w sieci `biblioteka_net`).
- **Cache (Redis 7):** współdzielony między replikami backendu cache w pamięci dla zapytań `GET /ksiazki` i `GET /ksiazki/{ksiazka_id}` (z automatycznym unieważnianiem po operacjach `POST`, `PUT`, `DELETE` oraz zmianach stanu wypożyczeń, rezerwacji i zwrotów).
- **Prometheus:** wykrywa wszystkie repliki backendu przez `dns_sd_configs` (rekordy `A` dla usługi `backend`), cyklicznie pobiera metryki z `/metrics` oraz ocenia reguły alertowe z pliku `alert.rules.yml`.
- **Grafana:** wizualizuje dane na dwóch gotowych dashboardach - technicznym (metryki HTTP i wydajność API) oraz biznesowym (aktywność w systemie bibliotecznym: operacje na katalogu, logowania, wypożyczenia/rezerwacje, zwroty/kary i zdarzenia cache Redis).

## Bezpieczeństwo

- **Hashowanie haseł:** hasła użytkowników nigdy nie są przechowywane ani zwracane w postaci jawnej. Podczas rejestracji i logowania hasła są zabezpieczane algorytmem `PBKDF2-HMAC-SHA256` (`100 000` iteracji) z indywidualną, losową solą zapisywaną w formacie `sol$hash` w bazie danych, a porównywanie odbywa się z użyciem `hmac.compare_digest`.
- **Automatyczna migracja:** konto startowe `admin` oraz ewentualne starsze wpisy w bazie są automatycznie migrowane do postaci zahashowanej.
- **Izolacja sieciowa:** baza danych PostgreSQL działa wyłącznie w wewnętrznej sieci `biblioteka_net` bez wystawionego portu na hoście.
- **Podział ról (RBAC) i walidacja właściciela:** konto bibliotekarza (`admin`) ma zablokowaną możliwość wypożyczania i rezerwowania książek (`403 Forbidden`), a operacje wrażliwe (zgłoszenie zwrotu, opłacenie kary, przyjęcie zwrotu) weryfikują w bazie rolę lub właściciela wpisu.

## Monitoring i alerty (Prometheus + Grafana)

Backend udostępnia na endpointcie `/metrics` zarówno standardowe metryki HTTP (`prometheus-fastapi-instrumentator`), jak i własne metryki biznesowe:

- `biblioteka_ksiazki_operacje_total` - licznik operacji na katalogu książek (`CREATE`, `UPDATE`, `DELETE`),
- `biblioteka_logowania_total` - licznik prób logowania (`sukces`, `blad`),
- `biblioteka_aktywne_wypozyczenia` - aktualna liczba aktywnych wypożyczeń i rezerwacji synchronizowana ze stanem tabeli `wypozyczenia` w PostgreSQL,
- `biblioteka_wypozyczenia_operacje_total` - licznik operacji na wypożyczeniach z etykietą `akcja` (`wypozyczenie`, `rezerwacja`, `potwierdzenie`, `anulowanie`, `zgloszenie_zwrotu`, `zwrot`, `oplacenie_kary`),
- metryki zdarzeń cache Redis (`hit`, `miss`, `invalidate`).

W Grafanie skonfigurowano 2 dashboardy:

- **Dashboard techniczny (API/HTTP):** prezentuje ruch HTTP, czasy odpowiedzi i kody statusów z replik backendu.
- **Dashboard biznesowy (aktywność biblioteki):** prezentuje operacje na katalogu książek, zdarzenia cache Redis, aktualne wypożyczenia i rezerwacje, próby logowania (sukces/błąd) oraz statystyki operacji na wypożyczeniach, zwrotach i karach.

W pliku `alert.rules.yml` zdefiniowano zbiorcze reguły wykrywania anomalii (sumujące zdarzenia ze wszystkich replik backendu):

- `ZbytWieleBlednychLogowan` (`warning`) - co najmniej 5 nieudanych prób logowania w ciągu ostatnich 5 minut,
- `MasoweUsuwanieKsiazek` (`warning`) - co najmniej 5 operacji `DELETE` na katalogu książek w ciągu ostatnich 5 minut,
- `BrakPelnejLiczbyReplikBackendu` (`critical`) - spadek liczby aktywnych replik backendu (`UP`) poniżej 3 przez ponad 1 minutę.

## Frontend

- Okienko zalogowania i rejestracji do systemu
- Katalog pozycji z wyświetlaniem liczby dostępnych egzemplarzy (`dostepne_sztuki / liczba_egzemplarzy`) oraz długości kolejki rezerwacji
- Filtrowanie pozycji po roku wydania i rodzaju pozycji (książka, czasopismo, komiks)
- Karta szczegółów wybranej pozycji z wygenerowaną okładką oraz dynamicznym przyciskiem **Wypożycz** (gdy są wolne egzemplarze) lub **Zarezerwuj** (zapis do kolejki FIFO przy `0` dostępnych sztuk); dla konta `admin` przyciski wypożyczania są ukryte
- Rozbudowany panel konta użytkownika z podziałem na sekcje: *Gotowe do odbioru* (48 h na potwierdzenie lub anulowanie), *Aktualnie wypożyczone* (termin zwrotu, bieżąca kara, przycisk **Zwróć**), *Oczekujące na potwierdzenie zwrotu*, *Rezerwacje w kolejce* oraz *Nieopłacone kary* z możliwością uregulowania należności online i podglądem uwag bibliotekarza
- Panel bibliotekarza (`admin`) z obsługą pola `liczba_egzemplarzy` przy dodawaniu i edycji pozycji, usuwaniem, podglądem historii zmian oraz przejściem do dwóch dedykowanych podstron:
  - `zwroty.html` — weryfikacja zgłoszonych zwrotów (stan dobry lub uszkodzenie z naliczeniem dodatkowej kary i uwag), ręczne oznaczanie kar jako opłacone (`bibliotekarz`) oraz podgląd wszystkich wypożyczeń z filtrem statusu
  - `historia.html` — pełna tabela historii zmian w katalogu z filtrowaniem

## Backend

- Kod systemu z zaimplementowanym FastAPI do komunikacji ze stroną i łączący się z bazą danych PostgreSQL. Format wymiany danych: **JSON**.

### Endpointy API

| Metoda | Ścieżka | Opis | Kody statusu |
| :--- | :--- | :--- | :--- |
| `GET` | `/ksiazki` | Pobiera listę książek wraz z `liczba_egzemplarzy`, `dostepne_sztuki` i `dlugosc_kolejki` | `200 OK` |
| `GET` | `/ksiazki/{ksiazka_id}` | Pobiera pojedynczą książkę po ID z aktualną dostępnością i kolejką | `200 OK`, `404 Not Found` |
| `POST` | `/ksiazki` | Dodaje nową książkę (z `liczba_egzemplarzy >= 1`) i zapisuje wpis w historii | `201 Created`, `400 Bad Request` |
| `PUT` | `/ksiazki/{ksiazka_id}` | Edytuje książkę po ID (w tym `liczba_egzemplarzy`) i zapisuje wpis w historii | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `DELETE` | `/ksiazki/{ksiazka_id}` | Usuwa książkę o podanym ID i zapisuje wpis w historii | `200 OK`, `404 Not Found` |
| `GET` | `/uzytkownicy` | Pobiera listę użytkowników (bez haseł) | `200 OK` |
| `POST` | `/uzytkownicy` | Dodaje nowe konto do bazy | `201 Created`, `400 Bad Request` |
| `POST` | `/logowanie` | Weryfikuje dane logowania i zwraca profil | `200 OK`, `401 Unauthorized` |
| `GET` | `/wypozyczenia` | Zwraca listę wszystkich wypożyczeń i rezerwacji dla admina (opcjonalny filtr `?status=`) | `200 OK` |
| `GET` | `/wypozyczenia/{uzytkownik_id}` | Zwraca pozycje użytkownika ze statusami, terminami i wyliczaną na żywo `kara_biezaca` (wygasza przeterminowane odbiory po 48 h) | `200 OK`, `404 Not Found` |
| `POST` | `/wypozyczenia` | Tworzy wypożyczenie (+14 dni) lub zapis do kolejki (`zarezerwowane`); blokuje `admina`, dłużników (`403`) i aktywne duplikaty (`400`) | `201 Created`, `400 Bad Request`, `403 Forbidden` |
| `POST` | `/wypozyczenia/{wypozyczenie_id}/potwierdz` | Potwierdza odbiór pozycji ze statusem `gotowa_do_odbioru` i uruchamia 14-dniowe wypożyczenie | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `POST` | `/wypozyczenia/{wypozyczenie_id}/anuluj` | Anuluje rezerwację w kolejce lub nieodebrany egzemplarz (przekazując go kolejnej osobie) | `200 OK`, `400 Bad Request`, `404 Not Found` |
| `POST` | `/wypozyczenia/{wypozyczenie_id}/zglos-zwrot` | Zgłoszenie zwrotu przez czytelnika (`oczekuje_na_zwrot`) z zamrożeniem kary za spóźnienie | `200 OK`, `400 Bad Request`, `403 Forbidden`, `404 Not Found` |
| `POST` | `/wypozyczenia/{wypozyczenie_id}/przyjmij-zwrot` | Przyjęcie zwrotu przez admina (`zwrocone`), doliczenie ewentualnej kary za uszkodzenie i awans 1. osoby z kolejki | `200 OK`, `400 Bad Request`, `403 Forbidden`, `404 Not Found` |
| `POST` | `/wypozyczenia/{wypozyczenie_id}/oplac-kare` | Oznacza karę jako opłaconą przez właściciela (`online`) lub admina (`bibliotekarz`) | `200 OK`, `400 Bad Request`, `403 Forbidden`, `404 Not Found` |
| `GET` | `/health` | Sprawdza fizyczne połączenie z bazą | `200 OK`, `503 Service Unavailable` |
| `GET` | `/metrics` | Udostępnia metryki dla Prometheusa | `200 OK` |
| `GET` | `/ksiazki/{ksiazka_id}/history` | Zwraca historię zmian wybranej książki | `200 OK`, `404 Not Found` |
| `GET` | `/historia` | Zwraca pełną historię zmian z opcjonalnym filtrowaniem (`ksiazka_id`, `akcja`, `wykonawca`, `data_od`, `data_do`) | `200 OK`, `400 Bad Request` |

#### `GET /ksiazki`

Zwraca listę wszystkich książek wraz z dostępnością i długością kolejki:

```json
[
  {
    "id": 1,
    "tytul": "Wiedźmin",
    "autor": "Andrzej Sapkowski",
    "rok": 1990,
    "rodzaj": "Książka",
    "kolor_okladki": "#8b131b",
    "liczba_egzemplarzy": 3,
    "dostepne_sztuki": 3,
    "dlugosc_kolejki": 0
  }
]
```

#### `GET /ksiazki/{ksiazka_id}`

Zwraca pojedynczą książkę (lub kod `404`, gdy zasób nie istnieje):

```json
{
  "id": 1,
  "tytul": "Wiedźmin",
  "autor": "Andrzej Sapkowski",
  "rok": 1990,
  "rodzaj": "Książka",
  "kolor_okladki": "#8b131b",
  "liczba_egzemplarzy": 3,
  "dostepne_sztuki": 3,
  "dlugosc_kolejki": 0
}
```

#### `POST /ksiazki`

Dodaje nową książkę (zwraca kod `201` lub `400`, gdy pola są puste albo `liczba_egzemplarzy < 1`).

**Request (wysyłane dane):**

```json
{
  "tytul": "Solaris",
  "autor": "Stanisław Lem",
  "rok": 1961,
  "rodzaj": "Książka",
  "kolor_okladki": "#8b131b",
  "liczba_egzemplarzy": 3
}
```

**Response (odpowiedź serwera):**

```json
{
  "id": 2,
  "tytul": "Solaris",
  "autor": "Stanisław Lem",
  "rok": 1961,
  "rodzaj": "Książka",
  "kolor_okladki": "#8b131b",
  "liczba_egzemplarzy": 3
}
```

#### `PUT /ksiazki/{ksiazka_id}`

Aktualizuje dane książki o podanym ID:

```json
{
  "id": 1,
  "tytul": "Wiedźmin - Poprawiony",
  "autor": "Andrzej Sapkowski",
  "rok": 1990,
  "rodzaj": "Książka",
  "kolor_okladki": "#8b131b",
  "liczba_egzemplarzy": 4
}
```

#### `DELETE /ksiazki/{ksiazka_id}`

Usuwa książkę o podanym ID (lub zwraca kod `404`):

```json
{
  "status": "sukces",
  "usuniete_id": 1
}
```

#### `GET /ksiazki/{ksiazka_id}/history`

Zwraca chronologiczną historię zmian dla wybranej książki (od najnowszych wpisów):

```json
[
  {
    "id": 1,
    "ksiazka_id": 1,
    "akcja": "UPDATE",
    "wykonawca": "admin",
    "szczegoly": "Zaktualizowano pozycję: 'Wiedźmin - Poprawiony' (Andrzej Sapkowski, 1990, egzemplarze: 4)",
    "data_zmiany": "2026-11-28T14:00:00"
  }
]
```

#### `GET /historia`

Zwraca pełną tabelę `historia_zmian` (w tym wpisy po usuniętych pozycjach z `ksiazka_id: null`). Obsługuje opcjonalne parametry zapytania: `ksiazka_id`, `akcja`, `wykonawca`, `data_od` (`RRRR-MM-DD`), `data_do` (`RRRR-MM-DD`).

Przykład wywołania: `GET /historia?akcja=DELETE&wykonawca=admin`

```json
[
  {
    "id": 5,
    "ksiazka_id": null,
    "akcja": "DELETE",
    "wykonawca": "admin",
    "szczegoly": "Usunięto pozycję (ID 2): 'Solaris' (Stanisław Lem)",
    "data_zmiany": "2026-11-28T15:10:00"
  }
]
```

#### `GET /uzytkownicy`

Zwraca listę użytkowników:

```json
[
  {
    "id": 1,
    "login": "admin",
    "rola": "admin"
  }
]
```

#### `POST /uzytkownicy`

Dodaje użytkownika do bazy:

```json
{
  "id": 2,
  "login": "jan123",
  "rola": "user"
}
```

#### `POST /logowanie`

Sprawdza poprawność loginu i hasła.

**Request (wysyłane dane):**

```json
{
  "login": "jan123",
  "haslo": "tajnehaslo"
}
```

**Response (odpowiedź serwera):**

```json
{
  "id": 2,
  "login": "jan123",
  "rola": "user"
}
```

#### `GET /wypozyczenia/{uzytkownik_id}`

Pobiera listę wypożyczeń i rezerwacji użytkownika ze statusami, terminami i karą wyliczaną na żywo:

```json
[
  {
    "id": 1,
    "ksiazka_id": 1,
    "tytul": "Biblia",
    "typ": "wypożyczono",
    "status": "wypozyczone",
    "data_wypozyczenia": "2026-12-06T12:00:00",
    "termin_zwrotu": "2026-12-20T12:00:00",
    "data_zwrotu": null,
    "kara": 0.0,
    "kara_oplacona": false,
    "uwagi_zwrotu": null,
    "sposob_oplacenia": null,
    "kara_biezaca": 0.0
  }
]
```

#### `POST /wypozyczenia`

Tworzy wypożyczenie (gdy `dostepne_sztuki >= 1`) albo zapis do kolejki rezerwacji (`dostepne_sztuki == 0`). Pole `typ` jest opcjonalne.

**Request (wysyłane dane):**

```json
{
  "ksiazka_id": 1,
  "uzytkownik_id": 2
}
```

**Response (odpowiedź serwera):**

```json
{
  "id": 1,
  "ksiazka_id": 1,
  "uzytkownik_id": 2,
  "typ": "wypożyczono",
  "status": "wypozyczone",
  "termin_zwrotu": "2026-12-20T12:00:00"
}
```

#### `POST /wypozyczenia/{wypozyczenie_id}/przyjmij-zwrot`

Zatwierdza zwrot zgłoszony wcześniej przez `/zglos-zwrot`, dolicza ewentualną karę za uszkodzenie i przekazuje egzemplarz pierwszej osobie z kolejki:

**Request (wysyłane dane):**

```json
{
  "admin_id": 1,
  "kara_dodatkowa": 15.0,
  "uwagi": "Zalane strony"
}
```

**Response (odpowiedź serwera):**

```json
{
  "id": 1,
  "status": "zwrocone",
  "kara_calkowita": 15.0,
  "uwagi_zwrotu": "Zalane strony",
  "przekazano_wypozyczeniu_id": 2
}
```

#### `POST /wypozyczenia/{wypozyczenie_id}/oplac-kare`

Reguluje naliczoną karę — `wykonawca_id` właściciela zapisuje `sposob_oplacenia: "online"`, a `wykonawca_id` administratora zapisuje `"bibliotekarz"`:

```json
{
  "id": 1,
  "kara": 15.0,
  "kara_oplacona": true,
  "sposob_oplacenia": "online"
}
```

#### `GET /health`

Sprawdza kondycję serwisu:

```json
{
  "status": "ok"
}
```

## Database

- Relacyjna baza danych PostgreSQL zarządzana wewnątrz kontenera Docker na nazwanym wolumenie `pgdata`.
- Automatycznie generowane tabele `ksiazki` oraz `uzytkownicy` z danymi startowymi i kontem administratora (`admin`, hasło przechowywane w postaci zahashowanej).
- Tabela `ksiazki` przechowuje dodatkowo liczbę egzemplarzy (`liczba_egzemplarzy`, domyślnie `3`), a tabela `wypozyczenia` (z relacjami `FOREIGN KEY ... ON DELETE CASCADE`) przechowuje `status`, `termin_zwrotu`, `data_zwrotu`, `kara`, `kara_oplacona`, `uwagi_zwrotu` i `sposob_oplacenia`; nowe kolumny są migrowane automatycznie przy starcie przez `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`.
- Czwarta tabela `historia_zmian` powiązana z tabelą `ksiazki` (`ON DELETE SET NULL`), rejestrująca operacje `CREATE`, `UPDATE` i `DELETE` wraz z wykonawcą, szczegółami i czasem zmiany.
- Izolowana wewnętrzna sieć `biblioteka_net` (brak opublikowanego portu bazy), synchronizacja sekwencji `SERIAL` oraz blokada `pg_advisory_lock` zabezpieczająca start wielu replik.

## Testy automatyczne

Testy automatyczne backendu znajdują się w katalogu `tests/` (`conftest.py`, `test_api.py`) i korzystają z `pytest` oraz `TestClient`. Zestaw **27 testów** obejmuje wszystkie endpointy API, przypadki błędów (`400`, `401`, `403`, `404`, `503`), blokadę RBAC dla admina, kolejkę rezerwacji FIFO, wygasanie odbiorów po 48 h, dwuetapowe zwroty z naliczaniem kar, opłacanie zaległości (`online` / `bibliotekarz`), zapis zmian w `historia_zmian` oraz eksport metryk na `/metrics`, automatycznie czyszcząc dane testowe po każdym teście.

Uruchomienie testów jedną komendą (przy działających kontenerach):

```bash
docker compose exec backend pytest -v
```

Repozytorium posiada również skonfigurowany pipeline **GitHub Actions** (`.github/workflows/ci.yml`), który przy każdym `push` oraz `pull_request` uruchamia bazę testową PostgreSQL i automatycznie wykonuje cały zestaw testów `pytest`.

## Użycie AI

Podczas realizacji projektu narzędzia AI były wykorzystywane jako wsparcie programistyczne — m.in. przy propozycjach stylów CSS, naprowadzaniu w składni JavaScript i Python, diagnozowaniu konfiguracji Docker Compose i współbieżnego startu replik, doborze przypadków testowych `pytest` oraz redagowaniu dokumentacji. Wszystkie elementy były wdrażane, sprawdzane i testowane przez autorów w działającym środowisku (szczegóły dotyczące użycia AI przy poszczególnych zmianach znajdują się również w opisach commitów).