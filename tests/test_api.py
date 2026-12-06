from unittest.mock import patch
import pytest
from datetime import date, timedelta
from main import app, polacz_z_db

def test_health_ok(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

def test_health_db_error(client):
    with patch("main.polacz_z_db", side_effect=Exception("DB down")):
        res = client.get("/health")
    assert res.status_code == 503

def test_get_ksiazki(client):
    res = client.get("/ksiazki")
    assert res.status_code == 200
    dane = res.json()
    assert isinstance(dane, list)
    assert len(dane) >= 1


def test_get_ksiazka_by_id_ok(client):
    res = client.get("/ksiazki/1")
    assert res.status_code == 200
    assert res.json()["id"] == 1


def test_get_ksiazka_by_id_not_found(client):
    res = client.get("/ksiazki/999999")
    assert res.status_code == 404


def test_create_ksiazka_ok(client):
    payload = {
        "tytul": "[TEST] Diuna Testowa",
        "autor": "[TEST] Frank Herbert",
        "rok": 1965,
        "rodzaj": "Książka",
        "kolor_okladki": "#8b131b",
    }
    res = client.post("/ksiazki", json=payload)
    assert res.status_code == 201
    dane = res.json()
    assert dane["tytul"] == payload["tytul"]
    assert "id" in dane


def test_create_ksiazka_empty_fields_400(client):
    payload = {
        "tytul": "   ",
        "autor": "",
        "rok": 2020,
        "rodzaj": "Książka",
    }
    res = client.post("/ksiazki", json=payload)
    assert res.status_code == 400


def test_update_ksiazka_ok(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Przed edycją",
            "autor": "[TEST] Autor",
            "rok": 2000,
            "rodzaj": "Książka",
        },
    ).json()

    res = client.put(
        f"/ksiazki/{utworzona['id']}",
        json={
            "tytul": "[TEST] Po edycji",
            "autor": "[TEST] Autor",
            "rok": 2001,
            "rodzaj": "Książka",
            "kolor_okladki": "#123456",
        },
    )
    assert res.status_code == 200
    assert res.json()["tytul"] == "[TEST] Po edycji"
    assert res.json()["rok"] == 2001


def test_update_ksiazka_not_found_404(client):
    res = client.put(
        "/ksiazki/999999",
        json={
            "tytul": "[TEST] Brak",
            "autor": "[TEST] Brak",
            "rok": 2000,
            "rodzaj": "Książka",
        },
    )
    assert res.status_code == 404


def test_delete_ksiazka_ok(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Do usunięcia",
            "autor": "[TEST] Autor",
            "rok": 1999,
            "rodzaj": "Komiks",
        },
    ).json()

    res = client.delete(f"/ksiazki/{utworzona['id']}")
    assert res.status_code == 200
    assert res.json()["usuniete_id"] == utworzona["id"]

    po_usunieciu = client.get(f"/ksiazki/{utworzona['id']}")
    assert po_usunieciu.status_code == 404


def test_delete_ksiazka_not_found_404(client):
    res = client.delete("/ksiazki/999999")
    assert res.status_code == 404


def test_historia_zmian_create_update_delete(client):
    utworzona = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Historia Książki",
            "autor": "[TEST] Tester",
            "rok": 2024,
            "rodzaj": "Książka",
        },
    )
    assert utworzona.status_code == 201
    book_id = utworzona.json()["id"]

    edytowana = client.put(
        f"/ksiazki/{book_id}",
        json={
            "tytul": "[TEST] Historia Książki v2",
            "autor": "[TEST] Tester",
            "rok": 2025,
            "rodzaj": "Książka",
            "kolor_okladki": "#8b131b",
        },
    )
    assert edytowana.status_code == 200

    historia_res = client.get(f"/ksiazki/{book_id}/history")
    assert historia_res.status_code == 200
    wpisy = historia_res.json()
    akcje = [w["akcja"] for w in wpisy]
    assert "CREATE" in akcje
    assert "UPDATE" in akcje

    usunieta = client.delete(f"/ksiazki/{book_id}")
    assert usunieta.status_code == 200

    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT akcja FROM historia_zmian WHERE akcja = 'DELETE' AND szczegoly LIKE %s;",
        ("%[TEST] Historia Książki v2%",),
    )
    wpis_delete = cursor.fetchone()
    cursor.close()
    conn.close()
    assert wpis_delete is not None


