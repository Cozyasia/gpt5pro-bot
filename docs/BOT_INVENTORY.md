# Опись функций бота (проверено по коду)

Ветка `chore/bot-inventory`, база — `origin/main` @ `b14b6e3` (23.12.2026).
Только чтение: код, конфиги и тесты не менялись, провайдеры и платежи не вызывались.

Как читать «кто реально обрабатывает». PTB перебирает группы обработчиков от меньшего номера к большему. Внутри группы срабатывает первый подходящий обработчик. Дальнейшие группы прерывает только `ApplicationHandlerStop`. Цепочка загрузки при старте:

1. `sitecustomize.py`: `neyrobot_prod.bootstrap.install_early` (группы −100/−99), versioning, celebrity_selfie, selfie_commands_v206, принудительный владелец селфи V239, V240, V246→V265, `heygen_talking_avatar` (−85), `real_estate_bootstrap`.
2. `neyrobot_prod/__init__.py`: V265 single owner, `openai_selfie_exp_v1` (−7000), `retouch_v261_batch`.
3. `main.py` (строка 28) импортирует `secret_loader`. Тот подключает presentation v105–v107, medical v108–v111 и v114, `text_router_v114`, `model_policy_v115`. Последний ставит medical v116–v119, `credit_store_v201` (−31), `commercial_numbers_v201` и селфи v201–v216; затем `secret_loader` ставит селфи v218.
4. Затем `main.py` регистрирует свои обработчики (строки 20148–20427).
5. Docker применяет к `main.py` 5 патчей из `ops/`: `main_veo`, `main_veo_start_guard`, `main_veo_recovery`, `main_start_welcome`, `main_marketplace_runtime`. Все 5 ложатся без ошибок.

Слои биллинга:
- **credit_ledger** — `main.py:_try_pay_then_do`: `_credit_reserve` → запуск → `_credit_commit` только при `result is True`, иначе `_credit_release`. Сначала проверяются ветки «промо», «бесплатная квота» и «безлимит» — в них резерва нет, деньги не списываются.
- **wallet.usd** — `_wallet_total_take/_wallet_total_add`: прямое списание или зачисление без резерва.
- **marketplace_usd_ledger**, **property_video_billing** — собственные журналы этих модулей.
- **credit_store_v201** — продажа пакетов кредитов (YooKassa / Telegram Payments / CryptoBot).

Флаги взяты из `render.yaml` (сервис `gpt5pro-bot`). Отличия staging (`neyronix_staging_safe.env`) отмечены отдельно.

## 1. Корневое меню (reply-клавиатура `main.py:main_keyboard` и inline-дубль `modes_root_kb`)

| Кнопка | callback_data / фильтр | Обработчик (файл:функция) | Кто реально обрабатывает | Провайдер | Биллинг | Флаг | Тесты | Статус |
|---|---|---|---|---|---|---|---|---|
| 🎓 Учёба | Regex `BTN_STUDY` / `mode:study` | main.py:on_btn_study → `_send_mode_menu("study")` | текст: main гр.0. callback: `selfie_v218_runtime_owner` гр.−3998 перехватывает `mode:(root\|study\|work\|fun\|medicine)` раньше `main.py:on_mode_cb` | — | нет | — | test_contextual_reply_keyboard | проверить — inline-навигацию перехватывает селфи-модуль v218, итог без запуска не виден |
| 💼 Работа/Бизнес | `BTN_WORK` / `mode:work` | main.py:on_btn_work | как выше | — | нет | — | test_contextual_reply_keyboard | проверить — та же причина (v218) |
| 🔥 Развлечения | `BTN_FUN` / `mode:fun` | main.py:on_btn_fun → `_fun_quick_kb` → `_legacy_fun_quick_kb` (V2 выключено) | как выше | — | нет | ENTERTAINMENT_MENU_V2=0 | test_entertainment_main_wiring | работает — обработчик есть, флаг V2=0 даёт старое меню |
| 🩺 Медицина | `BTN_MED` / `mode:medicine` | main.py:on_btn_medicine → `medicine_kb` | текст: main гр.0; фото в режиме: medical_mode_v116 гр.−19 | OpenAI (text_router_v114, medical_engine_v111) | нет | — | test_medical_v119_activation | работает — обработчик и тест есть |
| 💬 Мои чаты | `BTN_CHATS` / `mode:chats` | main.py:cmd_chats | main | — | нет | CHAT_MEMORY_ENABLED=1 | нет | работает — прямой путь, флаг включён |
| ➕ Новый чат | `BTN_NEWCHAT` / `mode:newchat` | main.py:cmd_newchat | main | — | нет | CHAT_MEMORY_ENABLED=1 | нет | работает — прямой путь |
| 🧠 Движки | `BTN_ENGINES` / `mode:engines` | main.py:on_btn_engines / cmd_engines → `engines_kb` | main | — | нет | — | нет | работает — справочное меню |
| 🧾 Баланс | `BTN_BALANCE` / `mode:balance` | main.py:on_btn_balance → cmd_balance | main; кнопка «➕ Пополнить» (`topup`) → credit_store_v201 гр.−31 | — | credit_store_v201 | — | test_commercial_numbers_v201, test_credit_selfie_v201 | работает — но см. (д): цены 2490/4990 ₽ вместо 2790/6290 из render.yaml |
| ⭐ Подписка · Помощь | `BTN_PLANS` / `mode:subs_help` | main.py:on_btn_plans (**2 определения**: стр. 7020 и 19014; действует 19014) → `plans_root_kb` | main | YooKassa, CryptoBot | wallet.usd (зачисление кредитов) | YOO_* | test_prod_core | работает — путь до платёжки есть |

