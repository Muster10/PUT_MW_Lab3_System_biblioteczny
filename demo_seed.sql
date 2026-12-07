-- 1. Konta testowe (hasła bez '$' zahashują się automatycznie przy pierwszym logowaniu)
INSERT INTO uzytkownicy (login, haslo, rola)
VALUES
    ('user1', 'haslo1', 'user'),
    ('user2', 'haslo2', 'user'),
    ('user3', 'haslo3', 'user')
ON CONFLICT (login) DO NOTHING;

-- 2. Książka z 1 egzemplarzem (ID 1: Biblia) -> szybki pokaz kolejki FIFO (Wypożycz -> Zarezerwuj)
UPDATE ksiazki
SET liczba_egzemplarzy = 1
WHERE id = 1;

-- 3. Czyszczenie poprzednich wypożyczeń kont testowych (reset po próbie generalnej)
DELETE FROM wypozyczenia
WHERE uzytkownik_id IN (SELECT id FROM uzytkownicy WHERE login IN ('user1', 'user2', 'user3'));

-- 4. USER1: Przetrzymane wypożyczenie (ID 2: Neuromancer, 5 dni po terminie -> 5.00 PLN kary)
INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia, termin_zwrotu)
VALUES (
    2,
    (SELECT id FROM uzytkownicy WHERE login = 'user1'),
    'wypożyczono',
    'wypozyczone',
    CURRENT_TIMESTAMP - INTERVAL '19 days',
    CURRENT_TIMESTAMP - INTERVAL '5 days'
);

-- 5. USER3 (tło do zwroty.html): Zwrot oczekujący na weryfikację (sekcja 1 w zwroty.html)
INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia, termin_zwrotu, data_zwrotu, kara)
VALUES (
    3,
    (SELECT id FROM uzytkownicy WHERE login = 'user3'),
    'wypożyczono',
    'oczekuje_na_zwrot',
    CURRENT_TIMESTAMP - INTERVAL '16 days',
    CURRENT_TIMESTAMP - INTERVAL '2 days',
    CURRENT_TIMESTAMP - INTERVAL '2 hours',
    2.00
);

-- 6. USER3 (tło do zwroty.html): Nieopłacona kara za uszkodzenie (sekcja 2 w zwroty.html)
INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia, termin_zwrotu, data_zwrotu, kara, kara_oplacona, uwagi_zwrotu)
VALUES (
    4,
    (SELECT id FROM uzytkownicy WHERE login = 'user3'),
    'wypożyczono',
    'zwrocone',
    CURRENT_TIMESTAMP - INTERVAL '25 days',
    CURRENT_TIMESTAMP - INTERVAL '11 days',
    CURRENT_TIMESTAMP - INTERVAL '10 days',
    15.00,
    FALSE,
    'Uszkodzona okladka i zagiete strony'
);

-- 7. USER3 (tło do zwroty.html): Opłacona kara i anulowana rezerwacja (sekcja 3 w zwroty.html)
INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia, termin_zwrotu, data_zwrotu, kara, kara_oplacona, sposob_oplacenia)
VALUES (
    5,
    (SELECT id FROM uzytkownicy WHERE login = 'user3'),
    'wypożyczono',
    'zwrocone',
    CURRENT_TIMESTAMP - INTERVAL '30 days',
    CURRENT_TIMESTAMP - INTERVAL '16 days',
    CURRENT_TIMESTAMP - INTERVAL '13 days',
    3.00,
    TRUE,
    'online'
);

INSERT INTO wypozyczenia (ksiazka_id, uzytkownik_id, typ, status, data_wypozyczenia)
VALUES (
    7,
    (SELECT id FROM uzytkownicy WHERE login = 'user3'),
    'zarezerwowano',
    'anulowane',
    CURRENT_TIMESTAMP - INTERVAL '4 days'
);

-- 8. Przykładowa historia zmian (wypełnia historia.html i przycisk Historia przy Biblii)
DELETE FROM historia_zmian;

INSERT INTO historia_zmian (ksiazka_id, akcja, wykonawca, szczegoly, data_zmiany)
VALUES
    (1, 'UPDATE', 'admin', 'Zaktualizowano pozycje: ''Biblia'' (Jan Gutenberg, 1452, egzemplarze: 1)', CURRENT_TIMESTAMP - INTERVAL '3 hours'),
    (2, 'UPDATE', 'admin', 'Zaktualizowano pozycje: ''Neuromancer'' (William Gibson, 1984, egzemplarze: 3)', CURRENT_TIMESTAMP - INTERVAL '2 days'),
    (102, 'CREATE', 'admin', 'Dodano pozycje: ''Pan Samochodzik i templariusze'' (Zbigniew Nienacki, 1966, egzemplarze: 3)', CURRENT_TIMESTAMP - INTERVAL '5 days'),
    (NULL, 'DELETE', 'admin', 'Usunieto pozycje (ID 999): ''Stary katalog testowy'' (Autor Nieznany)', CURRENT_TIMESTAMP - INTERVAL '7 days');