let mojeWypozyczenia = {};
let aktualnaKsiazkaSzczegoly = null;

const ETYKIETY_STATUSOW = {
    wypozyczone: "wypożyczona",
    zarezerwowane: "w kolejce",
    gotowa_do_odbioru: "gotowa do odbioru",
    oczekuje_na_zwrot: "oczekuje na zwrot",
    zwrocone: "zwrócona",
    anulowane: "anulowana"
};

const AKTYWNE_STATUSY = ["wypozyczone", "zarezerwowane", "gotowa_do_odbioru", "oczekuje_na_zwrot"];

function FormatujDate(dataIso) {
    if (!dataIso) return "—";
    return new Date(dataIso).toLocaleString("pl-PL", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit"
    });
}

function FormatujRole(rola) {
    if (rola == "admin") return "Bibliotekarz";
    if (rola == "user") return "Czytelnik";
    return rola;
}

async function OdswiezWidokPoAkcji() {
    let otwarteId = aktualnaKsiazkaSzczegoly ? aktualnaKsiazkaSzczegoly.id : null;
    await SprawdzSesje();
    await PobierzKatalog();
    if (otwarteId !== null) {
        await PokazSzczegoly(otwarteId);
    }
}

async function SprawdzSesje() {
    mojeWypozyczenia = {};
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");

    let powitanie = document.getElementById("powitanie-uzytkownika");
    let linkLogowanie = document.getElementById("link-logowanie");
    let linkRejestracja = document.getElementById("link-rejestracja");
    let btnWyloguj = document.getElementById("btn-wyloguj");
    let panelAdmina = document.getElementById("panel-admina");
    let daneProfilu = document.getElementById("dane-profilu");

    if (tekstUzytkownika !== null) {
        let uzytkownik = JSON.parse(tekstUzytkownika);

        try {
            let checkRes = await fetch("/api/uzytkownicy");
            if (checkRes.ok) {
                let uzytkownicy = await checkRes.json();
                let kontoIstnieje = uzytkownicy.some(u => u.id === uzytkownik.id && u.login === uzytkownik.login);

                if (!kontoIstnieje) {
                    localStorage.removeItem("zalogowanyUzytkownik");
                    return;
                }
            }
        } catch (error) {
            console.error("Błąd weryfikacji sesji:", error);
        }

        powitanie.innerText = "Zalogowany: " + uzytkownik.login;
        linkLogowanie.style.display = "none";
        linkRejestracja.style.display = "none";
        btnWyloguj.style.display = "inline-block";

        if (uzytkownik.rola === "admin") {
            panelAdmina.style.display = "block";
            daneProfilu.innerHTML = `
                <p>ID konta: <b>${uzytkownik.id}</b></p>
                <p>Login: <b>${uzytkownik.login}</b></p>
                <p>Rola: <b>${FormatujRole(uzytkownik.rola)}</b></p>
                <p class="info-status">Konto bibliotekarza służy do zarządzania katalogiem, zwrotami i karami.</p>
            `;
            return;
        }

        let lista = [];
        try {
            let response = await fetch("/api/wypozyczenia/" + uzytkownik.id);
            if (response.ok) {
                lista = await response.json();
            }
        } catch (error) {
            console.error("Błąd pobierania wypożyczeń:", error);
        }

        let gotowe = [];
        let wypozyczone = [];
        let oczekujace = [];
        let kolejka = [];
        let karyDoZaplaty = [];
        let sumaZaleglosci = 0;

        lista.forEach(wpis => {
            if (AKTYWNE_STATUSY.includes(wpis.status)) {
                mojeWypozyczenia[wpis.ksiazka_id] = ETYKIETY_STATUSOW[wpis.status] || wpis.status;
            }

            if (wpis.status === "gotowa_do_odbioru") {
                gotowe.push(wpis);
            } else if (wpis.status === "wypozyczone") {
                wypozyczone.push(wpis);
                sumaZaleglosci += Number(wpis.kara_biezaca || 0);
            } else if (wpis.status === "oczekuje_na_zwrot") {
                oczekujace.push(wpis);
                if (!wpis.kara_oplacona) {
                    sumaZaleglosci += Number(wpis.kara || 0);
                }
            } else if (wpis.status === "zarezerwowane") {
                kolejka.push(wpis);
            }

            if (wpis.status === "zwrocone" && Number(wpis.kara || 0) > 0 && !wpis.kara_oplacona) {
                karyDoZaplaty.push(wpis);
                sumaZaleglosci += Number(wpis.kara || 0);
            }
        });

        let html = `
            <p>ID konta: <b>${uzytkownik.id}</b></p>
            <p>Login: <b>${uzytkownik.login}</b></p>
            <p>Rola: <b>${FormatujRole(uzytkownik.rola)}</b></p>
            <p>Zaległości do zapłaty: <b class="${sumaZaleglosci > 0 ? 'tekst-kara' : ''}">${sumaZaleglosci.toFixed(2)} PLN</b></p>
        `;

        if (gotowe.length > 0) {
            html += `<div class="profil-sekcja sekcja-wyrozniona"><h4>Gotowe do odbioru (${gotowe.length})</h4>`;
            gotowe.forEach(w => {
                html += `
                    <div class="profil-pozycja">
                        <b>${w.tytul}</b>
                        <small>Odbierz do: ${FormatujDate(w.termin_zwrotu)}</small>
                        <div class="profil-akcje">
                            <button type="button" class="btn btn-red btn-small" onclick="PotwierdzOdbior(${w.id})">Potwierdź odbiór</button>
                            <button type="button" class="btn btn-light btn-reset btn-small" onclick="AnulujRezerwacje(${w.id})">Anuluj</button>
                        </div>
                    </div>
                `;
            });
            html += `</div>`;
        }

        html += `<div class="profil-sekcja"><h4>Aktualnie wypożyczone (${wypozyczone.length})</h4>`;
        if (wypozyczone.length === 0) {
            html += `<p class="profil-brak">Brak wypożyczonych pozycji.</p>`;
        } else {
            wypozyczone.forEach(w => {
                let karaBiezaca = Number(w.kara_biezaca || 0);
                let karaInfo = karaBiezaca > 0
                    ? `<small class="tekst-kara">Przetrzymana! Bieżąca kara: ${karaBiezaca.toFixed(2)} PLN</small>`
                    : "";
                html += `
                    <div class="profil-pozycja">
                        <b>${w.tytul}</b>
                        <small>Termin zwrotu: ${FormatujDate(w.termin_zwrotu)}</small>
                        ${karaInfo}
                        <div class="profil-akcje">
                            <button type="button" class="btn btn-red btn-small" onclick="ZglosZwrot(${w.id})">Zwróć</button>
                        </div>
                    </div>
                `;
            });
        }
        html += `</div>`;

        if (oczekujace.length > 0) {
            html += `<div class="profil-sekcja"><h4>Oczekujące na potwierdzenie zwrotu (${oczekujace.length})</h4>`;
            oczekujace.forEach(w => {
                let karaZamrozona = Number(w.kara || 0);
                let infoKara = karaZamrozona > 0
                    ? `<small class="tekst-kara">Naliczona kara za spóźnienie: ${karaZamrozona.toFixed(2)} PLN (do opłaty po przyjęciu zwrotu)</small>`
                    : `<small>Czeka na weryfikację przez bibliotekarza.</small>`;
                html += `
                    <div class="profil-pozycja">
                        <b>${w.tytul}</b>
                        <small>Zgłoszono: ${FormatujDate(w.data_zwrotu)}</small>
                        ${infoKara}
                    </div>
                `;
            });
            html += `</div>`;
        }

        if (kolejka.length > 0) {
            html += `<div class="profil-sekcja"><h4>Rezerwacje w kolejce (${kolejka.length})</h4>`;
            kolejka.forEach(w => {
                html += `
                    <div class="profil-pozycja">
                        <b>${w.tytul}</b>
                        <small>Zapisano: ${FormatujDate(w.data_wypozyczenia)}</small>
                        <div class="profil-akcje">
                            <button type="button" class="btn btn-light btn-reset btn-small" onclick="AnulujRezerwacje(${w.id})">Anuluj rezerwację</button>
                        </div>
                    </div>
                `;
            });
            html += `</div>`;
        }

        if (karyDoZaplaty.length > 0) {
            html += `<div class="profil-sekcja sekcja-kara"><h4>Nieopłacone kary (${karyDoZaplaty.length})</h4>`;
            karyDoZaplaty.forEach(w => {
                let uwagiHtml = w.uwagi_zwrotu ? `<small>Uwagi: ${w.uwagi_zwrotu}</small>` : "";
                html += `
                    <div class="profil-pozycja">
                        <b>${w.tytul}</b>
                        <small class="tekst-kara">Kwota: ${Number(w.kara).toFixed(2)} PLN</small>
                        ${uwagiHtml}
                        <div class="profil-akcje">
                            <button type="button" class="btn btn-red btn-small" onclick="OplacKare(${w.id})">Opłać karę</button>
                        </div>
                    </div>
                `;
            });
            html += `</div>`;
        }

        daneProfilu.innerHTML = html;
    }
}

