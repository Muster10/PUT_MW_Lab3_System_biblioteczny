# System biblioteczny (wypożyczenie, rezerwacja)

Wykonujący: Bartosz Hauff, Adam Musiał

Ostatnia aktualizacja: 04.12.2026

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
- **Cache (Redis 7):** współdzielony między replikami backendu cache w pamięci dla zapytań `GET /ksiazki` i `GET /ksiazki/{ksiazka_id}` (z automatycznym unieważnianiem po operacjach `POST`, `PUT`, `DELETE`).
- **Prometheus:** wykrywa wszystkie repliki backendu przez `dns_sd_configs` (rekordy `A` dla usługi `backend`), cyklicznie pobiera metryki z `/metrics` oraz ocenia reguły alertowe z pliku `alert.rules.yml`.
- **Grafana:** wizualizuje dane na dwóch gotowych dashboardach - technicznym (metryki HTTP i wydajność API) oraz biznesowym (aktywność w systemie bibliotecznym: operacje na katalogu, logowania, wypożyczenia/rezerwacje i zdarzenia cache Redis).

## Bezpieczeństwo

- **Hashowanie haseł:** hasła użytkowników nigdy nie są przechowywane ani zwracane w postaci jawnej. Podczas rejestracji i logowania hasła są zabezpieczane algorytmem `PBKDF2-HMAC-SHA256` (`100 000` iteracji) z indywidualną, losową solą zapisywaną w formacie `sol$hash` w bazie danych, a porównywanie odbywa się z użyciem `hmac.compare_digest`.
- **Automatyczna migracja:** konto startowe `admin` oraz ewentualne starsze wpisy w bazie są automatycznie migrowane do postaci zahashowanej.
- **Izolacja sieciowa:** baza danych PostgreSQL działa wyłącznie w wewnętrznej sieci `biblioteka_net` bez wystawionego portu na hoście.

## Monitoring i alerty (Prometheus + Grafana)

Backend udostępnia na endpointcie `/metrics` zarówno standardowe metryki HTTP (`prometheus-fastapi-instrumentator`), jak i własne metryki biznesowe:

- `biblioteka_ksiazki_operacje_total` - licznik operacji na katalogu książek (`CREATE`, `UPDATE`, `DELETE`),
- `biblioteka_logowania_total` - licznik prób logowania (`sukces`, `blad`),
- `biblioteka_aktywne_wypozyczenia` - aktualna liczba aktywnych wypożyczeń i rezerwacji synchronizowana ze stanem tabeli `wypozyczenia` w PostgreSQL,
- metryki zdarzeń cache Redis (`hit`, `miss`, `invalidate`).

W Grafanie skonfigurowano 2 dashboardy:

- **Dashboard techniczny (API/HTTP):** prezentuje ruch HTTP, czasy odpowiedzi i kody statusów z replik backendu.
- **Dashboard biznesowy (aktywność biblioteki):** prezentuje operacje na katalogu książek, zdarzenia cache Redis, aktualne wypożyczenia i rezerwacje oraz próby logowania (sukces/błąd).

W pliku `alert.rules.yml` zdefiniowano zbiorze reguły wykrywania anomalii (sumujące zdarzenia ze wszystkich replik backendu):

- `ZbytWieleBlednychLogowan` (`warning`) - co najmniej 5 nieudanych prób logowania w ciągu ostatnich 5 minut,
- `MasoweUsuwanieKsiazek` (`warning`) - co najmniej 5 operacji `DELETE` na katalogu książek w ciągu ostatnich 5 minut,
- `BrakPelnejLiczbyReplikBackendu` (`critical`) - spadek liczby aktywnych replik backendu (`UP`) poniżej 3 przez ponad 1 minutę.

## Frontend

- Okienko zalogowania/rejestracji do systemu
- Katalog pozycji w systemie (lista z danymi o pozycjach do wypożyczenia)
- Filtrowane pozycji po roku wydania, rodzaju pozycji (książka, czasopismo, komiks itp.)
- Po wybraniu interesującej nas pozycji otwiera się okienko z nią, widocznym zdjęciem i możliwością wypożyczenia/zarezerwowania
- Użytkownicy mają dostęp do swojej strony konta, gdzie widoczny jest ich profil, dane o wypożyczonych książkach, zaległości do zapłaty itp.
- Panel bibliotekarza (admina), który może dodawać nowe pozycje, edytować informacje o istniejących, usuwać je, przeglądać historię zmian dla wybranej pozycji oraz przejść do osobnej podstrony `historia.html` z pełną tabelą zmian i filtrowaniem

## Backend

- Kod systemu z zaimplementowanym FastAPI do komunikacji ze stroną i łączący się z bazą danych PostgreSQL. Format wymiany danych: **JSON**.

### Endpointy API