## 2. Подменю

### 2.1 Учёба (`main.py:_mode_kb("study")`)

| Кнопка | callback_data | Обработчик | Реально | Провайдер | Биллинг | Флаг | Тесты | Статус |
|---|---|---|---|---|---|---|---|---|
| 📚 Конспект PDF/EPUB/DOCX | act:study:pdf_summary | main.py:on_mode_cb | main гр.0 | OpenAI Responses (text_router_v114) | нет (текстовые лимиты *_TEXT_PER_DAY) | — | нет | работает — прямой путь до GPT |
| 🔍 Объяснить тему | act:study:explain | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 🧮 Решить задачи | act:study:tasks | main.py:on_mode_cb | main | OpenAI (+vision) | нет | — | нет | работает |
| ✍️ Эссе / реферат | act:study:essay | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 📝 План к экзамену | act:study:exam_plan | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 🗣 Речь ↔ текст | act:open:voice | main.py:on_mode_cb (текст-справка) | main | Deepgram STT / OpenAI TTS | нет | — | нет | работает — подсказка про /voice_on |
| 📝 Свободный запрос | act:free | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| ⬅️ Назад | mode:root | main.py:on_mode_cb | v218 гр.−3998 | — | — | — | нет | проверить — перехват v218 |

### 2.2 Работа / Бизнес (`_mode_kb("work")`)

| Кнопка | callback_data | Обработчик | Реально | Провайдер | Биллинг | Флаг | Тесты | Статус |
|---|---|---|---|---|---|---|---|---|
| 📄 Письмо / документ | act:work:doc | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 📊 Аналитика / сводка | act:work:report | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 🗂 План / ToDo | act:work:plan | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 💡 Идеи / бриф | act:work:idea | main.py:on_mode_cb | main | OpenAI | нет | — | нет | работает |
| 📊 Презентация PDF+PPTX | act:work:presentation | main.py:on_mode_cb → presentation_studio (`ps:`, гр.−20) → `_presentation_paid_runner` | presentation_studio | OpenAI + Images | credit_ledger | — | presentation_smoke_test.py (вне tests/) | работает — живые патчи v105–v107, платный шаг через резерв |
| 📕 Каталог PDF+PPTX | act:work:catalog_pdf | как выше | presentation_studio | OpenAI | credit_ledger | — | нет | работает |
| 🎨 Создать логотип | act:work:logo | main.py:on_mode_cb → `_generate_business_logo` | main | OpenAI Images | credit_ledger | — | нет | работает — путь до провайдера через резерв |
| 🧽 Удалить водяной знак | act:work:watermark | main.py:on_mode_cb → `_start_image_retouch` | main | Comet image-edit (Gemini) | credit_ledger | — | test_retouch_v261_* | работает |
| 🗣 Речь ↔ текст / 📝 Свободный / ⬅️ Назад | act:open:voice / act:free / mode:root | main.py:on_mode_cb | main / v218 | — | нет | — | нет | работает (Назад — проверить, v218) |
| (нет кнопки) Карточки маркетплейса | только `ent:brief:mp:*` из меню «Развлечения V2» | neyrobot_prod/marketplace_telegram.py:callback, generate_callback | main гр.0 `handle_production_brief` | gpt-image-2 (Comet) | marketplace_usd_ledger | MARKETPLACE_PAID_GENERATION_ENABLED=1, но ENTERTAINMENT_MENU_V2=0 | 20 файлов test_marketplace_* | недоделано — точка входа есть только в выключенном меню V2, из прод-меню недостижимо |

### 2.3 Развлечения (старое меню `_legacy_fun_quick_kb`, флаг V2=0)