function Wyloguj() {
    localStorage.removeItem("zalogowanyUzytkownik");
    window.location.href = "index.html";

}

async function PobierzKatalog() {
    let pojemnik = document.getElementById("katalog");
    let wybranyRodzaj = document.getElementById("filtr-rodzaj").value;
    let rokOd = document.getElementById("filtr-rok-od").value;
    let rokDo = document.getElementById("filtr-rok-do").value;
    pojemnik.innerHTML = "Pobieranie danych z bazy...";

    try {
        let response = await fetch("/api/ksiazki");
        let ksiazki = await response.json();
        ksiazki.sort((a, b) => a.id - b.id);

        pojemnik.innerHTML = "";

        ksiazki.forEach(ksiazka => {
                    let rok = ksiazka.rok;
                    let rodzaj = ksiazka.rodzaj;

                    if (!rok) {
                        rok = "Brak danych";
                    }
                    if (!rodzaj) {
                        rodzaj = "Brak danych";
                    }

                    if (wybranyRodzaj !== "wszystkie" && rodzaj !== wybranyRodzaj) {
                        return;
                    }
                    if (rokOd !== "" && (rok === "Brak danych" || Number(rok) < Number(rokOd))) {
                        return;
                    }
                    if (rokDo !== "" && (rok === "Brak danych" || Number(rok) > Number(rokDo))) {
                        return;
                    }
                    
                    let dostepne = ksiazka.dostepne_sztuki ?? ksiazka.liczba_egzemplarzy ?? 0;
                    let wszystkie = ksiazka.liczba_egzemplarzy ?? 3;
                    let kolejka = ksiazka.dlugosc_kolejki ?? 0;
                    let infoKolejka = kolejka > 0 ? ` | Kolejka: ${kolejka}` : "";

                    let kafelek = document.createElement("div");
                    kafelek.className = "ksiazka-karta";

                    kafelek.innerHTML = `
                        <h3>${ksiazka.tytul}</h3>
                        <p>Autor: <b>${ksiazka.autor}</b></p>
                        <p>Rodzaj: ${rodzaj} | Rok: ${rok}</p>
                        <p>Dostępne: <b>${dostepne} / ${wszystkie}</b>${infoKolejka}</p>
                        <p>ID: ${ksiazka.id}</p>
                        <input type="button" value="Szczegóły" onclick="PokazSzczegoly(${ksiazka.id})" class="btn btn-red">
                    `;
                    
                    pojemnik.appendChild(kafelek);
                });
    }
    catch (error) {
        pojemnik.innerHTML = "Wystąpił błąd przy połączeniu z API";
        console.error(error);
    }
}

