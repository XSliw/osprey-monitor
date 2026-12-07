# Osprey Aether 70+ (L/XL) monitor: Vinted.pl + OLX.pl -> Telegram

Мониторинг новых объявлений **Osprey Aether от 70 л (размер L/XL)** на **OLX.pl** и **Vinted.pl** через GitHub Actions с уведомлениями в Telegram.

## Настройка

1. Telegram: напишите боту `/start` (или любое сообщение), получите `chat.id` через `getUpdates`.
2. Репозиторий должен быть **публичным** (для публичных репозиториев GitHub Actions бесплатны без лимита минут).
3. `Settings -> Secrets and variables -> Actions`:
   - `TELEGRAM_BOT_TOKEN` — токен бота
   - `TELEGRAM_CHAT_ID` — ваш Telegram chat ID
   - `FIRECRAWL_API_KEY` — *(необязательно)* ключ с firecrawl.dev как запасной путь, если Vinted заблокирует прямые запросы с серверов GitHub
4. `Actions -> osprey-monitor -> Run workflow` (можно включить `dry_run` для проверки без отправки сообщений).

## Параметры в `monitor.py`

- `QUERIES` — поисковые запросы (`["osprey aether"]`)
- `MIN_LITERS` — минимальный объём (`70`)
- `MAX_PRICE_PLN` — максимальная цена в злотых (`None` = без ограничения)
- `ALLOW_UNKNOWN_SIZE` — присылать ли объявления без указанного размера (`True`, с пометкой)
- `FIRECRAWL_EVERY_MIN` — минимальный интервал между запросами к Firecrawl (`120` минут)
