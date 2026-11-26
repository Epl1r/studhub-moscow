# StudHub Москва — 100% бесплатный и автономный ИИ-агрегатор для студентов

Собирает мероприятия, хакатоны, кейс-чемпионаты, стажировки и практики для студентов Москвы (IT и технологии, Бизнес, Финансы, Менеджмент) из 21 Telegram-канала и сайта. Работает без VPS и оплаты за хостинг: **GitHub Actions** обновляет `docs/data/items.json` каждые 4 часа, а **GitHub Pages** раздаёт Telegram Mini App (`docs/index.html`).

## Запуск за 5 минут

1. Создай **публичный** репозиторий на GitHub (например, `studhub-moscow`) и загрузи туда все файлы из этой папки.
2. В **Settings -> Actions -> General -> Workflow permissions** выбери **Read and write permissions** и нажми **Save**.
3. В **Settings -> Pages** выбери **Deploy from a branch**, ветку `main` и папку `/docs`, нажми **Save**.
4. *(Рекомендуется для ИИ-фильтрации)* В **Settings -> Secrets and variables -> Actions** добавь секреты:
   - `LLM_API_KEY` — бесплатный ключ от [Groq](https://console.groq.com/keys) или [Google AI Studio](https://aistudio.google.com/docs/api-key)
   - `LLM_BASE_URL` — например, `https://api.groq.com/openai/v1` (или `https://generativelanguage.googleapis.com/v1beta/openai/`)
   - `LLM_MODEL` — например, `llama-3.3-70b-versatile` (или `gemini-2.5-flash`)
   - *(Опционально для дайджестов в Telegram)* `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`
   > Если не задавать `LLM_API_KEY`, сборщик всё равно сработает на встроенном эвристическом классификаторе.
5. Перейди во вкладку **Actions -> Collect Student Opportunities** и нажми **Run workflow** для первого сбора (далее всё обновляется само каждые 4 часа).
6. В `@BotFather` настрой **Main Mini App** и укажи URL: `https://<твой-логин>.github.io/studhub-moscow/`.

## Как добавлять новые каналы и сайты

Открой файл `sources.json` прямо на GitHub, нажми иконку карандаша (Edit) и добавь новую запись по аналогии с остальными. При следующем запуске Actions новый источник автоматически попадёт в сбор.