def test_historia_ksiazki_not_found_404(client):
    res = client.get("/ksiazki/999999/history")
    assert res.status_code == 404



def test_get_uzytkownicy(client):
    res = client.get("/uzytkownicy")
    assert res.status_code == 200
    dane = res.json()
    assert isinstance(dane, list)
    assert any(u["login"] == "admin" for u in dane)


def test_register_and_login_ok(client):
    reg = client.post("/uzytkownicy", json={"login": "uzyt1", "haslo": "haslo123"})
    assert reg.status_code == 201
    assert reg.json()["login"] == "uzyt1"
    assert reg.json()["rola"] == "user"

    login = client.post("/logowanie", json={"login": "uzyt1", "haslo": "haslo123"})
    assert login.status_code == 200
    assert login.json()["login"] == "uzyt1"


def test_register_duplicate_login_400(client):
    client.post("/uzytkownicy", json={"login": "uzyt2", "haslo": "haslo123"})
    dup = client.post("/uzytkownicy", json={"login": "uzyt2", "haslo": "haslo123"})
    assert dup.status_code == 400


def test_login_invalid_credentials_401(client):
    res = client.post("/logowanie", json={"login": "admin", "haslo": "zle_haslo"})
    assert res.status_code == 401



def test_wypozyczenia_flow_and_duplicate_400(client):
    user = client.post("/uzytkownicy", json={"login": "uzyt3", "haslo": "haslo123"}).json()
    book = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Wypożyczana",
            "autor": "[TEST] Autor",
            "rok": 2020,
            "rodzaj": "Książka",
        },
    ).json()

    utworzone = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": book["id"], "uzytkownik_id": user["id"], "typ": "wypożyczono"},
    )
    assert utworzone.status_code == 201

    duplikat = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": book["id"], "uzytkownik_id": user["id"], "typ": "wypożyczono"},
    )
    assert duplikat.status_code == 400

    lista = client.get(f"/wypozyczenia/{user['id']}")
    assert lista.status_code == 200
    assert len(lista.json()) == 1
    assert lista.json()[0]["tytul"] == "[TEST] Wypożyczana"


def test_wypozyczenia_fk_error_400(client):
    res = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": 999999, "uzytkownik_id": 999999, "typ": "wypożyczono"},
    )
    assert res.status_code == 400


def test_get_wypozyczenia_user_not_found_404(client):
    res = client.get("/wypozyczenia/999999")
    assert res.status_code == 404

def test_pobierz_cala_historie_i_filtry(client):
    res_create = client.post("/ksiazki", json={
        "tytul": "[TEST] Historia Pelna",
        "autor": "[TEST] Autor Testowy",
        "rok": 2025,
        "rodzaj": "Książka",
        "kolor_okladki": "#8b131b",
    })
    assert res_create.status_code == 201
    ksiazka_id = res_create.json()["id"]

    res_update = client.put(f"/ksiazki/{ksiazka_id}", json={
        "tytul": "[TEST] Historia Edytowana",
        "autor": "[TEST] Autor Testowy",
        "rok": 2026,
        "rodzaj": "Książka",
        "kolor_okladki": "#111111",
    })
    assert res_update.status_code == 200

    res_by_id = client.get(f"/historia?ksiazka_id={ksiazka_id}")
    assert res_by_id.status_code == 200
    wpisy_id = res_by_id.json()
    assert len(wpisy_id) >= 2
    assert all(w["ksiazka_id"] == ksiazka_id for w in wpisy_id)

    res_delete = client.delete(f"/ksiazki/{ksiazka_id}")
    assert res_delete.status_code == 200

    res_all = client.get("/historia")
    assert res_all.status_code == 200
    assert len(res_all.json()) >= 3

    res_del = client.get("/historia?akcja=delete")
    assert res_del.status_code == 200
    wpisy_del = res_del.json()
    assert len(wpisy_del) >= 1
    assert all(w["akcja"] == "DELETE" for w in wpisy_del)

    res_wyk = client.get("/historia?wykonawca=adm")
    assert res_wyk.status_code == 200
    wpisy_wyk = res_wyk.json()
    assert len(wpisy_wyk) >= 1
    assert all("adm" in w["wykonawca"].lower() for w in wpisy_wyk)

    wczoraj = (date.today() - timedelta(days=1)).isoformat()
    jutro = (date.today() + timedelta(days=1)).isoformat()
    res_daty = client.get(f"/historia?data_od={wczoraj}&data_do={jutro}")
    assert res_daty.status_code == 200
    assert len(res_daty.json()) >= 1


