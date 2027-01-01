# -*- coding: utf-8 -*-
"""
Ajoute aux bases du site les objets NOUVEAUX ou CORRIGES sur eqlwiki. Tourne chez GitHub
(Actions), sans aucune dependance et sans toucher au HTML du site.

eqlwiki n'est PAS la source du site, seulement de quoi reperer les nouveautes :
  - rien n'est jamais retire ;
  - une fiche du site n'est reprise que si celle du wiki a change depuis le dernier passage ;
  - taux de drop, quetes, descriptions d'effets et provenances deja connus restent.
spells.json (client du jeu) et era.json ne sont jamais modifies.

01/01/2027 : depuis le 31/12/2026 l'API d'eqlwiki refuse les programmes sans cle
(403 eql-key-required). On lit donc la copie publique du wiki, sans cle, que sa page
API_Documentation conseille pour les lectures en gros :
  https://github.com/Maergoth/EQL-EOZ, branche dataset
Elle ne contient ni taux de drop, ni description des effets, et la zone d'un mob y est
parfois fausse : seules les provenances ecrites sur la fiche de l'OBJET sont reprises.

GARDE-FOUS :
  - taille et empreinte de la copie verifiees ; copie amputee refusee ;
  - copie injoignable : avertissement, rien n'est ecrit, pas d'echec ; l'echec ne vient que
    si la base n'a pas pu etre rafraichie depuis JOURS_MAX jours ;
  - ecriture atomique, les revisions en dernier : un arret au milieu se rattrape seul.
"""
import gzip
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date

COPIE = "https://raw.githubusercontent.com/Maergoth/EQL-EOZ/dataset/"
UA = {"User-Agent": "EQLegendsGuide/2.0 (+https://xm2514-svg.github.io/sites/)"}
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVISIONS = "tools/eqlwiki_revisions.json"
SEUIL_TITRES = 5000
JOURS_MAX = 7

ALIAS = {
    "FBSS": "Flowing Black Silk Sash",
    "Sword of Ykesha": "Short Sword of the Ykesha",
    "Executioner's Axe": "An Executioners Axe",
    "Executioner's Hood": "Executioners Hood",
    "Dark Reaver": "A Dark Reaver",
    "Clawed Knuckle Ring": "Clawed Knuckle-Ring",
}


class Indisponible(Exception):
    """La copie du wiki est injoignable, abimee ou amputee."""


# --- fichiers ---------------------------------------------------------------

