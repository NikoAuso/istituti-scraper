"""Pulizia dei campi testuali dell'anagrafe MIUR: nomi delle scuole e siti web.

Il dato di partenza è scritto a mano da migliaia di segreterie: si corregge ciò che è
riconoscibile con certezza e, nel dubbio, si lascia il nome com'è o si scarta l'indirizzo.
"""

from __future__ import annotations

import re

# --- siti web --------------------------------------------------------------

_SCHEME = re.compile(r"h[tp]{2,4}(s?)\s*(?:[:;]+[/\\]*|[.,]?[/\\]+)", re.I)
# Domini di primo livello plausibili: scarta i nomi troncati ('www.icsupino', 'x.wixsite').
_HOST = re.compile(r"(?!www\.[^.]+$)(?:[a-z0-9_](?:[a-z0-9_-]*[a-z0-9])?\.)+(?:it|eu|com|org|net|info|"
                   r"biz|online|site|school|cloud|app|website|coop|academy|education|"
                   r"io|me|tv|cc|co|us|uk|ch|sm|va|fr|de|es|at|si|be|nl|pt|name|space|dev|page|one|"
                   r"link|social|club|blog|love|city|family|kids|care|roma|live|ee|tk)")


def _fix_host(host: str) -> str | None:
    host = host.lower().replace(",", ".")
    if "@" in host:
        # 'www.icpeyron@gov.it' è un sito scritto male, 'x@istruzione.it' è un'email
        if not re.match(r"www.*@(gov|edu)\.it$|www@|www.*@altervista\.org$", host):
            return None
        host = host.replace("@", ".")
    host = re.sub(r"\.{2,}", ".", host).strip(".-")
    host = re.sub(r"^w{2,4}\.", "www.", host)
    host = re.sub(r"^www(?=[a-z0-9])", "www.", host)          # 'wwwicsandonato.it'
    host = re.sub(r"\.(edu|gov)\.?(it?|t)$", r".\1.it", host)  # 'edu.t', 'eduit', 'gov.i'
    host = re.sub(r"\.(edu|gov)$", r".\1.it", host)          # sono tutte scuole italiane
    host = re.sub(r"\.(i|t|itt|itit)$", ".it", host)
    host = re.sub(r"\.(wordpress|weebly|wixsite|wix|jimdo)(\.co?)?$", r".\1.com", host)  # troncati
    return host if _HOST.fullmatch(host) else None


def clean_url(raw: str | None) -> str | None:
    """URL completo e valido ('http//www.x.it' -> 'http://www.x.it'), o None se il campo non
    contiene un sito. Senza schema si usa http://, che i siti https reindirizzano da soli."""
    text = re.sub(r"\s*\.\s*", ".", (raw or "").strip())      # 'www.x.gov. it'
    text = re.sub(r"^w{3}[\s/,]+", "www.", text.lstrip("/ "), flags=re.I)
    scheme = "http"
    first = _SCHEME.match(text)
    if first:
        scheme = "https" if first.group(1) else "http"
    # più indirizzi nello stesso campo: vale il primo utilizzabile
    for part in _SCHEME.sub(" ", text.replace(" ", "\n")).split(" "):
        part = part.strip()
        if not part or "\n" in part.split("/")[0]:
            # spazi dentro il nome del sito: si tiene solo un pezzo che sia già un sito www
            part = next((p for p in part.split("\n") if re.match(r"www\..+\.", p, re.I)), "")
        part = re.sub(r"^w{3}/+", "www.", part.split("\n")[0].lstrip("/"), flags=re.I)
        host, slash, path = part.partition("/")
        host = _fix_host(host)
        if host:
            path = re.sub(r"[^\w\-./?=&%#~+:;,!()'@]", "", path)
            return f"{scheme}://{host}{slash}{path}"
    return None


# --- nomi ------------------------------------------------------------------