| Metoda | Ścieżka | Opis | Kody statusu |
| :--- | :--- | :--- | :--- |
| `GET` | `/ksiazki` | Pobiera listę wszystkich książek | `200 OK` |
| `GET` | `/ksiazki/{ksiazka_id}` | Pobiera pojedynczą książkę po ID | `200 OK`, `404 Not Found` |
| `POST` | `/ksiazki` | Dodaje nową książkę do bazy i zapisuje wpis w historii | `201 Created`, `400 Bad Request` |
| `PUT` | `/ksiazki/{ksiazka_id}` | Edytuje pojedynczą książkę po ID i zapisuje wpis w historii | `200 OK`, `404 Not Found` |
| `DELETE` | `/ksiazki/{ksiazka_id}` | Usuwa książkę o podanym ID i zapisuje wpis w historii | `200 OK`, `404 Not Found` |
| `GET` | `/uzytkownicy` | Pobiera listę użytkowników (bez haseł) | `200 OK` |
| `POST` | `/uzytkownicy` | Dodaje nowe konto do bazy | `201 Created`, `400 Bad Request` |
| `POST` | `/logowanie` | Weryfikuje dane logowania i zwraca profil | `200 OK`, `401 Unauthorized` |
| `GET` | `/wypozyczenia/{uzytkownik_id}` | Zwraca listę pozycji użytkownika | `200 OK`, `404 Not Found` |
| `POST` | `/wypozyczenia` | Tworzy nowe wypożyczenie/rezerwacje | `201 Created`, `400 Bad Request` |
| `GET` | `/health` | Sprawdza fizyczne połączenie z bazą | `200 OK`, `503 Service Unavailable` |
| `GET` | `/metrics` | Udostępnia metryki dla Prometheusa | `200 OK`|
| `GET` | `/ksiazki/{ksiazka_id}/history` | Zwraca historię zmian wybranej książki | `200 OK`, `404 Not Found` |
| `GET` | `/historia` | Zwraca pełną historię zmian z opcjonalnym filtrowaniem (`ksiazka_id`, `akcja`, `wykonawca`, `data_od`, `data_do`) | `200 OK`, `400 Bad Request` |

#### `GET /ksiazki`

Zwraca listę wszystkich książek:

```json
[
  {
    "id": 1,
    "tytul": "Wiedźmin",
    "autor": "Andrzej Sapkowski",
    "rok": 1990,
    "rodzaj": "Książka",
    "kolor_okladki": "#8b131b"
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
  "kolor_okladki": "#8b131b"
}
```

#### `POST /ksiazki`

Dodaje nową książkę (zwraca kod `201` lub `400`, gdy pola są puste).

**Request (wysyłane dane):**

```json
{
  "tytul": "Solaris",
  "autor": "Stanisław Lem",
  "rok": 1961,
  "rodzaj": "Książka",
  "kolor_okladki": "#8b131b"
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
  "kolor_okladki": "#8b131b"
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
  "kolor_okladki": "#8b131b"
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
    "szczegoly": "Zaktualizowano pozycję: 'Wiedźmin - Poprawiony' (Andrzej Sapkowski, 1990)",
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

Pobiera listę wypożyczeń i rezerwacji użytkownika z wykorzystaniem `JOIN`:

```json
[
  {
    "ksiazka_id": 1,
    "tytul": "Wiedźmin",
    "typ": "wypożyczono",
    "data_wypozyczenia": "2026-11-12T15:30:00"
  }
]
```

#### `POST /wypozyczenia`

Dodaje akcję do książki:

**Request (wysyłane dane):**

```json
{
  "ksiazka_id": 1,
  "uzytkownik_id": 2,
  "typ": "wypożyczono"
}
```

**Response (odpowiedź serwera):**

```json
{
  "id": 1,
  "ksiazka_id": 1,
  "uzytkownik_id": 2,
  "typ": "wypożyczono"
}
```

####  `GET /health`

Sprawdza kondycję serwisu:

```json
{
  "status": "ok"
}
```

## Database

- Relacyjna baza danych PostgreSQL zarządzana wewnątrz kontenera Docker na nazwanym wolumenie `pgdata`.
- Automatycznie generowane tabele `ksiazki` oraz `uzytkownicy` z danymi startowymi i kontem administratora (`admin`, hasło przechowywane w postaci zahashowanej).
- Trzecia powiązana tabela `wypozyczenia` wykorzystująca relacje kluczy obcych (`FOREIGN KEY` i `ON DELETE CASCADE`) do połączenia książek z użytkownikami.
- Czwarta tabela `historia_zmian` powiązana z tabelą `ksiazki` (`ON DELETE SET NULL`), rejestrująca operacje `CREATE`, `UPDATE` i `DELETE` wraz z wykonawcą, szczegółami i czasem zmiany.
- Izolowana wewnętrzna sieć `biblioteka_net` (brak opublikowanego portu bazy), synchronizacja sekwencji `SERIAL` oraz blokada `pg_advisory_lock` zabezpieczająca start wielu replik.

## Testy automatyczne

Testy automatyczne backendu znajdują się w katalogu `tests/` (`conftest.py`, `test_api.py`) i korzystają z `pytest` oraz `TestClient`. Obejmują wszystkie endpointy API, przypadki błędów (`400`, `401`, `404`, `503`) oraz weryfikację zapisu zmian w tabeli `historia_zmian`, automatycznie czyszcząc dane testowe po każdym teście.

Uruchomienie testów jedną komendą (przy działających kontenerach):

```bash
docker compose exec backend pytest -v
```

Repozytorium posiada również skonfigurowany pipeline **GitHub Actions** (`.github/workflows/ci.yml`), który przy każdym `push` oraz `pull_request` uruchamia bazę testową PostgreSQL i automatycznie wykonuje cały zestaw testów `pytest`.

## Użycie AI

Podczas realizacji projektu narzędzia AI były wykorzystywane jako wsparcie programistyczne — m.in. przy propozycjach stylów CSS, naprowadzaniu w składni JavaScript i Python, diagnozowaniu konfiguracji Docker Compose i współbieżnego startu replik, doborze przypadków testowych `pytest` oraz redagowaniu dokumentacji. Wszystkie elementy były wdrażane, sprawdzane i testowane przez autorów w działającym środowisku (szczegóły dotyczące użycia AI przy poszczególnych zmianach znajdują się również w opisach commitów).
