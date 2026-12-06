let zalogowanyAdmin = null;
let wszystkieWypozyczenia = [];

const NAZWY_STATUSOW = {
    wypozyczone: "Wypożyczone",
    oczekuje_na_zwrot: "Oczekuje na zwrot",
    gotowa_do_odbioru: "Gotowa do odbioru",
    zarezerwowane: "W kolejce",
    zwrocone: "Zwrócone",
    anulowane: "Anulowane"
};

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

function PokazKomunikat(tekst, czyBlad = false) {
    let el = document.getElementById("zwroty-komunikat");
    el.innerText = tekst;
    el.className = czyBlad ? "zwroty-komunikat komunikat-blad" : "zwroty-komunikat komunikat-sukces";
}

async function SprawdzUprawnieniaAdmina() {
    let tekstUzytkownika = localStorage.getItem("zalogowanyUzytkownik");
    let brakDostepu = document.getElementById("brak-dostepu");
    let panelZwrotow = document.getElementById("panel-zwrotow");
    let powitanie = document.getElementById("powitanie-uzytkownika");
    let btnWyloguj = document.getElementById("btn-wyloguj");

    if (tekstUzytkownika === null) {
        brakDostepu.style.display = "block";
        return;
    }

    let uzytkownik = JSON.parse(tekstUzytkownika);
    let czyAdmin = false;

    try {
        let res = await fetch("/api/uzytkownicy");
        if (res.ok) {
            let uzytkownicy = await res.json();
            czyAdmin = uzytkownicy.some(
                u => u.id === uzytkownik.id && u.login === uzytkownik.login && u.rola === "admin"
            );
        }
    } catch (error) {
        console.error("Błąd weryfikacji uprawnień:", error);
    }

    if (!czyAdmin) {
        brakDostepu.style.display = "block";
        return;
    }

    zalogowanyAdmin = uzytkownik;
    powitanie.innerText = "Zalogowany: " + uzytkownik.login;
    btnWyloguj.style.display = "inline-block";
    panelZwrotow.style.display = "block";

    await ZaladujDane();
}

function Wyloguj() {
    localStorage.removeItem("zalogowanyUzytkownik");
    window.location.href = "index.html";
}

async function ZaladujDane() {
    try {
        let response = await fetch("/api/wypozyczenia");
        if (!response.ok) {
            PokazKomunikat("Nie udało się pobrać listy wypożyczeń.", true);
            return;
        }
        wszystkieWypozyczenia = await response.json();
        RenderujOczekujaceZwroty();
        RenderujNieoplaconeKary();
        RenderujWszystkieWypozyczenia();
    } catch (error) {
        PokazKomunikat("Brak połączenia z API.", true);
        console.error(error);
    }
}

function RenderujOczekujaceZwroty() {
    let tbody = document.getElementById("zwroty-oczekujace-body");
    let licznik = document.getElementById("oczekujace-licznik");
    let oczekujace = wszystkieWypozyczenia.filter(w => w.status === "oczekuje_na_zwrot");

    licznik.innerText = "Pozycji oczekujących na odbiór: " + oczekujace.length;

    if (oczekujace.length === 0) {
        tbody.innerHTML = '<tr><td colspan="7">Brak zwrotów oczekujących na weryfikację.</td></tr>';
        return;
    }

    let html = "";
    oczekujace.forEach(w => {
        let karaSpoznienie = Number(w.kara || 0).toFixed(2);
        html += `
            <tr>
                <td>${w.id}</td>
                <td><b>${w.login}</b></td>
                <td>${w.tytul}</td>
                <td>${FormatujDate(w.data_zwrotu)}</td>
                <td>${karaSpoznienie} PLN</td>
                <td>
                    <div class="ocena-zwrotu">
                        <select id="stan-${w.id}" onchange="ZmienStanZwrotu(${w.id})">
                            <option value="dobry">Dobry stan (+0 zł)</option>
                            <option value="uszkodzona">Uszkodzona (+kara)</option>
                        </select>
                        <div id="uszkodzenie-pola-${w.id}" class="pola-uszkodzenia" style="display: none;">
                            <input type="number" id="kara-${w.id}" min="0" step="0.50" value="10" placeholder="Kwota kary (PLN)">
                            <input type="text" id="uwagi-${w.id}" placeholder="Uwagi (np. zalane strony)">
                        </div>
                    </div>
                </td>
                <td>
                    <button type="button" class="btn btn-red btn-small" onclick="PrzyjmijZwrot(${w.id})">Przyjmij zwrot</button>
                </td>
            </tr>
        `;
    });
    tbody.innerHTML = html;
}

function RenderujNieoplaconeKary() {
    let tbody = document.getElementById("kary-tabela-body");
    let licznik = document.getElementById("kary-licznik");
    let kary = wszystkieWypozyczenia.filter(
        w => w.status === "zwrocone" && Number(w.kara || 0) > 0 && !w.kara_oplacona
    );

    licznik.innerText = "Nieopłaconych kar: " + kary.length;

    if (kary.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6">Brak nieopłaconych kar w systemie.</td></tr>';
        return;
    }

    let html = "";
    kary.forEach(w => {
        html += `
            <tr>
                <td>${w.id}</td>
                <td><b>${w.login}</b></td>
                <td>${w.tytul}</td>
                <td class="tekst-kara">${Number(w.kara).toFixed(2)} PLN</td>
                <td>${w.uwagi_zwrotu || "Przetrzymanie książki"}</td>
                <td>
                    <button type="button" class="btn btn-red btn-small" onclick="ZdejmijKare(${w.id})">Oznacz jako opłaconą</button>
                </td>
            </tr>
        `;
    });
    tbody.innerHTML = html;
}