# Sigle MIUR ricorrenti: rende il nome leggibile e più vicino alla grafia usata in
# OpenStreetMap (migliora l'abbinamento per nome).
ACRONYMS = {
    "I.C.": "Istituto Comprensivo", "I.C.S.": "Istituto Comprensivo Statale",
    "I.O.": "Istituto Omnicomprensivo", "I.S.": "Istituto Superiore",
    "I.I.S.": "Istituto Istruzione Superiore",
    "I.I.S.S.": "Istituto Istruzione Secondaria Superiore",
    "I.S.I.S.": "Istituto Statale Istruzione Superiore",
    "I.S.I.S.S.": "Istituto Statale Istruzione Secondaria Superiore",
    "I.T.": "Istituto Tecnico", "I.T.A.": "Istituto Tecnico Agrario",
    "I.T.C.": "Istituto Tecnico Commerciale",
    "I.T.C.G.": "Istituto Tecnico Commerciale e Geometri",
    "I.T.G.": "Istituto Tecnico Geometri", "I.T.I.": "Istituto Tecnico Industriale",
    "I.T.I.S.": "Istituto Tecnico Industriale", "I.T.E.": "Istituto Tecnico Economico",
    "I.T.T.": "Istituto Tecnico Tecnologico",
    "I.T.E.T.": "Istituto Tecnico Economico e Tecnologico",
    "I.P.": "Istituto Professionale", "I.P.S.": "Istituto Professionale",
    "I.P.A.A.": "Istituto Professionale Agricoltura e Ambiente",
    "I.P.I.A.": "Istituto Professionale Industria e Artigianato",
    "I.P.S.I.A.": "Istituto Professionale Industria e Artigianato",
    "I.P.S.A.R.": "Istituto Professionale Servizi Alberghieri e Ristorazione",
    "I.P.S.S.A.R.": "Istituto Professionale Servizi Alberghieri e Ristorazione",
    "I.P.S.A.S.R.": "Istituto Professionale Agricoltura e Sviluppo Rurale",
    "I.P.S.E.O.A.": "Istituto Professionale Enogastronomia e Ospitalità",
    "I.P.S.S.E.O.A.": "Istituto Professionale Enogastronomia e Ospitalità",
    "I.P.S.S.": "Istituto Professionale Servizi Sociali",
    "L.S.": "Liceo Scientifico", "L.C.": "Liceo Classico", "L.A.": "Liceo Artistico",
    "L.S.U.": "Liceo Scienze Umane", "S.M.S.": "Scuola Media Statale", "S.M.": "Scuola Media",
    "D.D.": "Direzione Didattica", "C.D.": "Circolo Didattico",
    "C.P.I.A.": "Centro Provinciale Istruzione Adulti",
    "C.T.P.": "Centro Territoriale Permanente",
    "S.R.L.": "S.r.l.", "S.A.S.": "S.a.s.", "S.N.C.": "S.n.c.", "S.P.A.": "S.p.A.",
}
ABBREV = {
    "IST.": "Istituto", "ISTIT.": "Istituto", "SC.": "Scuola", "LIC.": "Liceo",
    "S.EL.": "Scuola Elementare", "S.MAT.": "Scuola Materna", "S.INF.": "Scuola Infanzia",
    "INF.": "Infanzia", "MAT.": "Materna", "ELEM.": "Elementare", "EL.": "Elementare",
    "PRIM.": "Primaria", "SEC.": "Secondaria", "SECOND.": "Secondaria", "SECON.": "Secondaria",
    "GR.": "Grado", "SUP.": "Superiore", "COMPR.": "Comprensivo", "OMNICOMPR.": "Omnicomprensivo",
    "PARIT.": "Paritaria", "PARIF.": "Parificata", "STAT.": "Statale", "NAZ.": "Nazionale",
    "NAZ.LE": "Nazionale", "TEC.": "Tecnico", "TECN.": "Tecnico", "TECNOL.": "Tecnologico",
    "PROF.LE": "Professionale", "COMM.LE": "Commerciale", "COMM.LI": "Commerciali",
    "SCIENT.": "Scientifico", "LING.": "Linguistico", "CLASS.": "Classico",
    "ARTIG.": "Artigianato", "SERV.": "Servizi", "CONV.": "Convitto", "CIRC.": "Circolo",
    "ISTR.": "Istruzione", "ISTRUZ.": "Istruzione", "TERR.LE": "Territoriale",
    "SEZ.": "Sezione", "SUCC.": "Succursale", "CAP.": "Capoluogo", "CAPOL.": "Capoluogo",
    "CAP.GO": "Capoluogo", "FRAZ.": "Frazione", "LOC.": "Località", "COOP.": "Cooperativa",
    "F.LLI": "Fratelli", "MONS.": "Monsignor", "GIOV.": "Giovanni", "P.ZZA": "Piazza",
    "V.LE": "Viale", "C.SO": "Corso", "C.DA": "Contrada", "B.GO": "Borgo",
}
KNOWN = {**ACRONYMS, **ABBREV}
# Attaccate a un nome ('S.M.ADRIANO', 'L.A.MURATORI') queste possono essere iniziali.
_INITIALS = {"S.M.", "L.S.", "L.C.", "L.A.", "C.D.", "I.O."}
# Sigle riconosciute anche senza punti. Sono escluse quelle che coincidono con parole o nomi
# comuni (LA, IS, MAT, EL...).
NODOT = {k.replace(".", ""): v for k, v in KNOWN.items() if k.replace(".", "") in {
    "IC", "ICS", "IIS", "IISS", "ISIS", "ISISS", "ITC", "ITCG", "ITG", "ITI", "ITIS", "ITE", "ITT",
    "ITET", "IPS", "IPIA", "IPSIA", "IPSAR", "IPSSAR", "IPSASR", "IPSEOA", "IPSSEOA", "IPSS", "SMS",
    "DD", "CD", "CPIA", "CTP", "SRL", "IST", "ISTIT", "SEC", "SECOND", "NAZ", "STAT", "COMPR",
    "OMNICOMPR", "CONV", "SEZ", "FRAZ", "LOC", "ELEM", "PRIM"}}
