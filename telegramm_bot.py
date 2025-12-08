from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes


# Обработчик команды /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [InlineKeyboardButton(" Отчет по Рентгенографии", callback_data='RG')],
        [InlineKeyboardButton(" Отчет по Маммографии", callback_data='MG')],
        [InlineKeyboardButton(" Отчет по Компьютерной томографии", callback_data='CT')],
        [InlineKeyboardButton(" Отчет по Магнитно-резонансной томографии", callback_data='MR')],
        [InlineKeyboardButton(" Помощь", callback_data='help')],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        'Привет! Я бот отделения лучевой диагностики КДЦ Ромашково.\n'
        'Выберите опцию из меню ниже:',
        reply_markup=reply_markup
    )


# Обработчик нажатий на кнопки
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    data = query.data
    if data == 'RG':
        text = " Рабочие часы:\nПн-Пт: 8:00-20:00\nСб: 9:00-15:00\nВс: Выходной"
    elif data == 'MG':
        text = " Контакты:\n+7 (495) 123-45-67\nг. Ромашково, ул. Центральная, д. 1"
    elif data == 'CT':
        text = " Контакты:\n+7 (495) 123-45-67\nг. Ромашково, ул. Центральная, д. 1"
    elif data == 'MR':
        text = " Контакты:\n+7 (495) 123-45-67\nг. Ромашково, ул. Центральная, д. 1"
    elif data == 'help':
        text = " Помощь:\nОтчет по МРТ и рентгену в разработке"
    else:
        text = "Неизвестная команда"

    await query.edit_message_text(text=text)


# Обработчик текстовых сообщений
async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(update.message.text)


def main() -> None:
    application = Application.builder().token("8334858195:AAEJ2JjNROs3jQlnvYKZJCtjyFVPvs-JOVA").build()

    # Добавляем обработчики
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo))

    application.run_polling()


if __name__ == '__main__':
    main()