import re
import ssl

import httpx


EXAMPLES = {
    "Курага": "Абрикосы сушёные, консервант: диоксид серы (E220).",
    "Хлеб для тостов": "Мука пшеничная, вода, дрожжи, соль, сорбат калия (E202).",
    "Овсяные хлопья": "Хлопья овсяные цельнозерновые.",
}


def find_product(code):
    code = code.strip()
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12,14})", code):
        raise ValueError("Введите 8, 12, 13 или 14 цифр штрихкода.")
    fields = "product_name_ru,product_name_en,product_name,ingredients_text_ru,ingredients_text_en,ingredients_text,allergens_tags,traces_tags"
    try:
        response = httpx.get(f"https://world.openfoodfacts.org/api/v2/product/{code}.json",
                             params={"fields": fields}, headers={"User-Agent": "Almas/1.0 (local Streamlit demo)"},
                             timeout=8, verify=ssl.create_default_context(), follow_redirects=True)
        if response.status_code == 404:
            raise LookupError("Продукт отсутствует в Open Food Facts. Введите состав с упаковки вручную.")
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise LookupError("Open Food Facts сейчас недоступен. Можно выбрать пример или ввести состав вручную.") from exc
    if data.get("status") != 1:
        raise LookupError("Продукт отсутствует в Open Food Facts. Введите состав с упаковки вручную.")
    record = data["product"]
    def translated(field):
        return next((record[k].strip() for k in (field + "_ru", field + "_en", field)
                     if isinstance(record.get(k), str) and record[k].strip()), "")
    label = translated("ingredients_text")
    notes = []
    for field, caption in (("allergens_tags", "Аллергены по карточке"), ("traces_tags", "Возможные следы по карточке")):
        names = [tag.split(":", 1)[-1].replace("-", " ") for tag in record.get(field, []) or [] if isinstance(tag, str)]
        if names:
            notes.append(caption + ": " + ", ".join(names))
    if notes and not label:
        label = "Полный состав в карточке отсутствует."
    return translated("product_name"), "\n".join([label, *notes]).strip()