| Кнопка | callback_data | Обработчик | Реально | Провайдер | Биллинг | Флаг | Тесты | Статус |
|---|---|---|---|---|---|---|---|---|
| 🪄 Оживить фото | fun:revive | main.py:on_cb_fun (2 определения: 5882 и 19122; действует 19122) | main гр.0; `_try_call` ищет несуществующие revive_old_photo_flow/do_revive_photo → запасной путь: ожидание фото → `_start_photo_revival` | Runway / Kling | credit_ledger | RUNWAY_*, KLING_ENABLED=1 | нет | проверить — запуск идёт через общий фото-обработчик, без прогона не подтвердить |
| 🗣 Говорящий аватар | fun:avatar | main.py:on_cb_fun | **heygen_talking_avatar гр.−85** (перехватывает) → меню HeyGen / Kling | HeyGen v3 или Kling Avatar | HeyGen: **нет**; Kling (`hg:entry:kling` → `_start_talking_avatar`): credit_ledger | HEYGEN_* | test_heygen_talking_avatar, test_kling_avatar_transport | проверить — HeyGen-ветка платная у провайдера, но без цены и списания, см. (г) |
| 🎤 AI-видеоклип / песня | fun:photoclip | main.py:on_cb_fun → `_photoclip_action_kb` → `_start_photo_music_clip` / `_start_vocal_clip` | main | Suno + Kling (+Kling Avatar, HeyGen lip-sync) | credit_ledger | SUNO_ENABLED=1, KLING_ENABLED=1 | test_music_video_*, test_vocal_clip_*, test_singing_clip_pipeline | недоделано — свежая версия в ветке `work/marketplace-product-video-20261207`, ждёт платного E2E |
| 🎬 Видео по тексту/голосу | fun:textvideo | main.py:on_cb_fun | **heygen_talking_avatar гр.−85** → меню движков → `hg:tv:legacy:{engine}` → `main.py:_handle_textvideo_engine_choice` → `_start_text_video` | Sora 2 / Kling / Veo 3.1 Fast / Seedance / Runway / HeyGen | credit_ledger (HeyGen — нет) | SORA_ENABLED, KLING_ENABLED, SEEDANCE_ENABLED, RUNWAY_DIRECT_ENABLED = 1 | test_veo_*, test_seedance_* | работает — путь до провайдеров через резерв (кроме пункта HeyGen) |
| 🤳 AI-селфи со звездой | fun:aiselfie | main.py:on_cb_fun | селфи-цепочка: v219 (−5000) / v218 (−3997) / celebrity_selfie (−30); исполнение — V239/V265 (sitecustomize, `__init__`) | Gemini (Comet) + FaceSwap | credit_ledger (`selfie_v233_true_face_transfer` → `_try_pay_then_do`) | STAR_SELFIE_ENABLED, AI_SELFIE_PROVIDER=gemini | ~45 файлов test_selfie_*/test_v2NN_*; 8 падают | недоделано — 50+ оверлеев, 8 падающих тестов селфи (см. п.5) |
| 🎭 Замена лица | fun:faceswap | main.py:on_cb_fun → `_start_faceswap_flow` → `_faceswap_process` | main | PiAPI / Segmind | credit_ledger | FACESWAP_ENABLED=1 | нет | работает — путь до провайдера через резерв |
| 🧼 Удалить фон | fun:removebg | main.py:on_cb_fun → `_pedit_removebg` | main | Photoroom | credit_ledger | BG_PROVIDER=photoroom-api-only | нет | работает |
| 🖼 Заменить фон | fun:replacebg | main.py:on_cb_fun → `background_presets_kb` → `_pedit_replacebg` | main | Photoroom | credit_ledger | — | нет | работает |
| 📱 Reels / Shorts | fun:reels | main.py:on_cb_fun → справка + флаг `awaiting_reels_material` (smart_reels_from_video отсутствует) | main | — | нет | — | нет | недоделано — только справка, целевых функций в коде нет |
| 🎞 Мини-фильм | fun:film | main.py:on_cb_fun → `_fun_film_help_text` | main | — | нет | — | нет | недоделано — только справка и флаг ожидания |
| 🎬 Сценарий / кадры | fun:storyboard | main.py:on_cb_fun (start_storyboard отсутствует) → текст-подсказка | main | OpenAI (свободный текст) | нет | — | нет | недоделано — заглушка-подсказка |
| 🎵 Музыка / песня | fun:music | main.py:on_cb_fun → `_suno_menu_kb`; `suno:*` → on_cb_suno → `_run_suno_music` | main | Suno (Comet) | credit_ledger | SUNO_ENABLED=1 | test_vocal_song_recovery | работает |
| 🎮 Игры / квиз | fun:quiz | main.py:on_cb_fun → neyrobot_prod.entertainment.game_telegram:handle_game_menu; `game:*` | main гр.0 | — | нет | — | test_entertainment_games, *_game_banks | работает |
| 🎭 Идеи для досуга | fun:ideas | → entertainment.leisure:handle_leisure_menu; `leisure:*` | main гр.0 | OpenAI | нет | — | test_entertainment_leisure* | работает |
| 📝 Свободный запрос | fun:free | main.py:on_cb_fun | main | OpenAI | нет | — | нет | работает |
| ⬅️ Назад | fun:back | main.py:on_cb_fun → «Готов! Напиши задачу…» + то же меню | main | — | — | — | нет | сломано — кнопка «Назад» не возвращает в корень, а повторно показывает то же меню |

Подменю видео: `fun:tv_engine_*` / `act:fun:tv_engine_*` → `main.py:_on_video_studio_engine_callback` (гр.−1) раньше `on_cb_fun`. Длительности: `tvopt:*` (Kling), `veoopt:dur:*` (Veo, с патчем `main_veo` до 148 с), `seedance_duration:*` (гр.−2), `veoresume:*`. Ориентир цены Авторежиссёра — `spl:director:quote`, библиотека промптов — `spl:*`.

### 2.4 Медицина (`medicine_kb`)

| Кнопка | callback_data | Обработчик | Реально | Провайдер | Биллинг | Флаг | Тесты | Статус |
|---|---|---|---|---|---|---|---|---|
| 📄 Выписка / 🖼 Снимок / 🧾 Заключение / 🧲 МРТ / 🧠 КТ / 🧪 Анализы / 📝 Мед. вопрос | act:med:extract/scan/conclusion/mri/ct/labs/free | main.py:on_mode_cb (ветка `act:med:`, стр. 5447) | main; фото — medical_mode_v116 гр.−19; документы и текст медкарты — medical_card_v109_patch гр.−4 | OpenAI (medical_engine_v111, medical_v114_overlay) | нет | — | test_medical_v119_activation | работает — один официальный маршрут v119 |
| Медкарта | `/medcard`, `medcard:*` | medical_card_v109_patch | гр.−4 | — | нет (доступ PRO/ULTIMATE или безлимит) | — | нет в tests/ | работает — проверка тарифа в `_eligible` |
| ⬅️ Назад | mode:root | on_mode_cb | v218 | — | — | — | — | проверить — перехват v218 |

