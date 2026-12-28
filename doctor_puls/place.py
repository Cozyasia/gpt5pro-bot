"""Где лежит база. Слова «в России» появляются в текстах, только когда бот действительно работает с сервером в России."""
import os
RU = bool(os.environ.get("DB_REMOTE"))
PAIRS = [
    ("Данные зашифрованы и лежат на сервере бота, он может быть за рубежом.", "Данные зашифрованы и хранятся в России."),
    ("Записи зашифрованы и лежат на сервере бота, он может быть за рубежом.", "Записи зашифрованы и хранятся в России."),
    ("Записи и файлы зашифрованы и лежат на сервере бота, он может быть за рубежом.", "Записи и файлы зашифрованы и хранятся в России."),
    ("Сообщения и файлы обрабатывает ИИ на зарубежных серверах, база бота тоже за рубежом.", "Медкарта и дневник хранятся в России. Сообщения и файлы для ответа обрабатывает ИИ на зарубежных серверах."),
    ("Медкарта и дневник хранятся в зашифрованном виде. Для разбора документ обрабатывает ИИ на зарубежном сервере.", "Медкарта и дневник хранятся в России в зашифрованном виде. Для разбора документ обрабатывает ИИ на зарубежном сервере."),
    ("• Render (компания из США, сервер в Сингапуре): хостинг, на котором работает бот и лежит его база.", "• Хостинг в России: база бота, то есть медкарта, дневник, напоминания, счета и отметки о согласии.\n• Render (компания из США, сервер в Сингапуре): на нём работает сама программа. Через него проходят сообщения и файлы, переписка временно держится в его памяти."),
    ("Render, США, сервер в Сингапуре (хостинг и база);", "Render, США, сервер в Сингапуре (работа программы, временная память; база хранится в России);"),
    ("Документы обрабатывает ИИ на зарубежных серверах, база бота тоже за рубежом. Медкарта и дневник хранятся в зашифрованном виде.", "Медкарта и дневник хранятся в России в зашифрованном виде. Для разбора документы обрабатывает ИИ на зарубежных серверах."),
    ("The data is encrypted and stored on the bot's server in Singapore.", "The data is encrypted and stored in Russia."), ("Entries are encrypted and stored on the bot's server in Singapore.", "Entries are encrypted and stored in Russia."),
    ("Entries and files are encrypted and stored on the bot's server in Singapore.", "Entries and files are encrypted and stored in Russia."),
    ("Messages and files are processed by AI on servers in the USA, the bot's database is in Singapore.", "The medical record and diary are stored in Russia. Messages and files are processed for the answer by AI on servers in the USA."),
    ("The medical record and diary are stored encrypted in Singapore.", "The medical record and diary are stored encrypted in Russia."),
    ("• Render (a US company, server in Singapore): the hosting where the bot runs and its database is stored.", "• Hosting in Russia: the bot's database, that is the medical record, diary, reminders, invoices and consent marks.\n• Render (a US company, server in Singapore): runs the program itself. Messages and files pass through it, and the chat is kept in its memory for a short time."),
    ("Render, USA, server in Singapore (hosting and database);", "Render, USA, server in Singapore (running the program, temporary memory; the database is in Russia);"),
    ("The USA and Singapore may not provide", "The USA, Singapore and Russia may not provide"),
    ("Documents are processed by AI on servers in the USA, the bot's database is in Singapore. The medical record and diary are stored encrypted.", "The medical record and diary are stored encrypted in Russia. Documents are processed for the report by AI on servers in the USA."),
]
def fix(t, on=None):
    if RU if on is None else on:
        for a, b in PAIRS: t = t.replace(a, b)
    return t
