"""Telegram UI adapter for marketplace product intake (no billing or generation)."""
import json
import logging
import sqlite3
import time

from .marketplace_studio import (
    ProductProject, Stage, Output, Marketplace, select_output, select_marketplace,
    continue_after_references, upload_message, set_video_script_preview,
    begin_video_script_edit, edit_video_script, approve_video_script,
)
from .marketplace_navigation import back, cancel

STATE_KEY = 'marketplace_product_project'
log = logging.getLogger(__name__)


def _video_enabled(context):
    import os
    return (
        bool((getattr(context, 'bot_data', None) or {}).get('marketplace_video_enabled'))
        and os.getenv('MARKETPLACE_VIDEO_GENERATION_ENABLED', '0').strip() == '1'
    )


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
                          approved=bool(value.get('approved', False)))


def save(data, project):
    data[STATE_KEY] = dict(output=project.output.value if project.output else None,
                           marketplace=project.marketplace.value if project.marketplace else None,
                           stage=project.stage.value, reference_ids=list(project.reference_ids),
                           brief=project.brief, video_script=project.video_script,
                           video_script_confirmed=project.video_script_confirmed,
                           video_duration_seconds=project.video_duration_seconds,
                           generation_job_id=project.generation_job_id,
                           attributes_confirmed=project.attributes_confirmed,
                           approved=project.approved)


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


def _restore_context_draft(update, context):
    if STATE_KEY in context.user_data:
        return True
    user_id, db_path = _draft_identity(update, context)
    if not db_path or not user_id:
        return False
    try:
        with sqlite3.connect(db_path, timeout=20) as con:
            row = con.execute(
                "SELECT payload FROM marketplace_drafts WHERE user_id=?",
                (user_id,),
            ).fetchone()
        if not row:
            return False
        value = json.loads(row[0])
        project = load({STATE_KEY: value})
        save(context.user_data, project)
        log.info("Marketplace draft restored user_id=%s stage=%s", user_id, project.stage.value)
        return True
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            log.warning("Marketplace draft restore failed user_id=%s: %s", user_id, type(exc).__name__)
        return False
    except Exception as exc:
        log.warning("Marketplace draft restore rejected user_id=%s: %s", user_id, type(exc).__name__)
        return False


def restore_draft(update, context):
    """Restore a persisted product draft before routing non-text media updates."""
    return _restore_context_draft(update, context)