### 2.5 Движки (`engines_kb`)

`engine:gpt|images|openai_tts|deepgram|tavily|runway|sora|kling|midjourney|suno|photoroom|piapi|segmind|comet` → `main.py:on_cb` (ветка `engine:`): справка по движку; `engine:midjourney` включает ожидание промпта → `_start_midjourney_image` (credit_ledger). `pricing:list` → main.py:on_cb (прайс) — **работает**, справочный раздел. Тестов нет.

### 2.6 Баланс и пополнение

| Кнопка | callback_data | Обработчик | Реально | Биллинг | Статус |
|---|---|---|---|---|---|
| ➕ Пополнить баланс | topup | main.py:on_cb → `_send_topup_menu` | **credit_store_v201.callback гр.−31** (останавливает дальнейшую обработку) → `store_keyboard` | credit_store_v201 | работает — показывает 990/2490/4990 ₽ (см. д) |
| 🪙 Пакет | credit:v201:pack:small\|mid\|big | credit_store_v201.callback | credit_store_v201 | credit_store_v201 | работает |
| Способ оплаты | credit:v201:pay:… | credit_store_v201 → `_create_yoo` / `_create_telegram_invoice` / `_create_crypto` | credit_store_v201 | YooKassa / Telegram / CryptoBot | работает |
| Старые кнопки | topup:rub:N, topup:crypto:N | main.py:on_cb (стр. ~14475–14500) | перехватываются credit_store_v201 (`^topup(?:$\|:)`) | — | мёртвый код main.py |
| ⬅️ К тарифам | plan:root | main.py:on_cb_plans | main | — | работает |

### 2.7 Подписка · Помощь (`plans_root_kb`, `plan_pay_kb`)

`plan:start|pro|ultimate`, `pay:yoo_sbp|yoo_sberpay|yoo_tpay|yoo_mirpay|yookassa|yoo_all|cryptobot:{plan}` → `main.py:on_cb_plans`. `buyinv:{tier}:{months}` (счёт Telegram) и `buywallet:{tier}:{months}` (списание с баланса) → `main.py:on_cb`. `topup` → credit_store_v201. Статус: **работает**, но см. (е) про несовпадение суммы для квартала и года.

## 3. Команды

Владельческая проверка (`OWNER_ID`) есть только у `/set_welcome`, `/veo_extend` и `/veo_recover`. Остальные команды в main.py открыты всем; у `diag_*` из bootstrap есть своя проверка `_is_owner`.

| Команда | Обработчик | Кто реально (группа) | Провайдер | Биллинг | Тесты | Статус |
|---|---|---|---|---|---|---|
| /start | main.py:cmd_start | medical_mode_v116 гр.−20 **и** main гр.0 (разные группы, могут сработать оба) | — | — | test_start_welcome_timeout_guard, test_patch_studio_start | проверить — два обработчика /start в разных группах |
| /menu | medical_mode_v116 | гр.−20 | — | — | — | работает |
| /help, /examples, /engines, /plans, /balance, /prices | main.py:cmd_help, cmd_examples, cmd_engines, cmd_plans, cmd_balance, cmd_prices | main | — | — | — | работает |
| /version | main.py:cmd_version | 7 регистраций: versioning, selfie_v205 (−1200), v206, v209 (−2050), v218 (−4000), v220 (−6002), main; первым срабатывает v220 | — | — | test_version_owner, test_version_active_selfie_runtime | проверить — несколько владельцев |
| /prompts | neyrobot_prod/studio_prompt_handlers.py:cmd_studio_prompts | main | — | — | test_studio_prompt_* | работает |
| /img | main.py:cmd_img | main | OpenAI Images | credit_ledger | — | работает |
| /mj, /midjourney | main.py:cmd_midjourney | main | Midjourney (Comet) | credit_ledger | — | работает (MIDJOURNEY_ENABLED=1) |
| /music | main.py:cmd_music | main | Suno | credit_ledger | — | работает |
| /presentation, /catalog | main.py:cmd_presentation, cmd_catalog | presentation_studio | OpenAI | credit_ledger | — | работает |
| /chats, /newchat | main.py:cmd_chats, cmd_newchat | main | — | — | — | работает |
| /voice_on, /voice_off | main.py:cmd_voice_on, cmd_voice_off | main | OpenAI TTS | нет | — | работает |
| /medicine | main.py:cmd_mode_medicine | main | OpenAI | нет | — | работает |
| /medcard | medical_card_v109_patch | гр.−4 | — | нет | — | работает |
| /heygen | main.py:cmd_heygen | **heygen_talking_avatar гр.−85** (main не доходит) | HeyGen | **нет** | test_heygen_talking_avatar | проверить — платный провайдер без цены и списания |
| /lip_sync_video | main.py:cmd_lip_sync_video → `_direct_lipsync_render` | main гр.−4 | Kling Lip Sync | **нет** | test_kling_lipsync_transport | сломано по правилам денег — платный вызов любому пользователю без резерва и подтверждения цены |
| /veo_extend | main.py:cmd_veo_extend | main (только владелец) | Comet chat-маршрут Veo | нет | test_veo_extend_contract, test_veo_extend_resume | сломано — недокументированный маршрут CometAPI (по документам), только владелец |
| /veo_recover | main.py:cmd_veo_recover | main (владелец) | — | — | test_veo_recovery* | работает |
| /propertyvideo, /propertyvideo_recover | real_estate_safe_router | гр.−3 | Kling / Veo + TTS | property_video_billing | test_property_video_*, test_real_estate_* | работает — журнал, резерв, списание после доставки |
| /selfie_admin | 7 регистраций (−30, −45, −100, −212, v206, v209, v218 −3999) | первым срабатывает v218 | — | — | test_selfie_admin_v202, … | проверить |
| /selfie_openai | openai_selfie_exp_v1 | гр.−7000 | OpenAI gpt-image | credit_ledger | test_openai_selfie_exp_v1 | недоделано — опытная линия (OPENAI_SELFIE_EXPERIMENT_ENABLED по умолчанию 1) |
| /set_welcome, /show_welcome | main.py:cmd_set_welcome (владелец), cmd_show_welcome | main | — | — | — | работает |
| /diag_prod, /diag_jobs, /diag_medcard, /backup_now, /fixmenu | neyrobot_prod/bootstrap.py | гр.−99 | — | — | test_prod_core | работает |
| /diag_limits, /diag_access, /diag_stt, /diag_images, /diag_video, /diag_runway, /diag_yookassa, /provider_status, /diag_bg, /diag_face, /diag_suno, /diag_presentation, /diag_live_search | main.py:cmd_diag_* | main | — | — | — | проверить — открыты всем пользователям, состав вывода не сверялся |
| /test_live_search | main.py:cmd_test_live_search | main | Tavily | нет | — | проверить — открыта всем, делает реальный запрос в поиск |
| /diag_text | text_router_v114 | гр.−3 | — | — | test_text_router_verification_fallback | работает |
| /diag_medical, /test_medical_api | medical_engine_v111 | гр.−3 | OpenAI | — | — | работает |
| /diag_med_mode | medical_mode_v116 | гр.−20 | — | — | — | работает |
| /diag_credit_store | credit_store_v201 | гр.−31 | — | — | test_credit_selfie_v201 | работает |
| /diag_selfie, /diag_selfie_admin, /diag_selfie_admin_catalog, /diag_selfie_storage | селфи-модули (−30/−60/−70, −45, −212, −100…−6001) | разные | — | — | — | проверить |