_GLUED = re.compile(r"(?<=\w)([-(])(?=[A-Z]+\.|(?:" + "|".join(NODOT) + r")\b)")
AFTER_LICEO = {"SC.": "Scientifico", "ART.": "Artistico", "MUS.": "Musicale"}
AFTER_TECNICO = {"COMM.": "Commerciale", "IND.": "Industriale", "ECON.": "Economico",
                 "AGR.": "Agrario"}
# "PROF." è "Professionale" solo accanto a queste parole, altrimenti è il titolo "Prof."
_PROF_BEFORE = {"ISTITUTO", "I.", "TECNICO", "POLO", "SEZIONE", "CORSO", "SERALE", "E", "ISTRUZIONE"}
_PROF_AFTER = re.compile(r"(PER|SER|SERV\w*|SERALE|SOC\w*|COMM\w*|ALB\w*|AGR\w*|IND|INDUSTR\w*|"
                         r"MAT|MANUT\w*|ECON\w*|SANIT\w*|ART|ARTIG\w*|ENOG\w*|OSP\w*|SETTORE)\b")
_SANTI = set("""GIOVANNI GIUSEPPE PIETRO GIORGIO FRANCESCO MARTINO MICHELE LORENZO MARCO BARTOLOMEO
VITO PAOLO CARLO BENEDETTO NICOLA NICOLO' VINCENZO GIACOMO DOMENICO GREGORIO ROCCO SALVATORE MAURO
BIAGIO PIO GIULIANO LUIGI FILIPPO DONATO LEONARDO TOMMASO SISTO GAETANO SEBASTIANO BERNARDINO
CLEMENTE BERNARDO FELICE GIROLAMO GENNARO MATTEO""".split())
_SANTE = set("""MARIA LUCIA CATERINA TERESA CHIARA CROCE MARGHERITA MARTA FRANCESCA RITA ROSA MARINA
BARBARA CRISTINA SOFIA""".split())
_SANT = set("""ANNA ANTONIO ANGELO ANDREA AGATA AGOSTINO ANTONINO ANASTASIA ELIA AMBROGIO ORSOLA
ANTIMO ELENA ALESSANDRO ARCANGELO EUFEMIA EGIDIO IGNAZIO ORSO ALFONSO AGNESE ELPIDIO ERASMO""".split())

# particelle che restano minuscole nel title-case italiano
_LOWER = {"di", "del", "della", "dei", "delle", "dello", "degli", "e", "ed", "da", "dal", "dalla",
          "in", "a", "al", "ai", "alla", "alle", "per", "con", "c/o"}
_ROMAN = re.compile(r"X{0,3}(IX|IV|V?I{0,3})")


def _is_roman(w: str) -> bool:
    u = w.upper()
    return bool(u) and set(u) <= {"I", "V", "X"} and _ROMAN.fullmatch(u) is not None


def _title(word: str) -> str:
    """Maiuscola iniziale, anche dopo apostrofo, trattino e parentesi; numeri romani intatti."""
    parts = re.split(r"([\-/()])", word)
    return "".join(p.upper() if _is_roman(p) else
                   re.sub(r"(^\W*|')(\w)", lambda m: m.group(1) + m.group(2).upper(), p.lower())
                   for p in parts)