def lis(chemin):
    """Une base du site. Absente : vide. Illisible : on s'arrete, pour ne pas l'ecraser."""
    p = os.path.join(RACINE, chemin)
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def ecris(chemin, d):
    p = os.path.join(RACINE, chemin)
    with open(p + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(p + ".tmp", p)
    print("%s ecrit, %.0f Ko" % (chemin, os.path.getsize(p) / 1024))


# --- la copie du wiki -------------------------------------------------------

def telecharge(nom):
    for essai in range(1, 5):
        try:
            req = urllib.request.Request(COPIE + nom, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read()
        except Exception as e:
            if essai == 4:
                raise Indisponible("%s injoignable (%s)" % (nom, e))
            time.sleep(10 * essai)


def copie(connue):
    """(version, jour, donnees). donnees vaut None si cette version est deja passee."""
    for essai in range(1, 4):
        try:
            m = json.loads(telecharge("manifest.json"))
            version, jour = m["version"], m["generatedAt"][:10]
            date.fromisoformat(jour)
            if version == connue:
                return version, jour, None
            z = telecharge(m["pack"])
            # une publication en cours peut donner un manifeste et un paquet d'ages differents
            if len(z) == m["bytes"] and hashlib.sha256(z).hexdigest() == m["sha256"]:
                return version, jour, json.loads(gzip.decompress(z))
            raison = "empreinte fausse"
        except (KeyError, TypeError, ValueError, OSError, EOFError) as e:
            raison = "illisible (%s)" % e
        if essai < 3:
            time.sleep(30)
    raise Indisponible("copie du wiki : " + raison)


# --- mise en forme ----------------------------------------------------------

def propre(t):
    t = (t or "").replace("&nbsp;", " ").replace("\xa0", " ")
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    for _ in range(3):   # modeles imbriques
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[([^\]|]*\|)?([^\]]*)\]\]", r"\2", t)
    t = re.sub(r"'''?", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\s*\n\s*", "\n", t).strip()


def deja_dit(site, wiki):
    """Le site dit la meme chose (aux espaces pres), ou la meme chose et plus : on le garde."""
    a, b = (" ".join(propre(t).lower().split()) for t in (site, wiki))
    return a == b or a.startswith(b + " |")


def provenance(x, avant=""):
    """"Zone\n* mob" : complete ce qu'on a deja, n'en retire jamais rien."""
    if len(avant) >= 190:   # deja coupe a 200 : on ne sait plus ce qui manque
        return avant
    blocs = []
    for l in avant.split("\n") if avant else []:
        if l.lstrip().startswith("*") and blocs:
            blocs[-1].append(l)
        else:
            blocs.append([l])
    connus = {l.strip(" *").lower() for b in blocs for l in b}
    for s in x.get("dropSources") or []:
        if not any(l.get("field") == "dropsfrom" for l in s.get("lootSources") or []):
            continue
        zone, mob = propre(s.get("zone")), propre(s.get("name"))
        if not mob or mob.lower() in connus:
            continue
        connus.add(mob.lower())
        bloc = next((b for b in blocs if b[0].strip().lower() == zone.lower()), None)
        if bloc is None:
            bloc = [zone] if zone else []
            blocs.append(bloc)
        bloc.append("* " + mob)
    d = "\n".join(l for b in blocs for l in b)
    if d != avant and len(d) > 200:
        d = d[:201].rsplit("\n", 1)[0][:200]
        if len(d) < len(avant):
            return avant
    return d


def usage(x, avant):
    """A quoi sert l'objet. Ce que le site dit deja reste."""
    u = dict(avant)
    sources = x.get("acquisitionSources") or []
    for cle, genres, maxi in (("q", ("related", "quest"), 6), ("c", ("craft",), 8)):
        noms = [propre(s.get("name")) for s in sources if s.get("kind") in genres]
        noms = list(dict.fromkeys(n for n in noms if n))[:maxi]
        if noms and not u.get(cle):
            u[cle] = noms
    n = re.sub(r"\s+", " ", re.sub(r"(?m)^[*:\s]+", "", propre(x.get("notes")))).strip()[:300]
    if n:
        u["n"] = n
    return u


def droppeurs(x, npcs):
    out = []
    for nom in dict.fromkeys(s.get("name") for s in x.get("dropSources") or []):
        if not nom:
            continue
        ligne, n = {"m": nom}, npcs.get(nom, {})
        bas, haut = n.get("levelMin"), n.get("levelMax")
        if bas:
            ligne["lvl"] = "%s-%s" % (bas, haut) if haut and haut != bas else str(bas)
        if n.get("loc"):
            ligne["loc"] = n["loc"][:2]
        out.append(ligne)
    return out[:8]


def effets_du_jeu(stats, connus):
    """Effets cites et inconnus du site, decrits d'apres les fichiers du JEU (spells.json).
    Une description a trous (#1, @2, %3, $4) ne veut rien dire pour le lecteur : ignoree."""
    desc = {}
    for s in lis("spells.json").get("spells", {}).values():
        d = s.get("d") or ""
        if d and not re.search(r"[#@%$]", d):
            desc.setdefault(s.get("n"), d)
    cites = {e for s in stats for e in re.findall(r"Effect:\s*([^(\n]+?)\s*\(", s)}
    return {e: {"d": desc[e], "e": []} for e in sorted(cites) if e not in connus and e in desc}


def cites_dans_le_guide(noms):
    with open(os.path.join(RACINE, "index.html"), encoding="utf-8") as f:
        page = f.read()
    texte = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ",
                   re.sub(r"<script.*?</script>", "", page, flags=re.S)))
    vus = {n for n in noms if len(n) >= 6 and n in texte}
    return vus | {v for a, v in ALIAS.items() if v in noms and (a in texte or v in texte)}


