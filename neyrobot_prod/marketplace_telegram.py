"""Telegram UI adapter for marketplace product intake (no billing or generation)."""
import json
import logging
import sqlite3
import time

from .marketplace_studio import (
    ProductProject, Stage, Output, Marketplace, SHOT_ROLE_NAMES,
    select_output, select_marketplace, continue_after_references, upload_message,
    set_video_script_preview, begin_video_script_edit, edit_video_script,
    approve_video_script, shot_role_options, required_shot_roles,
    toggle_shot_role, confirm_shotlist,
)
from .marketplace_assets import brief_fact_conflicts
from .marketplace_flags import marketplace_video_generation_enabled
from .marketplace_navigation import back, cancel
from .marketplace_profiles import marketplace_profile

STATE_KEY = 'marketplace_product_project'
log = logging.getLogger(__name__)


def _video_enabled(context):
    return (
        bool((getattr(context, 'bot_data', None) or {}).get('marketplace_video_enabled'))
        and marketplace_video_generation_enabled()
    )


def video_enabled(context):
    """Expose the same fail-closed video gate to host media handlers."""
    return _video_enabled(context)


def _has_unlimited_access(update):
    """Use the host application's canonical account access rule."""
    user = getattr(update, 'effective_user', None)
    if user is None:
        return False
    import sys
    for module_name in ('__main__', 'main'):
        runtime = sys.modules.get(module_name)
        checker = getattr(runtime, 'is_unlimited', None) if runtime is not None else None
        if callable(checker):
            try:
                return bool(checker(int(user.id), getattr(user, 'username', None) or ''))
            except Exception as exc:
                log.warning("Marketplace unlimited access check failed: %s", type(exc).__name__)
                return False
    return False


def load(data):
    value = data.get(STATE_KEY) or {}
    return ProductProject(output=Output(value['output']) if value.get('output') else None,
                          marketplace=Marketplace(value['marketplace']) if value.get('marketplace') else None,
                          stage=Stage(value.get('stage', 'output')),
                          reference_ids=tuple(value.get('reference_ids', ())),
                          brief=value.get('brief', ''),
                          video_script=value.get('video_script', ''),
                          video_script_confirmed=bool(value.get('video_script_confirmed', False)),
                          video_duration_seconds=int(value.get('video_duration_seconds', 15) or 15),
                          generation_job_id=value.get('generation_job_id', ''),
                          attributes_confirmed=bool(value.get('attributes_confirmed', False)),
                          approved=bool(value.get('approved', False)),
                          brief_answers=tuple(str(item) for item in (value.get('brief_answers') or ())[:4]),
                          brief_step=int(value.get('brief_step', 0) or 0),
                          shot_roles=tuple(str(item) for item in (value.get('shot_roles') or ())))


def save(data, project):
    data[STATE_KEY] = dict(output=project.output.value if project.output else None,
                           marketplace=project.marketplace.value if project.marketplace else None,
                           stage=project.stage.value, reference_ids=list(project.reference_ids),
                           brief=project.brief, video_script=project.video_script,
                           video_script_confirmed=project.video_script_confirmed,
                           video_duration_seconds=project.video_duration_seconds,
                           generation_job_id=project.generation_job_id,
                           attributes_confirmed=project.attributes_confirmed,
                           approved=project.approved,
                           brief_answers=list(project.brief_answers),
                           brief_step=project.brief_step,
                           shot_roles=list(project.shot_roles))


def _write_draft(db_path, user_id, project):
    if not db_path or not user_id:
        return
    payload = {}
    save(payload, project)
    with sqlite3.connect(db_path, timeout=20) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS marketplace_drafts("
            "user_id INTEGER PRIMARY KEY,payload TEXT NOT NULL,updated_ts INTEGER NOT NULL)"
        )
        con.execute(
            "INSERT INTO marketplace_drafts(user_id,payload,updated_ts) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload,updated_ts=excluded.updated_ts",
            (int(user_id), json.dumps(payload[STATE_KEY], ensure_ascii=False), int(time.time())),
        )


def _delete_draft(db_path, user_id):
    if not db_path or not user_id:
        return
    with sqlite3.connect(db_path, timeout=20) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS marketplace_drafts("
            "user_id INTEGER PRIMARY KEY,payload TEXT NOT NULL,updated_ts INTEGER NOT NULL)"
        )
        con.execute("DELETE FROM marketplace_drafts WHERE user_id=?", (int(user_id),))


def _draft_identity(update, context):
    query = getattr(update, 'callback_query', None)
    user = getattr(update, 'effective_user', None) or getattr(query, 'from_user', None)
    user_id = int(getattr(user, 'id', 0) or 0)
    bot_data = getattr(context, 'bot_data', None) or {}
    return user_id, bot_data.get('marketplace_db_path')


def _persist_context_draft(update, context, project):
    user_id, db_path = _draft_identity(update, context)
    try:
        _write_draft(db_path, user_id, project)
    except Exception as exc:
        log.warning("Marketplace draft persist failed user_id=%s: %s", user_id, type(exc).__name__)


