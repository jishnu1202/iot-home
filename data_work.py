import telegram
import cv2
import json
from pathlib import Path

with Path(__file__).with_name("local_settings.json").open(encoding="utf-8") as settings_file:
    settings = json.load(settings_file)
count=5
bot = telegram.Bot(token=settings["telegram_bot_token"])
image_path = f'img{count}.jpg'
#bot.sendMessage(chat_id=settings["telegram_chat_id"], text='Hello, World!')

try:
    bot.sendPhoto(chat_id=settings["telegram_chat_id"], photo=open('img1.jpg', 'rb'))
except Exception as e:
    print("Error sending photo via Telegram:", e)
                    