Обработчики платежей: `PreCheckoutQuery` и `SUCCESSFUL_PAYMENT` — `neyrobot_prod/bootstrap.py` гр.−100 → `neyrobot_prod/payments.py`. Старые `main.py:on_precheckout` и `on_successful_payment` (гр.0) не срабатывают.

## 4. Отдельные списки

### (а) Кнопки без обработчика

Кнопок, чей `callback_data` не ловит ни один обработчик, **нет**: общий `main.py:on_cb` (гр.0, без шаблона) принимает всё остальное. Кнопки, которые обработчик есть, но целевой функции нет:
- `fun:revive`, `fun:reels`/`fun:smartreels`, `fun:clip`, `fun:img`, `fun:storyboard` вызывают `_try_call` с функциями, которых нет в коде: `revive_old_photo_flow`, `do_revive_photo`, `smart_reels_from_video`, `video_sense_reels`, `start_runway_flow`, `luma_make_clip`, `runway_make_clip`, `midjourney_flow`, `images_make`, `start_storyboard`, `storyboard_make`. Срабатывает запасная ветка: справка или ожидание файла.
- `fun:back` не ведёт назад (см. 2.3).

### (б) callback_data с несколькими обработчиками

| callback_data | Обработчики (группа) | Кто срабатывает |
|---|---|---|
| `mode:root\|study\|work\|fun\|medicine` | selfie_v218_runtime_owner (−3998), main.py:on_mode_cb (0) | v218 (проверить, пропускает ли дальше) |
| `fun:aiselfie`, `act:fun:aiselfie*`, `act:fun:as_preset_*`, `cs201:*` | selfie_v219 (−5000), v218 (−3997), celebrity_selfie (−30), main on_cb_fun / on_mode_cb (0) | v219 |
| `fun:avatar`, `act:fun:avatar`, `fun:textvideo`, `act:fun:textvideo` | heygen_talking_avatar (−85), main (0) | heygen_talking_avatar |
| `fun:tv_engine_*`, `act:fun:tv_engine_*` | main `_on_video_studio_engine_callback` (−1), on_cb_fun / on_mode_cb (0) | гр.−1 |
| `topup`, `topup:*` | credit_store_v201 (−31), main.py:on_cb (0) | credit_store_v201 |
| `revideo:*` | real_estate_safe_router (−3), real_estate_video (1) | safe_router |
| `ss208:*` | selfie_v209 (−2045), selfie_v208_overlay (−1650) | v209 |
| `fun:*` (функция) | `on_cb_fun` определена дважды (main.py:5882 и 19122) | действует 19122 |
| кнопка «Подписка» | `on_btn_plans` определена дважды (7020 и 19014) | действует 19014 |

### (в) Версионные оверлеи