def _restore_context_draft(update, context, *, expected_stage=None):
    """Restore a missing draft, or refresh a stale in-memory stage from SQLite."""
    state_present = STATE_KEY in context.user_data
    current_valid = False
    if state_present:
        try:
            current = load(context.user_data)
            current_valid = True
            if expected_stage is None or current.stage == expected_stage:
                return True
        except Exception as exc:
            log.warning("Marketplace in-memory draft rejected: %s", type(exc).__name__)

    user_id, db_path = _draft_identity(update, context)
    if not db_path or not user_id:
        return current_valid
    try:
        with sqlite3.connect(db_path, timeout=20) as con:
            row = con.execute(
                "SELECT payload FROM marketplace_drafts WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if not row:
            return current_valid
        value = json.loads(row[0])
        project = load({STATE_KEY: value})
        if expected_stage is not None and project.stage != expected_stage:
            return current_valid
        previous_stage = load(context.user_data).stage.value if current_valid else None
        save(context.user_data, project)
        event = "refreshed" if current_valid else "restored"
        log.info(
            "Marketplace draft %s from SQLite stage=%s previous_stage=%s",
            event, project.stage.value, previous_stage,
        )
        return True
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            log.warning("Marketplace draft restore failed: %s", type(exc).__name__)
        return current_valid
    except Exception as exc:
        log.warning("Marketplace draft restore rejected: %s", type(exc).__name__)
        return current_valid


def restore_draft(update, context):
    """Restore a persisted product draft before routing non-text media updates."""
    return _restore_context_draft(update, context)


def buttons(project, *, video_enabled=None, unlimited=False):
    video_enabled = (
        marketplace_video_generation_enabled()
        if video_enabled is None
        else bool(video_enabled) and marketplace_video_generation_enabled()
    )
    if project.stage == Stage.OUTPUT:
        choices = [
            ('Студийные фото · 3 кадра', 'mp:output:photos'),
            ('Главное фото + инфографика · 2 файла', 'mp:output:infographics'),
        ]
        if video_enabled:
            choices.append(('Видео-реклама с AI-аватаром', 'mp:output:video'))
        choices.append(('Полный комплект · 4 фото + инфографика', 'mp:output:complete'))
        return choices
    if project.output == Output.VIDEO and not video_enabled:
        return [('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.MARKETPLACE:
        return [(name, 'mp:market:' + value) for name, value in
                [('Wildberries', 'wildberries'), ('Ozon', 'ozon'), ('Яндекс Маркет', 'yandex'),
                 ('Avito', 'avito'), ('Amazon', 'amazon'), ('Универсальный', 'generic')]]
    if project.stage == Stage.REFERENCES:
        add_photo_label = (
            '📎 Добавить ещё фото' if project.reference_ids else '📎 Добавить фото'
        )
        return [(add_photo_label, 'mp:more'), ('Продолжить', 'mp:continue'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.BRIEF:
        controls = []
        if project.brief_step > 0:
            controls.append(('Предыдущий вопрос', 'mp:brief:previous'))
            if project.brief_step < 4:
                controls.append(('Пропустить вопрос', 'mp:brief:skip'))
        else:
            controls.append(('Назад к фотографиям', 'mp:back'))
        controls.append(('Отмена', 'mp:cancel'))
        return controls
    if project.stage == Stage.REVIEW:
        return [('Характеристики верны', 'mp:confirm'), ('Исправить последний ответ', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.SHOTLIST:
        selected = set(project.shot_roles)
        controls = [
            (('✅ ' if role in selected else '▫️ ') + SHOT_ROLE_NAMES[role], 'mp:shot:toggle:' + role)
            for role in shot_role_options(project)
        ]
        controls.extend([('Подтвердить план кадров', 'mp:shot:confirm'), ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')])
        return controls
    if project.stage == Stage.APPROVAL:
        if project.output == Output.VIDEO and not project.video_script_confirmed:
            return [('Подготовить текст ролика', 'mp:preview'),
                    ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
        create_label = (
            'Создать за указанную стоимость'
            if not unlimited else 'Создать без списания'
        )
        return [('Проверить задание', 'mp:preview'), ('Рассчитать стоимость', 'mp:quote'),
                (create_label, 'mp:generate'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.SCRIPT_REVIEW:
        return [('Сценарий подходит', 'mp:script:approve'),
                ('Изменить текст', 'mp:script:edit'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.SCRIPT_EDIT:
        return [('Назад к сценарию', 'mp:back'), ('Отмена', 'mp:cancel')]
    return [('Отмена', 'mp:cancel')]


_BRIEF_PROMPTS = (
    "📝 Шаг 1/4 — товар. Как называется товар? Укажите категорию и бренд/модель, если известны. Если не уверены — опишите предмет своими словами, мы не будем угадывать скрытые сведения.",
    "📋 Шаг 2/4 — характеристики. Какие точные данные известны: размер или объём, материал, цвет, комплектация, совместимость? Укажите только подтверждённое и исправьте ошибки голосового ввода; неизвестные сведения можно пропустить.",
    "⭐ Шаг 3/4 — факты для инфографики. Назовите до трёх коротких подтверждённых фактов или преимуществ. Если повторяете объём, материал, цвет, размер или комплектацию, используйте те же данные, что и в шаге 2. Не добавляйте обещания, сертификаты и непроверенные свойства.",
    "🎨 Шаг 4/4 — оформление. Какой фон и настроение нужны: светлая студия, премиальный тёмный фон или сцена использования? Укажите, что в товаре и упаковке нельзя менять."
)


def prompt(project):
    if project.stage == Stage.OUTPUT:
        return '🛍 Мастер маркетплейсов. Выберите комплект карточки или формат видео-рекламы; число файлов указано на кнопках.'
    if project.stage == Stage.MARKETPLACE:
        return 'Выберите маркетплейс.'
    if project.stage == Stage.REFERENCES:
        if project.output == Output.VIDEO:
            return (
                'Для видео Seedance использует первое загруженное фото товара как '
                'визуальный референс, поэтому начните с главного ракурса.\n\n'
                + upload_message(project)
            )
        return upload_message(project)
    if project.stage == Stage.BRIEF:
        step = min(max(int(project.brief_step), 0), len(_BRIEF_PROMPTS) - 1)
        profile = marketplace_profile(project.marketplace.value if project.marketplace else None)
        if step == 0:
            return (f"📝 Шаг 1/4 — товар для {profile.name}. Как он называется? Укажите категорию "
                    "и бренд/модель, если известны; если нет — просто опишите предмет.")
        if step == 2 and project.output == Output.PHOTOS:
            return ("🎯 Шаг 3/4 — покупатель и сценарий. Кто обычно покупает товар и где/как его используют? "
                    "Какую подтверждённую особенность показать заметнее? Это поможет выбрать кадры, "
                    "но не станет рекламной надписью или неподтверждённым фактом.")
        if step == 3:
            return (_BRIEF_PROMPTS[step] + " "
                    f"Профиль {profile.name}: {profile.ratio_label}; {profile.summary}. "
                    "Пожелания к стилю будут учтены в этих рамках.")
        return _BRIEF_PROMPTS[step]
    if project.stage == Stage.REVIEW:
        profile = marketplace_profile(project.marketplace.value if project.marketplace else None)
        review = (f'Проверьте бриф для {profile.name} ({profile.ratio_label}):\n\n'
                  + (project.brief or '—')
                  + '\n\nФотографий: ' + str(len(project.reference_ids))
                  + '\nПравила макета: ' + profile.summary)
        conflicts = brief_fact_conflicts(project.brief)
        if conflicts:
            review += ('\n\n⚠️ Проверьте несовпадение между характеристиками и фактами инфографики:\n'
                       + '\n'.join('• ' + item for item in conflicts)
                       + '\nИсправьте последний ответ перед подтверждением.')
        else:
            review += '\nПодтвердите характеристики или вернитесь к последнему ответу.'
        return review
    if project.stage == Stage.SCRIPT_REVIEW:
        return (
            'Проверьте текст, который произнесёт AI-аватар. Исправьте любые неточные '
            'характеристики до генерации:\n\n' + project.video_script
        )
    if project.stage == Stage.SCRIPT_EDIT:
        return 'Пришлите исправленный текст речи аватара одним сообщением (до 1200 символов).'
    if project.stage == Stage.APPROVAL and project.output == Output.VIDEO:
        return (
            'Текст AI-ведущего подтверждён. Можно проверить задание, рассчитать точную '
            'стоимость ролика и запустить его после отдельного подтверждения.'
        )
    if project.stage == Stage.SHOTLIST:
        required = required_shot_roles(project)
        selected_names = [SHOT_ROLE_NAMES[role] for role in project.shot_roles]
        selected_text = '\n'.join('• ' + name for name in selected_names) or '• Пока ни одного'
        infographic_note = ' Инфографика также включена в полный комплект.' if project.output == Output.COMPLETE else ''
        return (
            '📸 План съёмки под категорию товара. Главное фото уже включено.' + infographic_note + ' Выберите '
            f'ровно {required} дополнительных кадра. Выбрано: {len(project.shot_roles)} из {required}.\n\n'
            'Выбрано:\n' + selected_text +
            '\n\nОтметьте подходящие сцены. Число генераций и стоимость фиксированы для выбранного комплекта.'
        )
    profile = marketplace_profile(project.marketplace.value if project.marketplace else None)
    if project.output == Output.PHOTOS:
        output_note = 'Все студийные фотографии будут без текста и рекламных элементов.'
    else:
        output_note = 'Главное фото остаётся без надписей; инфографика содержит максимум три крупных подтверждённых факта.'
    return (f'Площадка: {profile.name} · формат {profile.ratio_label}. '
            + output_note + ' Проверьте задание, получите точную стоимость '
            'и только затем подтвердите создание комплекта.')


def apply_action(project, action):
    if action == 'cancel':
        return cancel()
    if action == 'back':
        return back(project)
    if action == 'more' and project.stage == Stage.REFERENCES:
        return project
    if action == 'brief:skip':
        from .marketplace_studio import skip_brief_answer
        return skip_brief_answer(project)
    if action == 'brief:previous':
        from .marketplace_studio import previous_brief_answer
        return previous_brief_answer(project)
    if action == 'confirm':
        from .marketplace_studio import confirm_attributes
        conflicts = brief_fact_conflicts(project.brief)
        if conflicts:
            raise ValueError(
                'Нельзя подтвердить бриф: ' + '; '.join(conflicts)
                + '. Исправьте последний ответ, затем проверьте бриф снова.'
            )
        return confirm_attributes(project)
    if action == 'script:approve':
        return approve_video_script(project)
    if action == 'script:edit':
        return begin_video_script_edit(project)
    if action == 'shot:confirm':
        return confirm_shotlist(project)
    if action.startswith('shot:toggle:'):
        return toggle_shot_role(project, action.rsplit(':', 1)[-1])
    if action in ('preview', 'quote', 'generate') and project.stage == Stage.APPROVAL:
        return project
    if action == 'finish' and project.stage == Stage.APPROVAL:
        raise ValueError('Нажмите «Создать за указанную стоимость», чтобы запустить генерацию.')
    if action == 'continue':
        return continue_after_references(project)
    if action.startswith('output:'):
        return select_output(project, Output(action.split(':', 1)[1]))
    if action.startswith('market:'):
        return select_marketplace(project, Marketplace(action.split(':', 1)[1]))
    raise ValueError('Invalid marketplace action')


async def callback(update, context):
    query = update.callback_query
    raw = query.data or ''
    if raw.startswith('ent:brief:mp:'):
        action = raw.removeprefix('ent:brief:mp:')
    elif raw.startswith('mp:'):
        action = raw.removeprefix('mp:')
    else:
        return
    _restore_context_draft(update, context)
    if STATE_KEY not in context.user_data:
        await query.message.reply_text('Проект уже закрыт. Начните новый через меню.')
        return
    if action == 'output:video' and not _video_enabled(context):
        await query.message.reply_text(
            'Создание видео-рекламы пока отключено. Средства не списаны.'
        )
        return
    project = load(context.user_data)
    if (
        project.output == Output.VIDEO
        and not _video_enabled(context)
        and action not in ('back', 'cancel')
    ):
        await query.message.reply_text(
            'Создание видео-рекламы пока отключено. Средства не списаны.'
        )
        return
    if action == 'more' and project.stage == Stage.REFERENCES:
        count = len(project.reference_ids)
        if count:
            text = (
                'Чтобы добавить ещё фото, нажмите на скрепку 📎 рядом с полем ввода, '
                'выберите изображение и отправьте его в чат.'
            )
        else:
            text = (
                'Нажмите на скрепку 📎 рядом с полем ввода, выберите изображение '
                'и отправьте его в чат.'
            )
        await query.answer(text=text, show_alert=True)
        return
    if action == 'continue' and context.user_data.get('mp_album_last_photo_at'):
        import time
        if time.monotonic() - context.user_data['mp_album_last_photo_at'] < 3:
            await query.message.reply_text('Фотоальбом ещё загружается. Подождите несколько секунд и нажмите «Продолжить» снова.')
            return
    try:
        project = apply_action(project, action)
    except ValueError as error:
        await query.message.reply_text(str(error))
        return
    if action == 'quote':
        await quote_callback(update, context, project)
        return
    if action == 'generate':
        await generate_callback(update, context, project)
        return
    if action == 'preview':
        from .marketplace_generation import prepare_generation, build_product_image_prompt
        try:
            request = prepare_generation(
                project,
                require_video_script=(project.output != Output.VIDEO),
            )
        except ValueError as error:
            await query.message.reply_text(str(error))
            return
        if request.output == Output.VIDEO:
            if project.video_script:
                script_project = set_video_script_preview(project, project.video_script)
            else:
                service = (getattr(context, 'bot_data', None) or {}).get(
                    'marketplace_video_script_service'
                )
                if service is None:
                    await query.message.reply_text(
                        'Подготовка сценария ролика сейчас недоступна. Генерация не запускалась.'
                    )
                    return
                try:
                    script = await service(
                        request=request,
                        user_id=update.effective_user.id,
                        chat_id=update.effective_chat.id,
                    )
                    script_project = set_video_script_preview(project, script)
                except (ValueError, RuntimeError) as error:
                    await query.message.reply_text(str(error))
                    return
                except Exception:
                    log.exception('Marketplace product-video script creation failed')
                    await query.message.reply_text(
                        'Не удалось подготовить текст ролика. Попробуйте ещё раз; платная генерация не запускалась.'
                    )
                    return
            save(context.user_data, script_project)
            _persist_context_draft(update, context, script_project)
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            markup = InlineKeyboardMarkup([
                [InlineKeyboardButton(label, callback_data='ent:brief:' + data)]
                for label, data in buttons(script_project, video_enabled=_video_enabled(context))
            ])
            await query.message.reply_text(
                'Черновик речи AI-аватара (только из сведений, которые вы указали). '
                'Проверьте формулировки; при необходимости нажмите «Изменить текст».\n\n'
                + script_project.video_script,
                reply_markup=markup,
            )
        else:
            try:
                preview = build_product_image_prompt(request)
                if request.shot_roles:
                    shot_names = [SHOT_ROLE_NAMES[role] for role in request.shot_roles]
                    preview += '\n\nПлан комплекта: главное фото; ' + '; '.join(shot_names)
                    if request.output == Output.COMPLETE:
                        preview += '; инфографика'
            except ValueError as error:
                await query.message.reply_text(str(error))
                return
            await query.message.reply_text('Предпросмотр задания для генератора (без запуска и списания):\n\n' + preview)
        return
    if action not in ('preview', 'quote'):
        context.user_data.pop('mp_quoted_usd_cents', None)
        context.user_data.pop('mp_quote_fingerprint', None)
        context.user_data.pop('mp_generation_job_id', None)
        context.user_data.pop('mp_quote_details', None)
        context.user_data.pop('mp_quote_created_ts', None)
    if action == 'cancel':
        context.user_data.pop(STATE_KEY, None)
        context.user_data.pop('mp_last_album_id', None)
        context.user_data.pop('mp_album_status_message', None)
        context.user_data.pop('mp_album_last_photo_at', None)
        user_id, db_path = _draft_identity(update, context)
        try:
            _delete_draft(db_path, user_id)
        except Exception as exc:
            log.warning("Marketplace draft delete failed user_id=%s: %s", user_id, type(exc).__name__)
    else:
        save(context.user_data, project)
        _persist_context_draft(update, context, project)
        if action == 'continue':
            for key in ('mp_last_album_id', 'mp_album_status_message', 'mp_album_last_photo_at', 'mp_quoted_usd_cents', 'mp_quote_fingerprint', 'mp_quote_details', 'mp_quote_created_ts', 'mp_generation_job_id'):
                context.user_data.pop(key, None)
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data='ent:brief:' + data)]
        for label, data in buttons(
            project,
            video_enabled=_video_enabled(context),
            unlimited=_has_unlimited_access(update),
        )
    ])
    await query.message.reply_text(prompt(project), reply_markup=keyboard)


async def receive_photo(update, context):
    """Consume product images only while the marketplace wizard awaits references.

    Telegram can deliver gallery images as PhotoSize entries or as image documents.
    Return False for unrelated messages so the other bot workflows keep ownership.
    """
    from .marketplace_studio import add_references

    message = getattr(update, 'effective_message', None) or getattr(update, 'message', None)
    if message is None:
        return False

    photos = getattr(message, 'photo', None) or ()
    document = getattr(message, 'document', None)
    file_id = None
    media_kind = None
    document_mime = ''
    document_ext = ''

    if photos:
        file_id = getattr(photos[-1], 'file_id', None)
        media_kind = 'photo'
    elif document:
        document_mime = (getattr(document, 'mime_type', None) or '').lower().strip()
        filename = (getattr(document, 'file_name', None) or '').lower()
        import os
        document_ext = os.path.splitext(filename)[1]
        image_exts = {'.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif'}
        if not document_mime.startswith('image/') and document_ext not in image_exts:
            return False
        file_id = getattr(document, 'file_id', None)
        media_kind = 'document'
    else:
        return False

    _restore_context_draft(update, context, expected_stage=Stage.REFERENCES)
    if STATE_KEY not in context.user_data:
        log.info("Marketplace image not consumed: no active reference draft media=%s", media_kind)
        return False
    try:
        project = load(context.user_data)
    except Exception as exc:
        log.warning("Marketplace image ignored; invalid draft: %s", type(exc).__name__)
        return False
    if project.stage != Stage.REFERENCES:
        log.info("Marketplace image not consumed: draft stage=%s media=%s", project.stage.value, media_kind)
        return False
    if project.output == Output.VIDEO and not _video_enabled(context):
        await message.reply_text(
            'Создание видео-рекламы пока отключено. Загрузка для этого черновика остановлена.'
        )
        return True

    if media_kind == 'document':
        supported_mimes = {'image/jpeg', 'image/png', 'image/webp'}
        supported_exts = {'.jpg', '.jpeg', '.png', '.webp'}
        if document_mime not in supported_mimes and document_ext not in supported_exts:
            await message.reply_text(
                'Для карточки пришлите изображение в формате JPG, PNG или WebP. '
                'Этот файл останется вне проекта карточки.'
            )
            return True

    if not file_id:
        await message.reply_text('Не удалось прочитать файл изображения. Отправьте фотографию ещё раз.')
        return True
    try:
        project = add_references(project, (file_id,))
    except ValueError as error:
        await message.reply_text(str(error))
        return True
    save(context.user_data, project)
    _persist_context_draft(update, context, project)
    album = getattr(message, 'media_group_id', None)
    if album:
        import time
        context.user_data['mp_album_last_photo_at'] = time.monotonic()
    if album and context.user_data.get('mp_last_album_id') == album:
        status_id = context.user_data.get('mp_album_status_message')
        if status_id:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            try:
                await context.bot.edit_message_text(
                    chat_id=update.effective_chat.id,
                    message_id=status_id,
                    text=prompt(project),
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(label, callback_data='ent:brief:' + action)]
                        for label, action in buttons(
                            project,
                            video_enabled=_video_enabled(context),
                            unlimited=_has_unlimited_access(update),
                        )
                    ]),
                )
            except Exception:
                pass
        return True
    if album:
        context.user_data['mp_last_album_id'] = album
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data='ent:brief:' + action)]
        for label, action in buttons(
            project,
            video_enabled=_video_enabled(context),
            unlimited=_has_unlimited_access(update),
        )
    ])
    sent = await message.reply_text(prompt(project), reply_markup=markup)
    log.info("Marketplace reference accepted media=%s count=%s", media_kind, len(project.reference_ids))
    if album and sent:
        context.user_data['mp_album_status_message'] = sent.message_id
    return True


async def receive_text(update, context):
    """Consume text while the wizard awaits a product brief or script edit."""
    if not update.message or not update.message.text:
        return False
    return await receive_transcript(update, context, update.message.text)


async def receive_transcript(update, context, transcript):
    """Accept brief or script text through the shared validation path.

    Speech-to-text remains the host application's responsibility; this function
    can also receive ordinary typed text from the Telegram adapter.
    """
    from .marketplace_studio import set_brief_answer
    _restore_context_draft(update, context)
    if STATE_KEY not in context.user_data or not update.message:
        return False
    try:
        project = load(context.user_data)
    except Exception as exc:
        log.warning("Marketplace text draft rejected: %s", type(exc).__name__)
        return False
    if (
        project.output == Output.VIDEO
        and project.stage in (Stage.BRIEF, Stage.SCRIPT_EDIT)
        and not _video_enabled(context)
    ):
        await update.message.reply_text(
            'Создание видео-рекламы пока отключено. Изменения в черновик не внесены.'
        )
        return True
    if project.stage == Stage.SCRIPT_EDIT:
        try:
            project = edit_video_script(project, transcript)
        except ValueError as error:
            await update.message.reply_text(str(error))
            return True
    elif project.stage == Stage.BRIEF:
        try:
            project = set_brief_answer(project, transcript)
        except ValueError as error:
            await update.message.reply_text(str(error))
            return True
    else:
        return False
    save(context.user_data, project)
    _persist_context_draft(update, context, project)
    for key in (
        'mp_quoted_usd_cents', 'mp_quote_fingerprint', 'mp_quote_details',
        'mp_quote_created_ts', 'mp_generation_job_id',
    ):
        context.user_data.pop(key, None)
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data='ent:brief:' + action)]
        for label, action in buttons(
            project,
            video_enabled=_video_enabled(context),
            unlimited=_has_unlimited_access(update),
        )
    ])
    await update.message.reply_text(prompt(project), reply_markup=markup)
    return True


