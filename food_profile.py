"""Local label rules. Free-text profile entries never become external queries."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    reason: str
    words: str
    pattern: str
    query: str


def allergen(name, words, pattern, english):
    return Rule("Аллергия: " + name, words, pattern, english + " AND food allergy AND labeling")


ALLERGIES = {
    "Арахис": allergen("арахис", "арахис, peanut", r"арахис\w*|peanuts?|groundnuts?", "peanut"),
    "Молоко": allergen("молоко", "молоко, молочный белок, сыворотка, казеин, milk, whey, casein",
        r"молок[оау]|молочн\w*|сыворот\w*|казеин\w*|milk(?:fat)?|whey|casein(?:ates?)?", "milk"),
    "Яйцо": allergen("яйцо", "яйцо, яичный белок, альбумин, egg",
        r"яйц\w*|яиц|яичн\w*|желт[ок]\w*|альбумин\w*|eggs?|albumen", "egg"),
    "Соя": allergen("соя", "соя, соевый, soy", r"со[яию]|соев\w*|soy(?:a|beans?)?", "soy"),
    "Кунжут": allergen("кунжут", "кунжут, тахини, sesame, tahini", r"кунжут\w*|тахин[аи]?|sesame|tahini", "sesame"),
    "Пшеница": allergen("пшеница", "пшеница, пшеничная мука, wheat",
        r"пшениц\w*|пшенич\w*|wheat|spelt|полб\w*", "wheat"),
    "Орехи": allergen("орехи", "орех, фундук, миндаль, кешью, фисташка, hazelnut, almond",
        r"орех\w*|фундук\w*|миндал\w*|кешью|фисташ\w*|пекан\w*|макадам\w*|nuts?|(?:hazel|wal)nuts?|almonds?|cashews?|pistachios?|pecans?|macadamias?", "tree nuts"),
}

CONDITIONS = {
    "Целиакия": Rule("Целиакия", "глютен, пшеница, рожь, ячмень, полба, тритикале",
        ALLERGIES["Пшеница"].pattern + r"|глютен\w*|клейковин\w*|рожь|рж[аи]\w*|ячмен\w*|ячмень|тритикале|gluten|rye|barley|triticale",
        "celiac disease AND gluten AND food labeling"),
    "Непереносимость лактозы": Rule("Непереносимость лактозы", "лактоза, молоко, сыворотка, lactose, milk, whey",
        r"лактоз\w*|молок[оау]|молочн\w*|сыворот\w*|lactose|milk|whey", "lactose intolerance AND food labeling"),
}


def custom_rule(reason, term):
    return Rule(reason, term, re.escape(term.strip()), "food ingredient labeling AND consumer understanding")


def label_hits(text, rules):
    # OFF sometimes surrounds allergens with underscores for emphasis.
    text = text.replace("_", " ")
    hits = []
    for rule in rules:
        matches = re.finditer(r"(?<!\w)(?:" + rule.pattern + r")(?!\w)", text, re.I)
        words = list(dict.fromkeys(m.group() for m in matches))
        if words:
            hits.append((rule, ", ".join(words)))
    return hits