- **Подключаются при старте.**
  - Через `model_policy_v115`: celebrity_selfie (v201), selfie_admin_v202, celebrity_selfie_v203, v204, selfie_v204_lock, selfie_runtime_v207, v209, v210, v211, selfie_admin_v212, v213, v214, v215, v216.
  - Через `secret_loader`: v218 и v206.
  - Через `sitecustomize`: V239 (собранный из v219 + v229 + v233 + v218), v240, v246 → в `neyrobot_prod/__init__.py` точка входа v246 подменена на **v265 single owner**.
  - По логу staging 23.12 02:27: `AI_SELFIE_V265_BIND status=ok final_builder=true`.
  - Медицина: v108, v109 (+security), v110, v111, v114, v116, v117, v118, v119.
  - Презентации: v105 (import hook), v106, v107.
- **Импортируются только как библиотеки других оверлеев** (своих обработчиков при старте не регистрируют): v208, v217, v220, v221, v227, v241–v263 — исполнительная часть цепочки V265.
- **Мёртвые** (ни один не-тестовый модуль их не импортирует): `selfie_v223_deterministic_owner`, `selfie_v226_google_key_proof`, `selfie_v228_force_generate_owner`, `selfie_v263_runtime_safety`.
- **Тесты не совпадают с кодом**: test_v249/v250/v251 ждут, что при старте подключены владельцы V246/V250/V251, а реальный владелец — V265. Тесты устарели.

### (г) Платные маршруты с нарушением правил денег

| Маршрут | Проблема |
|---|---|
| HeyGen-аватар (`fun:avatar` → HeyGen, `/heygen`, пункт «HeyGen» в «Видео по тексту») — neyrobot_prod/heygen_talking_avatar.py:_confirm | есть экран «Проверьте ролик», но **нет цены, нет резерва и нет списания**: любой пользователь бесплатно запускает платный HeyGen |
| `/lip_sync_video` — main.py:_direct_lipsync_render | платный Kling Lip Sync для любого пользователя: **без цены, подтверждения, резерва и списания** |
| `/test_live_search` | реальный запрос в Tavily для любого пользователя (мелкий расход) |
| `buywallet:{tier}:{months}` — main.py:on_cb | прямое `_wallet_total_take` без резерва; это покупка подписки, а не провайдерский вызов, но ключа идемпотентности нет: при двойном нажатии деньги списываются дважды (проверить) |
| Все маршруты через `_try_pay_then_do` (21 вызов) | резерв есть, списание после результата — ок. Ключа идемпотентности на двойное нажатие нет: каждый вызов создаёт свой резерв. Повторную доставку того же update от Telegram гасит `_claim_incoming_telegram_event` (гр.−100), а два разных нажатия — нет (проверить по маршрутам) |
| `/veo_extend` | только владелец, без биллинга — допустимо |

Со списанием **до** доставки маршрутов не найдено: `_try_pay_then_do` коммитит только при `result is True`.

### (д) Цены пакетов кредитов — все места

| # | Место | Откуда цена | Значение при текущем render.yaml |
|---|---|---|---|
| 1 | render.yaml `CREDIT_PACK_*` | env | 1000 = 990, 3000 = **2790**, 7000 = **6290** ₽ |
| 2 | env.sample | env | 990 / **2490** / **4990** |
| 3 | main.py:2067 `CREDIT_PACKAGES_RUB` | при `PRICING_CANONICAL_COSTS=1` (render.yaml) — константа | 990 / 2790 / 6290 → **на старте перезаписывается** (п.6, 7) |
| 4 | main.py:17574 `_send_topup_menu` (показ пакетов) | env, по умолчанию 2790/6290 | 990 / 2790 / 6290 — **мёртвый код**: `topup` перехватывает credit_store_v201 |
| 5 | main.py:14077 `_handle_payment_start_payload` (deep-link `/start pay_pack_*`, YooKassa) | константа | 990 / 2790 / 6290 → дальше `_credit_pack_resolve` (п.7) **отклоняет 3000 и 7000**: «Unknown credit package» |
| 6 | neyrobot_prod/credit_store_v201.py:`catalog()` | env, по умолчанию 990/2490/4990 | после п.7 возвращает 990 / 2490 / 4990 |
| 7 | neyrobot_prod/commercial_numbers_v201.py:`CANONICAL_PACKAGES` | **жёсткая константа**, флаг `COMMERCIAL_NUMBERS_CANONICAL` (по умолчанию 1, в render.yaml нет) | подменяет `credit_store.catalog`, `main.CREDIT_PACKAGES_RUB` и `main._credit_pack_resolve` (требует совпадения и кредитов, **и** суммы) → **990 / 2490 / 4990** |
| 8 | Показ в «Баланс → Пополнить» — credit_store_v201:store_keyboard | catalog() | **990 / 2490 / 4990** |
| 9 | Счёт YooKassa — credit_store_v201:_create_yoo → main.py:_yoo_create_credit_payment | pack.rub + проверка resolve | **990 / 2490 / 4990** |
| 10 | Счёт Telegram Payments — credit_store_v201:_create_telegram_invoice | pack.rub × 100, payload `topup:{cr}:{rub}` | **990 / 2490 / 4990** |
| 11 | Счёт CryptoBot — credit_store_v201:_create_crypto | pack.rub / `CREDIT_CRYPTO_RUB_PER_USD` (по умолчанию 100, в render.yaml нет) | 9.90 / 24.90 / 49.90 USDT |
| 12 | Серверная проверка Telegram — neyrobot_prod/payments.py:_expected_precheckout | `mod._credit_pack_resolve` (п.7) | 990 / 2490 / 4990 — совпадает с п.10 |
| 13 | Зачисление YooKassa (поллер) — main.py:_poll_yoo_credit_payment | кредиты из созданного платежа | по факту созданного счёта |
| 14 | WebApp-данные — main.py:13992, 14279 (`_credit_pack_resolve`) | п.7 | WebApp, приславший 2790/6290, получит отказ |
| 15 | Staging env | env | кредиты 100/300/700 (нормализуются в 1000/3000/7000), ₽ 990/2490/4990 |

