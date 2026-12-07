import os
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI,HTTPException
from pydantic import BaseModel
from prometheus_fastapi_instrumentator import Instrumentator
from typing import Optional
import json
import redis
from redis.exceptions import RedisError
from prometheus_client import Counter, REGISTRY
import hashlib
import hmac
import secrets
from prometheus_client.core import GaugeMetricFamily

app = FastAPI(title="Biblioteka", root_path="/api")
Instrumentator().instrument(app).expose(app)
DATABASE_URL = os.getenv("DATABASE_URL")

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6739/0")
redis_client = redis.Redis.from_url(
    REDIS_URL,
    decode_responses = True,
    socket_connect_timeout = 1,
    socket_timeout = 1,
)

CACHE_ALL_BOOKS_KEY = "ksiazki:all"
CACHE_TTL_SECONDS = 60

KSIAZKI_OPERACJE_TOTAL = Counter(
    "biblioteka_ksiazki_operacje_total",
    "Liczba operacji na katalogu ksiazek",
    ["akcja"],
)

CACHE_ZDARZENIA_TOTAL = Counter(
    "biblioteka_cache_zdarzenia_total",
    "Zdarzenia cache Redis dla ksiazek",
    ["zdarzenie"],
)

LOGOWANIA_TOTAL = Counter(
    "biblioteka_logowania_total",
    "Próby logowania do systemu",
    ["wynik"],
)

WYPOZYCZENIA_OPERACJE_TOTAL = Counter(
    "biblioteka_wypozyczenia_operacje_total",
    "Liczba operacji na wypozyczeniach, rezerwacjach, zwrotach i karach",
    ["akcja"],
)

class AktywneWypozyczeniaCollector:
    def collect(self):
        metryka = GaugeMetricFamily(
            "biblioteka_aktywne_wypozyczenia",
            "Aktualna liczba wypozyczen i rezerwacji wg statusu",
            labels=["status"],
        )
        stany = {
            "wypozyczone": 0,
            "zarezerwowane": 0,
            "gotowa_do_odbioru": 0,
            "oczekuje_na_zwrot": 0,
        }
        try:
            conn = polacz_z_db()
            cursor = conn.cursor()
            cursor.execute("""
                SELECT status, COUNT(*)
                FROM wypozyczenia
                WHERE status IN ('wypozyczone', 'zarezerwowane', 'gotowa_do_odbioru', 'oczekuje_na_zwrot')
                GROUP BY status;
            """)
            for status_wyp, ile in cursor.fetchall():
                stany[status_wyp] = ile
            cursor.close()
            conn.close()
        except Exception:
            return

        for status_wyp, ile in stany.items():
            metryka.add_metric([status_wyp], ile)
        yield metryka

REGISTRY.register(AktywneWypozyczeniaCollector())

def polacz_z_db():
    return psycopg2.connect(DATABASE_URL)

class NowaKsiazka(BaseModel):
    tytul: str
    autor: str
    rok: int
    rodzaj: str
    kolor_okladki: str = "#8b131b"
    liczba_egzemplarzy: int = 3

class NowyUzytkownik(BaseModel):
    login: str
    haslo: str

class NoweWypozyczenie(BaseModel):
    ksiazka_id: int
    uzytkownik_id: int
    typ: Optional[str] = None

class DaneLogowania(BaseModel):
    login: str
    haslo: str

class ZgloszenieZwrotu(BaseModel):
    uzytkownik_id: Optional[int] = None

class PrzyjecieZwrotu(BaseModel):
    admin_id: Optional[int] = None
    kara_dodatkowa: float = 0.0
    uwagi: Optional[str] = None

class OplacenieKary(BaseModel):
    wykonawca_id: int

def zapisz_historie(cursor, ksiazka_id, akcja: str, szczegoly: str, wykonawca: str = "admin"):
    cursor.execute("""
        INSERT INTO historia_zmian (ksiazka_id, akcja, wykonawca, szczegoly)
        VALUES (%s, %s, %s, %s);
        """,
        (ksiazka_id, akcja, wykonawca, szczegoly),
    )

def cache_get(key: str):
    try:
        raw = redis_client.get(key)
        return json.loads(raw) if raw is not None else None
    except RedisError:
        return None

def cache_set(key: str, value, ttl: int = CACHE_TTL_SECONDS):
    try:
        redis_client.set(key, json.dumps(value, default=str), ex=ttl)
    except RedisError:
        pass

def cache_invalidate_books(ksiazka_id: Optional[int] = None):
    try:
        keys = [CACHE_ALL_BOOKS_KEY]
        if ksiazka_id is not None:
            keys.append(f"ksiazki:{ksiazka_id}")
        redis_client.delete(*keys)
    except RedisError:
        pass

def przekaz_kolejnej_osobie(cursor, ksiazka_id: int) -> Optional[int]:
    cursor.execute(
        """
        SELECT id FROM wypozyczenia
        WHERE ksiazka_id = %s AND status = 'zarezerwowane'
        ORDER BY data_wypozyczenia ASC, id ASC
        LIMIT 1;
        """,
        (ksiazka_id,),
    )
    nastepny = cursor.fetchone()
    if not nastepny:
        return None

    nastepny_id = nastepny["id"] if isinstance(nastepny, dict) else nastepny[0]
    cursor.execute(
        """
        UPDATE wypozyczenia
        SET status = 'gotowa_do_odbioru',
            typ = 'zarezerwowano',
            termin_zwrotu = CURRENT_TIMESTAMP + INTERVAL '48 hours'
        WHERE id = %s;
        """,
        (nastepny_id,),
    )
    return nastepny_id

def wygas_nieodebrane_rezerwacje(cursor) -> list:
    cursor.execute(
        """
        UPDATE wypozyczenia
        SET status = 'anulowane', termin_zwrotu = NULL
        WHERE status = 'gotowa_do_odbioru'
          AND termin_zwrotu IS NOT NULL
          AND termin_zwrotu < CURRENT_TIMESTAMP
        RETURNING ksiazka_id;
        """
    )
    wygasle = cursor.fetchall()
    zmienione_ksiazki = []
    for wiersz in wygasle:
        k_id = wiersz["ksiazka_id"] if isinstance(wiersz, dict) else wiersz[0]
        zmienione_ksiazki.append(k_id)
        przekaz_kolejnej_osobie(cursor, k_id)
    return zmienione_ksiazki

def hashuj_haslo(haslo: str) -> str:
    sol = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", haslo.encode("utf-8"), sol.encode("utf-8"), 100_000)
    return f"{sol}${dk.hex()}"