function FiltrujKatalog() {
    PobierzKatalog();
}

async function PokazSzczegoly(idKsiazki) {
    let pojemnikSzczegolow = document.getElementById("szczegoly-pozycji");
    pojemnikSzczegolow.innerHTML = "Ładowanie szczegółów...";

    try {
        let response = await fetch("/api/ksiazki/" + idKsiazki);
        if (!response.ok) {
            pojemnikSzczegolow.innerHTML = "<p>Nie znaleziono pozycji o podanym ID.</p>";
            return;
        }
        let ksiazka = await response.json();
        aktualnaKsiazkaSzczegoly = ksiazka;

        let rok = ksiazka.rok || "Brak danych";
        let rodzaj = ksiazka.rodzaj || "Brak danych";
        let dostepne = ksiazka.dostepne_sztuki ?? ksiazka.liczba_egzemplarzy ?? 0;
        let wszystkie = ksiazka.liczba_egzemplarzy ?? 3;
        let kolejka = ksiazka.dlugosc_kolejki ?? 0;

        let czyAdmin = false;
        let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
        if (tekstUzytkownika !== null) {
            let uzytkownik = JSON.parse(tekstUzytkownika);
            if (uzytkownik.rola === "admin") {
                czyAdmin = true;
            }
        }

        let przyciskiAkcji = "";
        if (czyAdmin) {
            przyciskiAkcji = `
                <p class="info-status">Tryb bibliotekarza — wypożyczanie i rezerwacja są wyłączone.</p>
                <input type="button" value="Edytuj" onclick="ZaladujDoEdycji()" class="btn btn-red">
                <input type="button" value="Usuń" onclick="UsunKsiazke(${ksiazka.id})" class="btn btn-red">
                <input type="button" value="Historia" onclick="PokazHistorieKsiazki(${ksiazka.id})" class="btn btn-red">
            `;
        } else {
            let statusPozycji = mojeWypozyczenia[ksiazka.id];
            let atrybutDisabled = statusPozycji ? "disabled" : "";
            let infoStatus = statusPozycji
                ? `<p class="info-status">Ta pozycja jest już na Twoim koncie (${statusPozycji}).</p>`
                : "";
            let etykietaPrzycisku = dostepne >= 1
                ? "Wypożycz"
                : "Zarezerwuj (zapisz się do kolejki)";

            przyciskiAkcji = `
                ${infoStatus}
                <input type="button" value="${etykietaPrzycisku}" onclick="WypozyczLubZarezerwuj(${ksiazka.id})" class="btn btn-red" ${atrybutDisabled}>
            `;
        }

        let infoKolejkaHtml = kolejka > 0
            ? `<p>Osób w kolejce: <b>${kolejka}</b></p>`
            : "";

        pojemnikSzczegolow.innerHTML = `
            <div class="ksiazka-karta">
                <div class="okladka-ksiazki" style="background: linear-gradient(135deg, ${ksiazka.kolor_okladki || '#8b131b'}, #4a070b);">
                    <img src="Logo.png" alt="Logo" class="okladka-logo">
                    <div class="okladka-tytul">${ksiazka.tytul}</div>
                    <div class="okladka-autor">${ksiazka.autor}</div>
                </div>
                <h3>${ksiazka.tytul}</h3>
                <p>Autor: <b>${ksiazka.autor}</b></p>
                <p>Rodzaj: ${rodzaj} | Rok: ${rok}</p>
                <p>Dostępne egzemplarze: <b>${dostepne} / ${wszystkie}</b></p>
                ${infoKolejkaHtml}
                <p>ID: ${ksiazka.id}</p>
                ${przyciskiAkcji}
                <div id="historia-pozycji"></div>
            </div>
        `;
    }
    catch (error) {
        pojemnikSzczegolow.innerHTML = "Wystąpił błąd przy pobieraniu szczegółów";
        console.log(error);
    }
}

