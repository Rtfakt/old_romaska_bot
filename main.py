from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes
from telegram.error import BadRequest
from get_pacs_data import get_modality_statistics
from datetime import datetime, timedelta
import asyncio
import logging
import csv
import os
import random
from dotenv import load_dotenv

# Загрузка переменных окружения
load_dotenv()

# Настройка логирования для httpx - убираем INFO сообщения
httpx_logger = logging.getLogger("httpx")
httpx_logger.setLevel(logging.WARNING)

# Загрузка конфигурации из переменных окружения
BOT_TOKEN = os.getenv("BOT_TOKEN")
GROUP_CHAT_ID = int(os.getenv("GROUP_CHAT_ID"))
TEST_MODE = os.getenv("TEST_MODE", "False").lower() == "true"

# Парсинг списка разрешенных пользователей
ALLOWED_USERS = []
allowed_users_str = os.getenv("ALLOWED_USERS", "")
if allowed_users_str:
    for item in allowed_users_str.split(','):
        try:
            user_id_str, description = item.split(':', 1)
            ALLOWED_USERS.append((int(user_id_str), description.strip()))
        except ValueError:
            logger.error(f"Ошибка парсинга пользователя: {item}")

# Парсинг списка администраторов
ADMIN_IDS = []
admin_ids_str = os.getenv("ADMIN_IDS", "")
if admin_ids_str:
    ADMIN_IDS = [int(id_str) for id_str in admin_ids_str.split(',')]

# Настройки PACS
PACS_IP = os.getenv("PACS_IP")
PACS_PORT = int(os.getenv("PACS_PORT", 104))
PACS_AE_TITLE = os.getenv("PACS_AE_TITLE")
CLIENT_AE_TITLE = os.getenv("CLIENT_AE_TITLE")

# Извлекаем список ID для проверки доступа
ALLOWED_CHAT_IDS = [user[0] for user in ALLOWED_USERS]

# Файлы для хранения данных
SENT_REPORTS_FILE = 'sent_reports.csv'
SCHEDULED_REPORTS_FILE = 'scheduled_reports.csv'
REPORT_LOG_FILE = 'report_log.csv'

# Включаем логирование для отладки
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def get_user_description(chat_id: int) -> str:
    """Получает описание пользователя по его ID"""
    for user_id, description in ALLOWED_USERS:
        if user_id == chat_id:
            return description
    return f"Неизвестный пользователь ({chat_id})"