def test_historia_niepoprawny_format_daty(client):
    res_od = client.get("/historia?data_od=zla-data")
    assert res_od.status_code == 400

    res_do = client.get("/historia?data_do=99-99-9999")
    assert res_do.status_code == 400

def test_create_ksiazka_invalid_egzemplarze_400(client):
    res = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Zero sztuk",
            "autor": "[TEST] Autor",
            "rok": 2024,
            "rodzaj": "Książka",
            "liczba_egzemplarzy": 0,
        },
    )
    assert res.status_code == 400


def test_wypozyczenie_admin_forbidden_403(client):
    uzytkownicy = client.get("/uzytkownicy").json()
    admin = next(u for u in uzytkownicy if u["login"] == "admin")

    res = client.post(
        "/wypozyczenia",
        json={"ksiazka_id": 1, "uzytkownik_id": admin["id"]},
    )
    assert res.status_code == 403

def test_kolejka_zwrot_uszkodzenie_i_potwierdzenie(client):
    admin = next(u for u in client.get("/uzytkownicy").json() if u["login"] == "admin")
    u1 = client.post("/uzytkownicy", json={"login": "usr1", "haslo": "haslo123"}).json()
    u2 = client.post("/uzytkownicy", json={"login": "usr2", "haslo": "haslo123"}).json()

    book = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Jedna sztuka",
            "autor": "[TEST] Autor",
            "rok": 2024,
            "rodzaj": "Książka",
            "liczba_egzemplarzy": 1,
        },
    ).json()

    # 1. Pierwszy czytelnik wypożycza jedyny egzemplarz
    w1_res = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u1["id"]})
    assert w1_res.status_code == 201
    w1 = w1_res.json()
    assert w1["status"] == "wypozyczone"
    assert w1["termin_zwrotu"] is not None

    stan_po_w1 = client.get(f"/ksiazki/{book['id']}").json()
    assert stan_po_w1["dostepne_sztuki"] == 0
    assert stan_po_w1["dlugosc_kolejki"] == 0

    # 2. Drugi czytelnik trafia do kolejki rezerwacji
    w2_res = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u2["id"]})
    assert w2_res.status_code == 201
    w2 = w2_res.json()
    assert w2["status"] == "zarezerwowane"
    assert w2["termin_zwrotu"] is None

    stan_po_w2 = client.get(f"/ksiazki/{book['id']}").json()
    assert stan_po_w2["dlugosc_kolejki"] == 1

    # 3. Inny użytkownik nie może zgłosić cudzego zwrotu
    cudzy_zwrot = client.post(f"/wypozyczenia/{w1['id']}/zglos-zwrot", json={"uzytkownik_id": u2["id"]})
    assert cudzy_zwrot.status_code == 403

    # 4. Właściciel zgłasza zwrot -> status oczekuje_na_zwrot
    zglos = client.post(f"/wypozyczenia/{w1['id']}/zglos-zwrot", json={"uzytkownik_id": u1["id"]})
    assert zglos.status_code == 200
    assert zglos.json()["status"] == "oczekuje_na_zwrot"

    lista_admin = client.get("/wypozyczenia?status=oczekuje_na_zwrot")
    assert lista_admin.status_code == 200
    assert any(w["id"] == w1["id"] for w in lista_admin.json())

    # 5. Zwykły użytkownik nie może przyjąć zwrotu, ale admin już tak (+ kara za uszkodzenie)
    blad_rola = client.post(
        f"/wypozyczenia/{w1['id']}/przyjmij-zwrot",
        json={"admin_id": u1["id"], "kara_dodatkowa": 0.0},
    )
    assert blad_rola.status_code == 403

    przyjecie = client.post(
        f"/wypozyczenia/{w1['id']}/przyjmij-zwrot",
        json={"admin_id": admin["id"], "kara_dodatkowa": 15.0, "uwagi": "Zalane strony"},
    )
    assert przyjecie.status_code == 200
    dane_zwrotu = przyjecie.json()
    assert dane_zwrotu["status"] == "zwrocone"
    assert dane_zwrotu["kara_calkowita"] == 15.0
    assert dane_zwrotu["uwagi_zwrotu"] == "Zalane strony"
    assert dane_zwrotu["przekazano_wypozyczeniu_id"] == w2["id"]

    # 6. Drugi czytelnik ma status gotowa_do_odbioru i potwierdza odbiór
    wyp_u2 = client.get(f"/wypozyczenia/{u2['id']}").json()
    assert wyp_u2[0]["status"] == "gotowa_do_odbioru"

    potw = client.post(f"/wypozyczenia/{w2['id']}/potwierdz")
    assert potw.status_code == 200
    assert potw.json()["status"] == "wypozyczone"
    assert potw.json()["termin_zwrotu"] is not None

