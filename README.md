# Osprey Aether 70+ (L/XL) + X-Bionic monitor: Vinted.pl + OLX.pl + Kufar.by -> Telegram

Мониторинг новых объявлений на **OLX.pl**, **Vinted.pl** и **Kufar.by** через GitHub Actions с уведомлениями, фото и автоматическим пересчётом цены из **zł в BYN** по курсу НБРБ в Telegram:
- **Osprey Aether** от 70 л, размер `L/XL` (или не указан; `S/M`, `XS/S`, `M`, `S`, `Ariel` отсеиваются)
- **X-Bionic** термобельё (мужское или без указания пола; все размеры кроме `S`/`XS`/`S-M`; цена до `400 zł` / эквивалент в BYN; без носков, шапок, перчаток, велоформы, детских и женских моделей)

## Настройка

1. Telegram: напишите боту `/start`, получите `chat.id` через `getUpdates`.
2. Репозиторий должен быть **публичным** (для публичных репозиториев GitHub Actions бесплатны без лимита минут).
3. `Settings -> Secrets and variables -> Actions`:
   - `TELEGRAM_BOT_TOKEN` — токен бота
   - `TELEGRAM_CHAT_ID` — ваш Telegram chat ID
   - `FIRECRAWL_API_KEY` — *(необязательно)* запасной путь для Vinted
4. `Actions -> osprey-monitor -> Run workflow`:
   - `dry_run` — тестовый прогон без отправки в Telegram
   - `send_existing` — отправить все текущие подходящие объявления с фото
   - `only_watcher` — запустить только `osprey` или `xbionic` (пусто = оба)
