"""Measure search quality on the bank's real documents. Needs the network; the first run indexes them for minutes.

DATA_DIR=data uv run python tests/search_quality.py
"""

import asyncio
import os
import re
from typing import get_args

os.environ.setdefault("MONOBANK_TOKEN", "unused")
os.environ.setdefault("MCP_TOKEN", "unused")

from monobank_mcp.documents import database, store
from monobank_mcp.models import DocumentName, FoundPassage

# A question, and a pattern for "document | section | text" of a passage that answers it.
QUESTIONS = [
    # everyday wording that differs from the document
    ("загубив картку, що буде з моїми грошима", r"втрат[аиіу][^.]{0,60}картк"),
    ("хто отримає мій депозит якщо я помру", r"Депозиту спадкоємц"),
    ("скільки грошей повернуть якщо банк збанкрутує", r"відшкодовуються кошти в розм"),
    ("куди поскаржитися на банк", r"Скарги Клієнтів за Договором"),
    ("чи можна забрати депозит раніше", r"Депозит Стандартний.*(Дострокове розірвання|достроково розірвати)"),
    ("який штраф якщо не платити кредит два місяці", r"60 календарних днів"),
    ("скільки коштує зняти гроші в банкоматі в іншій країні", r"(готівки|коштів) за карткою за кордоном"),
    ("скільки коштує надіслати долари в інший банк за кордон", r"(вихідн\w+ SWIFT|SWIFT[- –]*переказ)"),
    ("чи може дитина мати свою картку", r"Дитяча картка MONOBANK|рахунку та видачі Дитячої картки"),
    ("що буде з дитячою карткою коли дитині виповниться 14", r"14-річного віку"),
    ("чи захищені мої гроші державою", r"учасником Фонду гарантування|гарантовано Фондом"),
    ("чи може банк стежити де я знаходжуся", r"геопозиціонування"),
    ("мій рахунок заарештували, що зробить банк", r"накладення арешту на грошові кошти|накладено арешт"),
    ("як платити за покупку кілька місяців", r"Покупка частинами.*(щомісячн|платеж)"),
    ("скільки коштує нова пластикова картка для військового", r"військовослужбовцем"),
    ("який відсоток дають за вклад у гривні", r"rates \| Депозит.*(\d+ міс|річних)"),
    ("чи беруть гроші за поповнення мобільного", r"[Пп]оповнення (мобільного|рахунків операторів мобільного)"),
    ("чи можна повернути гроші за операцію, якої я не робив", r"оскаржу"),
    ("скільки бере банк з магазину за оплату карткою", r"Комісія за операції в еквайринговій мережі"),
    ("кредит для бізнесу коли на рахунку немає грошей", r"[Оо]вердрафт"),
    (
        "чи може банк закрити доступ до картки якщо паспорт недійсний",
        r"(ідентифікаційного документа|втрати чинності).{0,400}|призупинити розрахунки по Карті",
    ),
    ("зібрати гроші на благодійність через інтернет скільки комісія", r"Base by mono|благодійних пожертв"),
    # terms taken from the documents
    ("пеня та штрафи platinum", r"platinum.*(пеня|штраф)"),
    ("Дія.картка переказ коштів мобільний зв'язок", r"Дія\.картка.*мобільн"),
    ("картка єВідновлення тип картки валюта", r"єВідновлення.*Валюта картрахунку"),
    ("Національний кешбек картка оформлення", r"Національний кешбек.*(Оформлення|Валюта|Тип картки)"),
    ("WesternUnion вихідний переказ комісія", r"WesternUnion"),
    ("овердрафт базова процентна ставка", r"Овердрафт.*Базова процентна ставка"),
    ("Дострокова виплата підвищена процентна ставка", r"Дострокова виплата.*процентна ставка"),
    ("Market by mono комісія кількість платежів", r"Market by mono.*Кількість платежів"),
    ("monoбазар комісія продавцю", r"rates.*monoбазар"),
    ("дитяча картка зняття готівки за кордоном", r"Дитяча картка.*за кордоном"),
    ("біла картка поповнення з картки закордонного банку", r"Біла картка.*закордонного банку"),
    ("Iron Bank вид картки World Elite", r"World Elite"),
    ("сервіс накопичення Банка регулярне поповнення", r"Банка.*(Регулярне поповнення|щотижня)"),
    (
        "чорна картка збільшена відсоткова ставка",
        r"Чорна картка.*(Збільшена відсоткова|збільшен\w+ (процентн|відсотков)\w+ ставк)",
    ),
    ("токен клієнтське API заблокувати", r"анулювати Токен"),
    ("CurrencyCloud обмін GBP CAD", r"CurrencyCloud.*(GBP|CAD)"),
    ("кредит готівкою штраф за порушення", r"Кредит готівкою.*штраф"),
    ("До завтра штраф заборгованість", r"До завтра.*штраф"),
]


def rank(passages: list[FoundPassage], pattern: str) -> int | None:
    """Position of the first passage in the top 5 that answers the question."""
    for position, passage in enumerate(passages[:5], 1):
        if re.search(pattern, " ".join(f"{passage.document} | {passage.section} | {passage.text}".split())):
            return position
    return None


async def main() -> None:
    names = list(get_args(DocumentName))
    await store.update_all(names)
    await database.add_missing_vectors()
    ranks: dict[str, list[int | None]] = {"words": [], "meaning": [], "both": []}
    async with database.connect() as db:
        for question, pattern in QUESTIONS:
            by_words = await database.search_words(db, names, question)
            by_meaning = await database.search_meaning(db, names, question)
            for method, rankings in [
                ("words", [by_words]),
                ("meaning", [by_meaning]),
                ("both", [by_words, by_meaning]),
            ]:
                ranks[method].append(rank(database.merge(*rankings), pattern))
    for method, found in ranks.items():
        hits = [position for position in found if position]
        mrr = sum(1 / position for position in hits) / len(found)
        print(f"{method:8} in top 5: {len(hits)}/{len(found)}, first: {hits.count(1)}/{len(found)}, MRR {mrr:.2f}")


if __name__ == "__main__":
    asyncio.run(main())