def test_wygasanie_48h_i_anulowanie(client):
    admin = next(u for u in client.get("/uzytkownicy").json() if u["login"] == "admin")
    u_a = client.post("/uzytkownicy", json={"login": "u_a", "haslo": "haslo123"}).json()
    u_b = client.post("/uzytkownicy", json={"login": "u_b", "haslo": "haslo123"}).json()
    u_c = client.post("/uzytkownicy", json={"login": "u_c", "haslo": "haslo123"}).json()

    book = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Wygasanie kolejki",
            "autor": "[TEST] Autor",
            "rok": 2024,
            "rodzaj": "Książka",
            "liczba_egzemplarzy": 1,
        },
    ).json()

    w_a = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u_a["id"]}).json()
    w_b = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u_b["id"]}).json()
    w_c = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u_c["id"]}).json()

    # u_a zwraca książkę -> egzemplarz trafia do u_b (gotowa_do_odbioru)
    client.post(f"/wypozyczenia/{w_a['id']}/zglos-zwrot", json={"uzytkownik_id": u_a["id"]})
    client.post(f"/wypozyczenia/{w_a['id']}/przyjmij-zwrot", json={"admin_id": admin["id"]})

    # Symulujemy upływ 48h dla rezerwacji u_b bezpośrednio w bazie
    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE wypozyczenia SET termin_zwrotu = CURRENT_TIMESTAMP - INTERVAL '1 hour' WHERE id = %s;",
        (w_b["id"],),
    )
    conn.commit()
    cursor.close()
    conn.close()

    # u_b próbuje potwierdzić po czasie -> 400, rezerwacja wygasa i przechodzi na u_c
    spoznione_potw = client.post(f"/wypozyczenia/{w_b['id']}/potwierdz")
    assert spoznione_potw.status_code == 400

    assert client.get(f"/wypozyczenia/{u_b['id']}").json()[0]["status"] == "anulowane"
    assert client.get(f"/wypozyczenia/{u_c['id']}").json()[0]["status"] == "gotowa_do_odbioru"

    # u_c rezygnuje z odbioru -> książka wraca do puli dostępnych
    anul = client.post(f"/wypozyczenia/{w_c['id']}/anuluj")
    assert anul.status_code == 200
    assert anul.json()["status"] == "anulowane"

    stan_koncowy = client.get(f"/ksiazki/{book['id']}").json()
    assert stan_koncowy["dostepne_sztuki"] == 1
    assert stan_koncowy["dlugosc_kolejki"] == 0

