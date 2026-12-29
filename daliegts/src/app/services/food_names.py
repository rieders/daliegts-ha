"""Zutatennamen (v0.38.32): „Barilla Spaghetti No.5“ -> „Nudeln“. Grundlage: Kategorien von Open Food Facts, sonst Wörter im Namen."""
from __future__ import annotations

import re

# Open-Food-Facts-Kategorie (ohne „en:“) -> Zutatenname. Die speziellste passende Kategorie gewinnt (OFF sortiert von grob nach fein).
CATEGORIES = {
    "pastas": "Nudeln", "rices": "Reis", "flours": "Mehl", "wheat-flours": "Mehl", "sugars": "Zucker", "salts": "Salz", "table-salts": "Salz",
    "milks": "Milch", "butters": "Butter", "margarines": "Margarine", "creams": "Sahne", "yogurts": "Joghurt", "quarks": "Quark", "cheeses": "Käse",
    "mozzarella": "Mozzarella", "feta": "Feta", "parmigiano-reggiano": "Parmesan", "cream-cheeses": "Frischkäse", "eggs": "Eier", "chicken-eggs": "Eier",
    "tomatoes": "Tomaten", "canned-tomatoes": "Tomaten (Dose)", "tomato-sauces": "Tomatensauce", "tomato-pastes": "Tomatenmark", "tomato-purees": "Passierte Tomaten",
    "ketchup": "Ketchup", "mustards": "Senf", "mayonnaises": "Mayonnaise", "vinegars": "Essig", "olive-oils": "Olivenöl", "vegetable-oils": "Öl",
    "sunflower-oils": "Öl", "rapeseed-oils": "Öl", "honeys": "Honig", "jams": "Marmelade", "chocolates": "Schokolade", "cocoa-powders": "Kakao", "coffees": "Kaffee",
    "teas": "Tee", "breads": "Brot", "breakfast-cereals": "Müsli", "oat-flakes": "Haferflocken", "rolled-oats": "Haferflocken", "lentils": "Linsen", "chickpeas": "Kichererbsen",
    "kidney-beans": "Kidneybohnen", "red-beans": "Kidneybohnen", "beans": "Bohnen", "peas": "Erbsen", "sweet-corn": "Mais", "canned-corn": "Mais", "potatoes": "Kartoffeln",
    "onions": "Zwiebeln", "garlic": "Knoblauch", "carrots": "Karotten", "spinachs": "Spinat", "mushrooms": "Pilze", "olives": "Oliven", "pickles": "Gewürzgurken",
    "tunas": "Thunfisch", "canned-tunas": "Thunfisch", "salmons": "Lachs", "hams": "Schinken", "bacon": "Speck", "sausages": "Wurst", "salamis": "Salami",
    "chickens": "Hähnchen", "minced-meats": "Hackfleisch", "beef": "Rindfleisch", "pork": "Schweinefleisch", "coconut-milks": "Kokosmilch", "soy-sauces": "Sojasauce",
    "pestos": "Pesto", "broths": "Brühe", "bouillon-cubes": "Brühe", "yeasts": "Hefe", "baking-powders": "Backpulver", "starches": "Speisestärke", "corn-starch": "Speisestärke",
    "breadcrumbs": "Paniermehl", "almonds": "Mandeln", "walnuts": "Walnüsse", "hazelnuts": "Haselnüsse", "raisins": "Rosinen", "couscous": "Couscous", "bulgurs": "Bulgur",
    "tofu": "Tofu", "waters": "Wasser", "orange-juices": "Orangensaft", "apple-juices": "Apfelsaft", "pizzas": "Pizza", "ice-creams": "Eis",
}
# Wörter im Produktnamen -> Zutatenname (in dieser Reihenfolge; längere zuerst)
WORDS = [
    ("tomatenmark", "Tomatenmark"), ("passierte tomaten|passata", "Passierte Tomaten"), ("gehackte tomaten|geschälte tomaten|stückige tomaten|pelati", "Tomaten (Dose)"),
    ("tomatensauce|tomatensoße", "Tomatensauce"), ("spaghetti|penne|fusilli|rigatoni|tagliatelle|farfalle|linguine|makkaroni|spirelli|nudeln|pasta|spätzle", "Nudeln"),
    ("basmati|jasminreis|langkornreis|milchreis|risotto|reis", "Reis"), ("buttermilch", "Buttermilch"), ("kokosmilch", "Kokosmilch"), ("hafermilch|haferdrink", "Haferdrink"),
    ("frischkäse", "Frischkäse"), ("mozzarella", "Mozzarella"), ("parmesan|parmigiano|grana padano", "Parmesan"), ("gouda|emmentaler|edamer|butterkäse|bergkäse|käse", "Käse"),
    ("schlagsahne|sahne|cuisine", "Sahne"), ("schmand", "Schmand"), ("crème fraîche|creme fraiche", "Crème fraîche"), ("joghurt|jogurt", "Joghurt"), ("quark", "Quark"),
    ("milch", "Milch"), ("butter", "Butter"), ("margarine", "Margarine"), ("eier", "Eier"), ("olivenöl", "Olivenöl"), ("rapsöl|sonnenblumenöl|pflanzenöl", "Öl"),
    ("haferflocken", "Haferflocken"), ("paniermehl|semmelbrösel", "Paniermehl"), ("mehl", "Mehl"), ("puderzucker", "Puderzucker"), ("zucker", "Zucker"), ("salz", "Salz"),
    ("hackfleisch|gehacktes", "Hackfleisch"), ("hähnchen|hühnchen", "Hähnchen"), ("schinken", "Schinken"), ("salami", "Salami"), ("speck|bacon", "Speck"), ("thunfisch", "Thunfisch"), ("lachs", "Lachs"),
    ("kidneybohnen", "Kidneybohnen"), ("kichererbsen", "Kichererbsen"), ("linsen", "Linsen"), ("bohnen", "Bohnen"), ("erbsen", "Erbsen"), ("mais", "Mais"),
    ("zwiebel|zwiebeln", "Zwiebeln"), ("knoblauch", "Knoblauch"), ("kartoffel|kartoffeln", "Kartoffeln"), ("karotten|möhren", "Karotten"), ("paprika", "Paprika"),
    ("spinat", "Spinat"), ("champignons|pilze", "Pilze"), ("tomaten|rispentomaten|cherrytomaten", "Tomaten"), ("gurke|gurken", "Gurken"), ("äpfel|apfel", "Äpfel"), ("bananen|banane", "Bananen"),
    ("honig", "Honig"), ("marmelade|konfitüre", "Marmelade"), ("kakao", "Kakao"), ("schokolade", "Schokolade"), ("kaffee", "Kaffee"), ("tee", "Tee"), ("brot|toast", "Brot"), ("brühe|bouillon", "Brühe"),
    ("senf", "Senf"), ("ketchup", "Ketchup"), ("mayonnaise", "Mayonnaise"), ("essig", "Essig"), ("sojasauce|sojasoße", "Sojasauce"), ("hefe", "Hefe"), ("backpulver", "Backpulver"),
]
_WORDS = [(re.compile(rf"(?<![a-zäöüß])(?:{p})(?![a-zäöüß])", re.I), n) for p, n in WORDS]
# Zusammengesetzte Wörter („Vollmilch“, „Weizenmehl“) – nur für eindeutige Endungen
_TAILS = [(re.compile(rf"[a-zäöüß]{{2,}}{p}(?![a-zäöüß])", re.I), n) for p, n in
          (("nudeln", "Nudeln"), ("milch", "Milch"), ("mehl", "Mehl"), ("reis", "Reis"), ("tomaten", "Tomaten"), ("zucker", "Zucker"), ("joghurt", "Joghurt"), ("käse", "Käse"), ("brot", "Brot"), ("quark", "Quark"), ("sahne", "Sahne"))]


def key(name: str) -> str:
    """Vergleichsschlüssel: klein, ohne Zusätze in Klammern und Satzzeichen."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", re.sub(r"\(.*?\)", " ", (name or "").lower()))).strip()


def suggest(name: str, categories: list[str] | None = None, brand: str = "") -> str:
    for c in reversed(categories or []):
        if hit := CATEGORIES.get(c.split(":", 1)[-1]):
            return hit
    for rx, n in (*_WORDS, *_TAILS):
        if rx.search(name or ""):
            return n
    s = name or ""
    for b in filter(None, (x.strip() for x in (brand or "").split(","))):
        s = re.sub(re.escape(b), " ", s, flags=re.I)
    s = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:x\s*\d+\s*)?(?:kg|g|ml|cl|l|stk|stück|%)?\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" -–,.")[:120] or (name or "")[:120]