async function WypozyczLubZarezerwuj(idKsiazki) {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");

    if (tekstUzytkownika === null) {
        alert("Musisz się zalogować, aby wypożyczyć lub zarezerwować pozycję!");
        return;
    }

    let uzytkownik = JSON.parse(tekstUzytkownika);

    let response = await fetch("/api/wypozyczenia", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({
            ksiazka_id: idKsiazki,
            uzytkownik_id: uzytkownik.id
        })
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się wykonać operacji.");
        return;
    }

    await SprawdzSesje();
    await PobierzKatalog();
    await PokazSzczegoly(idKsiazki);
}

async function PotwierdzOdbior(idWypozyczenia) {
    let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/potwierdz`, {
        method: "POST"
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się potwierdzić odbioru.");
    }
    await OdswiezWidokPoAkcji();
}

async function AnulujRezerwacje(idWypozyczenia) {
    let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/anuluj`, {
        method: "POST"
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się anulować rezerwacji.");
    }
    await OdswiezWidokPoAkcji();
}

async function ZglosZwrot(idWypozyczenia) {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
    if (tekstUzytkownika === null) return;
    let uzytkownik = JSON.parse(tekstUzytkownika);

    let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/zglos-zwrot`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ uzytkownik_id: uzytkownik.id })
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się zgłosić zwrotu.");
        return;
    }

    await OdswiezWidokPoAkcji();
}

async function OplacKare(idWypozyczenia) {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
    if (tekstUzytkownika === null) return;
    let uzytkownik = JSON.parse(tekstUzytkownika);

    let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/oplac-kare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wykonawca_id: uzytkownik.id })
    });

    if (!response.ok) {
        let blad = await response.json().catch(() => ({}));
        alert(blad.detail || "Nie udało się opłacić kary.");
        return;
    }

    await OdswiezWidokPoAkcji();
}

async function DodajLubEdytujKsiazke(event) {
    event.preventDefault();

    let idEdycji = document.getElementById("edytuj-id").value;
    let tytul = document.getElementById("tytul-ksiazki").value;
    let autor = document.getElementById("autor-ksiazki").value;
    let rok = document.getElementById("rok-ksiazki").value;
    let rodzaj = document.getElementById("rodzaj-ksiazki").value;
    let egzemplarze = Number(document.getElementById("egzemplarze-ksiazki").value);
    let kolor = document.getElementById("kolor-ksiazki").value;
    let komunikat = document.getElementById("komunikat-admin");

    let metoda = "POST";
    let adres = "/api/ksiazki";

    if (idEdycji !== "") {
        metoda = "PUT";
        adres = "/api/ksiazki/" + idEdycji;
    }

    try {
        let response = await fetch(adres, {
            method: metoda,
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                tytul: tytul,
                autor: autor,
                rok: Number(rok),
                rodzaj: rodzaj,
                kolor_okladki: kolor,
                liczba_egzemplarzy: egzemplarze
            })
        });

        if (response.ok) {
            komunikat.style.color = "green";
            komunikat.innerText = "Zapisano pozycję w bazie!";

            let zapamietaneId = idEdycji;

            document.getElementById("formularz-ksiazki").reset();
            document.getElementById("edytuj-id").value = "";
            document.getElementById("egzemplarze-ksiazki").value = 3;
            document.getElementById("btn-zapisz-ksiazke").innerText = "Dodaj pozycję";

            await PobierzKatalog();

            if (zapamietaneId !== "") {
                await PokazSzczegoly(zapamietaneId);
                await SprawdzSesje();
            }
        } else {
            let blad = await response.json().catch(() => ({}));
            komunikat.style.color = "red";
            komunikat.innerText = blad.detail || "Błąd zapisu danych.";
        }
    }
    catch (error) {
        komunikat.style.color = "red";
        komunikat.innerText = "Brak połączenia z API.";
        console.error(error);
    }
}

function ZaladujDoEdycji() {
    if (!aktualnaKsiazkaSzczegoly) return;

    let k = aktualnaKsiazkaSzczegoly;
    document.getElementById("edytuj-id").value = k.id;
    document.getElementById("tytul-ksiazki").value = k.tytul;
    document.getElementById("autor-ksiazki").value = k.autor;
    document.getElementById("rok-ksiazki").value = k.rok;
    if (k.rodzaj) {
        document.getElementById("rodzaj-ksiazki").value = k.rodzaj;
    }
    document.getElementById("egzemplarze-ksiazki").value = k.liczba_egzemplarzy ?? 3;
    if (k.kolor_okladki) {
        document.getElementById("kolor-ksiazki").value = k.kolor_okladki;
    }
    document.getElementById("btn-zapisz-ksiazke").innerText = "Zapisz zmiany (ID: " + k.id + ")";
}

async function UsunKsiazke(idKsiazki) {
    try {
        let response = await fetch("/api/ksiazki/" + idKsiazki, {
            method: "DELETE"
        });

        if (response.ok) {
            aktualnaKsiazkaSzczegoly = null;
            document.getElementById("szczegoly-pozycji").innerHTML = "<p>Usunięto pozycję z bazy.</p>";
            await PobierzKatalog();
            await SprawdzSesje();
        }
    } catch (error) {
        console.error(error);
    }
}

async function PokazHistorieKsiazki(idKsiazki) {
    let pojemnik = document.getElementById("historia-pozycji");
    if (!pojemnik) return;

    pojemnik.innerHTML = "<p>Ładowanie historii...</p>";

    try {
        let response = await fetch(`/api/ksiazki/${idKsiazki}/history`);
        if (!response.ok) {
            pojemnik.innerHTML = "<p>Nie udało się pobrać historii zmian.</p>";
            return;
        }

        let wpisy = await response.json();
        if (wpisy.length === 0) {
            pojemnik.innerHTML = "<p>Brak zapisanych zmian dla tej pozycji.</p>";
            return;
        }

        let html = "<h4>Historia zmian</h4><ul>";
        wpisy.forEach(w => {
            html += `<li><b>${w.akcja}</b> - ${w.wykonawca} (${w.data_zmiany}): ${w.szczegoly || ""}</li>`;
        });
        html += "</ul>";
        pojemnik.innerHTML = html;
    } catch (error) {
        pojemnik.innerHTML = "<p>Błąd połączenia przy pobieraniu historii.</p>";
        console.error(error);
    }
}

SprawdzSesje();
if (document.getElementById("katalog")) {
    PobierzKatalog();
}