def start_project(user_data, *, user_id=None, db_path=None):
    """Start a fresh product-card draft; explicit entrypoint for the host menu."""
    project = ProductProject()
    for key in ('mp_last_album_id', 'mp_album_status_message', 'mp_album_last_photo_at'):
        user_data.pop(key, None)
    save(user_data, project)
    try:
        _write_draft(db_path, user_id, project)
    except Exception as exc:
        log.warning("Marketplace draft start persist failed user_id=%s: %s", user_id, type(exc).__name__)
    return project


def is_active(user_data, stage=None):
    """Gate shared photo/text/voice handlers without stealing unrelated updates."""
    if STATE_KEY not in user_data:
        return False
    try:
        return stage is None or load(user_data).stage == stage
    except Exception as exc:
        log.warning("Marketplace in-memory draft could not be routed: %s", type(exc).__name__)
        return False


def clear_project(user_data):
    user_data.pop(STATE_KEY, None)
    for key in ('mp_last_album_id', 'mp_album_status_message', 'mp_album_last_photo_at'):
        user_data.pop(key, None)


async def quote_callback(update, context, project):
    """Quote only through a configured billing integration; never invent prices."""
    from .marketplace_generation import prepare_generation

    try:
        if project.output == Output.VIDEO and not _video_enabled(context):
            raise ValueError('Видеореклама пока отключена. Средства не списаны.')
        request = prepare_generation(project)
        quote_service = context.bot_data.get('marketplace_quote_service')
        if quote_service is None:
            await update.callback_query.message.reply_text(
                'Расчёт стоимости пока недоступен. Кредиты не списаны.'
            )
            return
        quote = await quote_service(request=request, user_id=update.effective_user.id)
        from .marketplace_pricing import MarketplaceQuote
        if not isinstance(quote, MarketplaceQuote):
            raise ValueError('Сервис стоимости не вернул полный расчёт в USD.')
        quote = MarketplaceQuote.from_dict(quote.to_dict())
        expected_media_type = 'video' if request.output == Output.VIDEO else 'image'
        if quote.media_type != expected_media_type:
            raise ValueError('Расчёт стоимости не соответствует выбранному формату.')
        from .marketplace_quote import fingerprint
        import time
        context.user_data['mp_quoted_usd_cents'] = quote.amount_cents
        context.user_data['mp_quote_fingerprint'] = fingerprint(request)
        context.user_data['mp_quote_details'] = quote.to_dict()
        context.user_data['mp_quote_created_ts'] = time.time()

        result_names = {
            Output.PHOTOS: 'Студийные фото · 3 кадра',
            Output.INFOGRAPHICS: 'Главное фото + инфографика · 2 файла',
            Output.VIDEO: 'Вертикальная видео-реклама с AI-аватаром',
            Output.COMPLETE: 'Полный комплект · 4 фото + инфографика',
        }
        profile = marketplace_profile(request.marketplace)
        if quote.media_type == 'video':
            details = (
                f'Длительность: {quote.duration_seconds} сек.\n'
                'Визуальный референс: первое загруженное фото товара.\n'
            )
        else:
            details = (
                f'Изображений в результате: {quote.delivered_image_count}.\n'
                f'Файлов в комплекте: {quote.delivered_image_count}.\n'
                f'Основных референсов: {quote.selected_reference_count} '
                f'из {len(request.reference_file_ids)}.\n'
            )
        unlimited = _has_unlimited_access(update)
        format_label = (
            'вертикальный 9:16' if quote.media_type == 'video' else profile.ratio_label
        )
        if unlimited:
            pricing_note = (
                f'Обычная стоимость: {quote.credits} кр. (${quote.retail_usd:.2f} USD).\n'
                'Безлимитный режим тестирования: к списанию 0 кр.\n\n'
            )
            launch_note = 'Для запуска нажмите «Создать без списания». '
        else:
            pricing_note = (
                f'Итоговая стоимость: {quote.credits} кр. (${quote.retail_usd:.2f} USD).\n'
                f'Сумма списания после доставки: {quote.credits} кр. (${quote.retail_usd:.2f} USD).\n\n'
            )
            launch_note = 'Для запуска нажмите «Создать за указанную стоимость». '
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        create_label = (
            'Создать без списания' if unlimited
            else 'Создать за указанную стоимость'
        )
        await update.callback_query.message.reply_text(
            'Расчёт готов:\n'
            f'Результат: {result_names[request.output]}.\n'
            f'Площадка: {profile.name}; формат: {format_label}.\n'
            + details + pricing_note + launch_note
            + (
                'Результат будет создан без списания по безлимитному режиму.'
                if unlimited
                else 'До успешной доставки результата списаний не будет.'
            ),
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton(create_label, callback_data='ent:brief:mp:generate')
            ]]),
        )
    except (ValueError, RuntimeError) as error:
        await update.callback_query.message.reply_text(str(error))