def buttons(project, *, video_enabled=None):
    import os
    feature_flag = os.getenv('MARKETPLACE_VIDEO_GENERATION_ENABLED', '0').strip() == '1'
    video_enabled = feature_flag and (True if video_enabled is None else bool(video_enabled))
    if project.stage == Stage.OUTPUT:
        choices = [
            ('Студийные фото', 'mp:output:photos'),
            ('Главное фото + инфографика', 'mp:output:infographics'),
        ]
        if video_enabled:
            choices.append(('Видео-реклама с AI-аватаром', 'mp:output:video'))
        choices.append(('Полный комплект', 'mp:output:complete'))
        return choices
    if project.output == Output.VIDEO and not video_enabled:
        return [('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.MARKETPLACE:
        return [(name, 'mp:market:' + value) for name, value in
                [('Wildberries', 'wildberries'), ('Ozon', 'ozon'), ('Яндекс Маркет', 'yandex'),
                 ('Amazon', 'amazon'), ('Универсальный', 'generic')]]
    if project.stage == Stage.REFERENCES:
        return [('Добавить фото', 'mp:more'), ('Продолжить', 'mp:continue'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.REVIEW:
        return [('Характеристики верны', 'mp:confirm'), ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.APPROVAL:
        if project.output == Output.VIDEO and not project.video_script_confirmed:
            return [('Подготовить текст ролика', 'mp:preview'),
                    ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
        return [('Проверить задание', 'mp:preview'), ('Рассчитать стоимость', 'mp:quote'),
                ('Создать за указанную стоимость', 'mp:generate'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.SCRIPT_REVIEW:
        return [('Сценарий подходит', 'mp:script:approve'),
                ('Изменить текст', 'mp:script:edit'),
                ('Назад', 'mp:back'), ('Отмена', 'mp:cancel')]
    if project.stage == Stage.SCRIPT_EDIT:
        return [('Назад к сценарию', 'mp:back'), ('Отмена', 'mp:cancel')]
    return [('Отмена', 'mp:cancel')]


def prompt(project):
    if project.stage == Stage.OUTPUT:
        return '🛍 AI-карточка товара. Выберите результат.'
    if project.stage == Stage.MARKETPLACE:
        return 'Выберите маркетплейс.'
    if project.stage == Stage.REFERENCES:
        if project.output == Output.VIDEO:
            return (
                'Загрузите фото товара. Для первой версии видеорекламы Seedance использует '
                'первое загруженное изображение как визуальный референс, поэтому отправьте '
                'главный ракурс первым. После загрузки нажмите «Продолжить».\n\n'
                + upload_message(project)
            )
        return upload_message(project)
    if project.stage == Stage.BRIEF:
        return 'Опишите товар текстом или голосом. Подтвердите его характеристики.'
    if project.stage == Stage.REVIEW:
        return ('Проверьте описание товара:\n\n' + project.brief +
                '\n\nФотографий: ' + str(len(project.reference_ids)) +
                '\nПодтвердите характеристики или вернитесь для исправления.')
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
    return ('Характеристики подтверждены. Проверьте задание, получите точную стоимость '
            'и только затем подтвердите создание комплекта.')


def apply_action(project, action):
    if action == 'cancel':
        return cancel()
    if action == 'back':
        return back(project)
    if action == 'more' and project.stage == Stage.REFERENCES:
        return project
    if action == 'confirm':
        from .marketplace_studio import confirm_attributes
        return confirm_attributes(project)
    if action == 'script:approve':
        return approve_video_script(project)
    if action == 'script:edit':
        return begin_video_script_edit(project)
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
            except ValueError as error:
                await query.message.reply_text(str(error))
                return
            await query.message.reply_text('Предпросмотр задания для генератора (без запуска и списания):\\n\\n' + preview)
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
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data='ent:brief:' + data)] for label, data in buttons(project, video_enabled=_video_enabled(context))])
    await query.message.reply_text(prompt(project), reply_markup=keyboard)


async def receive_photo(update, context):
    """Return False when this update belongs to another bot workflow."""
    from .marketplace_studio import add_references
    _restore_context_draft(update, context)
    if STATE_KEY not in context.user_data or not update.message or not update.message.photo:
        return False
    project = load(context.user_data)
    if project.stage != Stage.REFERENCES:
        return False
    if project.output == Output.VIDEO and not _video_enabled(context):
        await update.message.reply_text(
            'Создание видео-рекламы пока отключено. Загрузка для этого черновика остановлена.'
        )
        return True
    try:
        project = add_references(project, (update.message.photo[-1].file_id,))
    except ValueError as error:
        await update.message.reply_text(str(error))
        return True
    save(context.user_data, project)
    _persist_context_draft(update, context, project)
    album = getattr(update.message, 'media_group_id', None)
    if album:
        import time
        context.user_data['mp_album_last_photo_at'] = time.monotonic()
    if album and context.user_data.get('mp_last_album_id') == album:
        status_id = context.user_data.get('mp_album_status_message')
        if status_id:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            try:
                await context.bot.edit_message_text(chat_id=update.effective_chat.id, message_id=status_id, text=prompt(project), reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data='ent:brief:' + action)] for label, action in buttons(project, video_enabled=_video_enabled(context))]))
            except Exception:
                pass
        return True
    if album:
        context.user_data['mp_last_album_id'] = album
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data='ent:brief:' + action)] for label, action in buttons(project, video_enabled=_video_enabled(context))])
    sent = await update.message.reply_text(prompt(project), reply_markup=markup)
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
    from .marketplace_studio import set_brief
    _restore_context_draft(update, context)
    if STATE_KEY not in context.user_data or not update.message:
        return False
    project = load(context.user_data)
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
            project = set_brief(project, transcript)
        except ValueError as error:
            await update.message.reply_text(str(error))
            return True
    else:
        return False
    save(context.user_data, project)
    _persist_context_draft(update, context, project)
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data='ent:brief:' + action)] for label, action in buttons(project, video_enabled=_video_enabled(context))])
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
    return stage is None or load(user_data).stage == stage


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
        # Round-trip validation also rejects malformed values before they enter user_data.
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
            Output.PHOTOS: 'Студийные фото',
            Output.INFOGRAPHICS: 'Главное фото + инфографика',
            Output.VIDEO: 'Вертикальная видео-реклама с AI-аватаром',
            Output.COMPLETE: 'Полный комплект',
        }
        refs_note = (
            f'Основных референсов: {quote.selected_reference_count} '
            f'из {len(request.reference_file_ids)}.\n'
        )
        if quote.media_type == 'video':
            description = (
                'Длительность: '
                f'{quote.duration_seconds} сек.\n'
                'Визуальный референс: первое загруженное фото товара.\n'
            )
        else:
            description = (
                f'Изображений в результате: {quote.delivered_image_count}.\n'
                + refs_note
            )
        await update.callback_query.message.reply_text(
            'Расчёт готов:\n'
            f'Результат: {result_names[request.output]}.\n'
            + description
            + f'Итоговая стоимость: {quote.credits} кр. (${quote.retail_usd:.2f} USD).\n'
            f'Сумма списания после доставки: {quote.credits} кр. (${quote.retail_usd:.2f} USD).\n\n'
            'Для запуска нажмите «Создать за указанную стоимость». '
            'До успешной доставки списания не будет.'
        )
    except (ValueError, RuntimeError) as error:
        await update.callback_query.message.reply_text(str(error))


