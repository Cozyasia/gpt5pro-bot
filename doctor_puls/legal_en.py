"""English versions of the documents. The Russian text in legal.py prevails; keep both in step."""
import pay

def owner(who):
    return {"Алдуненков Сергей Сергеевич, самозанятый (плательщик налога на профессиональный доход)": "Sergey Sergeevich Aldunenkov, self-employed in Russia (payer of the professional income tax)"}.get(who, who)

def build(DATE, MAIL, WHO, INN, ADDR, HOURS, L):
    link = lambda t, n: f"[{t}]({L % n})"
    ZPP, GK, PD, MED = link("Consumer Protection Law of Russia", 305), link("Civil Code of Russia", 5142), link("Federal Law 152-FZ on personal data", 61801), link("Federal Law 323-FZ on health protection", 121895)
    WHO = owner(WHO)
    OWNER = "\n".join(["**Provider and data operator**", WHO] + [f"Tax ID (INN): {INN}"] * bool(INN) + [f"Address: {ADDR}"] * bool(ADDR) + [f"Contact: {MAIL}"]); p = pay.ITEMS
    price = lambda k: f"{p[k]['rub']} ₽ or {p[k]['stars']} Telegram Stars"
    offer = f"""**📜 User agreement**
Version of {DATE}. This is a translation. If it differs from the Russian version, the Russian version prevails, unless the mandatory law of your country says otherwise.

**1. What this agreement is**
1.1. This is a public offer (Articles 435 and 437 of the {GK}). By tapping “Start” you accept it in full. If you disagree with any clause, do not use the bot.
1.2. The Provider gives access to the program “Doctor Pulse”. With the help of artificial intelligence (AI) it prepares informational reports on text, voice, photos and PDF files and keeps a diary, a medical record and reminders.
1.3. You must be 18 or older. By tapping “Start” you confirm your age and legal capacity.
1.4. The bot is not aimed at countries where such a service requires a licence or registration that the Provider does not have. Check that using it is allowed where you live.

**2. What the bot is not**
2.1. “Doctor” in the name and in the chat is the name and character of a program. Your questions are answered by AI, there is no human doctor in the chat.
2.2. The Provider is not a medical organisation. The bot does not provide medical care or medical services (Article 2 of the {MED}), does not hold telemedicine consultations, does not make diagnoses, does not prescribe treatment and does not issue prescriptions or certificates.
2.3. The bot is not registered as a medical device in any country and is not intended for clinical decisions.
2.4. “Visit”, “report”, “diagnostics”, “medical record” and similar words describe functions of the program. They are not medical documents.
2.5. The bot's conclusions, including possible causes and names of medicines, are assumptions and information for a conversation with a doctor. Only a doctor who treats you makes a diagnosis and prescribes treatment.

**3. Emergencies**
3.1. The bot is not a rescue service. Nobody monitors your condition, an answer may be late or not come at all.
3.2. If life is at risk, call your local emergency number at once. Do not wait for the bot. No warning from the bot does not mean there is no danger.

**4. Limits of AI**
4.1. AI makes mistakes: it may misread a number, miss a finding on a scan, mix up sides or give an inaccurate or outdated fact. The second check lowers this risk but does not remove it.
4.2. A photo of a scan is worse than the original. A report does not replace a radiologist's description.
4.3. The bot knows only what you send and cannot examine you.
4.4. Charts, diary notes and reminders are auxiliary. A reminder may not arrive because of a failure, connection or Telegram settings. Keep important dates elsewhere too.

**5. What you are responsible for**
5.1. You decide how to use the answers and are responsible for those decisions.
5.2. You agree:
• to compare the numbers in a report with the original document;
• not to start, change or stop treatment and not to take prescription medicines without a doctor;
• not to delay seeing a doctor or calling an ambulance because of the bot's answer;
• to give accurate information: age, pregnancy, allergies, conditions, medicines;
• to check contraindications in the leaflet and with a doctor or pharmacist;
• to protect access to your Telegram and your account password: actions from your account are treated as yours.
5.3. By sending another person's documents you confirm that you have their consent or are their legal representative (parent, guardian). You are responsible if you do not have this right. If the Provider suffers losses because of this, it may claim them under the law.
5.4. You may not: present the bot's answers as a doctor's opinion, use them to treat other people or for the work of a clinic, insurance or hiring decisions, resell access, hack or overload the bot, or send illegal materials.

**6. Liability of the Provider**
6.1. To the extent allowed by law the Provider is not liable for:
• decisions based on the bot's answers and their consequences;
• consequences of breaching sections 2–5, or of incomplete or wrong data from the user;
• actions of doctors, clinics, laboratories and pharmacies;
• failures of Telegram, payment systems, hosting, the AI provider or the connection that are not its fault;
• force majeure (Article 401 of the {GK}).
6.2. The bot is provided as is. The Provider does not promise that a report will match a doctor's opinion or suit your purpose.
6.3. This agreement does not remove liability that the law does not allow to exclude (Article 16 of the {ZPP}, Articles 400 and 401 of the {GK}) and does not limit your rights as a consumer, including mandatory rights in your country.

**7. Payment**
7.1. Chat, the diary and visit reminders are free. Reports are paid with credits, the price is shown in the bot before you start.
7.2. Prices: {p['c100']['credits']} credits {price('c100')}, {p['c300']['credits']} credits {price('c300')}, {p['c1000']['credits']} credits {price('c1000')}. A 30-day subscription: Plus {price('plus')} ({p['plus']['credits']} credits), Pro {price('pro')} ({p['pro']['credits']} credits). You can pay with Telegram Stars, with crypto through CryptoBot, or by card through YooKassa. What a Star costs in your currency is set by Telegram or the app store. New prices do not affect what is already paid.
7.3. The subscription does not renew itself. There are no repeated charges, the bot does not receive or store card data.
7.4. A report counts as provided when it is delivered to the chat. If it is not delivered because of a failure, the credits are returned to your balance.
7.5. Credits work only inside the bot. Gifted credits cannot be exchanged for money.

**8. Refunds**
8.1. You may give up the service at any time (Article 32 of the {ZPP}). The payment is returned minus the costs actually incurred, including reports already made.
8.2. Write to {MAIL}. State the invoice number from the bot and the payment date. A lawful request is met within 10 days. Money is returned the same way if possible. Stars return to your Telegram balance.
8.3. If a report was made with defects, you have rights under Article 29 of the {ZPP}. The fact that your doctor reached another conclusion is not by itself a defect of the program.

**9. Rights to materials**
9.1. Your documents remain yours. The Provider uses them only to run the bot.
9.2. You may save, print and show reports to a doctor. You may not publish them as a doctor's opinion.
9.3. The program, design and name of the bot belong to the Provider.

**10. Changes and blocking**
10.1. The bot will tell you about material changes and ask you to accept the new version. Services already paid for follow the terms of the payment day.
10.2. If clause 5.4 is broken, access may be suspended. Unused payment is returned under section 8.
10.3. The Provider may close the bot after giving notice and returning unused payment.

**11. Disputes**
11.1. Russian law applies. This does not take away the protection that mandatory consumer law of your country gives you. Please write to us first: {MAIL}. It is usually faster than a court, but it is not required.
11.2. A consumer chooses the court under Article 17 of the {ZPP} or under the mandatory law of their country.
11.3. If one clause is found invalid, the others stay in force.

{OWNER}"""
    priv = f"""**🔒 Data policy**
Version of {DATE}. This is a translation, the Russian version prevails unless the mandatory law of your country says otherwise.

**1. What data**
• Telegram ID, name and username provided by Telegram, the chosen language, country mark and time zone.
• If you created an account on the website: email, fingerprints of the password and of the recovery code (the password itself is not stored), registration date. The IP address is used in server memory to protect against password guessing and is not written to the database; the hosting provider keeps addresses in its own logs.
• If you sign in with Yandex: your Yandex ID account number and name.
• Everything you send: messages, voice messages, photos, PDF files. They may contain names, age, tests, diagnoses, scans and medicines. The law treats health data as a special category (Article 10 of the {PD}).
• The medical record, diary and reminders, if you created them.
• Invoices: number, amount, date, status. Card data stays with the payment system.
• Technical logs: time, type of operation, volume and errors, without the text of messages.
• The mark that you accepted the documents: version and time.
• For the web account: a one-time sign-in code and a technical cookie for 30 days. There are no advertising cookies.

**2. Why and on what basis**
• To prepare reports and keep the medical record, diary and reminders: your consent.
• To take payment and refund it: performance of the agreement and legal requirements.
• To protect the bot and answer claims: the operator's legitimate interest, without health data.
The bot does not target advertising using your health data and does not sell data.

**3. Who receives it**
• OpenAI (USA): texts, voice and images for the AI's answer. When searching for a medicine equivalent, OpenAI searches the internet by ingredient, form and country, without your data.
• Render (a US company, server in Singapore): the hosting where the bot runs and its database is stored.
• Telegram: message delivery and payment in Stars.
• YooKassa and CryptoBot: invoice data, without health data.
• Government bodies: only on a lawful request.
The USA and Singapore may not provide the same level of data protection as your country. If this does not suit you, do not use the bot.

**4. How long it is kept**
• Email and password fingerprint: while the account exists. To delete them too, write to {MAIL}.
• The chat in the bot's memory: up to {HOURS} h without activity or until the /delete command.
• A report put aside until payment: 2 days.
• The medical record, diary and reminders: until you delete them or withdraw consent. Past reminders are deleted automatically.
• Payment details and consent marks: for as long as the law and defence in a dispute require.
• Copies at OpenAI, Telegram and in hosting backups are deleted under the rules of those services.
• You delete the messages in the Telegram chat yourself.

**5. How it is protected**
The medical record, diary and reminder texts are stored encrypted. Access to the server is limited. No service gives complete protection from hacking, so cover your insurance number, passport number and address on photos: they are not needed for a report.

**6. Your rights**
To learn what data is held, correct it, export the medical record to PDF, withdraw consent, and complain to the data protection authority of your country or to a court.
• Delete everything at once: “📄 Terms and data” → “🗑 Withdraw consent and delete everything”.
• Other requests: {MAIL}. We answer within 10 working days.

**7. Other people and children**
Send a family member's documents only with their consent or as their legal representative. People under 18 may not use the bot on their own.

{OWNER}"""
    cons = f"""**✍️ Consent to personal data processing**
Version of {DATE}. A separate document under Articles 9 and 10 of the {PD}. This is a translation, the Russian version prevails unless the mandatory law of your country says otherwise.

By tapping “✅ I agree, start”, I freely, of my own will and in my own interest allow the operator to process my personal data.

**Who I am:** the owner of the Telegram account or website account from which the button is tapped.

**What data:** Telegram ID, name and username; email, if I sign in with it; full name, age, sex; messages, voice messages, photos and documents; health data: symptoms, diagnoses, tests, scans, medicines, allergies, diary values, visit dates.

**Purpose:** informational reports with the help of AI, a medical record, a diary and reminders.

**Actions:** collection, recording, organisation, storage, correction, retrieval, use, transfer (access) to the parties below, deletion. Processing is automated.

**Who may receive it, including abroad:** OpenAI, USA (AI answers); Render, USA, server in Singapore (hosting and database); Telegram (message delivery). I understand that the level of data protection there may be lower than in my country.

**Term:** until I withdraw it. I can withdraw it at any time with the button “Withdraw consent and delete everything” or by writing to {MAIL}. After that the operator stops processing and deletes the data, except what the law requires it to keep.

{OWNER}"""
    return {"offer": offer, "priv": priv, "cons": cons}

ASK = ("🔒 Last step\n\n"
       "To go through your symptoms and tests I need your consent to process data, including health data.\n\n"
       "The medical record and diary are stored encrypted in Singapore. For a report your document is processed by AI on a server in the USA. You can delete everything at any time.")