function RenderujWszystkieWypozyczenia() {
    let tbody = document.getElementById("wszystkie-wyp-body");
    let licznik = document.getElementById("wszystkie-licznik");
    let wybranyStatus = document.getElementById("filtr-status-wyp").value;

    let lista = wybranyStatus === ""
        ? wszystkieWypozyczenia
        : wszystkieWypozyczenia.filter(w => w.status === wybranyStatus);

    licznik.innerText = "Wyświetlono pozycji: " + lista.length;

    if (lista.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6">Brak wpisów dla wybranego statusu.</td></tr>';
        return;
    }

    let html = "";
    lista.forEach(w => {
        let kwota = Number(w.kara_biezaca ?? w.kara ?? 0);
        let opisKary = "0.00 PLN";
        if (kwota > 0) {
            opisKary = w.kara_oplacona
                ? `${kwota.toFixed(2)} PLN (opłacona: ${w.sposob_oplacenia || "tak"})`
                : `<span class="tekst-kara">${kwota.toFixed(2)} PLN (nieopłacona)</span>`;
        }

        html += `
            <tr>
                <td>${w.id}</td>
                <td><b>${w.login}</b></td>
                <td>${w.tytul}</td>
                <td><span class="badge-akcja status-${w.status}">${NAZWY_STATUSOW[w.status] || w.status}</span></td>
                <td>${FormatujDate(w.termin_zwrotu)}</td>
                <td>${opisKary}</td>
            </tr>
        `;
    });
    tbody.innerHTML = html;
}
function ZmienStanZwrotu(idWypozyczenia) {
    let wybor = document.getElementById(`stan-${idWypozyczenia}`).value;
    let pola = document.getElementById(`uszkodzenie-pola-${idWypozyczenia}`);
    pola.style.display = wybor === "uszkodzona" ? "flex" : "none";
}

async function PrzyjmijZwrot(idWypozyczenia) {
    if (!zalogowanyAdmin) return;

    let stan = document.getElementById(`stan-${idWypozyczenia}`).value;
    let karaDodatkowa = 0;
    let uwagi = null;

    if (stan === "uszkodzona") {
        let poleKara = document.getElementById(`kara-${idWypozyczenia}`).value;
        karaDodatkowa = Number(poleKara);
        if (Number.isNaN(karaDodatkowa) || karaDodatkowa < 0) {
            PokazKomunikat("Podaj poprawną, nieujemną kwotę kary za uszkodzenie.", true);
            return;
        }
        let tekstUwag = document.getElementById(`uwagi-${idWypozyczenia}`).value.trim();
        uwagi = tekstUwag !== "" ? tekstUwag : "Uszkodzenie egzemplarza";
    }

    try {
        let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/przyjmij-zwrot`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                admin_id: zalogowanyAdmin.id,
                kara_dodatkowa: karaDodatkowa,
                uwagi: uwagi
            })
        });

        let dane = await response.json().catch(() => ({}));
        if (!response.ok) {
            PokazKomunikat(dane.detail || "Nie udało się przyjąć zwrotu.", true);
            return;
        }

        let infoKolejka = dane.przekazano_wypozyczeniu_id
            ? ` Egzemplarz przekazano kolejnej osobie z kolejki (wypożyczenie ID ${dane.przekazano_wypozyczeniu_id}).`
            : " Egzemplarz wrócił do puli dostępnych książek.";

        PokazKomunikat(
            `Przyjęto zwrot (ID ${idWypozyczenia}). Łączna kara: ${Number(dane.kara_calkowita).toFixed(2)} PLN.${infoKolejka}`
        );
        await ZaladujDane();
    } catch (error) {
        PokazKomunikat("Brak połączenia z API.", true);
        console.error(error);
    }
}

async function ZdejmijKare(idWypozyczenia) {
    if (!zalogowanyAdmin) return;

    try {
        let response = await fetch(`/api/wypozyczenia/${idWypozyczenia}/oplac-kare`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ wykonawca_id: zalogowanyAdmin.id })
        });

        let dane = await response.json().catch(() => ({}));
        if (!response.ok) {
            PokazKomunikat(dane.detail || "Nie udało się oznaczyć kary jako opłaconej.", true);
            return;
        }

        PokazKomunikat(
            `Kara dla wypożyczenia ID ${idWypozyczenia} (${Number(dane.kara).toFixed(2)} PLN) została oznaczona jako opłacona (${dane.sposob_oplacenia}).`
        );
        await ZaladujDane();
    } catch (error) {
        PokazKomunikat("Brak połączenia z API.", true);
        console.error(error);
    }
}

SprawdzUprawnieniaAdmina();