def test_kary_blokada_oplacanie_i_metryki(client):
    admin = next(u for u in client.get("/uzytkownicy").json() if u["login"] == "admin")
    u1 = client.post("/uzytkownicy", json={"login": "u_p1", "haslo": "haslo123"}).json()
    u2 = client.post("/uzytkownicy", json={"login": "u_p2", "haslo": "haslo123"}).json()

    book = client.post(
        "/ksiazki",
        json={
            "tytul": "[TEST] Przetrzymana książka",
            "autor": "[TEST] Autor",
            "rok": 2024,
            "rodzaj": "Książka",
            "liczba_egzemplarzy": 2,
        },
    ).json()

    # 1. u1 wypożycza i cofamy mu termin zwrotu o 3 dni
    w1 = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u1["id"]}).json()
    conn = polacz_z_db()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE wypozyczenia SET termin_zwrotu = CURRENT_TIMESTAMP - INTERVAL '3 days' - INTERVAL '1 hour' WHERE id = %s;",
        (w1["id"],),
    )
    conn.commit()
    cursor.close()
    conn.close()

    # Sprawdzenie kary naliczanej na żywo (3 zł)
    lista_u1 = client.get(f"/wypozyczenia/{u1['id']}").json()
    assert float(lista_u1[0]["kara_biezaca"]) == 3.0

    # Zgłoszenie zwrotu zamraża 3 zł, admin dolicza 10 zł za uszkodzenie -> 13 zł
    zglos = client.post(f"/wypozyczenia/{w1['id']}/zglos-zwrot", json={"uzytkownik_id": u1["id"]})
    assert zglos.json()["kara_za_spoznienie"] == 3.0

    przyj = client.post(
        f"/wypozyczenia/{w1['id']}/przyjmij-zwrot",
        json={"admin_id": admin["id"], "kara_dodatkowa": 10.0, "uwagi": "Zniszczony grzbiet"},
    )
    assert przyj.json()["kara_calkowita"] == 13.0

    # 2. Nieopłacona kara blokuje kolejne wypożyczenie (403)
    zablokowane = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u1["id"]})
    assert zablokowane.status_code == 403

    # 3. u2 nie może opłacić cudzej kary, ale u1 opłaca ją online
    cudza_oplata = client.post(f"/wypozyczenia/{w1['id']}/oplac-kare", json={"wykonawca_id": u2["id"]})
    assert cudza_oplata.status_code == 403

    oplata_online = client.post(f"/wypozyczenia/{w1['id']}/oplac-kare", json={"wykonawca_id": u1["id"]})
    assert oplata_online.status_code == 200
    assert oplata_online.json()["kara_oplacona"] is True
    assert oplata_online.json()["sposob_oplacenia"] == "online"

    # Ponowna próba opłacenia tej samej kary -> 400
    duplikat_oplaty = client.post(f"/wypozyczenia/{w1['id']}/oplac-kare", json={"wykonawca_id": u1["id"]})
    assert duplikat_oplaty.status_code == 400

    # Po opłaceniu u1 może znowu wypożyczyć tę samą książkę
    ponowne = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u1["id"]})
    assert ponowne.status_code == 201

    # 4. Ścieżka admina: zdjęcie kary z konta u2 (sposob_oplacenia = 'bibliotekarz')
    w2 = client.post("/wypozyczenia", json={"ksiazka_id": book["id"], "uzytkownik_id": u2["id"]}).json()
    client.post(f"/wypozyczenia/{w2['id']}/zglos-zwrot", json={"uzytkownik_id": u2["id"]})
    client.post(
        f"/wypozyczenia/{w2['id']}/przyjmij-zwrot",
        json={"admin_id": admin["id"], "kara_dodatkowa": 5.0, "uwagi": "Brak strony"},
    )
    oplata_admin = client.post(f"/wypozyczenia/{w2['id']}/oplac-kare", json={"wykonawca_id": admin["id"]})
    assert oplata_admin.status_code == 200
    assert oplata_admin.json()["sposob_oplacenia"] == "bibliotekarz"

    # 5. Weryfikacja nowej metryki Prometheus na /metrics
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "biblioteka_wypozyczenia_operacje_total" in metrics.text