# --- passage ----------------------------------------------------------------

def passage():
    rev = lis(REVISIONS)
    connues = rev.get("items", {})
    version, jour, d = copie(rev.get("version"))
    if d is None:
        print("copie du %s : deja dans la base, rien a faire" % jour)
        if (date.today() - date.fromisoformat(jour)).days > JOURS_MAX:
            print("::warning::la copie publique du wiki n a plus bouge depuis le %s" % jour)
        return

    wiki = {x["wikiTitle"]: x for x in d.get("items") or []
            if x.get("wikiTitle") and propre("\n".join(x.get("displayLines") or []))}
    tous = lis("items-all.json")
    items = tous.setdefault("items", {})
    avant = len(connues) or len(items)      # les objets propres au site ne comptent pas
    if len(wiki) < SEUIL_TITRES or len(wiki) < avant * 0.8:
        raise Indisponible("copie amputee : %d objets contre %d" % (len(wiki), avant))

    guide, quetes = lis("items.json"), lis("quests.json")
    drops, effets = lis("drops.json"), lis("effects.json")
    uses = quetes.setdefault("uses", {})
    butin = drops.setdefault("drops", {})
    npcs = {n.get("wikiTitle"): n for n in d.get("npcs") or []}

    neufs, corriges = [], []
    for nom, x in wiki.items():
        s, avant = propre("\n".join(x["displayLines"])), items.get(nom)
        if avant:
            if nom in connues:
                if connues[nom] == x.get("revisionId"):
                    continue            # le wiki n'a pas bouge : le site garde le sien
            elif deja_dit(avant["s"], s):
                continue                # premier passage : deja d'accord
        avant = avant or {}
        fiche = dict(avant, s=avant["s"] if avant and deja_dit(avant["s"], s) else s,
                     d=provenance(x, avant.get("d", "")))
        u = usage(x, uses.get(nom, {}))
        if u and u != uses.get(nom):
            uses[nom] = u
        if nom not in butin:
            lignes = droppeurs(x, npcs)
            if lignes:
                butin[nom] = lignes
        if fiche != avant:
            (corriges if avant else neufs).append(nom)
            items[nom] = fiche

    ancien = guide.get("items", {})
    touches = set(neufs) | set(corriges)
    vises = cites_dans_le_guide(set(items) | set(ancien))
    nouveau = {n: items[n] if n in touches or n not in ancien else ancien[n] for n in sorted(vises)}
    if len(nouveau) < len(ancien) * 0.8:
        raise Indisponible("items.json : %d objets contre %d avant" % (len(nouveau), len(ancien)))

    plus = effets_du_jeu((items[n]["s"] for n in touches), effets.get("effects", {}))
    effets.setdefault("effects", {}).update(plus)
    guide["alias"] = dict(ALIAS, **guide.get("alias", {}))
    guide["items"] = nouveau
    print("copie du %s : %d objets nouveaux, %d corriges, %d effets nouveaux, %d dans le guide"
          % (jour, len(neufs), len(corriges), len(plus), len(nouveau)))

    for chemin, base in (("items-all.json", tous), ("quests.json", quetes), ("drops.json", drops),
                         ("effects.json", effets), ("items.json", guide)):
        base["updated"] = jour
        ecris(chemin, base)
    ecris(REVISIONS, {"version": version,
                      "items": {n: x.get("revisionId") for n, x in sorted(wiki.items())}})


def main():
    try:
        passage()
    except Indisponible as e:
        print("::warning::%s. Rien n'est change, nouvel essai au prochain passage." % e)
        maj = lis("items-all.json").get("updated")
        if maj and (date.today() - date.fromisoformat(maj)).days > JOURS_MAX:
            sys.exit("La base n'a pas pu etre rafraichie depuis le %s." % maj)


if __name__ == "__main__":
    main()