def weryfikuj_haslo(haslo: str, zapisany_hash: str) -> bool:
    if "$" not in zapisany_hash:
        return hmac.compare_digest(haslo, zapisany_hash)
    sol, hash_hex = zapisany_hash.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", haslo.encode("utf-8"), sol.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), hash_hex)

@app.on_event("startup")
def utworz_tabele():
    conn = polacz_z_db()
    cursor = conn.cursor()

    cursor.execute("SELECT pg_advisory_lock(123456);")      #zapobiega sytuacji, gdy 3 kontenery backendu próbują w ten samej milisekundzie tworzyć tabele i wywala to błędy
    try:
        #tabela książek

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ksiazki (
                id SERIAL PRIMARY KEY,
                tytul VARCHAR(255) NOT NULL,
                autor VARCHAR(255) NOT NULL,
                rok INTEGER NOT NULL,
                rodzaj VARCHAR(255) NOT NULL,
                kolor_okladki VARCHAR(7) DEFAULT '#8b131b'
            );
        """)

        #dodawanie na starcie książki początkowej

        cursor.execute("SELECT COUNT(*) FROM ksiazki;")
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                INSERT INTO ksiazki (id, tytul, autor, rok, rodzaj, kolor_okladki) VALUES 
                (1, 'Biblia', 'Jan Gutenberg', 1452, 'Książka', '#8b131b'),
                (2, 'Neuromancer', 'William Gibson', 1984, 'Książka', '#bf19b2'),
                (3, 'The Walking Dead', 'Robert Kirkman, Tony Moore', 2003, 'Komiks', '#96aef0'),
                (4, 'Człowiek z Wysokiego Zamku', 'Philip K. Dick', 1962, 'Książka', '#fc6f74'),
                (5, 'Pixel', 'Idea Ahead', 2023, 'Czasopismo', '#1b0e55'),
                (6, 'Ekrany', 'Wydawnictwo Ekrany', 2023, 'Czasopismo', '#80e9f4'),
                (7, 'Czy androidy śnią o elektrycznych owcach?', 'Philip K. Dick', 1968, 'Książka', '#3c664c'),
                (8, 'Ubik', 'Philip K. Dick', 1969, 'Książka', '#82f3d7'),
                (9, 'Trudno być bogiem', 'Arkadij i Borys Strugaccy', 1964, 'Książka', '#f71421'),
                (10, 'Punisher: Witaj powrotem, Frank', 'Garth Ennis, Steve Dillon', 2000, 'Komiks', '#2eefde'),
                (11, 'Piknik na skraju drogi', 'Arkadij i Borys Strugaccy', 1972, 'Książka', '#a1879f'),
                (12, 'Daredevil: Odrodzony', 'Frank Miller, David Mazzucchelli', 1986, 'Komiks', '#bc8524'),
                (13, 'Kino', 'Fundacja Kino', 2023, 'Czasopismo', '#ff2ac8'),
                (14, 'Modlitwa o Owena', 'John Irving', 1989, 'Książka', '#38940c'),
                (15, 'Sens', 'Wydawnictwo Zwierciadło', 2023, 'Czasopismo', '#fc4ffd'),
                (16, 'Regulamin tłoczni win', 'John Irving', 1985, 'Książka', '#1307fc'),
                (17, 'Świat według Garpa', 'John Irving', 1978, 'Książka', '#790362'),
                (18, 'Lód', 'Jacek Dukaj', 2007, 'Książka', '#d6c3ea'),
                (19, 'Inne pieśni', 'Jacek Dukaj', 2003, 'Książka', '#29d19f'),
                (20, 'Perfekcyjna niedoskonałość', 'Jacek Dukaj', 2004, 'Książka', '#e33671'),
                (21, 'X-Men: Mroczna Phoenix', 'Chris Claremont, John Byrne', 1980, 'Komiks', '#9335ac'),
                (22, 'Czarne oceany', 'Jacek Dukaj', 2001, 'Książka', '#c908b0'),
                (23, 'Ślepnąc od świateł', 'Jakub Żulczyk', 2014, 'Książka', '#c0a1fd'),
                (24, 'Spider-Man: Ostatnie łowy Kravena', 'J.M. DeMatteis, Mike Zeck', 1987, 'Komiks', '#8f4071'),
                (25, 'Charaktery', 'Forum Media Polska', 2023, 'Czasopismo', '#71dd65'),
                (26, 'Morfina', 'Szczepan Twardoch', 2012, 'Książka', '#b612c7'),
                (27, 'Król', 'Szczepan Twardoch', 2016, 'Książka', '#a506fd'),
                (28, 'Empuzjon', 'Olga Tokarczuk', 2022, 'Książka', '#199f5e'),
                (29, 'Prawiek i inne czasy', 'Olga Tokarczuk', 1996, 'Książka', '#0d05ef'),
                (30, 'Księgi Jakubowe', 'Olga Tokarczuk', 2014, 'Książka', '#f80f6f'),
                (31, 'Bieguni', 'Olga Tokarczuk', 2007, 'Książka', '#f59528'),
                (32, 'Znak', 'Społeczny Instytut Wydawniczy Znak', 2023, 'Czasopismo', '#5e3574'),
                (33, 'Stary człowiek i morze', 'Ernest Hemingway', 1952, 'Książka', '#83cfcd'),
                (34, 'Kod Da Vinci', 'Dan Brown', 2003, 'Książka', '#f514e1'),
                (35, 'Pismo. Magazyn opinii', 'Fundacja Pismo', 2023, 'Czasopismo', '#a14b10'),
                (36, 'Mężczyźni, którzy nienawidzą kobiet', 'Stieg Larsson', 2005, 'Książka', '#a9115d'),
                (37, 'Grona gniewu', 'John Steinbeck', 1939, 'Książka', '#dd95c7'),
                (38, 'Przekrój', 'Fundacja Przekrój', 2023, 'Czasopismo', '#7ec1e3'),
                (39, 'Imię róży', 'Umberto Eco', 1980, 'Książka', '#1232a8'),
                (40, 'Przeminęło z wiatrem', 'Margaret Mitchell', 1936, 'Książka', '#8c49c4'),
                (41, 'Hellboy: Nasienie zniszczenia', 'Mike Mignola', 1994, 'Komiks', '#167367'),
                (42, 'Wichrowe Wzgórza', 'Emily Brontë', 1847, 'Książka', '#c7115a'),
                (43, 'Duma i uprzedzenie', 'Jane Austen', 1813, 'Książka', '#73bfb1'),
                (44, 'Bracia Karamazow', 'Fiodor Dostojewski', 1880, 'Książka', '#cdac99'),
                (45, 'Sin City: Miasto grzechu', 'Frank Miller', 1991, 'Komiks', '#ae6f0f'),
                (46, 'Nowy wspaniały świat', 'Aldous Huxley', 1932, 'Książka', '#4fc86f'),
                (47, 'Tygodnik Powszechny', 'Tygodnik Powszechny Sp. z o.o.', 2023, 'Czasopismo', '#73417a'),
                (48, 'Sieci', 'Fratria', 2023, 'Czasopismo', '#79cf9d'),
                (49, 'Wielki Gatsby', 'F. Scott Fitzgerald', 1925, 'Książka', '#6f3a98'),
                (50, 'Do Rzeczy', 'Orle Pióro', 2023, 'Czasopismo', '#fafc37'),
                (51, 'Kaznodzieja', 'Garth Ennis, Steve Dillon', 1995, 'Komiks', '#c6b176'),
                (52, 'Wprost', 'AWR Wprost', 2023, 'Czasopismo', '#893953'),
                (53, 'Zabić drozda', 'Harper Lee', 1960, 'Książka', '#90169f'),
                (54, 'Persepolis', 'Marjane Satrapi', 2000, 'Komiks', '#404ce5'),
                (55, 'Lolita', 'Vladimir Nabokov', 1955, 'Książka', '#ae1fc7'),
                (56, 'Buszujący w zbożu', 'J.D. Salinger', 1951, 'Książka', '#4e47f4'),
                (57, 'Pachnidło', 'Patrick Süskind', 1985, 'Książka', '#f22615'),
                (58, 'Newsweek Polska', 'Ringier Axel Springer Polska', 2023, 'Czasopismo', '#8d6a48'),
                (59, 'Maus', 'Art Spiegelman', 1986, 'Komiks', '#0b3afa'),
                (60, 'Sandman: Preludia i nokturny', 'Neil Gaiman', 1989, 'Komiks', '#adf2f4'),
                (61, 'V jak vendetta', 'Alan Moore, David Lloyd', 1982, 'Komiks', '#5e138c'),
                (62, 'Alchemik', 'Paulo Coelho', 1988, 'Książka', '#a52399'),
                (63, 'Strażnicy', 'Alan Moore, Dave Gibbons', 1986, 'Komiks', '#17d0dc'),
                (64, 'Igrzyska śmierci', 'Suzanne Collins', 2008, 'Książka', '#7d20d3'),
                (65, 'Opowieści z Narnii: Lew, Czarownica i stara szafa', 'C.S. Lewis', 1950, 'Książka', '#e24e8b'),
                (66, 'Gra o tron', 'George R.R. Martin', 1996, 'Książka', '#42092f'),
                (67, 'Batman: Zabójczy żart', 'Alan Moore, Brian Bolland', 1988, 'Komiks', '#bc2c56'),
                (68, 'Złodziejka książek', 'Markus Zusak', 2005, 'Książka', '#e5243e'),
                (69, 'Sto lat samotności', 'Gabriel García Márquez', 1967, 'Książka', '#1d9a4c'),
                (70, 'Polityka', 'Polityka Sp. z o.o.', 2023, 'Czasopismo', '#797c2a'),
                (71, 'Smerfy: Czarne Smerfy', 'Peyo', 1963, 'Komiks', '#b246a1'),
                (72, 'Diuna', 'Frank Herbert', 1965, 'Książka', '#d72361'),
                (73, 'Cień wiatru', 'Carlos Ruiz Zafón', 2001, 'Książka', '#2786cd'),
                (74, 'Harry Potter i Kamień Filozoficzny', 'J.K. Rowling', 1997, 'Książka', '#daf3f1'),
                (75, 'Hobbit, czyli tam i z powrotem', 'J.R.R. Tolkien', 1937, 'Książka', '#8bc2b3'),
                (76, 'Władca Pierścieni: Drużyna Pierścienia', 'J.R.R. Tolkien', 1954, 'Książka', '#e6d3b1'),
                (77, 'National Geographic Polska', 'Burda Media Polska', 2023, 'Czasopismo', '#d47801'),
                (78, 'Mały Książę', 'Antoine de Saint-Exupéry', 1943, 'Książka', '#2200a0'),
                (79, 'Focus', 'Burda Media Polska', 2022, 'Czasopismo', '#7b6bb0'),
                (80, 'Folwark zwierzęcy', 'George Orwell', 1945, 'Książka', '#3b78db'),
                (81, 'Rok 1984', 'George Orwell', 1949, 'Książka', '#eb1789'),
                (82, 'Świat Nauki', 'Prószyński Media', 2023, 'Czasopismo', '#2b1d18'),
                (83, 'Tintin: Cygaro faraona', 'Hergé', 1934, 'Komiks', '#af35f1'),
                (84, 'Asteriks z Galij', 'René Goscinny, Albert Uderzo', 1961, 'Komiks', '#b40e64'),
                (85, 'Mistrz i Małgorzata', 'Michaił Bułhakow', 1967, 'Książka', '#b18652'),
                (86, 'Zbrodnia i kara', 'Fiodor Dostojewski', 1866, 'Książka', '#296a3a'),
                (87, 'Wiedza i Życie', 'Prószyński Media', 2023, 'Czasopismo', '#68b3c0'),
                (88, 'Chłopi', 'Władysław Reymont', 1904, 'Książka', '#1ebac5'),
                (89, 'Kaczor Donald', 'Egmont Polska', 2023, 'Czasopismo', '#20ef8d'),
                (90, 'Thorgal: Zdradzona czarodziejka', 'Grzegorz Rosiński, Jean Van Hamme', 1980, 'Komiks', '#4abd53'),
                (91, 'Wesele', 'Stanisław Wyspiański', 1901, 'Książka', '#436c32'),
                (92, 'Silmarillion', 'J.R.R Tolkien', '1977', 'Książka', '#72a83d'),
                (93, 'Dziady, cz. III', 'Adam Mickiewicz', 1832, 'Książka', '#2dc9f1'),
                (94, 'Ferdydurke', 'Witold Gombrowicz', 1937, 'Książka', '#1a092e'),
                (95, 'Quo Vadis', 'Henryk Sienkiewicz', 1896, 'Książka', '#8c6dc5'),
                (96, 'Kajko i Kokosz: Szkoła latania', 'Janusz Christa', 1975, 'Komiks', '#84f2fd'),
                (97, 'CD-Action', 'Wydawnictwo Bauer', 2023, 'Czasopismo', '#67ea7d'),
                (98, 'Lalka', 'Bolesław Prus', 1890, 'Książka', '#b933b8'),
                (99, 'Pan Tadeusz', 'Adam Mickiewicz', 1834, 'Książka', '#9f5539'),
                (100, 'Solaris', 'Stanisław Lem', 1961, 'Książka', '#fe14eb'),
                (101, 'Wiedźmin: Ostatnie życzenie', 'Andrzej Sapkowski', 1993, 'Książka', '#7372b2'),
                (102, 'Pan Samochodzik i templariusze', 'Zbigniew Nienacki', 1966, 'Książka', '#8b131b');
            """
            )

        #tabela użytkowników

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS uzytkownicy (
                id SERIAL PRIMARY KEY,
                login VARCHAR(6) UNIQUE NOT NULL,
                haslo VARCHAR(255) NOT NULL,
                rola VARCHAR(50) DEFAULT 'user'
            );
        """)

        #dodawanie na starcie konta admina

        cursor.execute("SELECT id, haslo FROM uzytkownicy WHERE login = 'admin';")
        admin_row = cursor.fetchone()
        if not admin_row:
            cursor.execute(
                "INSERT INTO uzytkownicy (login, haslo, rola) VALUES (%s, %s, %s);",
                ("admin", hashuj_haslo("admin1"), "admin"),
            )
        elif "$" not in admin_row[1]:
            cursor.execute(
                "UPDATE uzytkownicy SET haslo = %s WHERE id = %s;",
                (hashuj_haslo("admin1"), admin_row[0]),
            )

        #tabela wypożyczeń, REFERENCES tworzy klucz obcy, ON DELETE CASCADE powoduje efekt kaskadowy (usunięcie książki z tabeli usuwa z tej tabeli wpisy dotyczące tej książki) - zabezpieczenie przed błędami

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS wypozyczenia (
                id SERIAL PRIMARY KEY,
                ksiazka_id INTEGER NOT NULL REFERENCES ksiazki(id) ON DELETE CASCADE,
                uzytkownik_id INTEGER NOT NULL REFERENCES uzytkownicy(id) ON DELETE CASCADE,
                typ VARCHAR(255) NOT NULL,
                data_wypozyczenia TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        cursor.execute("""
            ALTER TABLE ksiazki
            ADD COLUMN IF NOT EXISTS liczba_egzemplarzy INTEGER NOT NULL DEFAULT 3;
        """)

        cursor.execute("""
            ALTER TABLE wypozyczenia
            ADD COLUMN IF NOT EXISTS status VARCHAR(30) NOT NULL DEFAULT 'wypozyczone',
            ADD COLUMN IF NOT EXISTS termin_zwrotu TIMESTAMP,
            ADD COLUMN IF NOT EXISTS data_zwrotu TIMESTAMP,
            ADD COLUMN IF NOT EXISTS kara NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
            ADD COLUMN IF NOT EXISTS kara_oplacona BOOLEAN NOT NULL DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS uwagi_zwrotu TEXT,
            ADD COLUMN IF NOT EXISTS sposob_oplacenia VARCHAR(20);
        """)

        #synchronizacja licznika dla tabeli książek
        cursor.execute("SELECT setval('ksiazki_id_seq', (SELECT MAX(id) FROM ksiazki));")

        #tabela historii zmian

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS historia_zmian (
            id SERIAL PRIMARY KEY,
            ksiazka_id INTEGER REFERENCES ksiazki(id) ON DELETE SET NULL,
            akcja VARCHAR(20) NOT NULL,
            wykonawca VARCHAR(100) NOT NULL DEFAULT 'admin',
            szczegoly TEXT,
            data_zmiany TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        conn.commit()

    finally:
        cursor.execute("SELECT pg_advisory_unlock(123456);")
        cursor.close()
        conn.close()

@app.get("/ksiazki")
def pobierz_ksiazki():
    cached = cache_get(CACHE_ALL_BOOKS_KEY)
    if cached is not None:
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="hit").inc()
        return cached
    
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor) #RealDictCursor zmienia wyniki SQL na słowniki i przez to FastAPI zamienia łatwo na JSON
    cursor.execute("""
        SELECT
            k.*,
            GREATEST(
                0,
                k.liczba_egzemplarzy - COUNT(w.id) FILTER (
                    WHERE w.status IN ('wypozyczone', 'oczekuje_na_zwrot', 'gotowa_do_odbioru')
                )
            ) AS dostepne_sztuki,
            COUNT(w.id) FILTER (WHERE w.status = 'zarezerwowane') AS dlugosc_kolejki
        FROM ksiazki k
        LEFT JOIN wypozyczenia w ON w.ksiazka_id = k.id
        GROUP BY k.id
        ORDER BY k.id;
    """)
    dane = cursor.fetchall()

    cursor.close()
    conn.close()

    cache_set(CACHE_ALL_BOOKS_KEY, dane)
    CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="miss").inc()
    return dane

@app.get("/ksiazki/{ksiazka_id}")
def pobierz_ksiazke(ksiazka_id: int):
    cache_key = f"ksiazki:{ksiazka_id}"
    cached = cache_get(cache_key)
    if cached is not None:
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="hit").inc()
        return cached

    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute("""
        SELECT
            k.*,
            GREATEST(
                0,
                k.liczba_egzemplarzy - COUNT(w.id) FILTER (
                    WHERE w.status IN ('wypozyczone', 'oczekuje_na_zwrot', 'gotowa_do_odbioru')
                )
            ) AS dostepne_sztuki,
            COUNT(w.id) FILTER (WHERE w.status = 'zarezerwowane') AS dlugosc_kolejki
        FROM ksiazki k
        LEFT JOIN wypozyczenia w ON w.ksiazka_id = k.id
        WHERE k.id = %s
        GROUP BY k.id;
    """, (ksiazka_id,))
    dane = cursor.fetchone()
    cursor.close()
    conn.close()

    if not dane:
        raise HTTPException(status_code=404, detail="Książka o podanym ID nie istnieje")

    cache_set(cache_key, dane)
    CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="miss").inc()
    return dane

@app.get("/uzytkownicy")
def pobierz_uzytkownikow():
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute("SELECT id, login, rola FROM uzytkownicy;")
    dane = cursor.fetchall()

    cursor.close()
    conn.close()
    return dane

@app.get("/health")
def health_check():
    try:
        conn = polacz_z_db()
        cursor = conn.cursor()
        cursor.execute("SELECT 1;")
        cursor.fetchone()
        cursor.close()
        conn.close()
        return {"status": "ok"}
    except Exception as e:
        raise HTTPException(status_code=503, detail="Baza danych nie odpowiada")

@app.post("/ksiazki", status_code=201)
def dodaj_ksiazke(ksiazka: NowaKsiazka):
    if ksiazka.tytul.strip() == "" or ksiazka.autor.strip() == "":
        raise HTTPException(status_code=400, detail="Tytuł albo autor nie może być pustym polem")
    if ksiazka.liczba_egzemplarzy < 1:
        raise HTTPException(status_code=400, detail="Liczba egzemplarzy musi wynosić co najmniej 1")

    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO ksiazki (tytul, autor, rok, rodzaj, kolor_okladki, liczba_egzemplarzy)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id;
        """,
        (ksiazka.tytul, ksiazka.autor, ksiazka.rok, ksiazka.rodzaj, ksiazka.kolor_okladki, ksiazka.liczba_egzemplarzy),
    )
    nowe_id = cursor.fetchone()[0]

    zapisz_historie(
        cursor,
        ksiazka_id=nowe_id,
        akcja="CREATE",
        szczegoly=f"Dodano pozycję: '{ksiazka.tytul}' ({ksiazka.autor}, {ksiazka.rok}, egzemplarze: {ksiazka.liczba_egzemplarzy})",
    )

    conn.commit()

    cache_invalidate_books()
    KSIAZKI_OPERACJE_TOTAL.labels(akcja="CREATE").inc()
    CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

    cursor.close()
    conn.close()
    return {
        "id": nowe_id,
        "tytul": ksiazka.tytul,
        "autor": ksiazka.autor,
        "rok": ksiazka.rok,
        "rodzaj": ksiazka.rodzaj,
        "kolor_okladki": ksiazka.kolor_okladki,
        "liczba_egzemplarzy": ksiazka.liczba_egzemplarzy,
    }

