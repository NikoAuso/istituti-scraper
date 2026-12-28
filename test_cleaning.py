"""Check della pulizia di nomi e siti web. Nessuna rete. Esegui: python test_cleaning.py"""

from cleaning import clean_name, clean_url


def test_clean_name():
    assert clean_name('LICEO CLASSICO "M.PAGANO"') == "Liceo Classico M. Pagano"
    assert clean_name('I.C. "AVENZA G.MENCONI" CARRARA') == "Istituto Comprensivo Avenza G. Menconi Carrara"
    assert clean_name('S.M.S."SALVATONI" GANDINO') == "Scuola Media Statale Salvatoni Gandino"
    assert clean_name(None) is None
    # maiuscola dopo l'apostrofo
    assert clean_name('I.C. "G. D\'ANNUNZIO"') == "Istituto Comprensivo G. D'Annunzio"
    assert clean_name("LICEO ARTISTICO SANT'ELPIDIO") == "Liceo Artistico Sant'Elpidio"


def test_sigle():
    for raw, atteso in (
        ("SC.MAT.PARIT. SACRO CUORE", "Scuola Materna Paritaria Sacro Cuore"),
        ("SEC. I GR. MANZONI", "Secondaria I Grado Manzoni"),
        ("PASSIRANO FRAZ.CAMIGNONE", "Passirano Frazione Camignone"),
        ("CUNEO-FRAZ.TETTO CANALE", "Cuneo - Frazione Tetto Canale"),
        ("CENTRO (IC CATTOLICA)", "Centro (Istituto Comprensivo Cattolica)"),
        ("I.I.S.S MAJORANA", "Istituto Istruzione Secondaria Superiore Majorana"),
        ("LICEO SC. R.MATTIOLI", "Liceo Scientifico R. Mattioli"),
        ("LICEO LING. E SC. UMANE", "Liceo Linguistico e Scienze Umane"),
        ("LICEO SC. UMANE", "Liceo Scienze Umane"),
        ("S.ANNA", "Sant'Anna"), ("S. CATERINA", "Santa Caterina"), ("S.PAOLO", "San Paolo"),
        # iniziali di persone o luoghi: restano iniziali
        ("S.PERTINI", "S. Pertini"), ("COOP. A R.L.S.", "Cooperativa a R. L. S."),
        ("L.A.MURATORI", "L. A. Muratori"), ("NA 76 POGG.LE", "Na 76 Pogg.le"),
        ("UDINE - FERMI-LEOPARDI (NORD)", "Udine - Fermi-Leopardi (Nord)"),
    ):
        assert clean_name(raw) == atteso, (raw, clean_name(raw))


def test_prof():
    for raw, atteso in (
        ("IC \"PROF. NUCCIO ORDINE\"", "Istituto Comprensivo Prof. Nuccio Ordine"),
        ("PROF. V. ZAGAMI", "Prof. V. Zagami"),
        ("IST. PROF. GRANDI", "Istituto Professionale Grandi"),
        ("MANTEGNA - PROF. ALBERGHIERO", "Mantegna - Professionale Alberghiero"),
        ("ISTITUTO PROF.LE PERRONE", "Istituto Professionale Perrone"),
    ):
        assert clean_name(raw) == atteso, (raw, clean_name(raw))


def test_url():
    for raw, atteso in (
        ("http//www.icbozzaotra.edu.it", "http://www.icbozzaotra.edu.it"),
        ("https//www.icmanzi.edu.it/Sedi/A", "https://www.icmanzi.edu.it/Sedi/A"),
        ("HTPPS//WWW.ICSX.EDU.IT", "https://www.icsx.edu.it"),
        ("https://www.x.edu.it/", "https://www.x.edu.it/"),
        ("www.polourbani.edu.it", "http://www.polourbani.edu.it"),
        ("www. icsicignano.gov. it", "http://www.icsicignano.gov.it"),
        ("WWW ICSANDONATO.GOV.IT", "http://www.icsandonato.gov.it"),
        ("www..ic2.edu,it.", "http://www.ic2.edu.it"),
        ("www.icpeyron.gov", "http://www.icpeyron.gov.it"),
        ("www.iccuneo.edu.t", "http://www.iccuneo.edu.it"),
        ("www.icpeyron@gov.it", "http://www.icpeyron.gov.it"),
        ("www.a.it www.b.it", "http://www.a.it"),
    ):
        assert clean_url(raw) == atteso, (raw, clean_url(raw))
    for raw in (None, "", "no", "---", "XXXX", "krps02000q@istruzione.it", "www.icriano", "in allestimento",
                "www.liceo buonarroti.edu.it", "javascript:alert(1)", "data:text/html,x",
                "http://user@evil.com"):
        assert clean_url(raw) is None, (raw, clean_url(raw))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("Tutti i test passati.")