async def generate_callback(update, context, project):
    """Run paid generation only after validating the accepted quote and provider."""
    import os
    import uuid
    from .marketplace_generation import prepare_generation
    from .marketplace_quote import validated_marketplace_quote

    message = update.callback_query.message
    try:
        request = prepare_generation(project)
        quote = validated_marketplace_quote(context.user_data, request)
        if os.getenv('MARKETPLACE_PAID_GENERATION_ENABLED') != '1':
            raise ValueError('Платная генерация отключена администратором. Средства не списаны.')
        ledger = context.bot_data.get('marketplace_usd_ledger')
        if ledger is None:
            raise ValueError('Платёжный модуль не настроен. Средства не списаны.')

        is_video = request.output == Output.VIDEO
        unlimited = _has_unlimited_access(update)
        if is_video:
            if not _video_enabled(context):
                raise ValueError('Видеореклама пока не включена администратором. Средства не списаны.')
            provider = context.bot_data.get('marketplace_video_provider')
            if not provider:
                raise ValueError('Seedance через Comet не настроен для видеорекламы. Средства не списаны.')
            if quote.media_type != 'video':
                raise ValueError('Сначала получите расчёт именно для видеоролика.')
        else:
            if request.output not in (Output.PHOTOS, Output.INFOGRAPHICS, Output.COMPLETE):
                raise ValueError('Этот формат не поддерживается платным генератором.')
            provider = context.bot_data.get('marketplace_image_client')
            if provider is None:
                raise ValueError('Генератор изображений не настроен. Средства не списаны.')
            if quote.media_type != 'image':
                raise ValueError('Сначала получите расчёт именно для изображений.')

        lock = context.user_data.get('mp_generation_lock')
        if lock is None:
            import asyncio
            lock = asyncio.Lock()
            context.user_data['mp_generation_lock'] = lock
        if lock.locked():
            raise ValueError('Генерация уже выполняется. Дождитесь результата.')

        async with lock:
            if is_video:
                from .marketplace_studio import set_generation_job_id
                from .marketplace_video_pipeline import (
                    generate_video_and_deliver,
                    validate_video_quote,
                )
                validate_video_quote(request, quote, provider)
                job_id = project.generation_job_id or uuid.uuid4().hex
                project = set_generation_job_id(project, job_id)
                save(context.user_data, project)
                _persist_context_draft(update, context, project)
                if unlimited:
                    start_message = (
                        f'Запрос принят. Ролик: {quote.duration_seconds} сек, 9:16. '
                        f'Обычная стоимость: {quote.credits} кр. '
                        f'(${quote.retail_usd:.2f} USD). Безлимитный режим: '
                        'к списанию 0 кр. Запускаю Seedance.'
                    )
                else:
                    start_message = (
                        f'Запрос принят. Ролик: {quote.duration_seconds} сек, 9:16. '
                        f'Подтверждённая стоимость: {quote.credits} кр. '
                        f'(${quote.retail_usd:.2f} USD). Запускаю Seedance.'
                    )
                await message.reply_text(start_message)
                await generate_video_and_deliver(
                    project=project,
                    bot=context.bot,
                    chat_id=update.effective_chat.id,
                    provider_config=provider,
                    credit_ledger=ledger,
                    user_id=update.effective_user.id,
                    quote=quote,
                    quote_accepted=True,
                    provider_enabled=True,
                    billing_exempt=unlimited,
                    job_id=job_id,
                    artifact_dir=context.bot_data.get(
                        'marketplace_artifact_dir', '/data/marketplace_jobs'
                    ),
                )
            else:
                from .marketplace_pipeline import generate_and_deliver
                user_id = update.effective_user.id
                previous_job_id = context.user_data.get('mp_generation_job_id')
                retrying_known_pre_generation_failure = False
                if (
                    isinstance(previous_job_id, str)
                    and await ledger.can_retry_known_pre_generation_failure(
                        user_id=user_id,
                        idempotency_key=f'marketplace:{user_id}:{previous_job_id}',
                    )
                ):
                    job_id = uuid.uuid4().hex
                    context.user_data['mp_generation_job_id'] = job_id
                    retrying_known_pre_generation_failure = True
                else:
                    job_id = context.user_data.setdefault(
                        'mp_generation_job_id', uuid.uuid4().hex
                    )
                profile = marketplace_profile(request.marketplace)
                if unlimited:
                    start_message = (
                        f'Запрос принят для {profile.name}. Будет создано изображений: '
                        f'{quote.delivered_image_count}. Безлимитный доступ активен: '
                        'баланс не списывается. Начинаю обработку.'
                    )
                else:
                    start_message = (
                        f'Запрос принят для {profile.name}. Будет создано изображений: '
                        f'{quote.delivered_image_count}. Подтверждённая стоимость: '
                        f'{quote.credits} кр. (${quote.retail_usd:.2f} USD). Начинаю обработку.'
                    )
                if retrying_known_pre_generation_failure:
                    start_message = (
                        'Предыдущая попытка завершилась до создания изображения. '
                        'Запускаю повторно.\n\n' + start_message
                    )
                await message.reply_text(start_message)
                await generate_and_deliver(
                    project=project,
                    bot=context.bot,
                    chat_id=update.effective_chat.id,
                    provider_client=provider,
                    credit_ledger=ledger,
                    user_id=update.effective_user.id,
                    quote=quote,
                    quote_accepted=True,
                    provider_enabled=True,
                    billing_exempt=unlimited,
                    job_id=job_id,
                    artifact_dir=context.bot_data.get(
                        'marketplace_artifact_dir', '/data/marketplace_jobs'
                    ),
                )
                context.user_data.pop('mp_generation_job_id', None)

            clear_project(context.user_data)
            user_id, db_path = _draft_identity(update, context)
            try:
                _delete_draft(db_path, user_id)
            except Exception as exc:
                log.warning('Marketplace draft cleanup failed user_id=%s: %s', user_id, type(exc).__name__)
            for key in (
                'mp_quoted_usd_cents', 'mp_quote_fingerprint', 'mp_quote_details',
                'mp_quote_created_ts', 'mp_generation_job_id',
            ):
                context.user_data.pop(key, None)
            await message.reply_text(
                (
                    'Готово. MP4-ролик отправлен в чат. По безлимитному режиму '
                    'списано: 0 кр.' if unlimited else 'Готово. MP4-ролик отправлен в чат.'
                ) if is_video
                else 'Готово. Комплект отправлен файлами без сжатия.'
            )
    except Exception as error:
        if project.output == Output.VIDEO:
            from .marketplace_video_pipeline import (
                VideoGenerationFailedError,
                VideoGenerationUncertainError,
            )
            if isinstance(error, VideoGenerationFailedError):
                from dataclasses import replace
                project = replace(project, generation_job_id='')
                save(context.user_data, project)
                _persist_context_draft(update, context, project)
                await message.reply_text(str(error))
                return
            if isinstance(error, VideoGenerationUncertainError):
                error_text = str(error)
                if unlimited and "0 кр." not in error_text:
                    error_text = (
                        error_text
                        + '\n\nПо безлимитному режиму с баланса NEYRONIX списание: 0 кр. '
                        'Если запрос дошёл до Comet, расходы провайдера учитываются отдельно.'
                    )
                await message.reply_text(error_text)
                return
        if isinstance(error, (ValueError, RuntimeError)):
            await message.reply_text(str(error))
            return
        import logging
        logging.getLogger(__name__).exception('Marketplace paid generation failed')
        await message.reply_text(
            'Генерация завершилась ошибкой. Если средства были зарезервированы, '
            'операция требует проверки администратором.'
        )