@app.delete("/ksiazki/{ksiazka_id}")
def usun_ksiazke(ksiazka_id: int):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute("DELETE FROM ksiazki WHERE id = %s RETURNING id, tytul, autor;", (ksiazka_id,))
    usunieta = cursor.fetchone()

    if not usunieta:
        cursor.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Książka o podanym ID nie istnieje")

    zapisz_historie(
        cursor,
        ksiazka_id=None,
        akcja="DELETE",
        szczegoly=f"Usunięto pozycję (ID {usunieta['id']}): '{usunieta['tytul']}' ({usunieta['autor']})",
    )

    conn.commit()

    cache_invalidate_books(ksiazka_id)
    KSIAZKI_OPERACJE_TOTAL.labels(akcja="DELETE").inc()
    CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

    cursor.close()
    conn.close()

    return {"status": "sukces", "usuniete_id": usunieta["id"]}

@app.put("/ksiazki/{ksiazka_id}")
def edytuj_ksiazke(ksiazka_id: int, ksiazka: NowaKsiazka):
    if ksiazka.tytul.strip() == "" or ksiazka.autor.strip() == "":
        raise HTTPException(status_code=400, detail="Tytuł albo autor nie może być pustym polem")
    if ksiazka.liczba_egzemplarzy < 1:
        raise HTTPException(status_code=400, detail="Liczba egzemplarzy musi wynosić co najmniej 1")

    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE ksiazki
        SET tytul = %s, autor = %s, rok = %s, rodzaj = %s, kolor_okladki = %s, liczba_egzemplarzy = %s
        WHERE id = %s
        RETURNING id;
        """,
        (ksiazka.tytul, ksiazka.autor, ksiazka.rok, ksiazka.rodzaj, ksiazka.kolor_okladki, ksiazka.liczba_egzemplarzy, ksiazka_id),
    )
    zaktualizowana = cursor.fetchone()

    if not zaktualizowana:
        cursor.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Książka o podanym ID nie istnieje")

    zapisz_historie(
        cursor,
        ksiazka_id=ksiazka_id,
        akcja="UPDATE",
        szczegoly=f"Zaktualizowano pozycję: '{ksiazka.tytul}' ({ksiazka.autor}, {ksiazka.rok}, egzemplarze: {ksiazka.liczba_egzemplarzy})",
    )

    conn.commit()

    cache_invalidate_books(ksiazka_id)
    KSIAZKI_OPERACJE_TOTAL.labels(akcja="UPDATE").inc()
    CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

    cursor.close()
    conn.close()
    return {
        "id": ksiazka_id,
        "tytul": ksiazka.tytul,
        "autor": ksiazka.autor,
        "rok": ksiazka.rok,
        "rodzaj": ksiazka.rodzaj,
        "kolor_okladki": ksiazka.kolor_okladki,
        "liczba_egzemplarzy": ksiazka.liczba_egzemplarzy,
    }

@app.post("/uzytkownicy", status_code=201)
def zarejestruj_uzytkownika(uzytkownik: NowyUzytkownik):
    conn = polacz_z_db()
    cursor = conn.cursor()

    cursor.execute("SELECT id FROM uzytkownicy WHERE login = %s;", (uzytkownik.login,))
    if cursor.fetchone(): #jeśli można pobrać z tabeli informacje o tym koncie - konto istnieje czyli login zajęty
        cursor.close()
        conn.close()
        raise HTTPException(status_code=400, detail="Ten login jest już zajęty")

    cursor.execute("INSERT INTO uzytkownicy (login, haslo) VALUES (%s, %s) RETURNING id, rola;",
        (uzytkownik.login, hashuj_haslo(uzytkownik.haslo)))

    wynik = cursor.fetchone()
    conn.commit()
    cursor.close()
    conn.close()
    return {"id": wynik[0], "login": uzytkownik.login, "rola": wynik[1]}

@app.post("/logowanie")
def zaloguj_uzytkownika(dane: DaneLogowania):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)

    cursor.execute(
        "SELECT id, login, haslo, rola FROM uzytkownicy WHERE login = %s;",
        (dane.login,),
    )
    uzytkownik = cursor.fetchone()

    if not uzytkownik or not weryfikuj_haslo(dane.haslo, uzytkownik["haslo"]):
        cursor.close()
        conn.close()
        LOGOWANIA_TOTAL.labels(wynik="blad").inc()
        raise HTTPException(status_code=401, detail="Nieprawidłowy login lub hasło")

    if "$" not in uzytkownik["haslo"]:
        cursor.execute(
            "UPDATE uzytkownicy SET haslo = %s WHERE id = %s;",
            (hashuj_haslo(dane.haslo), uzytkownik["id"]),
        )
        conn.commit()

    cursor.close()
    conn.close()
    LOGOWANIA_TOTAL.labels(wynik="sukces").inc()
    return {
        "id": uzytkownik["id"],
        "login": uzytkownik["login"],
        "rola": uzytkownik["rola"],
    }

@app.get("/wypozyczenia")
def pobierz_wszystkie_wypozyczenia(status: Optional[str] = None):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        zmienione = wygas_nieodebrane_rezerwacje(cursor)
        if zmienione:
            conn.commit()
            for k_id in set(zmienione):
                cache_invalidate_books(k_id)

        warunek = ""
        parametry = []
        if status:
            warunek = "WHERE w.status = %s"
            parametry.append(status.strip())

        cursor.execute(
            f"""
            SELECT
                w.id, w.ksiazka_id, k.tytul, w.uzytkownik_id, u.login,
                w.typ, w.status, w.data_wypozyczenia, w.termin_zwrotu,
                w.data_zwrotu, w.kara, w.kara_oplacona, w.uwagi_zwrotu, w.sposob_oplacenia,
                CASE
                    WHEN w.status = 'wypozyczone' AND w.termin_zwrotu < CURRENT_TIMESTAMP
                    THEN ROUND(GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - w.termin_zwrotu)) / 86400)) * 1.00, 2)
                    ELSE w.kara
                END AS kara_biezaca
            FROM wypozyczenia w
            JOIN ksiazki k ON w.ksiazka_id = k.id
            JOIN uzytkownicy u ON w.uzytkownik_id = u.id
            {warunek}
            ORDER BY w.data_wypozyczenia DESC, w.id DESC;
            """,
            tuple(parametry),
        )
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

@app.get("/wypozyczenia/{uzytkownik_id}")
def pobierz_wypozyczenia_uzytkownika(uzytkownik_id: int):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        zmienione = wygas_nieodebrane_rezerwacje(cursor)
        if zmienione:
            conn.commit()
            for k_id in set(zmienione):
                cache_invalidate_books(k_id)

        cursor.execute("SELECT id FROM uzytkownicy WHERE id = %s;", (uzytkownik_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Użytkownik o podanym ID nie istnieje")

        cursor.execute(
            """
            SELECT
                w.id, w.ksiazka_id, k.tytul, w.typ, w.status,
                w.data_wypozyczenia, w.termin_zwrotu, w.data_zwrotu,
                w.kara, w.kara_oplacona, w.uwagi_zwrotu, w.sposob_oplacenia,
                CASE
                    WHEN w.status = 'wypozyczone' AND w.termin_zwrotu < CURRENT_TIMESTAMP
                    THEN ROUND(GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - w.termin_zwrotu)) / 86400)) * 1.00, 2)
                    ELSE w.kara
                END AS kara_biezaca
            FROM wypozyczenia w
            JOIN ksiazki k ON w.ksiazka_id = k.id
            WHERE w.uzytkownik_id = %s
            ORDER BY w.data_wypozyczenia DESC, w.id DESC;
            """,
            (uzytkownik_id,),
        )
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia", status_code=201)
def dodaj_wypozyczenie(wypoz: NoweWypozyczenie):
    conn = polacz_z_db()
    cursor = conn.cursor()

    try:
        # 0. Wygaszenie przeterminowanych rezerwacji przed sprawdzeniem dostępności
        zmienione = wygas_nieodebrane_rezerwacje(cursor)
        if zmienione:
            conn.commit()
            for k_id in set(zmienione):
                cache_invalidate_books(k_id)
        # 1. Sprawdzenie użytkownika i blokada dla admina
        cursor.execute("SELECT rola FROM uzytkownicy WHERE id = %s;", (wypoz.uzytkownik_id,))
        user_row = cursor.fetchone()
        if not user_row:
            raise HTTPException(status_code=400, detail="Nie ma takiego użytkownika w bazie")
        if user_row[0] == "admin":
            raise HTTPException(status_code=403, detail="Konto bibliotekarza (admin) nie może wypożyczać ani rezerwować książek.")

        # 2. Blokada dla użytkowników z nieopłaconymi karami
        cursor.execute(
            """
            SELECT 1 FROM wypozyczenia
            WHERE uzytkownik_id = %s AND kara > 0 AND kara_oplacona = FALSE
            LIMIT 1;
            """,
            (wypoz.uzytkownik_id,),
        )
        if cursor.fetchone() is not None:
            raise HTTPException(status_code=403, detail="Masz nieopłacone kary. Ureguluj zaległości przed kolejnym wypożyczeniem.")

        # 3. Sprawdzenie czy książka istnieje i ile ma egzemplarzy
        cursor.execute("SELECT liczba_egzemplarzy FROM ksiazki WHERE id = %s;", (wypoz.ksiazka_id,))
        book_row = cursor.fetchone()
        if not book_row:
            raise HTTPException(status_code=400, detail="Nie ma takiej książki w bazie")
        liczba_egzemplarzy = book_row[0]

        # 4. Blokada aktywnego duplikatu tej samej książki
        cursor.execute(
            """
            SELECT 1 FROM wypozyczenia
            WHERE ksiazka_id = %s AND uzytkownik_id = %s
              AND status IN ('wypozyczone', 'zarezerwowane', 'gotowa_do_odbioru', 'oczekuje_na_zwrot')
            LIMIT 1;
            """,
            (wypoz.ksiazka_id, wypoz.uzytkownik_id),
        )
        if cursor.fetchone() is not None:
            raise HTTPException(status_code=400, detail="Masz już tę pozycję na liście wypożyczeń lub rezerwacji.")

        # 5. Wyliczenie dostępności i wybór statusu (wypożyczenie vs kolejka)
        cursor.execute(
            """
            SELECT COUNT(*) FROM wypozyczenia
            WHERE ksiazka_id = %s
              AND status IN ('wypozyczone', 'oczekuje_na_zwrot', 'gotowa_do_odbioru');
            """,
            (wypoz.ksiazka_id,),
        )
        zajete = cursor.fetchone()[0]
        dostepne = max(0, liczba_egzemplarzy - zajete)

        if dostepne >= 1:
            status = "wypozyczone"
            typ_opis = "wypożyczono"
            cursor.execute(
                """
                INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, termin_zwrotu)
                VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP + INTERVAL '14 days')
                RETURNING id, termin_zwrotu;
                """,
                (wypoz.ksiazka_id, wypoz.uzytkownik_id, typ_opis, status),
            )
        else:
            status = "zarezerwowane"
            typ_opis = "zarezerwowano"
            cursor.execute(
                """
                INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, termin_zwrotu)
                VALUES (%s, %s, %s, %s, NULL)
                RETURNING id, termin_zwrotu;
                """,
                (wypoz.ksiazka_id, wypoz.uzytkownik_id, typ_opis, status),
            )

        nowe_id, termin_zwrotu = cursor.fetchone()
        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(
            akcja="wypozyczenie" if status == "wypozyczone" else "rezerwacja"
        ).inc()

        cache_invalidate_books(wypoz.ksiazka_id)
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

        return {
            "id": nowe_id,
            "ksiazka_id": wypoz.ksiazka_id,
            "uzytkownik_id": wypoz.uzytkownik_id,
            "typ": typ_opis,
            "status": status,
            "termin_zwrotu": termin_zwrotu,
        }
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia/{wypozyczenie_id}/potwierdz")
def potwierdz_odbior(wypozyczenie_id: int):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        zmienione = wygas_nieodebrane_rezerwacje(cursor)
        if zmienione:
            conn.commit()
            for k_id in set(zmienione):
                cache_invalidate_books(k_id)

        cursor.execute(
            "SELECT id, ksiazka_id, status FROM wypozyczenia WHERE id = %s;",
            (wypozyczenie_id,),
        )
        wypoz = cursor.fetchone()
        if not wypoz:
            raise HTTPException(status_code=404, detail="Wypożyczenie o podanym ID nie istnieje")
        if wypoz["status"] != "gotowa_do_odbioru":
            raise HTTPException(status_code=400, detail="Można potwierdzić tylko pozycję ze statusem 'gotowa_do_odbioru'.")

        cursor.execute(
            """
            UPDATE wypozyczenia
            SET status = 'wypozyczone',
                typ = 'wypożyczono',
                termin_zwrotu = CURRENT_TIMESTAMP + INTERVAL '14 days'
            WHERE id = %s
            RETURNING termin_zwrotu;
            """,
            (wypozyczenie_id,),
        )
        termin_zwrotu = cursor.fetchone()["termin_zwrotu"]
        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(akcja="potwierdzenie").inc()
        cache_invalidate_books(wypoz["ksiazka_id"])
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

        return {
            "id": wypozyczenie_id,
            "status": "wypozyczone",
            "termin_zwrotu": termin_zwrotu,
        }
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia/{wypozyczenie_id}/anuluj")
def anuluj_rezerwacje(wypozyczenie_id: int):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cursor.execute(
            "SELECT id, ksiazka_id, status FROM wypozyczenia WHERE id = %s;",
            (wypozyczenie_id,),
        )
        wypoz = cursor.fetchone()
        if not wypoz:
            raise HTTPException(status_code=404, detail="Wypożyczenie o podanym ID nie istnieje")
        if wypoz["status"] not in ("zarezerwowane", "gotowa_do_odbioru"):
            raise HTTPException(status_code=400, detail="Można anulować tylko aktywną rezerwację lub pozycję gotową do odbioru.")

        cursor.execute(
            """
            UPDATE wypozyczenia
            SET status = 'anulowane', termin_zwrotu = NULL
            WHERE id = %s;
            """,
            (wypozyczenie_id,),
        )

        if wypoz["status"] == "gotowa_do_odbioru":
            przekaz_kolejnej_osobie(cursor, wypoz["ksiazka_id"])

        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(akcja="anulowanie").inc()
        cache_invalidate_books(wypoz["ksiazka_id"])
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

        return {"id": wypozyczenie_id, "status": "anulowane"}
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia/{wypozyczenie_id}/zglos-zwrot")
def zglos_zwrot(wypozyczenie_id: int, dane: Optional[ZgloszenieZwrotu] = None):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cursor.execute(
            """
            SELECT id, ksiazka_id, uzytkownik_id, status, termin_zwrotu
            FROM wypozyczenia
            WHERE id = %s;
            """,
            (wypozyczenie_id,),
        )
        wypoz = cursor.fetchone()
        if not wypoz:
            raise HTTPException(status_code=404, detail="Wypożyczenie o podanym ID nie istnieje")

        if dane and dane.uzytkownik_id is not None and wypoz["uzytkownik_id"] != dane.uzytkownik_id:
            raise HTTPException(status_code=403, detail="Możesz zgłosić zwrot tylko własnego wypożyczenia.")

        if wypoz["status"] != "wypozyczone":
            raise HTTPException(status_code=400, detail="Można zgłosić zwrot tylko dla pozycji ze statusem 'wypozyczone'.")

        cursor.execute(
            """
            UPDATE wypozyczenia
            SET status = 'oczekuje_na_zwrot',
                data_zwrotu = CURRENT_TIMESTAMP,
                kara = CASE
                    WHEN termin_zwrotu IS NOT NULL AND termin_zwrotu < CURRENT_TIMESTAMP
                    THEN ROUND(GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - termin_zwrotu)) / 86400)) * 1.00, 2)
                    ELSE 0.00
                END
            WHERE id = %s
            RETURNING data_zwrotu, kara;
            """,
            (wypozyczenie_id,),
        )
        wynik = cursor.fetchone()
        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(akcja="zgloszenie_zwrotu").inc()
        return {
            "id": wypozyczenie_id,
            "status": "oczekuje_na_zwrot",
            "data_zwrotu": wynik["data_zwrotu"],
            "kara_za_spoznienie": float(wynik["kara"]),
        }
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia/{wypozyczenie_id}/przyjmij-zwrot")
def przyjmij_zwrot(wypozyczenie_id: int, dane: Optional[PrzyjecieZwrotu] = None):
    dane = dane or PrzyjecieZwrotu()
    if dane.kara_dodatkowa < 0:
        raise HTTPException(status_code=400, detail="Kara dodatkowa nie może być ujemna.")

    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        if dane.admin_id is not None:
            cursor.execute("SELECT rola FROM uzytkownicy WHERE id = %s;", (dane.admin_id,))
            admin_row = cursor.fetchone()
            if not admin_row or admin_row["rola"] != "admin":
                raise HTTPException(status_code=403, detail="Tylko bibliotekarz (admin) może przyjąć zwrot książki.")

        cursor.execute(
            "SELECT id, ksiazka_id, status FROM wypozyczenia WHERE id = %s;",
            (wypozyczenie_id,),
        )
        wypoz = cursor.fetchone()
        if not wypoz:
            raise HTTPException(status_code=404, detail="Wypożyczenie o podanym ID nie istnieje")

        if wypoz["status"] != "oczekuje_na_zwrot":
            raise HTTPException(status_code=400, detail="Można przyjąć zwrot tylko dla pozycji ze statusem 'oczekuje_na_zwrot'.")

        uwagi_clean = dane.uwagi.strip() if dane.uwagi and dane.uwagi.strip() else None

        cursor.execute(
            """
            UPDATE wypozyczenia
            SET status = 'zwrocone',
                kara = ROUND(kara + %s::numeric, 2),
                uwagi_zwrotu = %s
            WHERE id = %s
            RETURNING kara, uwagi_zwrotu;
            """,
            (dane.kara_dodatkowa, uwagi_clean, wypozyczenie_id),
        )
        wynik = cursor.fetchone()

        nastepny_id = przekaz_kolejnej_osobie(cursor, wypoz["ksiazka_id"])

        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(akcja="zwrot").inc()
        cache_invalidate_books(wypoz["ksiazka_id"])
        CACHE_ZDARZENIA_TOTAL.labels(zdarzenie="invalidate").inc()

        return {
            "id": wypozyczenie_id,
            "status": "zwrocone",
            "kara_calkowita": float(wynik["kara"]),
            "uwagi_zwrotu": wynik["uwagi_zwrotu"],
            "przekazano_wypozyczeniu_id": nastepny_id,
        }
    finally:
        cursor.close()
        conn.close()

@app.post("/wypozyczenia/{wypozyczenie_id}/oplac-kare")
def oplac_kare(wypozyczenie_id: int, dane: OplacenieKary):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    try:
        cursor.execute(
            "SELECT id, rola FROM uzytkownicy WHERE id = %s;",
            (dane.wykonawca_id,),
        )
        wykonawca = cursor.fetchone()
        if not wykonawca:
            raise HTTPException(status_code=404, detail="Użytkownik wykonujący operację nie istnieje")

        cursor.execute(
            """
            SELECT id, uzytkownik_id, kara, kara_oplacona
            FROM wypozyczenia
            WHERE id = %s;
            """,
            (wypozyczenie_id,),
        )
        wypoz = cursor.fetchone()
        if not wypoz:
            raise HTTPException(status_code=404, detail="Wypożyczenie o podanym ID nie istnieje")

        if wykonawca["rola"] == "admin":
            sposob = "bibliotekarz"
        elif wypoz["uzytkownik_id"] == dane.wykonawca_id:
            sposob = "online"
        else:
            raise HTTPException(
                status_code=403,
                detail="Możesz opłacić tylko własną karę lub zdjąć ją jako bibliotekarz (admin).",
            )

        if float(wypoz["kara"]) <= 0:
            raise HTTPException(status_code=400, detail="To wypożyczenie nie ma naliczonej kary do opłacenia.")

        if wypoz["kara_oplacona"]:
            raise HTTPException(status_code=400, detail="Kara dla tego wypożyczenia została już opłacona.")

        cursor.execute(
            """
            UPDATE wypozyczenia
            SET kara_oplacona = TRUE,
                sposob_oplacenia = %s
            WHERE id = %s;
            """,
            (sposob, wypozyczenie_id),
        )
        conn.commit()
        WYPOZYCZENIA_OPERACJE_TOTAL.labels(akcja="oplacenie_kary").inc()

        return {
            "id": wypozyczenie_id,
            "kara": float(wypoz["kara"]),
            "kara_oplacona": True,
            "sposob_oplacenia": sposob,
        }
    finally:
        cursor.close()
        conn.close() 

@app.get("/ksiazki/{ksiazka_id}/history")
def pobierz_historie_ksiazek(ksiazka_id: int):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)

    cursor.execute("SELECT id FROM ksiazki WHERE id = %s;", (ksiazka_id,))
    if not cursor.fetchone():
        cursor.close()
        conn.close()
        raise HTTPException(status_code=404, detail="Książka o podanym ID nie istnieje")

    cursor.execute(
        """
        SELECT id, ksiazka_id, akcja, wykonawca, szczegoly, data_zmiany
        FROM historia_zmian
        WHERE ksiazka_id = %s
        ORDER BY data_zmiany DESC, id DESC;
        """,
        (ksiazka_id,),
    )

    historia = cursor.fetchall()
    cursor.close()
    conn.close()
    return historia

@app.get("/historia")
def pobierz_cala_historie(
    ksiazka_id: Optional[int] = None,
    akcja: Optional[str] = None,
    wykonawca: Optional[str] = None,
    data_od: Optional[str] = None,
    data_do: Optional[str] = None,
):
    conn = polacz_z_db()
    cursor = conn.cursor(cursor_factory=RealDictCursor)

    warunki = []
    parametry = []

    if ksiazka_id is not None:
        warunki.append("ksiazka_id = %s")
        parametry.append(ksiazka_id)

    if akcja:
        warunki.append("UPPER(akcja) = UPPER(%s)")
        parametry.append(akcja.strip())

    if wykonawca:
        warunki.append("wykonawca ILIKE %s")
        parametry.append(f"%{wykonawca.strip()}%")

    if data_od:
        warunki.append("data_zmiany::date >= %s")
        parametry.append(data_od)

    if data_do:
        warunki.append("data_zmiany::date <= %s")
        parametry.append(data_do)

    zapytanie = """
        SELECT id, ksiazka_id, akcja, wykonawca, szczegoly, data_zmiany
        FROM historia_zmian
    """

    if warunki:
        zapytanie += " WHERE " + " AND ".join(warunki)

    zapytanie += " ORDER BY data_zmiany DESC, id DESC;"

    try:
        cursor.execute(zapytanie, tuple(parametry))
        historia = cursor.fetchall()
    except (psycopg2.errors.InvalidDatetimeFormat, psycopg2.errors.DatetimeFieldOverflow):
        conn.rollback()
        cursor.close()
        conn.close()
        raise HTTPException(status_code=400, detail="Nieprawidłowy format daty (użyj RRRR-MM-DD)")
    cursor.close()
    conn.close()
    return historia


# docker compose up --build -d
# docker-compose down -v

# Dodanie danych testowych dla prezentacji:
# Get-Content demo_seed.sql | docker compose exec -T database sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

# Wyszyczenie cache:
# docker compose exec redis redis-cli FLUSHDB