def _split_dots(token: str) -> list[str]:
    """Separa le sigle attaccate: 'SEZ.ASS.I.S.' -> ['SEZ.', 'ASS.', 'I.S.'],
    'M.PAGANO' -> ['M.', 'PAGANO']."""
    if "." not in token or token in KNOWN:
        return [token]
    parts = re.findall(r"[^.]+\.?|\.", token)
    out, i = [], 0
    single = [len(p) == 2 and p[0].isalpha() and p[1] == "." for p in parts]
    while i < len(parts):
        for j in range(len(parts), i, -1):                   # la sigla nota più lunga
            piece = "".join(parts[i:j])
            # una sigla di sole iniziali vale solo intera: 'R.L.S.' non contiene 'L.S.'
            whole = not all(single[i:j]) or not (
                (i and single[i - 1]) or (j < len(parts) and single[j]))
            if piece in KNOWN and whole and not (piece in _INITIALS and j < len(parts)):
                break
            if j == len(parts) and piece + "." in ACRONYMS:  # manca l'ultimo punto: 'I.I.S'
                piece += "."
                break
        else:
            j, piece = i + 1, parts[i]
            if len(piece) > 2 and j == len(parts) - 1 and len(parts[j]) == 2 and parts[j].isalpha():
                j, piece = j + 1, piece + parts[j]           # troncamento: 'POGG.LE'
        if len(piece) > 6 and piece not in KNOWN and j < len(parts):
            piece = piece.rstrip(".")                        # 'PRIMARIA.PARITARIA'
        out.append(piece)
        i = j
    return out


def _expand(token: str, before: str, after: str) -> str | None:
    """L'espansione della sigla, tenendo conto delle parole vicine; None se non è una sigla."""
    if token in ("PROF.", "PROF"):
        if before.upper() in _PROF_BEFORE or not after or _PROF_AFTER.match(after):
            return "Professionale"
        return "Prof."
    if token == "SC." and re.match(r"(UM|APPL|SOC)", after):
        return "Scienze"
    if before == "Liceo" and token in AFTER_LICEO:
        return AFTER_LICEO[token]
    if before == "Tecnico" and token in AFTER_TECNICO:
        return AFTER_TECNICO[token]
    if token == "S.":
        for names, title in ((_SANTI, "San"), (_SANTE, "Santa"), (_SANT, "Sant'")):
            if after in names:
                return title
    if token == "L." and re.match(r"(SCIEN|SC\.|ART\.|CLASSIC|ARTISTIC|LINGUISTIC|MUSICAL|COREUTIC)", after):
        return "Liceo"                                       # le iniziali dei nomi restano
    return KNOWN.get(token) or NODOT.get(token.rstrip("."))   # anche 'IC.'


def clean_name(den: str | None) -> str | None:
    """Nome leggibile e normalizzato: toglie virgolette, espande le sigle, separa le
    iniziali attaccate ('M.PAGANO' -> 'M. Pagano'), title-case."""
    if not den:
        return None
    text = re.sub(r'["“”]', " ", den).upper()
    text = _GLUED.sub(r" \1 ", text)                         # 'SCALO-S.M.' -> 'SCALO - S.M.'
    tokens = []
    for word in text.split():
        lead, core, tail = re.fullmatch(r"([^\w]*)(.*?)([^\w.']*)", word).groups()
        pieces = _split_dots(core) if core else [""]
        for n, body in enumerate(pieces):
            tokens.append((lead if n == 0 else "", body, tail if n == len(pieces) - 1 else ""))
    out: list[str] = []
    before = ""
    for i, (lead, body, tail) in enumerate(tokens):
        after = tokens[i + 1][1] if i + 1 < len(tokens) and not tail else ""
        word = _expand(body, before, after)
        if word is None:
            word = body.lower() if out and body.lower() in _LOWER else _title(body)
        before = word.split(" ")[-1] if body else before
        if out and out[-1].endswith("Sant'"):
            out[-1] += lead + word + tail                    # Sant'Anna
        else:
            out.append(lead + word + tail)
    name = re.sub(r"\s+", " ", " ".join(out)).strip()
    name = name.replace("( ", "(").replace(" )", ")")
    name = re.sub(r"\b(Scuola|Sc\.) Dell'(Infanzia|Inf\.)", "Scuola dell'Infanzia", name)
    name = name.replace("Tecnico Tecnico", "Tecnico")
    return name or None