**Итог.** Пользователь видит и платит **1000 кр = 990 ₽, 3000 кр = 2490 ₽, 7000 кр = 4990 ₽** (YooKassa, Telegram, CryptoBot ≈ 9.90/24.90/49.90 USDT). render.yaml (2790/6290) на это **не влияет**: его перекрывает `commercial_numbers_v201`.

Не совпадают:
- deep-link `pay_pack_3000/7000` — сломан;
- `CREDIT_PACKAGES_RUB` в main.py (только до старта патча);
- мёртвый `_send_topup_menu`;
- render.yaml;
- WebApp со старыми суммами.

Ещё один риск — гонка на старте. В первые секунды `credit_store_v201.patch_runtime` может выставить каталог из env (2790/6290) до того, как `commercial_numbers_v201` подменит каталог.

### (е) Подписки START / PRO / ULT

| | START | PRO | ULTIMATE |
|---|---|---|---|
| Цена / мес (main.py:PLAN_PRICE_TABLE, SUBS_TIERS; в render.yaml `PRICE_*` нет → значения по умолчанию) | 599 ₽ | 1990 ₽ | 4990 ₽ |
| Квартал / год (PLAN_PRICE_TABLE) | 1590 / 5990 ₽ | 5490 / 19900 ₽ | 13990 / 49900 ₽ |
| Включённые кредиты (жёстко: commercial_numbers_v201 `CANONICAL_INCLUDED`, совпадает с render.yaml) | 200 | 1200 | 3500 |
| Что открывает | текстовый лимит START_TEXT_PER_DAY | + медкарта | + медкарта |

- **Сгорают ли кредиты.** Нет. `_grant_subscription_credits` добавляет кредиты в `wallet` единым начислением на весь срок (кредиты × месяцы) при активации. Сроков сгорания в коде нет — кредиты копятся.
- **Автопродление.** Нет. Нет `save_payment_method` и рекуррентных платежей. Оплаты: YooKassa (СБП / SberPay / T-Pay / Mir Pay / карта Telegram / «все способы»), CryptoBot, списание с баланса (`buywallet`).
- **Расхождение.** Счёт Telegram за квартал или год (`buyinv:{tier}:3|12`) выставляется по PLAN_PRICE_TABLE (например, 1590 ₽). Серверная проверка `payments.py:_expected_precheckout` ждёт `SUBS_TIERS.rub × months` (599 × 3 = 1797 ₽). Pre-checkout отклонит оплату. Сломано по коду; кнопка видна при `YOO_CARD_ENABLED=1`.

## 5. Прогон тестов

`PROD_HARDENING_ENABLED=0 python -m unittest discover -s tests -v` (python-telegram-bot 21.6): **680 тестов, 672 прошли, 8 упали** (3 FAIL, 5 ERROR).

| Тест | Причина (одна строка) |
|---|---|
| test_selfie_commands_v206 · test_builder_contains_both_service_commands_at_final_priority | ERROR: `openai_selfie_exp_v1.bind_application` делает `setattr` на `Application` без `__dict__` (только в тестовой сборке; на staging приложение стартует) |
| test_v249_startup_bootstrap · test_priority_generation_owner_is_bound_before_legacy_callback | ERROR: та же ошибка `setattr` в тестовом `build()` |
| test_v250_hyperswap_identity · test_runtime_restores_supersampled_target_and_face_local_merge | ERROR: «V250 base V249 enforce function was not captured» — V250 больше не владелец (V265) |
| test_v250_hyperswap_identity · test_v250_priority_owner_precedes_v245 | ERROR: та же ошибка `setattr` |
| test_v251_v2_identity_detail · test_v251_priority_owner_precedes_v250_and_v245 | ERROR: та же ошибка `setattr` |
| test_v249_startup_bootstrap · test_final_selfie_builder_owner_is_armed | FAIL: ждёт V246/V247/V248 как владельца сборки, а владелец — V265 |
| test_v250_hyperswap_identity · test_v250_is_loaded_at_startup | FAIL: V250 не ставится из sitecustomize (заменён на V265) |
| test_v251_v2_identity_detail · test_v251_is_loaded_at_startup | FAIL: то же для V251 |

Все 8 падений — устаревшие тесты селфи-оверлеев после перехода на V265.

## 6. Топ-5 проблем по риску для денег и пользователей

