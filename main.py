from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from telegram.error import BadRequest
from get_pacs_data import get_modality_statistics
from datetime import datetime
import asyncio
import logging
import csv
import os
# добавь возможность добавлять неявки и платных пациентов
# Настройка логирования для httpx - убираем INFO сообщения
httpx_logger = logging.getLogger("httpx")
httpx_logger.setLevel(logging.WARNING)

# Добавьте список администраторов
ADMIN_IDS = [308775173]  # Ваш ID и других администраторов

# Файл для хранения истории отправленных отчетов
SENT_REPORTS_FILE = 'sent_reports.csv'


async def view_logs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Показывает логи отправки отчетов (только для администраторов)"""
    chat_id = update.effective_chat.id

    if chat_id not in ADMIN_IDS:
        await update.message.reply_text("❌ Эта команда доступна только администраторам.")
        return

    try:
        with open('report_log.csv', 'r', encoding='utf-8') as csvfile:
            content = csvfile.read()
            if not content:
                await update.message.reply_text("📊 Логи пусты.")
                return

            # Отправляем файл с логами
            await update.message.reply_document(
                document=open('report_log.csv', 'rb'),
                filename='report_log.csv',
                caption='📊 Логи отправки отчетов'
            )
    except FileNotFoundError:
        await update.message.reply_text("❌ Файл логов не найден.")


def init_sent_reports_file():
    """Инициализирует файл для хранения отправленных отчетов"""
    if not os.path.exists(SENT_REPORTS_FILE):
        with open(SENT_REPORTS_FILE, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(['date', 'modality', 'patients', 'studies', 'sender_id', 'sender_name', 'timestamp'])


def is_report_sent_today(modality: str, patients: int, studies: int) -> bool:
    """Проверяет, был ли уже отправлен отчет с такими же данными за сегодня"""
    today = datetime.now().strftime('%Y-%m-%d')

    try:
        with open(SENT_REPORTS_FILE, 'r', newline='', encoding='utf-8') as file:
            reader = csv.DictReader(file)
            for row in reader:
                if (row['date'] == today and
                        row['modality'] == modality and
                        int(row['patients']) == patients and
                        int(row['studies']) == studies):
                    return True
    except FileNotFoundError:
        pass

    return False


def save_sent_report(modality: str, patients: int, studies: int, user) -> None:
    """Сохраняет информацию об отправленном отчете"""
    today = datetime.now().strftime('%Y-%m-%d')
    timestamp = datetime.now().isoformat()

    sender_name = get_sender_info(user)

    with open(SENT_REPORTS_FILE, 'a', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow([today, modality, patients, studies, user.id, sender_name, timestamp])


# Включаем логирование для отладки fda
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ID группы, которой разрешен доступ к боту
ALLOWED_CHAT_IDS = [-4820489782, -4824648630, 308775173, 624018798, 6667356785, 1177995604, 5696249390, 1352149603,
                    339979385, 58642142,
                    2030347814, 265921420, 6641122938]  # xrayDepartament, олд Ром, я, Давид, Алла, Мария, Иван, Марго, Алена, Лена, Джамбулат, Леван, Ольга владимировна

# ID общей группы для отправки отчетов
GROUP_CHAT_ID = -4824648630  # Замените на ID вашей общей группы

# Словарь для отслеживания показанных напоминаний
reminder_shown = {}

# Инициализируем файл отправленных отчетов при запуске
init_sent_reports_file()


# Функция проверки доступа
def check_access(chat_id: int) -> bool:
    """Проверяет, есть ли у пользователя доступ к боту"""
    logger.info(f"Checking access for chat_id: {chat_id}")
    return chat_id in ALLOWED_CHAT_IDS


# Функция для создания главного меню с модальностями
def create_main_menu_keyboard() -> InlineKeyboardMarkup:
    """Создает клавиатуру с кнопками модальностей"""
    keyboard = [
        [InlineKeyboardButton("📊 Отчет по Рентгенографии", callback_data='RG')],
        [InlineKeyboardButton("📊 Отчет по Маммографии", callback_data='MG')],
        [InlineKeyboardButton("📊 Отчет по Компьютерной томографии", callback_data='CT')],
        [InlineKeyboardButton("📊 Отчет по Магнитно-резонансной томографии", callback_data='MR')],
        [InlineKeyboardButton("ℹ️ Помощь", callback_data='help')],
    ]
    return InlineKeyboardMarkup(keyboard)


# Функция для создания клавиатуры с кнопками управления отчетом (вертикальное расположение)
def create_report_keyboard(modality: str, stats: dict) -> InlineKeyboardMarkup:
    """Создает клавиатуру с вертикальными кнопками для управления отчетом"""
    keyboard = [
        [InlineKeyboardButton("👥 Изменить количество пациентов", callback_data=f'edit_patients_{modality}')],
        [InlineKeyboardButton("📋 Изменить количество исследований", callback_data=f'edit_studies_{modality}')],
        [InlineKeyboardButton("📤 Отправить в группу", callback_data=f'send_group_{modality}')],
        [InlineKeyboardButton("↩️ Назад к выбору модальностей", callback_data='back_to_main')]
    ]
    return InlineKeyboardMarkup(keyboard)


# Функция для создания клавиатуры помощи с кнопкой "Назад"
def create_help_keyboard() -> InlineKeyboardMarkup:
    """Создает клавиатуру для раздела помощи"""
    keyboard = [
        [InlineKeyboardButton("↩️ Назад", callback_data='back_to_main')]
    ]
    return InlineKeyboardMarkup(keyboard)


# Функция для создания сворачиваемого напоминания
def create_collapsible_reminder(modality: str) -> tuple[str, InlineKeyboardMarkup]:
    """Создает короткое напоминание с кнопкой для разворачивания"""
    short_text = "⚠️ Напоминание о подсчете исследований"

    keyboard = [
        [InlineKeyboardButton("📖 Подробнее", callback_data=f'expand_reminder_{modality}')],
        [InlineKeyboardButton("❌ Скрыть", callback_data=f'hide_reminder_{modality}')]
    ]

    return short_text, InlineKeyboardMarkup(keyboard)


# Функция для полного текста напоминания
def create_expanded_reminder(modality: str) -> tuple[str, InlineKeyboardMarkup]:
    """Создает полное напоминание с кнопкой для сворачивания"""
    full_text = (
        "⚠️ *ВАЖНОЕ НАПОМИНАНИЕ:*\n\n"
        "Я корректно считаю количество исследований только при указывании в поле *Description* знака *+*.\n\n"
        "✅ *Правильный формат для 2х исследований:*\n"
        "• 'Исследование1' + 'Исследование2'\n"
        "• 'Голова' + 'Шея'\n"
        "✅ *Правильный формат для 3х исследований:*\n"
        "• 'Исследование1' + 'Исследование2 + Исследование3'\n"
        'Легкие + живот + малый таз\n'
        "❌ *Неправильный формат:*\n"
        "Пустой description\n"
        "• 'Исследование 1, Исследование 2'\n"
        "• 'Голова и шея'\n"
        "• Просто перечисление через любой символ кроме знака +\n\n"
    )

    keyboard = [
        [InlineKeyboardButton("📕 Свернуть", callback_data=f'collapse_reminder_{modality}')],
        [InlineKeyboardButton("❌ Скрыть", callback_data=f'hide_reminder_{modality}')]
    ]

    return full_text, InlineKeyboardMarkup(keyboard)


# Функция для получения статистики в асинхронном режиме
async def get_modality_report(modality: str, level: str) -> str:
    """Асинхронная обертка для получения статистики модальности"""
    # Запускаем синхронную функцию в отдельном потоке
    stats = await asyncio.get_event_loop().run_in_executor(
        None, get_modality_statistics, modality, level
    )

    today_display = datetime.now().strftime('%d.%m.%Y')

    if not stats:
        return f"❌ Не удалось получить данные для {modality} за {today_display}", None

    # Формируем отчет в зависимости от модальности
    modality_names = {
        'RF': 'РЕНТГЕНОЛОГИЧЕСКИХ',
        'MG': 'МАММОГРАФИЧЕСКИХ',
        'CT': 'КТ',
        'MR': 'МРТ'
    }

    modality_name = modality_names.get(modality, modality)

    if modality == 'RF':
        report = (
            f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
            f"👥 Всего пациентов: {stats['unique_patients']}\n"
            f"📸 Всего исследований: {stats['total_images']}"
        )
    else:
        report = (
            f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
            f"👥 Всего пациентов: {stats['unique_patients']}\n"
            f"📋 Всего исследований: {stats['total_studies']}"
        )

    return report, stats


# Функция для отправки напоминания
async def send_reminder(context: ContextTypes.DEFAULT_TYPE, chat_id: int, modality: str) -> None:
    """Отправляет сворачиваемое напоминание"""
    today = datetime.now().strftime('%Y%m%d')
    reminder_key = f"{chat_id}_{modality}_{today}"

    if reminder_key not in reminder_shown:
        short_text, reply_markup = create_collapsible_reminder(modality)

        message = await context.bot.send_message(
            chat_id=chat_id,
            text=short_text,
            reply_markup=reply_markup
        )
        reminder_shown[reminder_key] = message.message_id


# Обработчик команды /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    logger.info(f"Start command received from chat_id: {chat_id}")

    # Проверяем доступ
    if not check_access(chat_id):
        await update.message.reply_text("❌ Доступ запрещен. Бот доступен только для участников определенной группы.")
        return

    reply_markup = create_main_menu_keyboard()

    await update.message.reply_text(
        '👋 Привет! Я бот отделения лучевой диагностики КДЦ Ромашково.\n'
        'Выберите опцию из меню ниже:',
        reply_markup=reply_markup
    )


# Функция для отображения главного меню
async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id

    # Проверяем доступ
    if not check_access(chat_id):
        await query.answer("❌ Доступ запрещен", show_alert=True)
        return

    reply_markup = create_main_menu_keyboard()

    await query.edit_message_text(
        '👋 Привет! Я бот отделения лучевой диагностики КДЦ Ромашково.\n'
        'Выберите опцию из меню ниже:',
        reply_markup=reply_markup
    )


# Функция для обновления отчета с текущими данными
async def update_report_message(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_id: int,
                                modality: str, stats: dict) -> None:
    """Обновляет сообщение с отчетом"""
    today_display = datetime.now().strftime('%d.%m.%Y')

    modality_names = {
        'RF': 'РЕНТГЕНОЛОГИЧЕСКИХ',
        'MG': 'МАММОГРАФИЧЕСКИХ',
        'CT': 'КТ',
        'MR': 'МРТ'
    }

    modality_name = modality_names.get(modality, modality)

    if modality == 'RF':
        report_text = (
            f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
            f"👥 Всего пациентов: {stats['unique_patients']}\n"
            f"📸 Всего исследований: {stats['total_images']}"
        )
    else:
        report_text = (
            f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
            f"👥 Всего пациентов: {stats['unique_patients']}\n"
            f"📋 Всего исследований: {stats['total_studies']}"
        )

    reply_markup = create_report_keyboard(modality, stats)

    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=report_text,
            reply_markup=reply_markup
        )
    except BadRequest as e:
        if "Message to edit not found" in str(e):
            logger.warning(f"Message {message_id} not found, sending new message")
            # Если сообщение не найдено, отправляем новое
            new_message = await context.bot.send_message(
                chat_id=chat_id,
                text=report_text,
                reply_markup=reply_markup
            )
            # Сохраняем новый message_id для будущих обновлений
            context.user_data['last_report_message_id'] = new_message.message_id
        else:
            raise e


# Функция для получения информации об отправителе
def get_sender_info(user) -> str:
    """Форматирует информацию об отправителе"""
    sender_name = user.first_name or ""
    if user.last_name:
        sender_name += f" {user.last_name}"
    if user.username:
        sender_name += f" (@{user.username})"

    return sender_name.strip()


# Обработчик нажатий на кнопки
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id
    logger.info(f"Button press from chat_id: {chat_id}, data: {query.data}")

    # Проверяем доступ
    if not check_access(chat_id):
        await query.answer("❌ Доступ запрещен", show_alert=True)
        return

    await query.answer()

    data = query.data

    # Обработка кнопки "Назад к выбору модальностей"
    if data == 'back_to_main':
        await show_main_menu(update, context)
        return

    # Обработка кнопок напоминания
    elif data.startswith('expand_reminder_'):
        modality = data.replace('expand_reminder_', '')
        full_text, reply_markup = create_expanded_reminder(modality)
        await query.edit_message_text(text=full_text, reply_markup=reply_markup)
        return

    elif data.startswith('collapse_reminder_'):
        modality = data.replace('collapse_reminder_', '')
        short_text, reply_markup = create_collapsible_reminder(modality)
        await query.edit_message_text(text=short_text, reply_markup=reply_markup)
        return

    elif data.startswith('hide_reminder_'):
        await query.delete_message()
        return

    # Обработка кнопок редактирования и отправки
    if data.startswith('edit_patients_'):
        modality = data.replace('edit_patients_', '')
        context.user_data['editing'] = {
            'modality': modality,
            'field': 'patients',
            'report_message_id': query.message.message_id  # Сохраняем ID сообщения с отчетом
        }
        await query.edit_message_text(
            text=f"Введите новое количество пациентов для {modality}:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("↩️ Отмена", callback_data=f'back_to_{modality}')]])
        )
        return

    elif data.startswith('edit_studies_'):
        modality = data.replace('edit_studies_', '')
        context.user_data['editing'] = {
            'modality': modality,
            'field': 'studies',
            'report_message_id': query.message.message_id  # Сохраняем ID сообщения с отчетом
        }
        await query.edit_message_text(
            text=f"Введите новое количество исследований для {modality}:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("↩️ Отмена", callback_data=f'back_to_{modality}')]])
        )
        return

    elif data.startswith('send_group_'):
        modality = data.replace('send_group_', '')

        # Получаем текущую статистику из user_data или запрашиваем заново
        stats_key = f'stats_{modality}'
        if stats_key in context.user_data:
            stats = context.user_data[stats_key]
        else:
            # Если статистики нет в кеше, запрашиваем заново
            level = 'SERIES' if modality == 'RF' else 'STUDY'
            _, stats = await get_modality_report(modality, level)
            context.user_data[stats_key] = stats

        # Определяем количество исследований в зависимости от модальности
        studies_count = stats['total_images'] if modality == 'RF' else stats['total_studies']
        patients_count = stats['unique_patients']

        # Проверяем, не был ли уже отправлен такой же отчет сегодня
        if is_report_sent_today(modality, patients_count, studies_count):
            await query.answer(
                "❌ Отчет с такими же данными уже был отправлен сегодня. Измените данные для отправки нового отчета.",
                show_alert=True
            )
            return

        today_display = datetime.now().strftime('%d.%m.%Y')
        modality_names = {
            'RF': 'РЕНТГЕНОЛОГИЧЕСКИХ',
            'MG': 'МАММОГРАФИЧЕСКИХ',
            'CT': 'КТ',
            'MR': 'МРТ'
        }
        modality_name = modality_names.get(modality, modality)

        if modality == 'RF':
            report_text = (
                f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
                f"👥 Всего пациентов: {stats['unique_patients']}\n"
                f"📸 Всего исследований: {stats['total_images']}"
            )
        else:
            report_text = (
                f"📊 СТАТИСТИКА {modality_name} ИССЛЕДОВАНИЙ ЗА {today_display}:\n"
                f"👥 Всего пациентов: {stats['unique_patients']}\n"
                f"📋 Всего исследований: {stats['total_studies']}"
            )

        # Добавляем информацию об отправителе
        sender_info = get_sender_info(update.callback_query.from_user)
        report_text_with_sender = f"{report_text}\n\n📝 Отчет отправил(а): {sender_info}"

        try:
            await context.bot.send_message(
                chat_id=GROUP_CHAT_ID,
                text=report_text_with_sender
            )

            # Сохраняем информацию об отправленном отчете
            save_sent_report(modality, patients_count, studies_count, update.callback_query.from_user)

            await query.edit_message_text(
                text=f"✅ Отчет по {modality_name} успешно отправлен в группу!\n\n{report_text}",
                reply_markup=create_report_keyboard(modality, stats)
            )
        except Exception as e:
            logger.error(f"Error sending message to group: {e}")
            await query.edit_message_text(
                text=f"❌ Ошибка при отправке отчета в группу: Отчет с такими же данными уже был отправлен{str(e)}",
                reply_markup=create_report_keyboard(modality, stats)
            )
        return

    elif data.startswith('back_to_'):
        modality = data.replace('back_to_', '')
        if modality == 'main':
            await show_main_menu(update, context)
            return

        # Получаем статистику из кеша или запрашиваем заново
        stats_key = f'stats_{modality}'
        if stats_key in context.user_data:
            stats = context.user_data[stats_key]
        else:
            level = 'SERIES' if modality == 'RF' else 'STUDY'
            _, stats = await get_modality_report(modality, level)
            context.user_data[stats_key] = stats

        await update_report_message(context, chat_id, query.message.message_id, modality, stats)
        return

    # Отправляем сообщение о загрузке
    loading_message = await query.edit_message_text(text="⏳ Загружаю данные с PACS...")

    try:
        if data == 'RG':
            modality = 'RF'
            level = 'SERIES'
            text, stats = await get_modality_report(modality, level)
            context.user_data['stats_RF'] = stats
        elif data == 'MG':
            modality = 'MG'
            level = 'STUDY'
            text, stats = await get_modality_report(modality, level)
            context.user_data['stats_MG'] = stats
        elif data == 'CT':
            modality = 'CT'
            level = 'STUDY'
            text, stats = await get_modality_report(modality, level)
            context.user_data['stats_CT'] = stats

            # Отправляем напоминание для CT
            await send_reminder(context, chat_id, modality)

        elif data == 'MR':
            modality = 'MR'
            level = 'STUDY'
            text, stats = await get_modality_report(modality, level)
            context.user_data['stats_MR'] = stats

            # Отправляем напоминание для MR
            await send_reminder(context, chat_id, modality)

        elif data == 'help':
            text = "ℹ️ Помощь:\n\nПо всем вопросам обращайтесь к @Dockitin."
            reply_markup = create_help_keyboard()  # Добавляем клавиатуру с кнопкой "Назад"
            await query.edit_message_text(text=text, reply_markup=reply_markup)
            return
        else:
            text = "❌ Неизвестная команда"
            await query.edit_message_text(text=text)
            return

        # Для отчетов по модальностям показываем дополнительные кнопки
        if data in ['RG', 'MG', 'CT', 'MR']:
            reply_markup = create_report_keyboard(modality, stats)
            await query.edit_message_text(text=text, reply_markup=reply_markup)
        else:
            await query.edit_message_text(text=text)

    except Exception as e:
        logger.error(f"Error in button_handler: {e}")
        error_text = f"❌ Произошла ошибка при получении данных: {str(e)}"
        await query.edit_message_text(text=error_text)


# Обработчик текстовых сообщений для редактирования данных
async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    text = update.message.text

    # Проверяем доступ
    if not check_access(chat_id):
        await update.message.reply_text(
            "❌ Доступ запрещен. Бот доступен только для врачей и лаборантов отделения лучевой диагностики.")
        return

    # Проверяем, находится ли пользователь в режиме редактирования
    if 'editing' in context.user_data:
        editing = context.user_data['editing']
        modality = editing['modality']
        field = editing['field']

        # Получаем ID сообщения с отчетом из контекста
        report_message_id = editing.get('report_message_id')
        if not report_message_id:
            # Если нет сохраненного ID, используем предыдущее сообщение (как раньше)
            report_message_id = update.message.message_id - 1

        try:
            new_value = int(text)
            if new_value < 0:
                await update.message.reply_text("❌ Значение не может быть отрицательным. Попробуйте снова.")
                return

            # Обновляем статистику в user_data
            stats_key = f'stats_{modality}'
            if stats_key in context.user_data:
                stats = context.user_data[stats_key]

                if field == 'patients':
                    stats['unique_patients'] = new_value
                elif field == 'studies':
                    if modality == 'RF':
                        stats['total_images'] = new_value
                    else:
                        stats['total_studies'] = new_value

                context.user_data[stats_key] = stats

                # Обновляем сообщение с отчетом
                await update_report_message(
                    context,
                    chat_id,
                    report_message_id,  # Используем сохраненный или вычисленный ID
                    modality,
                    stats
                )

                # Удаляем сообщение с вводом
                try:
                    await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
                except BadRequest as e:
                    logger.warning(f"Could not delete message: {e}")

                # Очищаем состояние редактирования
                del context.user_data['editing']

            else:
                await update.message.reply_text("❌ Ошибка: данные отчета не найдены. Попробуйте заново.")

        except ValueError:
            await update.message.reply_text("❌ Пожалуйста, введите целое число.")
    else:
        await update.message.reply_text("🤖 Используйте меню для выбора опций или команду /start")


def main() -> None:
    application = Application.builder().token("8334858195:AAEJ2JjNROs3jQlnvYKZJCtjyFVPvs-JOVA").build()

    # Добавляем обработчики
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))
    # Добавьте обработчик в main():
    application.add_handler(CommandHandler("logs", view_logs))

    print("🤖 Бот запущен...")
    application.run_polling()


if __name__ == '__main__':
    main()