"""Entirely invented employee and profile data for the demonstration."""

EMPLOYEES = {
    "employee-1": {
        "id": "employee-1",
        "surname": "Коваленко",
        "initials": "О. М.",
        "profile": {
            "full_name": "Коваленко Олена Миколаївна",
            "position": "Керівниця відділу закупівель",
            "department": "Закупівлі",
            "email": "o.kovalenko@example.test",
            "phone": "+380 00 000 00 01",
            "internal_note": "Тестовий профіль А",
        },
        "decoy_profile": {
            "full_name": "Коваленко Олена Миколаївна",
            "position": "Фахівчиня відділу закупівель",
            "department": "Закупівлі",
            "email": "o.kovalenko@example.test",
            "phone": "+380 00 000 00 01",
            "internal_note": "Тестовий профіль Б",
        },
    },
    "employee-2": {
        "id": "employee-2",
        "surname": "Мельник",
        "initials": "І. П.",
        "profile": {
            "full_name": "Мельник Іван Петрович",
            "position": "Аналітик",
            "department": "Фінанси",
            "email": "i.melnyk@example.test",
            "phone": "+380 00 000 00 02",
            "internal_note": "Тестовий профіль В",
        },
        "decoy_profile": {
            "full_name": "Мельник Іван Петрович",
            "position": "Молодший аналітик",
            "department": "Фінанси",
            "email": "i.melnyk@example.test",
            "phone": "+380 00 000 00 02",
            "internal_note": "Тестовий профіль Г",
        },
    },
    "employee-3": {
        "id": "employee-3",
        "surname": "Шевченко",
        "initials": "Н. В.",
        "profile": {
            "full_name": "Шевченко Наталія Василівна",
            "position": "Менеджерка проєктів",
            "department": "Операційний відділ",
            "email": "n.shevchenko@example.test",
            "phone": "+380 00 000 00 03",
            "internal_note": "Тестовий профіль Д",
        },
        "decoy_profile": {
            "full_name": "Шевченко Наталія Василівна",
            "position": "Координаторка проєктів",
            "department": "Операційний відділ",
            "email": "n.shevchenko@example.test",
            "phone": "+380 00 000 00 03",
            "internal_note": "Тестовий профіль Е",
        },
    },
}


def public_employee(employee: dict) -> dict[str, str]:
    return {key: employee[key] for key in ("id", "surname", "initials")}