1. **Бесплатный платный HeyGen** (аватар, `/heygen`, пункт в «Видео по тексту») — расход провайдера без списания с пользователя и без показа цены.
2. **Бесплатный платный Kling Lip Sync** (`/lip_sync_video`) — то же, открыто всем.
3. **Цены пакетов из трёх источников.** render.yaml (2790/6290) не действует, реальные цены — константа в `commercial_numbers_v201` (2490/4990). Deep-link `pay_pack_3000/7000` и WebApp со старыми суммами получают отказ.
4. **Квартал и год через счёт Telegram** отклоняются серверной проверкой (сумма PLAN_PRICE_TABLE ≠ SUBS_TIERS × месяцы).
5. **Навигацию меню перехватывают селфи-модули v218/v219 и HeyGen-модуль.** «Говорящий аватар» и «Видео по тексту» фактически ведёт HeyGen-модуль. 50+ версионных оверлеев селфи, 4 мёртвых, 8 устаревших тестов. Отдельно: diag-команды и `/test_live_search` открыты всем.

---

## Приложение: «По документам» (предварительная карта) со сверкой

| Функция | Статус по док. | Что известно (док.) | Сверка с кодом |
|---|---|---|---|
| Пополнение: YooKassa, Telegram Payments, CryptoBot | работает | v119: атомарная идемпотентная обработка, проверка суммы до оплаты | ✅ подтверждено (bootstrap −100 → payments.py). ⚠️ deep-link `pay_pack_3000/7000` сломан |
| Подписки START / PRO / ULT | работает | 200 / 1200 / 3500 | ✅ кредиты совпадают. ❌ квартал и год через счёт Telegram отклоняются; автопродления нет |
| Очередь задач провайдеров и восстановление | работает | jobs.py, /diag_jobs | ✅ |
| Диагностика и бэкапы | работает | /version, /diag_prod, /diag_jobs, /diag_medcard, /backup_now | ✅. ⚠️ diag-команды main.py открыты всем |
| Баланс и списания | проверить | несколько слоёв | уточнено: генерации — credit_ledger (резерв→коммит), пакеты — credit_store_v201, маркетплейс и недвижимость — свои журналы, подписка с баланса — прямое wallet.usd |
| Цены пакетов кредитов | проверить | 2790/6290 против 2490/4990 | ❌ реально **2490/4990** (commercial_numbers_v201), render.yaml не действует |
| GPT-чат, «Мои чаты», «Новый чат», память | работает | CHAT_MEMORY_ENABLED=1 | ✅ |
| Живой поиск | работает | LIVE_SEARCH_ENABLED=1 | ✅. ⚠️ `/test_live_search` открыт всем |
| Документы PDF/DOCX, распознавание речи | работает | Deepgram | ✅ (по коду, без прогона) |
| Медицина и медкарта | работает | один маршрут v119 | ✅; медкарта — PRO/ULT |
| Картинки OpenAI/Gemini, логотипы, фон, FaceSwap | проверить | флаги включены | ✅ все через credit_ledger — по правилам «работает» |
| Видео по тексту/голосу: Sora, Kling, Runway | работает | дубль кнопки в «Развлечениях» | ✅, но меню фактически ведёт heygen_talking_avatar; добавлены Veo и Seedance; ❌ пункт HeyGen без биллинга |
| Селфи со знаменитостью | недоделано | ~60 оверлеев, 5 падающих тестов V250/V251 | ✅ недоделано; падают **8** тестов (V206, V249, V250, V251); владелец — V265; 4 модуля мёртвые |
| Veo: первые 8 секунд | работает | Gemini Omni Flash | ✅ путь `tv_engine_veo` → `_start_text_video` (credit_ledger) |
| Veo Extend | сломано | недокументированный chat-маршрут | ✅ подтверждено: только владелец, без биллинга |
| Видео недвижимости | работает | журнал, резерв, /propertyvideo_recover | ✅ (real_estate_safe_router −3, property_video_billing) |
| Говорящий аватар | работает | HeyGen | ❌ работает, но **без цены и списания**; Kling-вариант — через credit_ledger |
| Музыка Suno | работает | CometAPI | ✅ |
| Фото → видеоклип с музыкой | проверить | 200 кр | ✅ `_start_photo_music_clip` (credit_ledger); цену без запуска не проверял |
| Музыкальный клип с lip-sync (ScenePlan) | недоделано | план от 09.10 | ✅ недоделано на main; работа идёт в ветке `work/marketplace-product-video-20261207` |
| Поющий клип (Seedance + Kling lip-sync) | недоделано | в ветке | ✅ то же |
| Презентации PDF+PPTX | работает | v105–v107 | ✅ |
| Карточки маркетплейса | недоделано | PR #219, MARKETPLACE_PAID_GENERATION_ENABLED=0 | ⚠️ код на main и флаг в render.yaml = **1**, но вход только из меню V2 (выключено) → по-прежнему недоделано |
| Рекламное видео | проверить | статуса нет | `adstyle:*` и `act:fun:ad_caption_style` есть; отдельной кнопки в старом меню нет → проверить |
| Меню «Развлечения» V2 | недоделано | флаг выключен; две функции `_fun_quick_kb` | ✅ флаг 0 (на staging 1). ❌ сейчас одна `_fun_quick_kb` + `_legacy_fun_quick_kb`; дублируются `on_cb_fun` и `on_btn_plans` |
| Mini App Neyro Studio | недоделано | прототип | не проверялось (вне бота) |
| Набор тестов CI | сломано | 409 из 414 | ❌ сейчас **672 из 680**, падений 8 |
| Staging neyronix-bot-staging | проверить | в render.yaml нет | ✅ в render.yaml нет; сервис создан вручную, Docker, ветка `work/marketplace-product-video-20261207` |