async def generate_callback(update, context, project):
    """Explicit user-triggered generation, disabled unless every dependency is configured."""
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
        if is_video:
            if os.getenv('MARKETPLACE_VIDEO_GENERATION_ENABLED', '0').strip() != '1':
                raise ValueError('Видеореклама пока не включена администратором. Средства не списаны.')
            provider = context.bot_data.get('marketplace_video_provider')
            if not provider or not context.bot_data.get('marketplace_video_enabled'):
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
        # A user-specific lock avoids simultaneous callbacks charging for the same draft.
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
                from .marketplace_video_pipeline import generate_video_and_deliver
                job_id = project.generation_job_id or uuid.uuid4().hex
                project = set_generation_job_id(project, job_id)
                save(context.user_data, project)
                _persist_context_draft(update, context, project)
                await message.reply_text(
                    f'Запрос принят. Ролик: {quote.duration_seconds} сек, 9:16. '
                    f'Подтверждённая стоимость: {quote.credits} кр. '
                    f'(${quote.retail_usd:.2f} USD). Запускаю Seedance.'
                )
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
                    job_id=job_id,
                    artifact_dir=context.bot_data.get(
                        'marketplace_artifact_dir', '/data/marketplace_jobs'
                    ),
                )
            else:
                from .marketplace_pipeline import generate_and_deliver
                job_id = context.user_data.setdefault('mp_generation_job_id', uuid.uuid4().hex)
                await message.reply_text(
                    f'Запрос принят. Будет создано изображений: {quote.delivered_image_count}. '
                    f'Подтверждённая стоимость: {quote.credits} кр. (${quote.retail_usd:.2f} USD). '
                    'Начинаю обработку.'
                )
                await generate_and_deliver(
                    project=project, bot=context.bot, chat_id=update.effective_chat.id,
                    provider_client=provider, credit_ledger=ledger,
                    user_id=update.effective_user.id, quote=quote,
                    quote_accepted=True, provider_enabled=True,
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
                log.warning("Marketplace draft cleanup failed user_id=%s: %s", user_id, type(exc).__name__)
            context.user_data.pop('mp_quoted_usd_cents', None)
            context.user_data.pop('mp_quote_fingerprint', None)
            context.user_data.pop('mp_quote_details', None)
            context.user_data.pop('mp_quote_created_ts', None)
            await message.reply_text(
                'Готово. MP4-ролик отправлен в чат.' if is_video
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
                project = replace(project, generation_job_id="")
                save(context.user_data, project)
                _persist_context_draft(update, context, project)
                await message.reply_text(str(error))
                return
            if isinstance(error, VideoGenerationUncertainError):
                await message.reply_text(str(error))
                return
        if isinstance(error, (ValueError, RuntimeError)):
            await message.reply_text(str(error))
            return
        import logging
        logging.getLogger(__name__).exception('Marketplace paid generation failed')
        await message.reply_text('Генерация завершилась ошибкой. Если средства были зарезервированы, операция требует проверки администратором.')