async def view_logs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Показывает логи отправки отчетов (только для администраторов)"""
    chat_id = update.effective_chat.id

    if chat_id not in ADMIN_IDS:
        await update.message.reply_text("❌ Эта команда доступна только администраторам.")
        return

    try:
        if not os.path.exists(REPORT_LOG_FILE):
            await update.message.reply_text("📊 Логи пусты.")
            return

        with open(REPORT_LOG_FILE, 'r', encoding='utf-8') as csvfile:
            content = csvfile.read()
            if not content:
                await update.message.reply_text("📊 Логи пусты.")
                return

            await update.message.reply_document(
                document=open(REPORT_LOG_FILE, 'rb'),
                filename='report_log.csv',
                caption='📊 Логи отправки отчетов'
            )
    except Exception as e:
        logger.error(f"Error viewing logs: {e}")
        await update.message.reply_text(f"❌ Ошибка при получении логов: {str(e)}")


def init_sent_reports_file():
    """Инициализирует файл для хранения отправленных отчетов"""
    if not os.path.exists(SENT_REPORTS_FILE):
        with open(SENT_REPORTS_FILE, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(
                ['date', 'modality', 'patients', 'studies', 'sender_id', 'sender_name', 'timestamp', 'send_type'])


def init_scheduled_reports_file():
    """Инициализирует файл для хранения запланированных отчетов"""
    if not os.path.exists(SCHEDULED_REPORTS_FILE):
        with open(SCHEDULED_REPORTS_FILE, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(
                ['modality', 'patients', 'studies', 'sender_id', 'sender_name', 'scheduled_time', 'status', 'chat_id',
                 'stats'])


def save_scheduled_report(modality: str, patients: int, studies: int, user, scheduled_time: datetime, chat_id: int,
                          stats: dict) -> None:
    """Сохраняет информацию о запланированном отчете"""
    sender_name = get_sender_info(user)

    with open(SCHEDULED_REPORTS_FILE, 'a', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        import json
        stats_str = json.dumps(stats)
        writer.writerow(
            [modality, patients, studies, user.id, sender_name, scheduled_time.isoformat(), 'scheduled', chat_id,
             stats_str])


def remove_scheduled_report(modality: str, patients: int, studies: int, user_id: int) -> None:
    """Удаляет запланированный отчет после отправки"""
    if not os.path.exists(SCHEDULED_REPORTS_FILE):
        return

    rows = []
    with open(SCHEDULED_REPORTS_FILE, 'r', newline='', encoding='utf-8') as file:
        reader = csv.reader(file)
        header = next(reader)
        rows.append(header)

        for row in reader:
            if len(row) >= 8:
                if not (row[0] == modality and
                        int(row[1]) == patients and
                        int(row[2]) == studies and
                        int(row[3]) == user_id):
                    rows.append(row)

    with open(SCHEDULED_REPORTS_FILE, 'w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerows(rows)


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


def save_sent_report(modality: str, patients: int, studies: int, user, scheduled: bool = False) -> None:
    """Сохраняет информацию об отправленном отчете"""
    today = datetime.now().strftime('%Y-%m-%d')
    timestamp = datetime.now().isoformat()
    sender_name = get_sender_info(user)

    with open(SENT_REPORTS_FILE, 'a', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow([today, modality, patients, studies, user.id, sender_name, timestamp,
                         'scheduled' if scheduled else 'immediate'])


def get_random_schedule_time() -> datetime:
    """Генерирует случайное время отправки между 19:30 и 20:00"""
    if TEST_MODE:
        return datetime.now() + timedelta(minutes=1)

    now = datetime.now()

    if now.hour >= 20 or (now.hour == 19 and now.minute > 0):
        return now

    random_minute = random.randint(30, 59)
    schedule_time = datetime.now().replace(hour=19, minute=random_minute, second=0, microsecond=0)

    if now > schedule_time:
        schedule_time = datetime.now().replace(hour=20, minute=0, second=0, microsecond=0)

    return schedule_time


async def send_report_to_group(context: ContextTypes.DEFAULT_TYPE, modality: str, stats: dict, user,
                               scheduled: bool = False) -> tuple:
    """Отправляет отчет в группу и возвращает результат"""
    studies_count = stats['total_images'] if modality == 'RF' else stats['total_studies']
    patients_count = stats['unique_patients']

    if is_report_sent_today(modality, patients_count, studies_count):
        return False, "Отчет с такими же данными уже был отправлен сегодня."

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

    sender_info = get_sender_info(user)

    if scheduled:
        report_text_with_sender = f"{report_text}\n\n📝 Отчет отправил(а): {sender_info}\n"
    else:
        report_text_with_sender = f"{report_text}\n\n📝 Отчет отправил(а): {sender_info}"

    try:
        await context.bot.send_message(
            chat_id=GROUP_CHAT_ID,
            text=report_text_with_sender
        )

        save_sent_report(modality, patients_count, studies_count, user, scheduled)
        return True, report_text
    except Exception as e:
        logger.error(f"Error sending message to group: {e}")
        return False, f"Ошибка при отправке отчета в группу: {str(e)}"


async def check_scheduled_reports(context: ContextTypes.DEFAULT_TYPE):
    """Проверяет запланированные отчеты и отправляет те, время которых наступило"""
    logger.info("🔍 Проверка запланированных отчетов...")

    if not os.path.exists(SCHEDULED_REPORTS_FILE):
        return

    now = datetime.now()
    reports_to_send = []

    with open(SCHEDULED_REPORTS_FILE, 'r', newline='', encoding='utf-8') as file:
        reader = csv.reader(file)
        header = next(reader)

        for row in reader:
            if len(row) >= 9:
                modality = row[0]
                patients = int(row[1])
                studies = int(row[2])
                user_id = int(row[3])
                scheduled_time_str = row[5]
                status = row[6]
                chat_id = int(row[7])
                stats_str = row[8]

                if status == 'scheduled':
                    try:
                        scheduled_time = datetime.fromisoformat(scheduled_time_str)

                        if now >= scheduled_time:
                            import json
                            stats = json.loads(stats_str)

                            reports_to_send.append({
                                'modality': modality,
                                'patients': patients,
                                'studies': studies,
                                'user_id': user_id,
                                'chat_id': chat_id,
                                'stats': stats,
                                'row': row
                            })
                    except Exception as e:
                        logger.error(f"Ошибка при обработке запланированного отчета: {e}")

    for report in reports_to_send:
        try:
            class SimpleUser:
                def __init__(self, user_id, row):
                    self.id = user_id
                    self.first_name = row[4]
                    self.last_name = ""
                    self.username = None

            user = SimpleUser(report['user_id'], report['row'])

            success, result = await send_report_to_group(
                context,
                report['modality'],
                report['stats'],
                user,
                scheduled=True
            )

            if success:
                remove_scheduled_report(
                    report['modality'],
                    report['patients'],
                    report['studies'],
                    report['user_id']
                )

                try:
                    await context.bot.send_message(
                        chat_id=report['chat_id'],
                        text=f"✅ Запланированный отчет по {report['modality']} успешно отправлен в группу!"
                    )
                    logger.info(f"✅ Отправлен запланированный отчет по {report['modality']}")
                except Exception as e:
                    logger.error(f"Ошибка уведомления пользователя: {e}")
            else:
                logger.error(f"Ошибка отправки запланированного отчета: {result}")

        except Exception as e:
            logger.error(f"Ошибка при отправке запланированного отчета: {e}")


# Инициализируем файлы при запуске программы
init_sent_reports_file()
init_scheduled_reports_file()


def check_access(chat_id: int) -> bool:
    """Проверяет, есть ли у пользователя доступ к боту"""
    logger.info(f"Checking access for chat_id: {chat_id}")
    return chat_id in ALLOWED_CHAT_IDS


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


def create_report_keyboard(modality: str, stats: dict) -> InlineKeyboardMarkup:
    """Создает клавиатуру с вертикальными кнопками для управления отчетом"""
    keyboard = [
        [InlineKeyboardButton("👥 Изменить количество пациентов", callback_data=f'edit_patients_{modality}')],
        [InlineKeyboardButton("📋 Изменить количество исследований", callback_data=f'edit_studies_{modality}')],
        [InlineKeyboardButton("📤 Отправить в группу", callback_data=f'send_group_{modality}')],
        [InlineKeyboardButton("⏰ Отправить позже (19:30-20:00)", callback_data=f'send_later_{modality}')],
        [InlineKeyboardButton("↩️ Назад к выбору модальностей", callback_data='back_to_main')]
    ]
    return InlineKeyboardMarkup(keyboard)


def create_help_keyboard() -> InlineKeyboardMarkup:
    """Создает клавиатуру для раздела помощи"""
    keyboard = [
        [InlineKeyboardButton("↩️ Назад", callback_data='back_to_main')]
    ]
    return InlineKeyboardMarkup(keyboard)


async def get_modality_report(modality: str, level: str) -> str:
    """Асинхронная обертка для получения статистики модальности"""
    stats = await asyncio.get_event_loop().run_in_executor(
        None, get_modality_statistics, modality, level
    )

    today_display = datetime.now().strftime('%d.%m.%Y')

    if not stats:
        return f"❌ Не удалось получить данные для {modality} за {today_display}", None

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


def get_sender_info(user) -> str:
    """Форматирует информацию об отправителе"""
    sender_name = user.first_name or ""
    if user.last_name:
        sender_name += f" {user.last_name}"
    if user.username:
        sender_name += f" (@{user.username})"

    return sender_name.strip()


def create_scheduled_report_message(modality: str, stats: dict, schedule_time: datetime) -> tuple[
    str, InlineKeyboardMarkup]:
    """Создает сообщение с отчетом и информацией о запланированной отправке"""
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

    full_report_text = (
        f"⏰ *ОТЧЕТ БУДЕТ ОТПРАВЛЕН ПОЗЖЕ*\n"
        f"🕐 Время отправки: {schedule_time.strftime('%H:%M:%S')}\n\n"
        f"{report_text}"
    )

    return full_report_text, create_report_keyboard(modality, stats)


def create_regular_report_message(modality: str, stats: dict) -> tuple[str, InlineKeyboardMarkup]:
    """Создает обычное сообщение с отчетом"""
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

    return report_text, create_report_keyboard(modality, stats)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    logger.info(f"Start command received from chat_id: {chat_id} ({get_user_description(chat_id)})")

    context.user_data['chat_id'] = chat_id

    if not check_access(chat_id):
        await update.message.reply_text("❌ Доступ запрещен. Бот доступен только для участников определенной группы.")
        return

    reply_markup = create_main_menu_keyboard()

    await update.message.reply_text(
        '👋 Привет! Я бот отделения лучевой диагностики КДЦ Ромашково.\n'
        'Выберите опцию из меню ниже:',
        reply_markup=reply_markup
    )


async def show_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id

    if not check_access(chat_id):
        await query.answer("❌ Доступ запрещен", show_alert=True)
        return

    await query.answer()

    reply_markup = create_main_menu_keyboard()

    await query.edit_message_text(
        '👋 Привет! Я бот отделения лучевой диагностики КДЦ Ромашково.\n'
        'Выберите опцию из меню ниже:',
        reply_markup=reply_markup
    )


async def update_report_message(context: ContextTypes.DEFAULT_TYPE, chat_id: int, message_id: int,
                                modality: str, stats: dict, schedule_time: datetime = None) -> None:
    """Обновляет сообщение с отчетом"""
    if schedule_time:
        report_text, reply_markup = create_scheduled_report_message(modality, stats, schedule_time)
    else:
        report_text, reply_markup = create_regular_report_message(modality, stats)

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
            new_message = await context.bot.send_message(
                chat_id=chat_id,
                text=report_text,
                reply_markup=reply_markup
            )
            context.user_data['last_report_message_id'] = new_message.message_id
        else:
            raise e


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id
    logger.info(f"Button press from chat_id: {chat_id} ({get_user_description(chat_id)}), data: {query.data}")

    if not check_access(chat_id):
        await query.answer("❌ Доступ запрещен", show_alert=True)
        return

    await query.answer()

    data = query.data

    if data == 'back_to_main':
        await show_main_menu(update, context)
        return

    if data.startswith('edit_patients_'):
        modality = data.replace('edit_patients_', '')
        context.user_data['editing'] = {
            'modality': modality,
            'field': 'patients',
            'report_message_id': query.message.message_id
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
            'report_message_id': query.message.message_id
        }
        await query.edit_message_text(
            text=f"Введите новое количество исследований для {modality}:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("↩️ Отмена", callback_data=f'back_to_{modality}')]])
        )
        return

    elif data.startswith('send_group_'):
        modality = data.replace('send_group_', '')

        stats_key = f'stats_{modality}'
        if stats_key in context.user_data:
            stats = context.user_data[stats_key]
        else:
            level = 'SERIES' if modality == 'RF' else 'STUDY'
            _, stats = await get_modality_report(modality, level)
            context.user_data[stats_key] = stats

        success, result = await send_report_to_group(context, modality, stats, update.callback_query.from_user)

        modality_names = {
            'RF': 'РЕНТГЕНОЛОГИЧЕСКИХ',
            'MG': 'МАММОГРАФИЧЕСКИХ',
            'CT': 'КТ',
            'MR': 'МРТ'
        }
        modality_name = modality_names.get(modality, modality)

        if success:
            await query.edit_message_text(
                text=f"✅ Отчет по {modality_name} успешно отправлен в группу!\n\n{result}",
                reply_markup=create_report_keyboard(modality, stats)
            )
        else:
            await query.edit_message_text(
                text=f"❌ {result}",
                reply_markup=create_report_keyboard(modality, stats)
            )
        return

    elif data.startswith('send_later_'):
        modality = data.replace('send_later_', '')

        stats_key = f'stats_{modality}'
        if stats_key in context.user_data:
            stats = context.user_data[stats_key]
        else:
            level = 'SERIES' if modality == 'RF' else 'STUDY'
            _, stats = await get_modality_report(modality, level)
            context.user_data[stats_key] = stats

        studies_count = stats['total_images'] if modality == 'RF' else stats['total_studies']
        patients_count = stats['unique_patients']

        schedule_time = get_random_schedule_time()
        now = datetime.now()

        if schedule_time <= now:
            success, result = await send_report_to_group(context, modality, stats, update.callback_query.from_user)

            modality_names = {
                'RF': 'РЕНТГЕНОЛОГИЧЕСКИХ',
                'MG': 'МАММОГРАФИЧЕСКИХ',
                'CT': 'КТ',
                'MR': 'МРТ'
            }
            modality_name = modality_names.get(modality, modality)

            if success:
                await query.edit_message_text(
                    text=f"✅ Отчет по {modality_name} успешно отправлен в группу!\n\n{result}",
                    reply_markup=create_report_keyboard(modality, stats)
                )
            else:
                await query.edit_message_text(
                    text=f"❌ {result}",
                    reply_markup=create_report_keyboard(modality, stats)
                )
            return
        else:
            save_scheduled_report(modality, patients_count, studies_count, update.callback_query.from_user,
                                  schedule_time, chat_id, stats)

            await update_report_message(context, chat_id, query.message.message_id, modality, stats, schedule_time)

            logger.info(f"📅 Отчет по {modality} запланирован на {schedule_time.strftime('%H:%M:%S')}")
            return

    elif data.startswith('back_to_'):
        modality = data.replace('back_to_', '')
        if modality == 'main':
            await show_main_menu(update, context)
            return

        stats_key = f'stats_{modality}'
        if stats_key in context.user_data:
            stats = context.user_data[stats_key]
        else:
            level = 'SERIES' if modality == 'RF' else 'STUDY'
            _, stats = await get_modality_report(modality, level)
            context.user_data[stats_key] = stats

        await update_report_message(context, chat_id, query.message.message_id, modality, stats)
        return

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
        elif data == 'MR':
            modality = 'MR'
            level = 'STUDY'
            text, stats = await get_modality_report(modality, level)
            context.user_data['stats_MR'] = stats
        elif data == 'help':
            help_text = (
                "ℹ️ *ПОМОЩЬ*\n\n"
                "*ВАЖНОЕ НАПОМИНАНИЕ:*\n\n"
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
                "*По всем вопросам обращайтесь к @Dockitin.*"
            )
            reply_markup = create_help_keyboard()
            await query.edit_message_text(text=help_text, reply_markup=reply_markup, parse_mode='Markdown')
            return
        else:
            text = "❌ Неизвестная команда"
            await query.edit_message_text(text=text)
            return

        if data in ['RG', 'MG', 'CT', 'MR']:
            reply_markup = create_report_keyboard(modality, stats)
            await query.edit_message_text(text=text, reply_markup=reply_markup)
        else:
            await query.edit_message_text(text=text)

    except Exception as e:
        logger.error(f"Error in button_handler: {e}")
        error_text = f"❌ Произошла ошибка при получении данных: {str(e)}"
        await query.edit_message_text(text=error_text)


async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    text = update.message.text

    if not check_access(chat_id):
        await update.message.reply_text(
            "❌ Доступ запрещен. Бот доступен только для врачей и лаборантов отделения лучевой диагностики.")
        return

    if 'editing' in context.user_data:
        editing = context.user_data['editing']
        modality = editing['modality']
        field = editing['field']

        report_message_id = editing.get('report_message_id')
        if not report_message_id:
            report_message_id = update.message.message_id - 1

        try:
            new_value = int(text)
            if new_value < 0:
                await update.message.reply_text("❌ Значение не может быть отрицательным. Попробуйте снова.")
                return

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

                await update_report_message(
                    context,
                    chat_id,
                    report_message_id,
                    modality,
                    stats
                )

                try:
                    await context.bot.delete_message(chat_id=chat_id, message_id=update.message.message_id)
                except BadRequest as e:
                    logger.warning(f"Could not delete message: {e}")

                del context.user_data['editing']

            else:
                await update.message.reply_text("❌ Ошибка: данные отчета не найдены. Попробуйте заново.")

        except ValueError:
            await update.message.reply_text("❌ Пожалуйста, введите целое число.")
    else:
        await update.message.reply_text("🤖 Используйте меню для выбора опций или команду /start")


async def scheduled_reports_checker(context: ContextTypes.DEFAULT_TYPE):
    """Периодическая проверка и отправка запланированных отчетов"""
    await check_scheduled_reports(context)


def main() -> None:
    # Проверка обязательных переменных
    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN не задан в .env файле")
        return

    if not GROUP_CHAT_ID:
        logger.error("❌ GROUP_CHAT_ID не задан в .env файле")
        return

    application = Application.builder() \
        .token(BOT_TOKEN) \
        .build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))
    application.add_handler(CommandHandler("logs", view_logs))

    job_queue = application.job_queue
    if job_queue:
        job_queue.run_repeating(scheduled_reports_checker, interval=30, first=10)
        logger.info("🔄 Запущена периодическая проверка запланированных отчетов (каждые 30 сек)")
    else:
        logger.error("❌ JobQueue недоступен")

    print("🤖 Бот запущен...")
    print("📅 Периодическая проверка запланированных отчетов запущена")

    # Вывод информации о конфигурации
    print(f"\n⚙️ Конфигурация бота:")
    print(f"   Группа для отчетов: {GROUP_CHAT_ID}")
    print(f"   Разрешенных пользователей: {len(ALLOWED_CHAT_IDS)}")
    print(f"   Администраторов: {len(ADMIN_IDS)}")
    print(f"   Режим тестирования: {'ВКЛЮЧЕН' if TEST_MODE else 'ВЫКЛЮЧЕН'}")
    print(f"   PACS сервер: {PACS_IP}:{PACS_PORT}")
    print(f"   PACS AE Title: {PACS_AE_TITLE}")
    print(f"   Client AE Title: {CLIENT_AE_TITLE}")

    if TEST_MODE:
        print("   ⚠️  Отчеты запланируются на 1 минуту вперед")
    else:
        print("   ⏰ Отчеты будут запланированы на 19:30-20:00")

    application.run_polling()


if __name__ == '__main__':
    main()